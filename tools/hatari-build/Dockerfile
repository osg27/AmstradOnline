# Reproducible build environment for the EmulatorJS Hatari (Atari ST) core.
# Mirrors EmulatorJS/build's devcontainer (Debian + emsdk 3.1.74), pinned.
FROM debian:bookworm

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates git python3 make build-essential pkgconf p7zip-full xz-utils bzip2 cmake \
    && rm -rf /var/lib/apt/lists/*

ARG EMSDK_VERSION=3.1.74
RUN git clone https://github.com/emscripten-core/emsdk.git /emsdk \
    && cd /emsdk && git checkout 3.1.74 \
    && ./emsdk install ${EMSDK_VERSION} && ./emsdk activate ${EMSDK_VERSION}

ENV EMSDK=/emsdk

WORKDIR /work
COPY build-core.sh /usr/local/bin/build-core.sh
RUN chmod +x /usr/local/bin/build-core.sh
ENTRYPOINT ["/usr/local/bin/build-core.sh"]
