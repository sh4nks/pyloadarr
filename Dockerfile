ARG PYTHON_VERSION=3.14

FROM python:${PYTHON_VERSION}-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /bin/

ENV UV_PYTHON_DOWNLOADS=0 \
    UV_LINK_MODE=copy

WORKDIR /app

RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-dev --extra plugins --no-install-project

COPY . /app

RUN --mount=type=cache,target=/root/.cache/uv \
    PATH="/app/.venv/bin:$PATH" bin/build_locale.sh && \
    uv sync --locked --no-dev --extra plugins --no-editable --compile-bytecode


FROM python:${PYTHON_VERSION}-slim

ARG APT_PACKAGES="7zip ffmpeg tesseract-ocr unrar"

# unrar is only in Debian's non-free section
RUN sed -i 's/^Components: main$/Components: main non-free/' /etc/apt/sources.list.d/debian.sources && \
    apt-get update && \
    apt-get install --yes --no-install-recommends $APT_PACKAGES && \
    rm -rf /var/lib/apt/lists/* && \
    useradd --uid 1000 --user-group --home-dir /config --no-create-home pyload && \
    install --directory --owner pyload --group pyload /config /downloads

COPY --from=builder /app/.venv /app/.venv
COPY docker/pyload.cfg /usr/local/share/pyload/pyload.cfg
COPY docker/entrypoint.sh /usr/local/bin/pyload-entrypoint

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    LANG=C.UTF-8 \
    HOME=/config

USER pyload

EXPOSE 8000 9666

VOLUME /config /downloads

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/robots.txt', timeout=4)"]

LABEL org.opencontainers.image.title="pyLoadarr" \
      org.opencontainers.image.description="The free and open-source Download Manager written in pure Python" \
      org.opencontainers.image.licenses="AGPL-3.0-or-later"

ENTRYPOINT ["pyload-entrypoint"]
