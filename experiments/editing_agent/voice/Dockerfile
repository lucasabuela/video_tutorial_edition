# The voice sandbox contains the synthesizer, for offline use.
ARG EDITING_IMAGE=tutogen-editing-trial

FROM ${EDITING_IMAGE}
USER root
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/python HF_HOME=/opt/hf HF_HUB_DISABLE_TELEMETRY=1
RUN uv venv --python 3.12 /opt/tts \
    && uv pip install --no-cache --python /opt/tts/bin/python \
        pocket-tts==4.0.1 faster-whisper==1.2.1 --torch-backend cpu
COPY --chmod=755 say listen /usr/local/bin/
# Downloads the weights, and proves the voice and local transcriber work.
RUN sed -i 's/\r$//' /usr/local/bin/say /usr/local/bin/listen \
    && say /tmp/test.wav "Bonjour." && listen /tmp/test.wav \
    && rm /tmp/test.wav && chmod -R a+rX /opt
ENV HF_HUB_OFFLINE=1
USER node
