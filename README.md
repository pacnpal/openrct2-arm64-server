Docker: https://hub.docker.com/repository/docker/pacnpal/openrct2-arm64

### OpenRCT2 Arm64 Server

This repository contains the files necessary to build the Docker Arm64 image for OpenRCT2, so it can be run as a headless server.

## Building and releasing

The Dockerfile builds the native headless ARM64 server on Ubuntu 24.04,
pinned to OpenRCT2 v0.5.8 and its exact upstream commit. Clients must use a
compatible OpenRCT2 network version. To update upstream, update both
`OPENRCT2_REF` and `OPENRCT2_COMMIT` in the Dockerfile and the
fixture pin and checksum in `test_image.sh`, then run the native validation. The server
uses OpenRCT2's installed object and graphics data; the optional GUI title
sequences and audio packs are not downloaded for this headless image.

On a native ARM64 Docker host:

```bash
docker build --platform linux/arm64 -t openrct2-candidate:local .
bash test_image.sh openrct2-candidate:local
```

The **Validate ARM64 image** workflow runs these checks on pull requests
and can be dispatched without registry credentials or changing any tags.
It loads a checksum-verified upstream test park in a temporary Docker volume,
tests the egg installer, allocated port and listener, restart with an explicit
port, preserved save/config, and explicit load failure without a listening
socket for a corrupt park. The pinned engine may remain alive on its title
scene after a load failure; that does not satisfy the egg's readiness marker.
This does not test a real Wings panel or a compatible client's full map download.

The existing Docker Hub, GHCR, and combined release workflows can be dispatched
from main with the exact stable version pinned by `OPENRCT2_REF` in the
Dockerfile, without the leading `v` (currently `0.5.8`). Other versions, suffixes
and `latest` are refused before building. The native smoke test checks the CLI
reports that same version before registry login. They then push the exact tested
image first under the versioned tag and then under `latest`. Use the combined workflow to keep both
registries on the same build. Registry tags are not atomic across registries;
if a push fails, inspect both registries and the workflow before retrying.
A new published image does not automatically update running Wings servers.
Back up their saved parks and configuration before changing the image or
restarting a production instance.

## Running the server

Put an existing, valid saved park in
`/home/container/serverdata/serverfiles/saves` before starting the container.
Set `GAME_SAVE_NAME` to the filename (relative to that saves directory; the
default is `docker.park`). The entrypoint reports a missing or empty file
instead of creating an unusable park. OpenRCT2 still needs legitimately
available game data and any objects required by the park.

The entrypoint passes the selected park as the native positional argument and
uses `--user-data-path` for the adjacent `user-data` directory, where OpenRCT2
reads `config.ini` and stores its own user data and autosaves. To use a
different mounted tree, set `SERVER_FILES_DIR` to its absolute path; it must
contain the `saves` and `user-data` subdirectories. The standard paths remain
unchanged.

`GAME_CONFIG` is optional, space-separated extra native OpenRCT2 CLI options
(for example, `--address=127.0.0.1` for a local-only test). The entrypoint
accepts the old imported egg's standard `--config-path` and `--save-path`
arguments without forwarding them to OpenRCT2; conflicting custom directory
arguments are rejected to avoid reading a different configuration or park.
The new egg no longer generates the obsolete options or writes a separate
legacy INI.

Nonempty environment settings update the matching native INI keys, preserving
other settings. In particular, `PUBLIC=0` sets `advertise = false` and
`PUBLIC=1` sets `advertise = true` (the existing egg default).

Leave `GAME_PORT` blank for Wings to use its primary allocated port
(`SERVER_PORT`). An explicitly configured `GAME_PORT` still overrides it;
ensure that TCP port is allocated, especially when re-importing older eggs
with the previous 11753 default. Outside Wings, leaving both variables unset
preserves the native INI. A native `GAME_CONFIG --port` option can override
the INI, so use it only for an allocated port. The egg now matches the native listener
message rather than the wrapper's configuration-complete message. This is not
a substitute for a compatible client join.

The password is stored in `[network] default_password` rather than printed on the command
line. Other unset or empty settings preserve the existing native config values. The
old egg's public `Docker` password placeholder is ignored to avoid replacing a
real password; the new egg leaves it blank. Set a unique password if access
control is required (public discovery is not the same as join authorization).
CR-only INI line boundaries are normalized during managed updates.

OpenRCT2 supports autosave intervals of 1, 5, 15, 30 or 60 minutes.
`AUTOSAVE_ENABLED=0` disables autosaves; `AUTOSAVE_ENABLED=1` uses the selected
interval. The new egg defaults to 5 minutes; the old egg's unsupported
10-minute default uses 5 minutes with a warning. If a saved park's latest
progress is only in an autosave, choose that actual park for the next launch;
the entrypoint does not silently substitute another file.

Run the isolated startup regression tests with
`python3 test_entrypoint.py`. They record the CLI arguments and inspect
the generated INI without launching a game or connecting to a network.

Run `python3 test_release_guard.py` for isolated release-tag and CLI-version
checks; they do not contact either registry or run Docker.
