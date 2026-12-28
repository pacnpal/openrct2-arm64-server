Docker: https://hub.docker.com/repository/docker/pacnpal/openrct2-arm64

### OpenRCT2 Arm64 Server

This repository contains the files necessary to build the Docker Arm64 image for OpenRCT2, so it can be run as a headless server.

## Building

According to the [Official Documentation](https://github.com/OpenRCT2/OpenRCT2/wiki/Building-OpenRCT2-on-Linux), these are the requirements to build on Debian/Ubuntu:

Required packages:
```bash
# Core build dependencies
apt-get install -y git cmake pkg-config gcc g++ libsdl2-dev libicu-dev libjansson-dev libspeex-dev libspeexdsp-dev libcurl4-openssl-dev libcrypto++-dev libfontconfig1-dev libfreetype6-dev libpng-dev libssl-dev libzip-dev ninja-build 

# Optional, but recommended dependencies
apt-get install -y libduktape207 liblzma-dev libdbus-1-dev libunwind-dev
```

Note: Package names and versions may vary slightly depending on your distribution and version.

## Compilation Steps

1. Clone the repository and enter its directory:
```bash
git clone https://github.com/OpenRCT2/OpenRCT2.git
cd OpenRCT2
```

2. Create a build directory and enter it:
```bash
mkdir build
cd build
```

3. Configure the build (headless mode for server):
```bash
cmake .. -G Ninja -DCMAKE_INSTALL_PREFIX=/usr -DCMAKE_BUILD_TYPE=MinSizeRel -DDOWNLOAD_TITLE_SEQUENCES=OFF -DDOWNLOAD_OBJECTS=OFF -DDISABLE_GUI=ON -DDISABLE_TTF=ON -DUSE_MMAP=OFF
```

4. Build OpenRCT2:
```bash
ninja
```

# Build Actions Documentation

## update-and-build.sh
Script to automatically update and rebuild OpenRCT2 from source.

### Purpose
- Maintains fresh builds of OpenRCT2 by automatically handling the update and build process
- Ensures clean builds by removing previous local copies
- Streamlines the build process for the Linux container image
- Automatically installs and configures required dependencies

### Process Flow
1. Checks for and installs required packages (git, docker) if missing
2. Removes existing local repository if present
3. Clones latest version from OpenRCT2 GitHub repository
4. Initiates Linux container image build

### Dependencies
The script will automatically install:
- Git (for repository management)
- Docker (for container builds)

### Supported Package Managers
- apt-get (Debian/Ubuntu based systems)
- yum (Red Hat/CentOS based systems)

### Usage
```bash
./update-and-build.sh
```

### Permissions
- Script requires sudo access for package installation and docker operations
- Execute permissions are required for the script (`chmod +x update-and-build.sh`)

### Error Handling
- Validates package manager availability
- Checks for successful package installations
- Verifies Docker service status
- Handles repository clone failures
- Monitors Docker build process

The compiled binary will be located in the `build` directory as `openrct2`.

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
