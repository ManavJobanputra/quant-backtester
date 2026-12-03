# syntax=docker/dockerfile:1
# Reproducible Linux runtime for the qbt API (and CLI scripts).
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    QBT_DB_PATH=/app/var/qbt.db \
    QBT_DATA_DIR=/app/data \
    QBT_MAX_WORKERS=2 \
    QBT_LOG_LEVEL=INFO

WORKDIR /app

# Install dependencies first (better layer caching), then the package itself.
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install ".[data]"

COPY scripts ./scripts

RUN useradd --create-home --uid 10001 qbt \
    && mkdir -p /app/var /app/data \
    && chown -R qbt:qbt /app/var /app/data
USER qbt

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=5 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"

CMD ["uvicorn", "qbt.api.app:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
