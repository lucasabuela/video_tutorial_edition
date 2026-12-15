# Isolated environment of the editing trial: HyperFrames, Chrome and ffmpeg, all pinned.
# Adapted from packages/cli/src/docker/Dockerfile.render of HyperFrames (Apache-2.0).
FROM node:22.23.5-bookworm-slim

ARG TARGETARCH

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl unzip xz-utils python3 \
    libgbm1 libnss3 libatk-bridge2.0-0 libdrm2 libxcomposite1 \
    libxdamage1 libxrandr2 libcups2 libasound2 libpangocairo-1.0-0 \
    libxshmfence1 libgtk-3-0 fonts-liberation fonts-dejavu-core fontconfig \
    && rm -rf /var/lib/apt/lists/*

ARG FFMPEG_RELEASE=https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-02-28-12-59
ARG FFMPEG_BUILD=ffmpeg-n8.0.1-66-g27b8d1a017
RUN case "$TARGETARCH" in \
      amd64) ARCH=linux64; SHA=26d2ecd0cefba99f9d1ea92252a3a4f743a58df4c1c3cf9f8bbaaa40b1fca5b0 ;; \
      arm64) ARCH=linuxarm64; SHA=d72cc324cb65dd92a9ffe699cc95ccbacfef4def8d3ad9fe2b5164a6a71b9595 ;; \
    esac \
    && curl -fsSL -o /tmp/f.tar.xz "$FFMPEG_RELEASE/$FFMPEG_BUILD-$ARCH-gpl-8.0.tar.xz" \
    && echo "$SHA  /tmp/f.tar.xz" | sha256sum -c - \
    && tar -xJf /tmp/f.tar.xz -C /usr/local/bin --strip-components=2 --wildcards '*/bin/ffmpeg' '*/bin/ffprobe' \
    && rm /tmp/f.tar.xz

# Chrome for Testing has no linux-arm64 build: Playwright's is used there.
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/browser
RUN if [ "$TARGETARCH" = "amd64" ]; then \
      npx --yes @puppeteer/browsers install chrome-headless-shell@158.0.8127.107 --path /opt/browser; \
    else \
      npx --yes playwright-core@1.61.1 install chromium-headless-shell; \
    fi \
    && ln -s "$(find /opt/browser \( -name chrome-headless-shell -o -name headless_shell \) -type f | head -1)" \
      /usr/local/bin/headless-shell \
    && /usr/local/bin/headless-shell --version

RUN npm install -g hyperframes@0.10.40

# The container has no network at run time: GSAP is served from the project itself.
# /work is the HyperFrames project; the trial mounts the base video in assets/, read-only.
RUN mkdir -p /work/assets && cd /tmp && npm pack gsap@3.14.2 \
    && tar -xzf gsap-3.14.2.tgz && cp package/dist/gsap.min.js /work/assets/ \
    && rm -rf package gsap-3.14.2.tgz && chown -R node:node /work

ENV PRODUCER_HEADLESS_SHELL_PATH=/usr/local/bin/headless-shell \
    PUPPETEER_EXECUTABLE_PATH=/usr/local/bin/headless-shell \
    CONTAINER=true HYPERFRAMES_NO_TELEMETRY=1 DO_NOT_TRACK=1 \
    HYPERFRAMES_NO_UPDATE_CHECK=1 HYPERFRAMES_NO_AUTO_INSTALL=1 HYPERFRAMES_SKIP_SKILLS=1

USER node
WORKDIR /work
CMD ["sleep", "infinity"]
