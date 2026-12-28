# Build the same upstream release as the supported multiplayer client.
FROM ubuntu:24.04 AS build-env
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install --no-install-recommends -y \
    ca-certificates \
    cmake \
    g++ \
    git \
    libcurl4-openssl-dev \
    libfontconfig1-dev \
    libfreetype6-dev \
    libicu-dev \
    libpng-dev \
    libssl-dev \
    libzip-dev \
    libzstd-dev \
    ninja-build \
    nlohmann-json3-dev \
    pkg-config \
    zlib1g-dev \
 && rm -rf /var/lib/apt/lists/*

ARG OPENRCT2_REF=v0.5.8
ARG OPENRCT2_COMMIT=7a2f140c39b66336139468ed0892de1d1b1fc6a0
WORKDIR /openrct2
RUN git clone --depth 1 --branch "$OPENRCT2_REF" https://github.com/OpenRCT2/OpenRCT2 . \
 && test "$(git rev-parse HEAD)" = "$OPENRCT2_COMMIT" \
 && cmake -S . -B build -G Ninja \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_INSTALL_PREFIX=/usr \
    -DDISABLE_GUI=ON \
    -DDISABLE_DISCORD_RPC=ON \
    -DDOWNLOAD_TITLE_SEQUENCES=OFF \
    -DDOWNLOAD_OPENSFX=OFF \
    -DDOWNLOAD_OPENMUSIC=OFF \
    -DENABLE_HEADERS_CHECK=OFF \
 && cmake --build build --parallel 2 \
 && DESTDIR=/openrct2-install cmake --install build \
 && find /openrct2-install/usr/lib -type f -name libopenrct2.a -delete \
 && test -f /openrct2-install/usr/share/openrct2/g2.dat \
 && test -d /openrct2-install/usr/share/openrct2/object

# Build runtime image
FROM ubuntu:24.04

ENV USER=container \
    HOME=/home/container \
    DEBIAN_FRONTEND=noninteractive

# Noble's runtime library names must match its native build libraries.
RUN apt-get update \
 && apt-get install --no-install-recommends -y \
    ca-certificates \
    curl \
    jq \
    libcurl4t64 \
    libfontconfig1 \
    libfreetype6 \
    libicu74 \
    libpng16-16t64 \
    libssl3t64 \
    libzip4t64 \
    libzstd1 \
    zlib1g \
 && rm -rf /var/lib/apt/lists/* \
 && useradd -d "$HOME" -m container \
 && install -d -o container -g container \
    "$HOME/serverdata" "$HOME/serverdata/serverfiles" \
    "$HOME/serverdata/serverfiles/user-data" \
    "$HOME/serverdata/serverfiles/user-data/logs" \
    "$HOME/serverdata/serverfiles/saves"

COPY --from=build-env /openrct2-install/usr/ /usr/
COPY --chmod=755 entrypoint.sh /entrypoint.sh

WORKDIR /home/container/serverdata
EXPOSE 11753
USER container
RUN openrct2-cli --version
ENTRYPOINT ["/bin/bash", "/entrypoint.sh"]
