# Design worker for LEGO Builder: takes one job off the Azure queue, runs Brickwright, uploads the result.
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim

# mesa-vulkan-drivers gives wgpu a software GPU (lavapipe): Brickwright draws previews with wgpu,
# and finishing a build fails without an adapter. Azure Container Apps has no GPU.
RUN apt-get update && apt-get install -y --no-install-recommends git curl unzip ca-certificates \
    mesa-vulkan-drivers libvulkan1 \
    && rm -rf /var/lib/apt/lists/*

# LDraw parts library (used by Brickwright's previews and by the allowed-parts check for part names).
RUN curl -fsSL -o /tmp/ldraw.zip https://library.ldraw.org/library/updates/complete.zip \
    && unzip -q /tmp/ldraw.zip -d /opt && rm /tmp/ldraw.zip \
    && rm -rf /opt/ldraw/models /opt/ldraw/*.exe /opt/ldraw/*.zip
ENV LDRAW_LIBRARY_PATH=/opt/ldraw

# Brickwright, pinned to the commit tested on 2026-12-18.
ARG BRICKWRIGHT_COMMIT=cea7e4cf66948ebf37ff231a5c91a07270353d6a
RUN git clone https://github.com/AvaLovelace1/brickwright /opt/brickwright \
    && cd /opt/brickwright && git checkout $BRICKWRIGHT_COMMIT && rm -rf .git assets
WORKDIR /opt/brickwright
# litellm imports `mcp` without declaring it, so it's added here.
RUN uv sync --frozen --no-dev && uv pip install mcp azure-identity azure-storage-queue azure-storage-blob

COPY worker.py parts.py /opt/worker/
ENV PYTHONUNBUFFERED=1 XDG_RUNTIME_DIR=/tmp
CMD ["/opt/brickwright/.venv/bin/python", "/opt/worker/worker.py"]
