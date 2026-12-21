"""Client and artifact persistence for the Self AI code sandbox (C2).

Only the internal ai-sandbox service executes code. This module sends the
approved job to it, verifies returned artifacts and stores them in the same
private artifact/usage ledger as generated documents. Sandbox output is
untrusted model-written data: it is exposed to the user only as private
AiArtifact blobs, never as files in the public static tree.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import os
import re
from datetime import datetime, timedelta
from pathlib import PurePosixPath
from typing import Any, Dict, List

import httpx
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.ai import AiArtifact, AiDocumentUsage
from app.services import ai_documents

SANDBOX_DEFAULT_TIMEOUT_SECONDS = 20
SANDBOX_MAX_TIMEOUT_SECONDS = 30
SANDBOX_MAX_CODE_CHARS = 18000
SANDBOX_HTTP_GRACE_SECONDS = 15
MAX_STDOUT_CHARS = 4500
MAX_STDERR_CHARS = 4500
_UNSAFE_FILENAME = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')


def sandbox_url() -> str:
    return os.environ.get("SC_AI_SANDBOX_URL", "").strip().rstrip("/")


def sandbox_token() -> str:
    return os.environ.get("SC_AI_SANDBOX_TOKEN", "").strip()


def sandbox_configured() -> bool:
    return bool(sandbox_url() and sandbox_token())


def _safe_filename(raw: Any) -> str:
    name = _UNSAFE_FILENAME.sub("_", str(raw or "").strip())[:200]
    return name or "sandbox-output.bin"


def _format_of(filename: str) -> str:
    suffix = PurePosixPath(filename).suffix.lower().lstrip(".")
    return suffix[:16] if re.fullmatch(r"[a-z0-9]{1,16}", suffix or "") else "bin"


def _decode_outputs(outputs: Any) -> List[Dict[str, Any]]:
    """Validate and decode each base64 output; skip malformed single outputs."""
    decoded: List[Dict[str, Any]] = []
    if not isinstance(outputs, list):
        return decoded
    for item in outputs[:80]:
        if not isinstance(item, dict):
            continue
        rel = str(item.get("path") or "").strip().replace("\\", "/")
        parts = PurePosixPath(rel).parts
        if not rel or rel.startswith("/") or ".." in parts or any(":" in p for p in parts):
            continue
        try:
            raw = base64.b64decode(str(item.get("dataBase64") or ""), validate=True)
        except (ValueError, binascii.Error):
            continue
        if not raw or len(raw) > ai_documents.MAX_ARTIFACT_BYTES:
            continue
        expected_sha = str(item.get("sha256") or "").lower()
        if expected_sha and hashlib.sha256(raw).hexdigest() != expected_sha:
            continue
        try:
            stated_size = int(item.get("sizeBytes") or 0)
        except (TypeError, ValueError):
            stated_size = 0
        if stated_size and stated_size != len(raw):
            continue
        decoded.append({
            "path": rel,
            "name": item.get("name") or PurePosixPath(rel).name,
            "sizeBytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "mimeType": str(item.get("mimeType") or "application/octet-stream")[:160],
            "content": raw,
        })
    return decoded


def _quota_state(db: Session, user_id: int, run_id: int) -> Dict[str, int]:
    cutoff = datetime.now() - timedelta(hours=24)
    base = db.query(AiDocumentUsage).filter(AiDocumentUsage.user_id == user_id)
    day = base.filter(AiDocumentUsage.create_time >= cutoff)
    run_count = int(base.filter(AiDocumentUsage.run_id == run_id).count())
    day_count = int(day.count())
    used_bytes = int(day.with_entities(func.coalesce(func.sum(AiDocumentUsage.size_bytes), 0)).scalar() or 0)
    return {
        "run_count": run_count,
        "day_count": day_count,
        "used_bytes": used_bytes,
        "run_remaining": max(0, ai_documents.MAX_DOCS_PER_RUN - run_count),
        "day_remaining": max(0, ai_documents.MAX_DOCS_PER_USER_24H - day_count),
        "byte_remaining": max(0, ai_documents.MAX_USER_BYTES_24H - used_bytes),
    }


def _store_outputs(db: Session, user_id: int, conversation_id: Any, run_id: int,
                   outputs: List[Dict[str, Any]]) -> tuple[List[Dict[str, Any]], List[str]]:
    """Create private artifacts within the existing document quota ledger."""
    state = _quota_state(db, user_id, run_id)
    artifacts: List[Dict[str, Any]] = []
    errors: List[str] = []
    for item in outputs:
        if state["run_remaining"] <= 0:
            errors.append("已达到单次运行 3 个文档产物的配额，输出 " + item["path"] + " 未保存")
            continue
        if state["day_remaining"] <= 0:
            errors.append("已达到近 24 小时 40 个文档产物的配额，输出 " + item["path"] + " 未保存")
            continue
        if len(item["content"]) > state["byte_remaining"]:
            errors.append("已达到近 24 小时 20 MiB 文档总量配额，输出 " + item["path"] + " 未保存")
            continue
        filename = _safe_filename(item["name"])
        artifact = AiArtifact(
            user_id=user_id,
            conversation_id=conversation_id,
            run_id=run_id,
            title=filename[:120],
            filename=filename,
            format=_format_of(filename),
            mime_type=item["mimeType"],
            size_bytes=len(item["content"]),
            sha256=item["sha256"],
            content=item["content"],
            create_time=datetime.now(),
        )
        db.add(artifact)
        db.flush()
        db.add(AiDocumentUsage(
            user_id=user_id,
            conversation_id=conversation_id,
            run_id=run_id,
            artifact_id=artifact.id,
            size_bytes=len(item["content"]),
            create_time=datetime.now(),
        ))
        state["run_remaining"] -= 1
        state["day_remaining"] -= 1
        state["byte_remaining"] -= len(item["content"])
        item_meta = ai_documents.artifact_dict(artifact)
        item_meta["path"] = item["path"]
        artifacts.append(item_meta)
    return artifacts, errors


def discard_sandbox_artifacts(db: Session, user_id: int, artifact_ids: Any) -> int:
    """Undo: delete only this user's artifacts; the quota ledger stays append-only."""
    ids: List[int] = []
    for value in artifact_ids or []:
        try:
            ids.append(int(value))
        except (TypeError, ValueError):
            continue
    if not ids:
        return 0
    q = db.query(AiArtifact).filter(AiArtifact.id.in_(ids), AiArtifact.user_id == user_id)
    return int(q.delete(synchronize_session=False))


def _call_sandbox(code: str, timeout_seconds: int, run_id: int, user_id: int) -> Dict[str, Any]:
    http_timeout = httpx.Timeout(timeout_seconds + SANDBOX_HTTP_GRACE_SECONDS, connect=3.0)
    try:
        with httpx.Client(timeout=http_timeout) as client:
            response = client.post(
                sandbox_url() + "/v1/execute",
                json={"runId": run_id, "userId": user_id, "code": code, "timeoutSeconds": timeout_seconds},
                headers={"Authorization": "Bearer " + sandbox_token()},
            )
    except httpx.HTTPError as exc:
        raise RuntimeError("代码沙箱暂不可用，未取得执行结果：" + type(exc).__name__)
    if response.status_code != 200:
        detail = ""
        try:
            body = response.json()
            if isinstance(body, dict) and "detail" in body:
                detail = str(body.get("detail"))
        except Exception:
            detail = ""
        if len(detail) > 300:
            detail = detail[:300]
        raise RuntimeError("代码沙箱返回错误（HTTP %s）%s" % (response.status_code, ("：" + detail) if detail else ""))
    try:
        data = response.json()
    except ValueError:
        raise RuntimeError("代码沙箱返回了无法解析的响应")
    if not isinstance(data, dict):
        raise RuntimeError("代码沙箱响应格式无效")
    return data


def execute(db: Session, user: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    """Tool implementation for 'execute'. Approval is enforced by _run_tool_sync."""
    if not sandbox_configured():
        raise RuntimeError("代码沙箱未配置或未启用")
    ctx = ai_documents.current_run_context()
    if not ctx or ctx.get("user_id") != getattr(user, "id", None):
        raise RuntimeError("代码沙箱只能在当前用户的 Agent 运行上下文中调用")
    run_id = int(ctx["run_id"])
    conversation_id = ctx.get("conversation_id")
    code = args.get("code")
    if not isinstance(code, str) or not code.strip():
        raise RuntimeError("code 不能为空")
    if len(code) > SANDBOX_MAX_CODE_CHARS:
        raise RuntimeError("code 过长（最多 18000 字符）")
    timeout_seconds = args.get("timeoutSeconds", SANDBOX_DEFAULT_TIMEOUT_SECONDS)
    if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int):
        raise RuntimeError("timeoutSeconds 必须是 1–30 的整数")
    if timeout_seconds < 1 or timeout_seconds > SANDBOX_MAX_TIMEOUT_SECONDS:
        raise RuntimeError("timeoutSeconds 必须在 1–30 秒之间")

    data = _call_sandbox(code, timeout_seconds, run_id, int(user.id))
    decoded = _decode_outputs(data.get("outputs"))
    try:
        artifacts, errors = _store_outputs(db, int(user.id), conversation_id, run_id, decoded)
        if artifacts:
            db.commit()
        else:
            db.rollback()
    except Exception:
        db.rollback()
        raise RuntimeError("沙箱执行完成，但保存文件产物失败，请稍后重试")

    stdout = str(data.get("stdout") or "")
    stderr = str(data.get("stderr") or "")
    exit_code = data.get("exitCode")
    timed_out = bool(data.get("timedOut"))
    ok = bool(data.get("ok"))
    notes: List[str] = []
    if timed_out:
        notes.append("执行已超过 %d 秒并中止；如无输出，请缩小计算量或范围" % timeout_seconds)
    elif not ok:
        notes.append("执行返回非零退出码 %s，请查看 stderr" % exit_code)
    if errors:
        notes.extend(errors[:5])
    if not artifacts and decoded:
        notes.append("沙箱产生了输出，但没有任何产物通过校验或被配额接纳")

    after_ids = [int(a["artifactId"]) for a in artifacts]
    result: Dict[str, Any] = {
        "exitCode": exit_code,
        "timedOut": timed_out,
        "durationMs": data.get("durationMs"),
        "artifacts": artifacts,
        "artifactErrors": errors[:10],
        "skippedOutputs": data.get("skippedOutputs") or [],
        "inputs": data.get("inputs") or [],
        "inputFiles": data.get("inputFiles", 0),
        "stdout": stdout[:MAX_STDOUT_CHARS],
        "stderr": stderr[:MAX_STDERR_CHARS],
        "stdoutTruncated": bool(data.get("stdoutTruncated")) or len(stdout) > MAX_STDOUT_CHARS,
        "stderrTruncated": bool(data.get("stderrTruncated")) or len(stderr) > MAX_STDERR_CHARS,
        # The following are consumed by _run_tool_sync for the write-action audit row.
        "targetType": "sandbox_execution",
        "targetId": None,
        "before": {"runId": run_id},
        "after": {
            "runId": run_id,
            "artifactId": after_ids,
            "outputPaths": [str(a.get("path") or "") for a in artifacts],
            "codeSha256": hashlib.sha256(code.encode("utf-8")).hexdigest(),
        },
        "note": " ".join(notes) if notes else "代码执行完成；输出文件已保存到我的文档，可在产物卡片中下载。",
    }
    return result
