# Self AI sandbox: isolated Python execution for the native Agent runtime (Phase C2).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
    PIP_TRUSTED_HOST=pypi.tuna.tsinghua.edu.cn

# bubblewrap creates an unprivileged user/mount/PID/network namespace per job.
# The container keeps cap_drop ALL + no-new-privileges; seccomp is released only
# so the unprivileged namespace syscalls used by bubblewrap are available.
RUN apt-get update \
    && apt-get install -y --no-install-recommends bubblewrap \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 sandbox \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /app --shell /usr/sbin/nologin sandbox \
    && mkdir -p /app /workspace /data /opt /srv /tmp/sc-sandbox-runs \
    && chown 10001:10001 /app /tmp/sc-sandbox-runs

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir --no-compile -r requirements.txt --index-url https://pypi.tuna.tsinghua.edu.cn/simple

COPY app ./app
COPY README.md ./

USER 10001:10001
EXPOSE 8092
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; assert urllib.request.urlopen('http://127.0.0.1:8092/healthz', timeout=2).status == 200"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8092", "--workers", "1"]
