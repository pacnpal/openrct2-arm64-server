#!/usr/bin/env bash
# Keep versioned publication and the native runtime check tied to the source pin.
set -euo pipefail

fail() {
    printf 'Release guard: %s\n' "$*" >&2
    exit 1
}

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
pin=$(sed -n 's/^ARG OPENRCT2_REF=//p' "$root/Dockerfile")
[[ "$pin" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] ||
    fail 'Dockerfile must pin exactly one stable OpenRCT2 release (vX.Y.Z).'
expected=${pin#v}

case "${1:-}" in
    request)
        [[ $# == 4 ]] || fail 'Usage: release_guard.sh request DESTINATION VERSION REF'
        case "$2" in
            none)
                # The no-push validation workflow has no release input.
                ;;
            dockerhub|ghcr|both)
                [[ "$4" == refs/heads/main ]] || fail 'Publish only from main.'
                [[ "$3" == "$expected" ]] ||
                    fail "Requested image tag must exactly match the pinned release '$expected'."
                ;;
            *) fail 'Unknown publish destination.' ;;
        esac
        ;;
    runtime)
        [[ $# == 2 ]] || fail 'Usage: release_guard.sh runtime VERSION_OUTPUT'
        # The CLI prints e.g. "OpenRCT2, v0.5.8 (7a2f140 on HEAD)".
        # Match its version field, not a substring or the separate network version.
        actual=$(sed -nE 's/^OpenRCT2, v([^[:space:]]+)([[:space:]].*)?$/\1/p' "$2")
        [[ "$actual" == "$expected" ]] ||
            fail "CLI version does not match the pinned release '$expected'."
        ;;
    *) fail 'Usage: release_guard.sh {request DESTINATION VERSION REF|runtime VERSION_OUTPUT}' ;;
esac
