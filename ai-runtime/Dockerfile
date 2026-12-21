# Self ai-runtime: a thin, internal-only octop-harness service. No Octop control plane.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    SC_AI_RUNTIME_WORKSPACE_ROOT=/data/workspaces

RUN groupadd --gid 10001 runtime \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /app --shell /usr/sbin/nologin runtime \
    && mkdir -p /app /data/workspaces \
    && chown 10001:10001 /data/workspaces

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir --no-compile --disable-pip-version-check -r requirements.txt

COPY app ./app
COPY OCTOP_HARNESS_LICENSE NOTICE.md ./

USER 10001:10001
EXPOSE 8091
# Liveness only: prevents the API from reporting a broken/missing engine as ready.
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; assert urllib.request.urlopen('http://127.0.0.1:8091/healthz', timeout=2).status == 200"]

# One worker, one asyncio loop: the active-run registry/cancel is process-local.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8091", "--workers", "1"]
