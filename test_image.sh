#!/usr/bin/env bash
# Native, isolated integration test of the exact image that may be published.
set -euo pipefail
image=${1:?Usage: test_image.sh IMAGE}
root=$(mktemp -d)
volume="openrct2-test-${RANDOM}-$$"
server="openrct2-test-server-${RANDOM}-$$"
cleanup() {
    docker rm -f "$server" >/dev/null 2>&1 || true
    docker volume rm "$volume" >/dev/null 2>&1 || true
    rm -rf -- "$root"
}
trap cleanup EXIT
test "$(uname -m)" = aarch64
test "$(docker image inspect --format '{{.Architecture}}' "$image")" = arm64
docker run --rm --network none --entrypoint openrct2-cli "$image" --version | tee "$root/version"
bash "$(dirname -- "$0")/release_guard.sh" runtime "$root/version"

# Upstream redistributable test fixture, pinned and checksum verified.
curl --fail --silent --show-error --location \
    'https://raw.githubusercontent.com/OpenRCT2/OpenRCT2/7a2f140c39b66336139468ed0892de1d1b1fc6a0/test/tests/testdata/parks/testReversedTrains.park' \
    --output "$root/test.park"
printf '%s  %s\n' 29625ad72fc4982271e3c3baaaeb68714f8c8fd195bb28524e114a3785df9e8b "$root/test.park" | sha256sum -c -
chmod 644 "$root/test.park"
docker volume create "$volume" >/dev/null

# Exercise the egg's installer against a fresh mounted directory. Wings
# subsequently sets the server volume's ownership; reproduce that here.
jq -r '.scripts.installation.script' egg-openrct2-arm64-server.json | tr -d '\r' |
    docker run --rm -i --network none --user 0 -w /mnt/server \
        -v "$volume:/mnt/server" --entrypoint /bin/bash "$image"
docker run --rm --network none --user 0 -w /mnt/server \
    -v "$volume:/mnt/server" -v "$root/test.park:/tmp/fixture.park:ro" \
    --entrypoint /bin/bash "$image" -ec '
        cp /tmp/fixture.park serverdata/serverfiles/saves/test.park
        printf "corrupt park" > serverdata/serverfiles/saves/corrupt.park
        chown -R container:container serverdata
    '

start() {
    docker run -d --name "$server" --network none \
        -v "$volume:/home/container" \
        -e "GAME_SAVE_NAME=$1" -e "SERVER_PORT=$2" -e "GAME_PORT=${3:-}" \
        -e PUBLIC=0 -e AUTOSAVE_ENABLED=0 \
        -e 'GAME_CONFIG=--address=127.0.0.1 --rct2-data-path=/tmp' \
        "$image" >/dev/null
}

ready() {
    local port=$1
    for _ in $(seq 1 120); do
        if docker logs "$server" 2>&1 | grep -F "Listening for clients on 127.0.0.1:$port" >/dev/null &&
            docker exec "$server" /bin/bash -c 'true < "/dev/tcp/127.0.0.1/$1"' _ "$port"; then
            return 0
        fi
        if [[ $(docker inspect --format '{{.State.Running}}' "$server") != true ]]; then
            break
        fi
        sleep 1
    done
    docker logs "$server" >&2
    return 1
}

# Default Wings allocation, then explicit override on the same volume.
start test.park 11754
ready 11754
docker stop --time 15 "$server" >/dev/null
docker rm "$server" >/dev/null
start test.park 11754 11755
ready 11755
docker stop --time 15 "$server" >/dev/null
docker rm "$server" >/dev/null

# The original park and real configuration survive stop/start.
docker run --rm --network none -v "$volume:/home/container" \
    --entrypoint /bin/bash "$image" -ec '
        cd serverfiles
        printf "%s  %s\n" 29625ad72fc4982271e3c3baaaeb68714f8c8fd195bb28524e114a3785df9e8b saves/test.park | sha256sum -c -
        grep -E "^default_port[[:space:]]*=[[:space:]]*11755$" user-data/config.ini
        grep -E "^advertise[[:space:]]*=[[:space:]]*false$" user-data/config.ini
    '

# Invalid park must report a load failure and never satisfy the egg readiness
# marker. OpenRCT2 v0.5.8 falls back to the title scene on load failure; the
# headless process can remain alive there without starting a network server.
start corrupt.park 11754
wait_status=0
timeout 60 docker wait "$server" >/dev/null || wait_status=$?
# A bounded timeout is expected for the idle title scene, not a Docker error.
if [[ "$wait_status" != 0 && "$wait_status" != 124 ]]; then
    docker logs "$server" >&2
    exit "$wait_status"
fi
docker logs "$server" > "$root/corrupt.log" 2>&1
cat "$root/corrupt.log"
grep -F "Failed to load '/home/container/serverdata/serverfiles/saves/corrupt.park'" "$root/corrupt.log"
if grep -F 'Listening for clients on ' "$root/corrupt.log"; then
    echo 'Corrupt park incorrectly reached readiness' >&2
    exit 1
fi
running=$(docker inspect --format '{{.State.Running}}' "$server")
if [[ "$running" == true ]]; then
    docker exec "$server" /bin/bash -c '
        if true < /dev/tcp/127.0.0.1/11754; then
            echo "Corrupt park unexpectedly has a listening socket" >&2
            exit 1
        fi
    '
elif [[ "$running" != false ]]; then
    echo "Unexpected container state: $running" >&2
    exit 1
fi
echo 'Native ARM64 image startup, allocation, restart, and corrupt-park checks passed.'
