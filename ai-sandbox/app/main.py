"""Internal-only HTTP surface for the Self AI code sandbox (C2).

Only self_backend can call this service (shared bearer token, internal Docker
network). The code is executed by executor.run_job in a per-job bubblewrap
namespace; this process never sends model output to a host shell.
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import os
import shutil
import threading
from pathlib import Path
from typing import Any, Dict

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app import executor

SERVICE_VERSION = "1.0.0"
TOKEN = os.environ.get("SC_AI_SANDBOX_TOKEN", "")
WORKSPACES = Path(os.environ.get("SC_AI_SANDBOX_USER_WORKSPACES", "/data/user-workspaces"))
RUN_ROOT = Path(os.environ.get("SC_AI_SANDBOX_RUN_ROOT", "/tmp/sc-sandbox-runs"))
_JOB_LOCK = threading.Lock()

app = FastAPI(title="Self AI Sandbox", docs_url=None, redoc_url=None, openapi_url=None)
logger = logging.getLogger("self.ai.sandbox")


class ExecuteBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    runId: int = Field(ge=1)
    userId: int = Field(ge=1)
    code: str = Field(min_length=1, max_length=executor.MAX_CODE_CHARS)
    timeoutSeconds: int = Field(default=executor.DEFAULT_TIMEOUT_SECONDS, ge=1, le=executor.MAX_TIMEOUT_SECONDS)


def require_service(authorization: str = Header(default="")) -> None:
    if not TOKEN:
        raise HTTPException(status_code=503, detail="沙箱服务未配置访问令牌")
    supplied = authorization[7:].strip() if authorization.lower().startswith("bearer ") else ""
    if not supplied or not hmac.compare_digest(supplied, TOKEN):
        raise HTTPException(status_code=401, detail="未授权的沙箱请求")


@app.get("/healthz")
def healthz() -> Dict[str, Any]:
    bwrap = os.path.isfile(executor.BWRAP) and os.access(executor.BWRAP, os.X_OK)
    if not bwrap:
        raise HTTPException(status_code=503, detail="bubblewrap 不可用")
    return {
        "status": "ok",
        "service": "self-ai-sandbox",
        "version": SERVICE_VERSION,
        "engine": "bubblewrap",
        "isolation": "user+mount+pid+net+cgroup namespaces",
        "maxTimeoutSeconds": executor.MAX_TIMEOUT_SECONDS,
        "maxInputMiB": executor.MAX_INPUT_BYTES // (1024 * 1024),
        "maxOutputMiB": executor.MAX_OUTPUT_TOTAL_BYTES // (1024 * 1024),
        "capabilities": ["python", "numpy", "pandas", "scipy", "statsmodels", "matplotlib", "openpyxl", "python-docx", "python-pptx"],
    }


@app.post("/v1/execute")
async def execute(body: ExecuteBody, _: None = Depends(require_service)) -> Dict[str, Any]:
    if not os.path.isdir(WORKSPACES):
        raise HTTPException(status_code=503, detail="沙箱工作区挂载不可用")
    source = WORKSPACES / ("u%d" % int(body.userId))
    if not _JOB_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="代码沙箱正忙，请稍后再试")
    try:
        result = await asyncio.to_thread(
            executor.run_job,
            workspace_source=source,
            user_id=body.userId,
            run_id=body.runId,
            code=body.code,
            timeout_seconds=body.timeoutSeconds,
            run_root=RUN_ROOT,
        )
        return result
    except executor.SandboxInputError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        logger.exception("sandbox job failed")
        raise HTTPException(status_code=500, detail="代码沙箱执行失败或内部错误，结果不可用")
    finally:
        _JOB_LOCK.release()
