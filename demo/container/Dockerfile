# Legwork public demo image.
# Build context = the legwork-app repo root (wrangler.jsonc: image_build_context ".."), so the demo
# always runs the exact commit being built. The repo-root .dockerignore keeps tests, docs, extension/,
# .git and any local data out of the context.
FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Install Legwork from this repo's own source (non-editable), then drop the sources.
WORKDIR /build
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN python -m pip install . \
    && rm -rf /build \
    && legwork --help >/dev/null

# Unprivileged runtime user; the app and guard files are root-owned and read-only.
RUN useradd --create-home --home-dir /home/demo --uid 10001 --shell /usr/sbin/nologin demo
WORKDIR /app
COPY demo/container/guard.py demo/container/start.sh /app/
RUN chmod 0555 /app/start.sh /app/guard.py

USER 10001:10001
EXPOSE 8080
CMD ["/bin/sh", "/app/start.sh"]
