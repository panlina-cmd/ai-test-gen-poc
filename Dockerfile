# syntax=docker/dockerfile:1.7
# AI Test Gen service — multi-stage build for AWS ECS Fargate.
#
# Stage 1 (builder): install Python deps into a self-contained tree.
# Stage 2 (runtime): copy the tree into a clean python:3.12-slim image,
# drop privileges, and run uvicorn. No build toolchain ships in the
# final image — keeps it small (≤200 MB target) and reduces CVE surface.

# ─────────────────────────────── builder ───────────────────────────────
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# build-essential is needed by some wheels (e.g. scikit-learn deps) when
# binary wheels aren't published for the current platform.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY tools/test_gen/requirements.txt /build/requirements.txt

# Strip dev-only tooling (pytest, ruff) from the runtime install. They
# stay in tools/test_gen/requirements.txt so local dev + CI keep using
# the same file, but the production image carries only what uvicorn
# actually loads. Without this filter the image lands ~250 MB; with
# it, we stay comfortably under the 200 MB target.
RUN grep -Ev '^(pytest|ruff)([<>=!~ ]|$)' /build/requirements.txt \
        > /build/runtime-requirements.txt \
    && pip install --no-cache-dir \
        --target=/install/lib/python3.12/site-packages \
        -r /build/runtime-requirements.txt

# ─────────────────────────────── runtime ───────────────────────────────
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/usr/local/lib/python3.12/site-packages \
    PATH=/install/bin:$PATH \
    STATE_DB_PATH=/app/data/state.db

# Bring in the prebuilt site-packages tree from the builder stage. The
# wheels live under /install/lib/python3.12/site-packages which we add
# to PYTHONPATH below via a .pth file in the system site-packages dir.
COPY --from=builder /install /install

# Make builder-installed packages discoverable by the system python
# without overriding the stdlib path. A single .pth file is the lightest
# way to graft an extra site-packages dir onto sys.path.
RUN echo "/install/lib/python3.12/site-packages" \
        > /usr/local/lib/python3.12/site-packages/install.pth

WORKDIR /app

# Application code. Keep this list narrow — .dockerignore takes care of
# the rest, but we copy explicit subtrees to make the image surface easy
# to audit.
COPY tools/             /app/tools/
COPY domain-context.yaml /app/domain-context.yaml

# Non-root runtime user. UID matches the EFS access-point posix-user so
# state.db files written into /app/data are owned correctly.
RUN groupadd --system --gid 10001 app \
    && useradd  --system --uid 10001 --gid 10001 --home /app --shell /sbin/nologin app \
    && mkdir -p /app/data \
    && chown -R app:app /app

USER app:app

EXPOSE 8080

# Use stdlib urllib so we don't have to bundle curl in the runtime layer.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys;\
sys.exit(0 if urllib.request.urlopen('http://localhost:8080/healthz', timeout=4).status == 200 else 1)"

CMD ["uvicorn", "tools.test_gen.service:app", "--host", "0.0.0.0", "--port", "8080"]
