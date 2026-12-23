"""AI 专家 Agent 运行时引擎（Phase B）：octop-harness 经 ai-runtime 服务的对接。

由 api/v1/ai.py::_agent_chat_stream 在 SC_AI_AGENT_ENGINE=octop_harness 且
provider.protocol == "openai" 时选用；返回与 ai_agent.run_agent_events 相同的事件字典契约。

本模块同时负责 runToken（短时、仅用于 ai-runtime → Self 内部网关）的签发与校验。
runToken 是独立的 HS256 JWT（typ="ai_runtime"），不复用用户登录 JWT。
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import json
import os
import time
import uuid
from typing import Any, AsyncIterator, Dict, List, Optional

import httpx

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.ai import AiApproval, AiQuestion, AiRun, AiRunContext, AiRunStep
from app.models.user import User
from app.api.v1 import ai_tools
from app.services import ai_agent, ai_documents, ai_run_trace

RUN_TOKEN_TYPE = "ai_runtime"
RUN_TOKEN_TTL_SECONDS = 600
RUNTIME_ENGINE = "octop-harness"
RUNTIME_ENGINE_VERSION = "1.0.15"
RUNTIME_MODEL_ALIAS = "self-runtime"
RUNTIME_DEFAULT_URL = "http://ai-runtime:8091"
RUNTIME_TIMEOUT_SECONDS = 300
RUNTIME_MAX_MODEL_ROUNDS = 4
RUNTIME_MAX_TOOL_CALLS = 8
STEP_POLL_INTERVAL_SECONDS = 0.2

# 测试可 monkeypatch 这个别名注入 fake runtime 客户端。
AsyncClient = httpx.AsyncClient


class RuntimeTokenError(ValueError):
    """runToken 无效（签名/类型/过期/声明缺失）。"""


# --------------------------------------------------------------------------
# 环境/开关
# --------------------------------------------------------------------------


def runtime_url() -> str:
    value = (os.getenv("SC_AI_RUNTIME_URL") or "").strip().rstrip("/")
    return value or RUNTIME_DEFAULT_URL


def runtime_service_token() -> str:
    return (os.getenv("SC_AI_RUNTIME_TOKEN") or "").strip()


def runtime_configured() -> bool:
    return bool(runtime_url() and runtime_service_token())


def get_agent_engine_setting() -> str:
    return ((os.getenv("SC_AI_AGENT_ENGINE") or "legacy").strip().lower().replace("-", "_")) or "legacy"


def runtime_engine_enabled() -> bool:
    return get_agent_engine_setting() == "octop_harness" and runtime_configured()


def choose_agent_engine(provider: Any) -> str:
    """选择 Agent 引擎：只有显式开启、runtime 配置齐全且 provider 为 openai 协议时才用新引擎。"""
    if not runtime_engine_enabled():
        return "legacy"
    protocol = str(getattr(provider, "protocol", "") or "").strip().lower()
    if protocol != "openai":
        return "legacy"
    return "octop_harness"


def agent_runner_for(provider: Any):
    """返回当前 provider 应使用的 Agent 事件生成器（普通对话/团队/评测/定时共用）。"""
    if choose_agent_engine(provider) == "octop_harness":
        return run_runtime_agent_events
    return ai_agent.run_agent_events


# --------------------------------------------------------------------------
# runToken：独立的短时 HS256 JWT
# --------------------------------------------------------------------------


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def _sign(signing_input: bytes) -> bytes:
    secret = str(getattr(settings, "JWT_SECRET", "") or "dev-secret").encode("utf-8")
    return hmac.new(secret, signing_input, hashlib.sha256).digest()


def create_run_token(
    *,
    run_id: int,
    user_id: int,
    provider_id: int,
    model: str,
    allowed_tools: Optional[List[str]] = None,
    ttl_seconds: Optional[int] = None,
    now: Optional[float] = None,
) -> str:
    """签发仅限 ai-runtime 内部网关使用的 runToken。"""
    issued = int(time.time() if now is None else now)
    ttl = int(RUN_TOKEN_TTL_SECONDS if ttl_seconds is None else ttl_seconds)
    header = {"alg": "HS256", "typ": "JWT"}
    claims = {
        "typ": RUN_TOKEN_TYPE,
        "run_id": int(run_id),
        "user_id": int(user_id),
        "provider_id": int(provider_id),
        "model": str(model),
        "allowed_tools": [str(n) for n in (allowed_tools or [])],
        "iat": issued,
        "exp": issued + ttl,
    }
    head = _b64url_encode(json.dumps(header, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    body = _b64url_encode(json.dumps(claims, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    signature = _b64url_encode(_sign((head + "." + body).encode("ascii")))
    return head + "." + body + "." + signature


def _int_claim(claims: Dict[str, Any], key: str) -> int:
    value = claims.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise RuntimeTokenError("runToken 缺少有效的 " + key)
    return value


def decode_run_token(token: str) -> Dict[str, Any]:
    """校验 runToken 的签名/typ/exp 并返回 claims；失败抛 RuntimeTokenError。"""
    if not isinstance(token, str) or not token.strip():
        raise RuntimeTokenError("缺少 runToken")
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise RuntimeTokenError("runToken 格式无效")
    head_b64, body_b64, sig_b64 = parts
    try:
        header = json.loads(_b64url_decode(head_b64))
        claims = json.loads(_b64url_decode(body_b64))
        signature = _b64url_decode(sig_b64)
    except Exception:
        raise RuntimeTokenError("runToken 格式无效")
    if not isinstance(header, dict) or header.get("alg") != "HS256":
        raise RuntimeTokenError("runToken 算法无效")
    expected = _sign((head_b64 + "." + body_b64).encode("ascii"))
    if not hmac.compare_digest(signature, expected):
        raise RuntimeTokenError("runToken 签名无效")
    if not isinstance(claims, dict) or claims.get("typ") != RUN_TOKEN_TYPE:
        raise RuntimeTokenError("runToken 类型无效")
    exp = claims.get("exp")
    if isinstance(exp, bool) or not isinstance(exp, (int, float)) or float(exp) <= time.time():
        raise RuntimeTokenError("runToken 已过期")
    _int_claim(claims, "run_id")
    _int_claim(claims, "user_id")
    _int_claim(claims, "provider_id")
    model = claims.get("model")
    if not isinstance(model, str) or not model.strip():
        raise RuntimeTokenError("runToken 缺少有效的 model")
    tools = claims.get("allowed_tools", [])
    if not isinstance(tools, list) or any(not isinstance(n, str) for n in tools):
        raise RuntimeTokenError("runToken 的 allowed_tools 无效")
    return claims


# 别名，便于调用方语义化使用。
verify_run_token = decode_run_token


# --------------------------------------------------------------------------
# 流式运行时调用
# --------------------------------------------------------------------------


def _prepare_messages(messages: List[Dict[str, Any]], extra_instructions: Optional[str]) -> List[Dict[str, Any]]:
    copied = [dict(m) for m in messages]
    if extra_instructions and str(extra_instructions).strip():
        extra_text = "【补充指令】\n" + str(extra_instructions).strip()
        for item in copied:
            if item.get("role") == "system":
                item["content"] = (str(item.get("content") or "").rstrip() + "\n\n" + extra_text).strip()
                break
        else:
            copied.insert(0, {"role": "system", "content": extra_text})
    return copied


def _split_messages(messages: List[Dict[str, Any]]) -> tuple[str, List[Dict[str, str]]]:
    """system 拼成 systemPrompt；其余只保留 runtime 接受的 user/assistant 字符串消息。"""
    system_parts: List[str] = []
    chat: List[Dict[str, str]] = []
    for item in messages:
        role = str(item.get("role") or "")
        content = item.get("content")
        if role == "system":
            if isinstance(content, str) and content.strip():
                system_parts.append(content)
            continue
        if role not in ("user", "assistant"):
            continue
        if isinstance(content, list):
            text = "\n".join(str(p.get("text") or "") for p in content if isinstance(p, dict))
        elif content is None:
            text = ""
        else:
            text = str(content)
        chat.append({"role": role, "content": text})
    return "\n\n".join(system_parts), chat


def _usage_int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _normalize_runtime_usage(event: Dict[str, Any]) -> Dict[str, Any]:
    """runtime 的增量 usage（inputTokens/outputTokens/totalTokens）→ ai_agent 累加用的 snake_case。"""
    nested = event.get("usage") if isinstance(event.get("usage"), dict) else {}
    source = nested or event
    prompt = source.get("prompt_tokens")
    if prompt is None:
        prompt = source.get("inputTokens", source.get("input_tokens", 0))
    completion = source.get("completion_tokens")
    if completion is None:
        completion = source.get("outputTokens", source.get("output_tokens", 0))
    total = source.get("total_tokens")
    if total is None:
        total = source.get("totalTokens", 0)
    out = {"prompt_tokens": _usage_int(prompt), "completion_tokens": _usage_int(completion)}
    total_int = _usage_int(total)
    out["total_tokens"] = total_int or (out["prompt_tokens"] + out["completion_tokens"])
    return out


def _approval_events(run_id: int, seen: Dict[int, str]) -> List[Dict[str, Any]]:
    """轮询该 run 的审批，把 pending 与后续状态迁移转成 SSE 事件（每个状态只发一次）。"""
    events: List[Dict[str, Any]] = []
    db = SessionLocal()
    try:
        approvals = (
            db.query(AiApproval)
            .filter(AiApproval.run_id == run_id)
            .order_by(AiApproval.id.asc())
            .all()
        )
        for approval in approvals:
            previous = seen.get(approval.id)
            if approval.status == "pending":
                if previous is not None:
                    continue
                seen[approval.id] = "pending"
                tool = ai_tools.TOOL_MAP.get(approval.tool_name) or {}
                events.append({
                    "type": "approval_required",
                    "approvalId": approval.id,
                    "runId": approval.run_id,
                    "stepId": approval.step_id,
                    "conversationId": approval.conversation_id,
                    "name": approval.tool_name,
                    "title": str(tool.get("title") or approval.tool_name),
                    "args": approval.args if isinstance(approval.args, dict) else {},
                    "summary": approval.summary or "",
                    "riskLevel": approval.risk_level or "medium",
                    "expiresAt": ai_agent._dt_text(approval.expires_at),
                    "status": "pending",
                })
            elif previous is not None and previous != approval.status:
                seen[approval.id] = approval.status
                events.append({
                    "type": "approval_resolved",
                    "approvalId": approval.id,
                    "status": approval.status,
                })
            elif previous is None:
                seen[approval.id] = approval.status
    except Exception:
        pass
    finally:
        db.close()
    return events


def _step_events(run_id: int, seen_started: set, seen_done: set, step_after_id: int = 0) -> List[Dict[str, Any]]:
    """短 Session 读取该 run 的步骤：新行 → tool_start；已完成行 → tool_result。"""
    events: List[Dict[str, Any]] = []
    db = SessionLocal()
    try:
        query = db.query(AiRunStep).filter(AiRunStep.run_id == run_id)
        if step_after_id:
            query = query.filter(AiRunStep.id > int(step_after_id))
        steps = query.order_by(AiRunStep.seq.asc(), AiRunStep.id.asc()).all()
        for step in steps:
            if step.id not in seen_started:
                seen_started.add(step.id)
                events.append({
                    "type": "tool_start",
                    "stepId": step.id,
                    "name": step.name,
                    "title": step.title or step.name,
                    "args": step.args if isinstance(step.args, dict) else {},
                })
            finished = bool(step.ok) or step.result is not None
            if finished and step.id not in seen_done:
                seen_done.add(step.id)
                item: Dict[str, Any] = {
                    "type": "tool_result",
                    "stepId": step.id,
                    "ok": bool(step.ok),
                    "result": step.result or "",
                    "durationMs": int(step.duration_ms or 0),
                }
                citations: List[Dict[str, Any]] = []
                if step.result:
                    try:
                        citations = ai_agent.extract_citations(step.result) or []
                    except Exception:
                        citations = []
                if citations:
                    item["citations"] = citations
                events.append(item)
    except Exception:
        pass
    finally:
        db.close()
    return events


def _question_events(run_id: int, seen: Dict[int, str]) -> List[Dict[str, Any]]:
    """轮询该 run 的用户提问：pending → question_required，之后的状态变化 → question_resolved。"""
    events: List[Dict[str, Any]] = []
    db = SessionLocal()
    try:
        questions = (
            db.query(AiQuestion).filter(AiQuestion.run_id == run_id)
            .order_by(AiQuestion.id.asc()).all()
        )
        for q in questions:
            previous = seen.get(q.id)
            if q.status == "pending":
                if previous is not None:
                    continue
                seen[q.id] = "pending"
                events.append({
                    "type": "question_required", "questionId": q.id, "runId": q.run_id,
                    "stepId": q.step_id, "conversationId": q.conversation_id,
                    "name": "ask_user_question",
                    "title": str((ai_tools.TOOL_MAP.get("ask_user_question") or {}).get("title") or "向用户提问"),
                    "questions": q.questions if isinstance(q.questions, list) else [],
                    "expiresAt": ai_agent._dt_text(q.expires_at), "status": "pending",
                })
            elif previous is not None and previous != q.status:
                seen[q.id] = q.status
                events.append({
                    "type": "question_resolved", "questionId": q.id,
                    "status": q.status, "answer": q.answer,
                })
            elif previous is None:
                seen[q.id] = q.status
    except Exception:
        pass
    finally:
        db.close()
    return events


async def _read_runtime_stream(
    queue: "asyncio.Queue[tuple[str, Any]]",
    *,
    url: str,
    service_token: str,
    payload: Dict[str, Any],
    secrets: List[Any],
    timeout_seconds: Optional[int] = None,
) -> None:
    try:
        timeout = httpx.Timeout(max(float(timeout_seconds or RUNTIME_TIMEOUT_SECONDS) + 30.0, 30.0), connect=15.0)
        headers = {"Authorization": "Bearer " + service_token, "Accept": "text/event-stream"}
        async with AsyncClient(timeout=timeout) as client:
            async with client.stream("POST", url + "/v1/runs", json=payload, headers=headers) as resp:
                if resp.status_code >= 400:
                    raw = await resp.aread()
                    detail = raw.decode("utf-8", "replace")
                    detail = ai_agent.hide_secrets(detail, secrets)[:300]
                    await queue.put(("reader_error", "AI Runtime 返回错误（HTTP %d）：%s" % (resp.status_code, detail)))
                    return
                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    line = line.strip()
                    if line.startswith("data:"):
                        data = line[len("data:"):].strip()
                    elif line.startswith(":"):
                        continue
                    else:
                        continue
                    if not data or data == "[DONE]":
                        continue
                    try:
                        event = json.loads(data)
                    except Exception:
                        continue
                    if isinstance(event, dict):
                        await queue.put(("runtime_event", event))
        await queue.put(("eof", None))
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        await queue.put(("reader_error", "AI Runtime 连接失败：" + ai_agent.safe_exception_text(exc, secrets)))


async def _poll_steps(queue: "asyncio.Queue[tuple[str, Any]]", run_id: int, seen_started: set, seen_done: set, seen_approvals: Optional[Dict[int, str]] = None, seen_questions: Optional[Dict[int, str]] = None, step_after_id: int = 0) -> None:
    approval_state: Dict[int, str] = {} if seen_approvals is None else seen_approvals
    question_state: Dict[int, str] = {} if seen_questions is None else seen_questions
    try:
        while True:
            await asyncio.sleep(max(0.01, float(STEP_POLL_INTERVAL_SECONDS)))
            for event in _step_events(run_id, seen_started, seen_done, step_after_id):
                await queue.put(("step_event", event))
            for event in _approval_events(run_id, approval_state):
                await queue.put(("step_event", event))
            for event in _question_events(run_id, question_state):
                await queue.put(("step_event", event))
    except asyncio.CancelledError:
        raise


async def _deadline(queue: "asyncio.Queue[tuple[str, Any]]", seconds: Optional[int] = None) -> None:
    await asyncio.sleep(max(0.01, float(seconds or RUNTIME_TIMEOUT_SECONDS)))
    await queue.put(("timeout", None))


async def request_runtime_cancel(run_id: int) -> bool:
    """尽力通知 ai-runtime 取消（不抛异常，短超时）。"""
    try:
        url = runtime_url()
        token = runtime_service_token()
        timeout = httpx.Timeout(5.0)
        async with AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                url + "/v1/runs/%d/cancel" % int(run_id),
                json={},
                headers={"Authorization": "Bearer " + token},
            )
            return 200 <= int(resp.status_code) < 300
    except (asyncio.CancelledError, Exception):
        return False


def _filter_runtime_tool_names(
    allowed_names: List[str],
    allowed_tool_names: Optional[List[str]],
    *,
    excluded_tool_names: Optional[List[str]] = None,
    strict: bool = False,
) -> List[str]:
    """运行级工具白名单：工作区、沙箱、联网与 C4 能力工具始终保留已授权的名称。

    allowed_names 已由 agent_tool_names 按 ai.chat.memory / delegate / schedule 动态门控；
    这里只决定技能/专家的 allowed_tools 是否能把它们过滤掉，不会放大权限。
    传统 Agent 流程仍按 allowed_tool_names 严格求交。
    """
    blocked = set(ai_agent.GATED_TOOL_NAMES) | set(ai_agent.DISABLED_TOOL_NAMES)
    wanted = set(allowed_tool_names) if allowed_tool_names is not None else None
    if strict and wanted is not None:
        # R4 已配置技能（专家默认/显式单选）只可携带技能声明的工具；
        # 能力工具不会再被无条件并回，否则会绕过技能边界。
        filtered = list(dict.fromkeys(n for n in allowed_names if n not in blocked and n in wanted))
    else:
        filtered = list(dict.fromkeys(
            n for n in allowed_names
            if n not in blocked
            and (
                wanted is None
                or n in wanted
                or n in ai_agent.WORKSPACE_TOOL_NAMES
                or n in ai_agent.SANDBOX_TOOL_NAMES
                or n in ai_agent.WEB_TOOL_NAMES
                or n in ai_agent.C4_TOOL_NAMES
            )
        ))
    if excluded_tool_names:
        excluded = set(excluded_tool_names)
        filtered = [n for n in filtered if n not in excluded]
    return filtered


async def run_runtime_agent_events(
    *,
    user_id: int,
    conversation_id: int,
    provider: Any,
    model: str,
    messages: List[Dict[str, Any]],
    params: Dict[str, Any],
    user_content: str,
    provider_id: Optional[int] = None,
    provider_name: Optional[str] = None,
    started: Optional[float] = None,
    stream_fn: Optional[Any] = None,  # 保留与 legacy 相同参数（新引擎不使用）
    extra_instructions: Optional[str] = None,
    allowed_tool_names: Optional[List[str]] = None,
    skill_meta: Optional[Dict[str, Any]] = None,
    run_lease_token: Optional[str] = None,
    expert_meta: Optional[Dict[str, Any]] = None,
    expert_hash: str = "",
    excluded_tool_names: Optional[List[str]] = None,
    existing_run_id: Optional[int] = None,
    defer_finalize: bool = False,
    timeout_seconds: Optional[int] = None,
    max_model_rounds: Optional[int] = None,
    max_tool_calls: Optional[int] = None,
    step_after_id: int = 0,
    usage_estimate: bool = True,
) -> AsyncIterator[Dict[str, Any]]:
    """octop-harness 引擎的一次 Agent run；事件契约与 ai_agent.run_agent_events 一致。"""
    started_at = time.time() if started is None else started
    messages = _prepare_messages(messages, extra_instructions)
    secrets = [getattr(provider, "api_key", None)]
    assistant_parts: List[str] = []
    usage_total: Dict[str, Any] = {}
    status = "error"
    error_msg = ""
    timeout_budget = max(1, int(timeout_seconds or RUNTIME_TIMEOUT_SECONDS))
    rounds_budget = max(1, int(max_model_rounds or RUNTIME_MAX_MODEL_ROUNDS))
    tools_budget = max(0, int(max_tool_calls if max_tool_calls is not None else RUNTIME_MAX_TOOL_CALLS))

    def elapsed_ms() -> int:
        return int((time.time() - started_at) * 1000)

    if provider_id is None:
        provider_id = getattr(provider, "id", None)
    if provider_id is None:
        yield {"type": "error", "error": "启动 Agent 失败：缺少模型服务配置", "conversationId": conversation_id}
        yield {"type": "done", "done": True, "conversationId": conversation_id, "latencyMs": elapsed_ms(), "usage": {}}
        return
    if not runtime_service_token():
        yield {"type": "error", "error": "AI Runtime 未配置（缺少 SC_AI_RUNTIME_TOKEN）", "conversationId": conversation_id}
        yield {"type": "done", "done": True, "conversationId": conversation_id, "latencyMs": elapsed_ms(), "usage": {}}
        return

    trace_id = uuid.uuid4().hex
    engine_version = RUNTIME_ENGINE_VERSION
    reused_run = existing_run_id is not None
    if reused_run:
        run_id = int(existing_run_id or 0)
        try:
            with SessionLocal() as check_db:
                prior = check_db.get(AiRun, run_id)
                if prior is None:
                    raise ValueError("找不到要续接的运行记录")
                trace_id = prior.trace_id or trace_id
                engine_version = prior.engine_version or engine_version
        except Exception as exc:
            msg = "续接 Agent 运行失败：" + ai_agent.safe_exception_text(exc, secrets)
            yield {"type": "error", "error": msg, "conversationId": conversation_id}
            yield {"type": "done", "done": True, "conversationId": conversation_id, "latencyMs": elapsed_ms(), "usage": {}}
            return
    else:
        try:
            run_id = ai_agent.claim_run(
                user_id=user_id,
                conversation_id=conversation_id,
                model=model,
                lease_token=run_lease_token,
                engine=RUNTIME_ENGINE,
                engine_version=engine_version,
                trace_id=trace_id,
            )
        except ai_agent.AgentRunBusy as exc:
            yield {"type": "error", "error": str(exc), "conversationId": conversation_id}
            yield {"type": "done", "done": True, "conversationId": conversation_id, "latencyMs": elapsed_ms(), "usage": {}}
            return
        except Exception as exc:
            msg = "启动 Agent 失败：" + ai_agent.safe_exception_text(exc, secrets)
            yield {"type": "error", "error": msg, "conversationId": conversation_id}
            yield {"type": "done", "done": True, "conversationId": conversation_id, "latencyMs": elapsed_ms(), "usage": {}}
            return

    document_context_token = None
    reader_task: Optional[asyncio.Task] = None
    poll_task: Optional[asyncio.Task] = None
    deadline_task: Optional[asyncio.Task] = None
    need_cancel = False
    run_start_emitted = False
    error_event_emitted = False
    buffered: List[Dict[str, Any]] = []
    seen_started: set = set()
    seen_done: set = set()
    seen_approvals: Dict[int, str] = {}
    seen_questions: Dict[int, str] = {}
    queue: "asyncio.Queue[tuple[str, Any]]" = asyncio.Queue()

    trace_round_started = time.time()
    trace_round_parts: List[str] = []
    trace_round_open = False
    trace_round_no = ai_run_trace.max_round_for_run(SessionLocal, run_id)
    trace_started_recorded = False

    def trace_append(event_type: str, **kwargs: Any) -> Optional[int]:
        try:
            return ai_run_trace.append_event(SessionLocal, run_id, event_type, **kwargs)
        except Exception:
            return None

    def trace_start() -> None:
        nonlocal trace_started_recorded
        if trace_started_recorded:
            return
        trace_started_recorded = True
        trace_append(
            "run_started", status="running",
            detail="%s · %s · %d 个可用工具" % (provider_name or "模型服务商", model, len(allowed_names)),
            payload={
                "engine": RUNTIME_ENGINE, "engineVersion": engine_version, "traceId": trace_id,
                "providerName": provider_name, "model": model,
                "budgets": {"maxModelRounds": rounds_budget, "maxToolCalls": tools_budget, "timeoutSeconds": timeout_budget},
                "allowedTools": list(allowed_names),
                "context": {"expert": expert_meta or None, "skill": skill_meta or None},
                "reusedRun": reused_run,
            },
            dedupe_key="run_started",
        )

    def trace_begin_round() -> None:
        nonlocal trace_round_no, trace_round_open, trace_round_started, trace_round_parts
        if trace_round_open:
            return
        trace_round_no += 1
        trace_round_open = True
        trace_round_started = time.time()
        trace_round_parts = []
        trace_append(
            "model_round_started", round_no=trace_round_no, attempt=1, status="running",
            title="模型第 %d 轮" % trace_round_no,
            detail="%s · %s" % (provider_name or "模型服务商", model),
            payload={"round": trace_round_no, "providerName": provider_name, "model": model},
            dedupe_key="model_round_started:%d" % trace_round_no,
        )

    def trace_step_event(ev: Dict[str, Any]) -> None:
        t = str(ev.get("type") or "")
        if t == "tool_start":
            sid = ev.get("stepId")
            trace_append(
                "tool_call", phase="tool", round_no=(trace_round_no or None), attempt=1,
                step_id=(int(sid) if sid is not None else None), tool_call_id=str(sid) if sid is not None else None,
                status="running", title=str(ev.get("title") or ev.get("name") or "工具")[:256],
                detail="调用 %s" % (ev.get("name") or "tool"),
                payload={"name": ev.get("name"), "title": ev.get("title"), "args": ev.get("args") or {}},
                dedupe_key="tool_call:%s" % sid,
            )
        elif t == "tool_result":
            sid = ev.get("stepId"); ok = bool(ev.get("ok"))
            trace_append(
                "tool_result", phase="tool", round_no=(trace_round_no or None), attempt=1,
                step_id=(int(sid) if sid is not None else None), tool_call_id=str(sid) if sid is not None else None,
                status=("ok" if ok else "error"), title="工具返回",
                detail=("成功" if ok else "失败"),
                duration_ms=int(ev.get("durationMs") or 0),
                payload={"ok": ok, "result": ev.get("result") or "", "citations": ev.get("citations") or []},
                dedupe_key="tool_result:%s" % sid,
            )
        elif t in ("approval_required", "approval_resolved"):
            aid = ev.get("approvalId"); st = str(ev.get("status") or "").strip()
            payload = {k: v for k, v in ev.items() if k != "type"}
            trace_append(
                t, phase="approval", status=(st or ("pending" if t == "approval_required" else None)),
                step_id=(int(ev.get("stepId")) if ev.get("stepId") is not None else None),
                title=str(ev.get("title") or "工具审批"),
                detail=("等待审批：%s" % (ev.get("title") or ev.get("name") or "")) if t == "approval_required" else ("审批状态：%s" % st),
                payload=payload,
                dedupe_key="%s:%s:%s" % (t, aid, st or "x"),
            )
        elif t in ("question_required", "question_resolved"):
            qid = ev.get("questionId"); st = str(ev.get("status") or "").strip()
            payload = {k: v for k, v in ev.items() if k != "type"}
            trace_append(
                t, phase="question", status=st or None,
                step_id=(int(ev.get("stepId")) if ev.get("stepId") is not None else None),
                title=("向用户提问" if t == "question_required" else "用户已响应"),
                detail=("等待用户回答" if t == "question_required" else "提问状态：%s" % st),
                payload=payload,
                dedupe_key="%s:%s:%s" % (t, qid, st or "x"),
            )

    def make_run_start() -> Dict[str, Any]:
        event: Dict[str, Any] = {
            "type": "run_start",
            "runId": run_id,
            "mode": "agent",
            "conversationId": conversation_id,
            "engine": RUNTIME_ENGINE,
            "engineVersion": engine_version,
            "traceId": trace_id,
        }
        if skill_meta:
            event["skill"] = skill_meta
        if expert_meta:
            event["expert"] = {
                "id": expert_meta.get("id"),
                "name": expert_meta.get("name"),
                "emoji": expert_meta.get("emoji"),
                "code": expert_meta.get("code"),
                "version": expert_meta.get("version"),
            }
        return event

    try:
        db = SessionLocal()
        try:
            user_row = db.get(User, user_id)
            allowed_names = ai_agent.agent_tool_names(db, user_row) if user_row is not None else []
        finally:
            db.close()
        strict_tool_scope = bool(isinstance(skill_meta, dict) and skill_meta.get("selectionMode"))
        allowed_names = _filter_runtime_tool_names(
            allowed_names, allowed_tool_names, excluded_tool_names=excluded_tool_names,
            strict=strict_tool_scope,
        )

        if not reused_run:
            try:
                ctx_db = SessionLocal()
                try:
                    ctx_skill = skill_meta or {}
                    ctx_expert = expert_meta or {}
                    ctx = AiRunContext(
                        run_id=run_id,
                        conversation_id=conversation_id,
                        user_id=user_id,
                        expert_code=ctx_expert.get("code"),
                        expert_name=ctx_expert.get("name"),
                        expert_version=str(ctx_expert.get("version")) if ctx_expert.get("version") is not None else None,
                        expert_hash=expert_hash or "",
                        skill_id=(int(ctx_skill["id"]) if ctx_skill.get("id") is not None else None),
                        skill_code=ctx_skill.get("code"),
                        skill_name=ctx_skill.get("name") or ctx_skill.get("title"),
                        skill_version=(str(ctx_skill.get("version")) if ctx_skill.get("version") is not None else None),
                        allowed_tools=list(allowed_names),
                    )
                    ctx_db.add(ctx)
                    ctx_db.flush()
                    from app.services.ai_skill_bindings import save_run_manifest

                    save_run_manifest(
                        ctx_db, run_id=run_id, conversation_id=conversation_id, user_id=user_id,
                        expert_meta=expert_meta, skill_meta=skill_meta, allowed_tools=allowed_names,
                    )
                    ctx_db.commit()
                finally:
                    ctx_db.close()
            except Exception as exc:
                print("Agent run context 保存失败: %s" % exc)

        document_context_token = ai_documents.bind_run_context(run_id, conversation_id, user_id)
        system_prompt, chat_messages = _split_messages(messages)
        token_ttl = max(RUN_TOKEN_TTL_SECONDS, timeout_budget + 60)
        run_token = create_run_token(
            run_id=run_id,
            user_id=user_id,
            provider_id=int(provider_id),
            model=model,
            allowed_tools=list(allowed_names),
            ttl_seconds=token_ttl,
        )
        payload: Dict[str, Any] = {
            "runToken": run_token,
            "runId": run_id,
            "userId": user_id,
            "traceId": trace_id,
            "modelAlias": RUNTIME_MODEL_ALIAS,
            "systemPrompt": system_prompt,
            "messages": chat_messages,
            "allowedTools": list(allowed_names),
            "maxModelRounds": rounds_budget,
            "maxToolCalls": tools_budget,
            "timeoutSeconds": timeout_budget,
        }

        reader_task = asyncio.create_task(
            _read_runtime_stream(
                queue, url=runtime_url(), service_token=runtime_service_token(),
                payload=payload, secrets=secrets, timeout_seconds=timeout_budget,
            )
        )
        poll_task = asyncio.create_task(_poll_steps(queue, run_id, seen_started, seen_done, seen_approvals, seen_questions, step_after_id))
        deadline_task = asyncio.create_task(_deadline(queue, timeout_budget))

        while True:
            kind, data = await queue.get()
            if kind == "step_event":
                if run_start_emitted:
                    trace_step_event(data)
                    yield data
                else:
                    buffered.append(data)
                continue
            if kind == "reader_error":
                error_msg = str(data)
                status = "error"
                need_cancel = True
                if not error_event_emitted:
                    error_event_emitted = True
                    yield {"type": "error", "error": error_msg, "conversationId": conversation_id}
                break
            if kind == "timeout":
                error_msg = "AI Runtime 调用超时（超过 %g 秒）" % float(timeout_budget)
                status = "error"
                need_cancel = True
                if not error_event_emitted:
                    error_event_emitted = True
                    yield {"type": "error", "error": error_msg, "conversationId": conversation_id}
                break
            if kind == "eof":
                error_msg = "AI Runtime 流意外结束，未返回 done 事件"
                status = "error"
                need_cancel = True
                if not error_event_emitted:
                    error_event_emitted = True
                    yield {"type": "error", "error": error_msg, "conversationId": conversation_id}
                break
            if kind != "runtime_event":
                continue
            event = data if isinstance(data, dict) else {}
            etype = str(event.get("type") or "")

            if etype == "started":
                if not run_start_emitted:
                    engine_version = str(event.get("engineVersion") or engine_version)
                    trace_id = str(event.get("traceId") or trace_id)
                    run_start_emitted = True
                    trace_start()
                    yield make_run_start()
                    for pending in buffered:
                        trace_step_event(pending)
                        yield pending
                    buffered = []
                continue
            if etype not in ("delta", "usage", "error", "done"):
                continue
            if not run_start_emitted:
                # runtime 契约应当先发 started；缺失时仍保证 run_start 先于其它事件。
                engine_version = str(event.get("engineVersion") or engine_version)
                trace_id = str(event.get("traceId") or trace_id)
                run_start_emitted = True
                trace_start()
                yield make_run_start()
                for pending in buffered:
                    trace_step_event(pending)
                    yield pending
                buffered = []
            if etype == "delta":
                piece = event.get("delta")
                if piece is None:
                    piece = event.get("content")
                if isinstance(piece, str) and piece:
                    trace_begin_round()
                    trace_round_parts.append(piece)
                    assistant_parts.append(piece)
                    yield {"type": "delta", "delta": piece}
            elif etype == "usage":
                trace_begin_round()
                normalized = _normalize_runtime_usage(event)
                trace_append(
                    "model_round_completed", round_no=trace_round_no, attempt=1, status="ok",
                    title="模型第 %d 轮" % trace_round_no,
                    detail="输出 %d 字 · 合计 %s token" % (len("".join(trace_round_parts)), normalized.get("total_tokens"),),
                    duration_ms=int((time.time() - trace_round_started) * 1000),
                    payload={
                        "round": trace_round_no, "providerName": provider_name, "model": model,
                        "output": "".join(trace_round_parts), "outputChars": len("".join(trace_round_parts)),
                        "usage": normalized, "finishReason": None,
                    },
                    dedupe_key="model_round_completed:%d" % trace_round_no,
                )
                trace_round_open = False
                trace_round_parts = []
                ai_agent._accumulate_usage(usage_total, normalized)
            elif etype == "error":
                message = str(event.get("message") or event.get("error") or "AI Runtime 执行失败")
                error_msg = "AI Runtime 执行失败：" + message
                status = "error"
                if not error_event_emitted:
                    error_event_emitted = True
                    yield {"type": "error", "error": error_msg, "conversationId": conversation_id}
            elif etype == "done":
                done_status = str(event.get("status") or "error")
                finish_reason = str(event.get("finishReason") or "")
                if done_status == "success":
                    if "".join(assistant_parts).strip():
                        status = "success"
                        error_msg = ""
                    else:
                        status = "error"
                        error_msg = error_msg or "模型没有返回可展示的内容"
                else:
                    status = "error"
                    if not error_msg:
                        error_msg = "AI Runtime 执行失败（finishReason=%s）" % (finish_reason or "error")
                if status != "success" and not error_event_emitted:
                    error_event_emitted = True
                    yield {"type": "error", "error": error_msg, "conversationId": conversation_id}
                break
    except asyncio.CancelledError:
        status = "cancelled"
        error_msg = "客户端已断开连接"
        need_cancel = True
        raise
    except GeneratorExit:
        status = "cancelled"
        error_msg = "客户端已断开连接"
        need_cancel = True
        raise
    except Exception as exc:
        status = "error"
        error_msg = "Agent 执行失败：" + ai_agent.safe_exception_text(exc, secrets)
        need_cancel = True
        if not error_event_emitted:
            error_event_emitted = True
            yield {"type": "error", "error": error_msg, "conversationId": conversation_id}
    finally:
        for task in (reader_task, poll_task, deadline_task):
            if task is not None and not task.done():
                task.cancel()
        for task in (reader_task, poll_task, deadline_task):
            if task is not None:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        if need_cancel:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await request_runtime_cancel(run_id)
        if document_context_token is not None:
            ai_documents.reset_run_context(document_context_token)
        reply = "".join(assistant_parts)
        if not usage_total and reply and usage_estimate:
            usage_total = {
                "prompt_tokens": len(user_content or ""),
                "completion_tokens": len(reply),
                "total_tokens": len(user_content or "") + len(reply),
                "estimated": True,
            }
        elif usage_total:
            usage_total.setdefault("prompt_tokens", 0)
            usage_total.setdefault("completion_tokens", 0)
            if not usage_total.get("total_tokens"):
                usage_total["total_tokens"] = int(usage_total.get("prompt_tokens") or 0) + int(usage_total.get("completion_tokens") or 0)
        latency_ms = elapsed_ms()
        if not defer_finalize:
            try:
                ai_agent._finalize_run(
                    run_id=run_id,
                    conversation_id=conversation_id,
                    user_id=user_id,
                    provider_id=provider_id,
                    provider_name=provider_name,
                    model=model,
                    user_content=user_content,
                    assistant_content=reply,
                    usage=usage_total,
                    latency_ms=latency_ms,
                    status=status,
                    error_msg=error_msg,
                    engine=RUNTIME_ENGINE,
                    engine_version=engine_version,
                    trace_id=trace_id,
                )
            except Exception as exc:
                print("Agent run finalize 失败: %s" % exc)

    yield {"type": "done", "done": True, "conversationId": conversation_id, "latencyMs": elapsed_ms(), "usage": usage_total, "status": status}
