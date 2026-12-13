# The voice sandbox contains the synthesizer and verifier for offline use.
ARG EDITING_IMAGE=tutogen-editing-trial

FROM debian:bookworm-slim AS whisper-build
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates cmake g++ git make && rm -rf /var/lib/apt/lists/*
RUN git clone --depth 1 --branch v1.8.3 https://github.com/ggml-org/whisper.cpp /src \
    && cmake -S /src -B /build -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF \
        -DGGML_NATIVE=OFF -DGGML_OPENMP=OFF -DWHISPER_BUILD_TESTS=OFF \
    && cmake --build /build --target whisper-cli --parallel 2

FROM ${EDITING_IMAGE}
USER root
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
COPY --from=whisper-build /build/bin/whisper-cli /usr/local/bin/whisper-cli
RUN mkdir -p /opt/whisper \
    && curl -fsSL --retry 3 \
        https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin \
        -o /opt/whisper/model.bin \
    && echo '394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2  /opt/whisper/model.bin' \
        | sha256sum -c -
ENV UV_PYTHON_INSTALL_DIR=/opt/python HF_HOME=/opt/hf HF_HUB_DISABLE_TELEMETRY=1
RUN uv venv --python 3.12 /opt/tts \
    && uv pip install --no-cache --python /opt/tts/bin/python pocket-tts==4.0.1 \
        --torch-backend cpu
COPY --chmod=755 say /usr/local/bin/say
# Downloads the weights, and proves the voice works.
RUN say /tmp/test.wav "Bonjour." && rm /tmp/test.wav && chmod -R a+rX /opt
ENV HF_HUB_OFFLINE=1
USER node
