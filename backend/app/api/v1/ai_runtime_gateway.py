"""ai-runtime → Self 内部网关（Phase B）。

仅供 ai-runtime 服务调用，使用每次 run 专属的 runToken（不是用户登录 JWT）：
  - POST /api/v1/ai/internal/runtime/model/v1/chat/completions  OpenAI 兼容模型网关
  - POST /api/v1/ai/internal/runtime/mcp                          MCP streamable HTTP (JSON-RPC 2.0)

每次请求都会重验 runToken 签名/typ/exp、AiRun.status == running、用户仍可用，并重算当前工具权限。
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from sqlalchemy import DateTime, bindparam, func, text as sql_text

from app.api.v1 import ai_tools
from app.core import ai_client
from app.core.database import SessionLocal
from app.models.ai import AiApproval, AiProvider, AiQuestion, AiRun, AiRunStep
from app.models.user import User
from app.services import ai_agent, ai_documents, ai_provider_catalog, ai_runtime

router = APIRouter()

MCP_PROTOCOL_VERSION = "2025-03-26"
MCP_SERVER_NAME = "self-ai-runtime-tools"
MCP_SERVER_VERSION = "1.0.0"


# --------------------------------------------------------------------------
# runToken 鉴权（绝不使用用户 JWT 依赖）
# --------------------------------------------------------------------------


def _bearer_token(request: Request) -> str:
    header = request.headers.get("authorization") or ""
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        raise HTTPException(status_code=401, detail="缺少 AI Runtime runToken")
    return value.strip()


def _authenticate_run(request: Request) -> Dict[str, Any]:
    """校验 runToken + 运行状态 + 用户可用性；返回本次请求的有效上下文。"""
    token = _bearer_token(request)
    try:
        claims = ai_runtime.decode_run_token(token)
    except ai_runtime.RuntimeTokenError as exc:
        raise HTTPException(status_code=401, detail=str(exc))
    db = SessionLocal()
    try:
        run = db.get(AiRun, int(claims["run_id"]))
        if run is None or int(run.user_id) != int(claims["user_id"]):
            raise HTTPException(status_code=403, detail="运行记录不存在或令牌不匹配")
        if run.status != "running":
            raise HTTPException(status_code=409, detail="运行已结束，令牌已失效")
        user = db.get(User, int(claims["user_id"]))
        if user is None or not ai_agent._ai_account_active(user):
            raise HTTPException(status_code=403, detail="当前用户不可用")
        current = ai_agent.agent_tool_names(db, user) or []
        token_tools = set(claims.get("allowed_tools") or [])
        # query_readonly 仍由开关/信任边界拦住；写工具按当前权限和 runToken
        # 白名单放行，但真正执行必须经过 MCP 层的人工审批。
        blocked = set(ai_agent.GATED_TOOL_NAMES) | set(ai_agent.DISABLED_TOOL_NAMES)
        allowed_names = [
            n for n in current
            if n in token_tools and n not in blocked
        ]
        allowed_names = list(dict.fromkeys(allowed_names))

        provider = db.get(AiProvider, int(claims["provider_id"]))
        provider_available = bool(
            provider is not None and ai_provider_catalog.provider_availability(provider)[0]
        )
        provider_ok = bool(
            provider_available
            and str(provider.protocol or "openai").strip().lower() == "openai"
        )
        snapshot = ai_agent.snapshot_provider(provider) if provider_ok else None
        return {
            "claims": claims,
            "run_id": int(run.id),
            "conversation_id": int(run.conversation_id),
            "user_id": int(claims["user_id"]),
            "provider_id": int(claims["provider_id"]),
            "model": str(claims["model"]),
            "allowed_names": allowed_names,
            "provider_ok": provider_ok,
            "provider": snapshot,
        }
    finally:
        db.close()


# --------------------------------------------------------------------------
# 模型网关：OpenAI-compatible /chat/completions（SSE 原样透传）
# --------------------------------------------------------------------------


@router.post("/internal/runtime/model/v1/chat/completions")
async def runtime_model_chat_completions(request: Request):
    ctx = _authenticate_run(request)
    provider = ctx.get("provider")
    if provider is None or not ctx.get("provider_ok"):
        raise HTTPException(status_code=403, detail="模型服务不可用或协议不受支持")
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="请求体不是有效 JSON")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    messages = body.get("messages")
    if not isinstance(messages, list) or not messages:
        raise HTTPException(status_code=400, detail="请求缺少 messages")

    params = {
        k: v for k, v in body.items()
        if k not in ("model", "messages", "stream", "tools", "tool_choice")
    }
    api_key = getattr(provider, "api_key", None)
    secrets = [api_key]
    url, headers, upstream_payload = ai_client.build_request(
        provider,
        ctx["model"],
        messages,
        params,
        stream=True,
        tools=body.get("tools"),
        tool_choice=body.get("tool_choice"),
    )
    timeout = httpx.Timeout(
        max(float(ai_runtime.RUNTIME_TIMEOUT_SECONDS), 30.0), connect=15.0, write=60.0, pool=15.0
    )
    client = httpx.AsyncClient(timeout=timeout)
    try:
        upstream_request = client.build_request("POST", url, headers=headers, json=upstream_payload)
        resp = await client.send(upstream_request, stream=True)
    except Exception as exc:
        with contextlib.suppress(Exception):
            await client.aclose()
        raise HTTPException(
            status_code=502,
            detail="上游模型服务连接失败：" + ai_agent.safe_exception_text(exc, secrets),
        )
    status_code = int(resp.status_code)
    if status_code >= 400:
        try:
            raw = await resp.aread()
        except Exception:
            raw = b""
        finally:
            with contextlib.suppress(Exception):
                await resp.aclose()
            with contextlib.suppress(Exception):
                await client.aclose()
        detail = raw.decode("utf-8", "replace") if raw else ""
        detail = ai_agent.hide_secrets(detail, secrets)[:300]
        return JSONResponse(
            status_code=502,
            content={
                "error": {
                    "message": "上游模型服务返回错误（HTTP %d）：%s" % (status_code, detail),
                    "type": "upstream_error",
                }
            },
        )
    media_type = resp.headers.get("content-type") or "text/event-stream"

    async def relay():
        try:
            async for chunk in resp.aiter_bytes():
                if chunk:
                    yield chunk
        finally:
            with contextlib.suppress(Exception):
                await resp.aclose()
            with contextlib.suppress(Exception):
                await client.aclose()

    return StreamingResponse(
        relay(),
        media_type=media_type,
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# --------------------------------------------------------------------------
# MCP streamable HTTP (JSON-RPC 2.0)
# --------------------------------------------------------------------------


def _rpc_result(msg_id: Any, result: Any) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _rpc_error(msg_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _mcp_tool_list(allowed_names: List[str]) -> List[Dict[str, Any]]:
    tools: List[Dict[str, Any]] = []
    for schema in ai_agent.build_tool_schemas(allowed_names):
        fn = schema.get("function") or {}
        name = fn.get("name")
        if not name:
            continue
        tools.append({
            "name": name,
            "description": fn.get("description") or "",
            "inputSchema": fn.get("parameters") or {"type": "object", "properties": {}},
        })
    return tools


def _mcp_tool_result(text_value: str, is_error: bool) -> Dict[str, Any]:
    return {"content": [{"type": "text", "text": str(text_value or "")}], "isError": bool(is_error)}


def _normalize_step_args(arguments: Any) -> Dict[str, Any]:
    if arguments is None:
        return {}
    if isinstance(arguments, dict):
        return arguments
    if isinstance(arguments, str):
        try:
            parsed = json.loads(arguments)
        except Exception:
            return {"_raw": arguments[:2000]}
        if isinstance(parsed, dict):
            return parsed
        return {"_raw": arguments[:2000]}
    return {"_raw": str(arguments)[:2000]}


def _reserve_step(run_id: int, name: str, title: str, args: Dict[str, Any]) -> Optional[int]:
    """原子地占用一次工具调用名额（上限 8）并创建 AiRunStep；超限返回 None。"""
    from app.models.ai import AiRunStep as _Step  # 便于测试 monkeypatch 不依赖；保持直接引用

    db = SessionLocal()
    try:
        dialect = str(db.get_bind().dialect.name or "")
        if dialect == "sqlite":
            sql = sql_text(
                "INSERT INTO ai_run_step "
                "(run_id, name, title, args, ok, error, result, duration_ms, seq, create_time) "
                "SELECT :run_id, :name, :title, :args, 0, NULL, NULL, 0, "
                "COALESCE((SELECT MAX(seq) FROM ai_run_step WHERE run_id = :run_id), 0) + 1, :create_time "
                "WHERE (SELECT COUNT(*) FROM ai_run_step WHERE run_id = :run_id) < :cap"
            ).bindparams(bindparam("create_time", type_=DateTime))
            result = db.execute(sql, {
                "run_id": run_id,
                "name": name[:64],
                "title": title[:200],
                "args": json.dumps(args or {}, ensure_ascii=False, default=str),
                "create_time": datetime.now(),
                "cap": int(ai_runtime.RUNTIME_MAX_TOOL_CALLS),
            })
            if int(result.rowcount or 0) <= 0:
                db.rollback()
                return None
            step_id = int(db.execute(sql_text("SELECT last_insert_rowid()")).scalar() or 0)
            db.commit()
            return step_id or None
        # PostgreSQL：锁住父 run 行串行化名额与 seq 计算。
        db.query(AiRun).filter(AiRun.id == run_id).with_for_update().first()
        count = db.query(func.count(_Step.id)).filter(_Step.run_id == run_id).scalar() or 0
        if int(count) >= int(ai_runtime.RUNTIME_MAX_TOOL_CALLS):
            db.rollback()
            return None
        max_seq = db.query(func.max(_Step.seq)).filter(_Step.run_id == run_id).scalar() or 0
        step = _Step(
            run_id=run_id,
            name=name[:64],
            title=title[:200],
            args=args or {},
            ok=False,
            duration_ms=0,
            seq=int(max_seq) + 1,
            create_time=datetime.now(),
        )
        db.add(step)
        db.commit()
        db.refresh(step)
        return int(step.id)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _abandon_runtime_approval(approval_id: int, message: str) -> None:
    """MCP 请求被取消时撤销未完成的审批：pending→cancelled，approved/executing→failed。"""
    with contextlib.suppress(Exception):
        ai_agent._fence_unfinished_approval(int(approval_id), message)
    db = SessionLocal()
    try:
        now = datetime.now()
        db.query(AiApproval).filter(
            AiApproval.id == int(approval_id), AiApproval.status == "pending"
        ).update(
            {AiApproval.status: "cancelled", AiApproval.result: message[:4000], AiApproval.update_time: now},
            synchronize_session=False,
        )
        db.commit()
    except Exception:
        with contextlib.suppress(Exception):
            db.rollback()
    finally:
        db.close()


async def _mcp_tools_call(ctx: Dict[str, Any], params: Dict[str, Any]) -> Dict[str, Any]:
    allowed_names: List[str] = list(ctx.get("allowed_names") or [])
    raw_name = str(params.get("name") or "")
    name = raw_name
    if name.startswith("self_"):
        candidate = name[len("self_"):]
        if candidate in allowed_names or candidate in ai_tools.TOOL_MAP:
            name = candidate
    if name not in allowed_names:
        denial = ai_agent._denial_message(name, allowed_names)
        return _mcp_tool_result("工具调用失败：" + str(denial), True)

    arguments = _normalize_step_args(params.get("arguments"))
    tool = ai_tools.TOOL_MAP.get(name) or {}
    title = str(tool.get("title") or name)[:200]
    step_id = _reserve_step(ctx["run_id"], name, title, arguments)
    if step_id is None:
        return _mcp_tool_result(
            "工具调用失败：本次任务工具调用总数超过上限（最多 %d 次）" % int(ai_runtime.RUNTIME_MAX_TOOL_CALLS),
            True,
        )

    if name == "ask_user_question":
        normalized, arg_error = ai_agent.validate_tool_args(name, arguments)
        if arg_error or normalized is None:
            err = "参数校验失败：" + str(arg_error or "未知错误")
            ai_agent._finish_step(step_id, ok=False, result="工具调用失败：" + err, error=err, duration_ms=0)
            return _mcp_tool_result("工具调用失败：" + err, True)
        arguments = normalized
        q_started = time.time()
        question_id: Optional[int] = None
        try:
            created = ai_agent._create_question(
                ctx["run_id"], step_id, ctx["user_id"], ctx["conversation_id"], arguments["questions"]
            )
            question_id = int(created["id"])
            q_status, q_answer = await ai_agent._wait_question(question_id)
        except asyncio.CancelledError:
            if question_id is not None:
                ai_agent._cancel_question(question_id)
            raise
        except Exception:
            if question_id is not None:
                ai_agent._cancel_question(question_id)
            raise
        q_ok, q_result, q_error = ai_agent._question_answer_result(question_id, q_status, q_answer)
        ai_agent._finish_step(
            step_id, ok=q_ok, result=q_result, error=(str(q_error) if q_error else None),
            duration_ms=int((time.time() - q_started) * 1000),
        )
        return _mcp_tool_result(q_result, not q_ok)

    approval_id: Optional[int] = None
    try:
        if name in ai_tools.WRITE_TOOL_NAMES:
            # 先校验参数再请求人工确认，避免为非法调用打扰用户。
            normalized, arg_error = ai_agent.validate_tool_args(name, arguments)
            if arg_error or normalized is None:
                err = "参数校验失败：" + str(arg_error or "未知错误")
                ai_agent._finish_step(step_id, ok=False, result="工具调用失败：" + err, error=err, duration_ms=0)
                return _mcp_tool_result("工具调用失败：" + err, True)
            arguments = normalized
            approval = ai_agent._create_approval(
                ctx["run_id"], step_id, ctx["user_id"], ctx["conversation_id"], name, arguments
            )
            approval_id = int(approval["id"])
            status = await ai_agent._wait_approval(approval_id)
            if status != "approved":
                reasons = {
                    "rejected": "用户已拒绝该写操作，未执行。",
                    "expired": "审批已过期，写操作未执行。",
                    "cancelled": "运行已结束，审批已取消，写操作未执行。",
                    "failed": "审批状态为 failed，写操作未执行。",
                    "executing": "该审批正在执行，不能重复执行。",
                    "executed": "该审批已执行，不能重复执行。",
                }
                err = reasons.get(status, "审批未通过（%s），写操作未执行。" % status)
                ai_agent._finish_step(step_id, ok=False, result="工具调用失败：" + err, error=err, duration_ms=0)
                return _mcp_tool_result("工具调用失败：" + err, True)
        token = ai_documents.bind_run_context(ctx["run_id"], ctx["conversation_id"], ctx["user_id"])
        try:
            outcome = await ai_agent._execute_tool_async(
                ctx["user_id"], name, arguments, allowed_names=allowed_names, approval_id=approval_id
            )
        finally:
            ai_documents.reset_run_context(token)
    except asyncio.CancelledError:
        if approval_id is not None:
            _abandon_runtime_approval(approval_id, "运行已取消，审批中止，写操作未执行。")
        raise
    except Exception:
        if approval_id is not None:
            _abandon_runtime_approval(approval_id, "工具执行异常，审批中止，写操作未执行。")
        raise

    outcome = outcome if isinstance(outcome, dict) else {}
    ok = bool(outcome.get("ok"))
    result_text = str(outcome.get("result") or "")
    err_text = outcome.get("error") or None
    duration_ms = int(outcome.get("durationMs") or 0)
    if not result_text:
        result_text = "" if ok else "工具调用失败：" + str(err_text or "未知错误")
    ai_agent._finish_step(
        step_id,
        ok=ok,
        result=result_text,
        error=str(err_text) if err_text else None,
        duration_ms=duration_ms,
    )
    return _mcp_tool_result(result_text, not ok)


async def _handle_rpc(ctx: Dict[str, Any], message: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(message, dict):
        return _rpc_error(None, -32600, "Invalid Request")
    method = message.get("method")
    if not isinstance(method, str) or not method:
        return _rpc_error(message.get("id"), -32600, "Invalid Request")
    has_id = "id" in message
    msg_id = message.get("id")
    params = message.get("params") if isinstance(message.get("params"), dict) else {}
    if method.startswith("notifications/"):
        return None
    if not has_id:
        return None
    if method == "initialize":
        result = {
            "protocolVersion": str(params.get("protocolVersion") or MCP_PROTOCOL_VERSION),
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": MCP_SERVER_NAME, "version": MCP_SERVER_VERSION},
        }
        return _rpc_result(msg_id, result)
    if method == "ping":
        return _rpc_result(msg_id, {})
    if method == "tools/list":
        return _rpc_result(msg_id, {"tools": _mcp_tool_list(list(ctx.get("allowed_names") or []))})
    if method == "tools/call":
        try:
            result = await _mcp_tools_call(ctx, params)
        except Exception as exc:
            result = _mcp_tool_result(
                "工具调用失败：" + ai_agent.safe_exception_text(exc, [getattr(ctx.get("provider"), "api_key", None)]),
                True,
            )
        return _rpc_result(msg_id, result)
    return _rpc_error(msg_id, -32601, "Method not found: %s" % method)


@router.post("/internal/runtime/mcp")
async def runtime_mcp(request: Request):
    ctx = _authenticate_run(request)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(
            status_code=400,
            content=_rpc_error(None, -32700, "Parse error"),
        )
    if isinstance(body, list):
        responses: List[Dict[str, Any]] = []
        for item in body:
            response = await _handle_rpc(ctx, item)
            if response is not None:
                responses.append(response)
        if not responses:
            return Response(status_code=202)
        return JSONResponse(status_code=200, content=responses)
    response = await _handle_rpc(ctx, body)
    if response is None:
        return Response(status_code=202)
    return JSONResponse(status_code=200, content=response)
