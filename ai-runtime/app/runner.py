from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import shutil
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

from octop_harness.agent import HarnessAgent
from octop_harness.config import HarnessAgentConfig, ModelConfig, ProviderConfig
from octop_harness.request import ChatRequest

from .config import (
    MCP_PATH,
    MODEL_BASE_PATH,
    SERVICE_NAME,
    Settings,
    get_engine_version,
)
from .registry import ActiveRun, RunRegistry
from .schemas import RunRequest

logger = logging.getLogger("ai_runtime.runner")

DEFAULT_SYSTEM_PROMPT = (
    "You are Self's AI assistant. Help the user using only the tools available "
    "for this run. Never claim a tool succeeded unless its result says so."
)

# Primary isolation is the explicit per-request allowed_tools whitelist (passed even
# when empty), which ToolsFilterMiddleware also enforces against forged tool calls.
# This denylist is defence in depth: it keeps unrelated harness builtins out of the
# model-visible tool catalog. Names here are unprefixed builtins, not Self MCP tools
# (those are always self_<name>).
BUILTIN_TOOLS_DISABLED = frozenset(
    {
        "ls",
        "read_file",
        "write_file",
        "edit_file",
        "delete",
        "glob",
        "grep",
        "execute",
        "execute_command",
        "bash",
        "shell",
        "task",
        "write_todos",
        "read_todos",
        "current_time",
        "web_fetch",
        "web_search",
        "browser_use",
        "desktop_screenshot",
        "send_file_to_user",
        "read_env_file",
        "write_env_file",
        "ask_user_question",
        "generate_image",
        "generate_video",
        "generate_3d",
        "acp_runner",
        "acp_delegate",
        "memory_search",
        "memory_get",
        "memory_save",
        "memory_delete",
        "memory_list",
        "memory_read",
        "memory_write",
        "read_memory",
        "write_memory",
        "send_message",
        "list_agents",
    }
)

_BACKGROUND_TASKS: set[asyncio.Task[Any]] = set()


def sse_encode(event: dict[str, Any]) -> str:
    """Encode one normalized event as a single SSE data line."""
    return "data: " + json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n\n"


def _track_background(task: asyncio.Task[Any]) -> None:
    _BACKGROUND_TASKS.add(task)

    def _done(done_task: asyncio.Task[Any]) -> None:
        _BACKGROUND_TASKS.discard(done_task)
        if done_task.cancelled():
            return
        exc = done_task.exception()
        if exc is not None:
            logger.warning("background cleanup failed: %s", type(exc).__name__)

    task.add_done_callback(_done)


def _as_int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _safe_error(exc: BaseException, run_token: str) -> str:
    text = f"{type(exc).__name__}: {exc}"
    if run_token:
        text = text.replace(run_token, "[REDACTED]")
    text = re.sub(r"(?i)(bearer\s+)[^\s\"']+", r"\1[REDACTED]", text)
    text = re.sub(r"(?i)(api[_-]?key[\"']?\s*[:=]\s*[\"']?)[^\s,\"'}]+", r"\1[REDACTED]", text)
    return text[:1000]


def _timeout_message(timeout_seconds: int) -> str:
    return f"run timed out after {timeout_seconds}s"


def build_harness_config(req: RunRequest, active: ActiveRun, settings: Settings) -> HarnessAgentConfig:
    """Build a per-run agent config. All remote calls carry the run capability token only."""
    base = settings.self_api_base.rstrip("/")
    return HarnessAgentConfig(
        name=f"self-ai-runtime-{req.runId}",
        workspace_dir=str(active.workspace_dir),
        providers=[
            ProviderConfig(
                id="selfgw",
                base_url=f"{base}{MODEL_BASE_PATH}",
                api_key=req.runToken,
                stream_usage=True,
                models=[
                    ModelConfig(
                        id=req.modelAlias,
                        context_window=100000,
                        max_output_tokens=4096,
                    )
                ],
            )
        ],
        default_model=f"selfgw/{req.modelAlias}",
        backend={"type": "state"},
        checkpointer=False,
        system_prompt=req.systemPrompt or DEFAULT_SYSTEM_PROMPT,
        tools_disabled=BUILTIN_TOOLS_DISABLED,
        mcp_server_configs={
            "self": {
                "transport": "streamable_http",
                "url": f"{base}{MCP_PATH}",
                "headers": {"Authorization": f"Bearer {req.runToken}"},
            }
        },
        memory_enabled=False,
        session_log_enabled=False,
        todos_enabled=False,
        web_search_tools=False,
        pii_enabled=False,
        media_offload_enabled=False,
        summarization_enabled=False,
        model_retry_enabled=False,
        tool_guard_enabled=False,
        subagents_auto_load=False,
        ask_user_enabled=False,
        team_enabled=False,
        acp_delegate_enabled=False,
        bootstrap_enabled=False,
        default_timezone="Asia/Shanghai",
    )


def make_active_run(req: RunRequest, settings: Settings) -> ActiveRun:
    """Create the run identity and its unique absolute workspace path."""
    thread_id = uuid.uuid4().hex
    now = time.monotonic()
    workspace = settings.workspace_root / str(req.userId) / f"run-{req.runId}-{thread_id[:12]}"
    return ActiveRun(
        request=req,
        thread_id=thread_id,
        workspace_dir=workspace,
        created_monotonic=now,
        deadline_monotonic=now + req.timeoutSeconds,
    )


async def _cleanup_late_build(
    build_task: asyncio.Task[Any], active: ActiveRun, registry: RunRegistry
) -> None:
    """Close an agent whose build outlived its timed-out/cancelled HTTP run."""
    agent: Any = None
    try:
        try:
            agent = await build_task
        except Exception as exc:
            logger.warning(
                "late HarnessAgent construction failed for run %s: %s",
                active.request.runId,
                _safe_error(exc, active.request.runToken),
            )
            return
        try:
            agent.cancel(active.thread_id)
        except Exception:
            pass
        try:
            await asyncio.wait_for(agent.aclose(), timeout=20.0)
        except Exception as exc:
            logger.warning(
                "late agent close failed for run %s: %s",
                active.request.runId,
                type(exc).__name__,
            )
    finally:
        shutil.rmtree(active.workspace_dir, ignore_errors=True)
        with contextlib.suppress(OSError):
            active.workspace_dir.parent.rmdir()
        registry.discard(active)


async def stream_run(
    req: RunRequest,
    active: ActiveRun,
    settings: Settings,
    registry: RunRegistry,
) -> AsyncIterator[dict[str, Any]]:
    """Construct a fresh HarnessAgent and yield normalized, incremental run events."""
    agent: Any = None
    build_task: asyncio.Task[Any] | None = None
    cancel_waiter: asyncio.Task[bool] | None = None
    pump_task: asyncio.Task[None] | None = None
    terminal: str | None = None  # limit | timeout | cancelled | error
    error_message: str | None = None
    natural_end = False
    model_rounds = 0
    tool_calls = 0
    seen_tool_ids: set[str] = set()
    started_at = time.monotonic()
    thread_id = active.thread_id
    workspace = active.workspace_dir
    deadline = active.deadline_monotonic

    async def _cleanup() -> None:
        nonlocal agent, build_task, pump_task
        if cancel_waiter is not None:
            if not cancel_waiter.done():
                cancel_waiter.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await cancel_waiter

        # The synchronous HarnessAgent constructor cannot be interrupted. If the
        # run was cancelled/timed out while it was still building, reap it in
        # the background and release the active-run slot afterwards.
        if build_task is not None and not build_task.done():
            pending_build = build_task
            build_task = None
            _track_background(asyncio.create_task(_cleanup_late_build(pending_build, active, registry)))
            return
        if build_task is not None:
            finished_build = build_task
            build_task = None
            try:
                late_agent = finished_build.result()
            except Exception as exc:
                logger.warning(
                    "HarnessAgent construction failed for run %s: %s",
                    req.runId,
                    _safe_error(exc, req.runToken),
                )
            else:
                if agent is None:
                    agent = late_agent

        try:
            # The pump task is the ONLY task that advances agent.stream().
            # HarnessAgent stores a ContextVar token across yields; closing its
            # async generator from another task (e.g. FastAPI's cancellation of
            # this generator on client disconnect) makes the token reset fail.
            if pump_task is not None:
                if not pump_task.done():
                    with contextlib.suppress(Exception):
                        agent.cancel(thread_id)
                    try:
                        await asyncio.wait_for(asyncio.shield(pump_task), timeout=8.0)
                    except TimeoutError:
                        # HarnessAgent.cancel() normally ends the stream on its
                        # own. Only force the owning task if it did not.
                        pump_task.cancel()
                        try:
                            await asyncio.wait_for(pump_task, timeout=5.0)
                        except Exception as exc:
                            logger.warning(
                                "pump stop failed for run %s: %s", req.runId, type(exc).__name__
                            )
                    except asyncio.CancelledError:
                        pass
                    except Exception as exc:
                        logger.warning("pump failed for run %s: %s", req.runId, type(exc).__name__)
                if pump_task.done() and not pump_task.cancelled():
                    with contextlib.suppress(Exception):
                        pump_task.exception()
            if agent is not None:
                if not natural_end:
                    with contextlib.suppress(Exception):
                        agent.cancel(thread_id)
                try:
                    await asyncio.wait_for(agent.aclose(), timeout=20.0)
                except Exception as exc:
                    logger.warning("agent close failed for run %s: %s", req.runId, type(exc).__name__)
        finally:
            shutil.rmtree(workspace, ignore_errors=True)
            # Keep the shared user parent only when another run is using it.
            with contextlib.suppress(OSError):
                workspace.parent.rmdir()
            registry.discard(active)

    try:
        yield {
            "type": "started",
            "engine": "octop-harness",
            "engineVersion": get_engine_version(),
            "traceId": req.traceId,
        }
        logger.info(
            "run %s started user=%s tools=%d timeout=%ss",
            req.runId,
            req.userId,
            len(req.allowedTools),
            req.timeoutSeconds,
        )

        remaining = deadline - time.monotonic()
        if active.cancel_event.is_set():
            terminal = "cancelled"
            error_message = "run cancelled"
        elif remaining <= 0:
            terminal = "timeout"
            error_message = _timeout_message(req.timeoutSeconds)
        else:
            await asyncio.to_thread(workspace.mkdir, parents=True, exist_ok=True)
            cfg = build_harness_config(req, active, settings)
            build_task = asyncio.create_task(asyncio.to_thread(HarnessAgent, cfg))
            cancel_waiter = asyncio.create_task(active.cancel_event.wait())
            done, _ = await asyncio.wait(
                {build_task, cancel_waiter},
                timeout=max(0.0, deadline - time.monotonic()),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if not done:
                terminal = "timeout"
                error_message = _timeout_message(req.timeoutSeconds)
            elif cancel_waiter in done:
                terminal = "cancelled"
                error_message = "run cancelled"
            else:
                try:
                    agent = build_task.result()
                finally:
                    build_task = None
                if not await registry.bind_agent(active, agent):
                    terminal = "error"
                    error_message = "run is no longer active"
                elif active.cancel_event.is_set():
                    terminal = "cancelled"
                    error_message = "run cancelled"
                elif time.monotonic() >= deadline:
                    terminal = "timeout"
                    error_message = _timeout_message(req.timeoutSeconds)
                else:
                    chat_request = ChatRequest(
                        messages=[{"role": m.role, "content": m.content} for m in req.messages],
                        thread_id=thread_id,
                        mcp_servers=["self"],
                        skills=[],
                        allowed_tools=[f"self_{name}" for name in req.allowedTools],
                    )
                    queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()

                    async def _pump() -> None:
                        # A single dedicated task owns ALL iteration of agent.stream().
                        # HarnessAgent binds a ContextVar token across yields; closing
                        # the generator from another task (FastAPI cancels request
                        # generators on disconnect) makes its reset fail.
                        stream = agent.stream(chat_request)
                        try:
                            async for event in stream:
                                await queue.put(("event", event))
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:
                            await queue.put(("error", exc))
                        else:
                            await queue.put(("end", None))
                        finally:
                            try:
                                await asyncio.wait_for(stream.aclose(), timeout=3.0)
                            except (asyncio.CancelledError, Exception):
                                pass

                    pump_task = asyncio.create_task(_pump())
                    while True:
                        if active.cancel_event.is_set():
                            terminal = "cancelled"
                            error_message = "run cancelled"
                            break
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            terminal = "timeout"
                            error_message = _timeout_message(req.timeoutSeconds)
                            break
                        getter = asyncio.create_task(queue.get())
                        try:
                            done, _ = await asyncio.wait(
                                {getter, cancel_waiter},
                                timeout=remaining,
                                return_when=asyncio.FIRST_COMPLETED,
                            )
                        except BaseException:
                            getter.cancel()
                            with contextlib.suppress(asyncio.CancelledError, Exception):
                                await getter
                            raise
                        if getter not in done:
                            getter.cancel()
                            with contextlib.suppress(asyncio.CancelledError, Exception):
                                await getter
                            if cancel_waiter in done:
                                terminal = "cancelled"
                                error_message = "run cancelled"
                            else:
                                terminal = "timeout"
                                error_message = _timeout_message(req.timeoutSeconds)
                            break
                        kind, payload = getter.result()
                        if active.cancel_event.is_set():
                            terminal = "cancelled"
                            error_message = "run cancelled"
                            break
                        if kind == "end":
                            natural_end = True
                            break
                        if kind == "error":
                            terminal = "error"
                            error_message = _safe_error(payload, req.runToken)
                            break
                        event = payload
                        if not isinstance(event, dict):
                            continue
                        event_type = event.get("type")
                        if event_type == "token":
                            content = event.get("content")
                            if isinstance(content, str) and content:
                                yield {"type": "delta", "delta": content}
                        elif event_type == "usage":
                            usage = event.get("usage")
                            if not isinstance(usage, dict):
                                usage = event
                            input_tokens = _as_int(usage.get("input_tokens") or usage.get("prompt_tokens"))
                            output_tokens = _as_int(usage.get("output_tokens") or usage.get("completion_tokens"))
                            total_tokens = _as_int(usage.get("total_tokens"))
                            if total_tokens == 0:
                                total_tokens = input_tokens + output_tokens
                            cached_input_tokens = _as_int(
                                usage.get("cache_read_tokens") or usage.get("cached_input_tokens")
                            )
                            model_rounds += 1
                            # Incremental, once per model call: the Self backend owns aggregation.
                            yield {
                                "type": "usage",
                                "inputTokens": input_tokens,
                                "outputTokens": output_tokens,
                                "totalTokens": total_tokens,
                                "cachedInputTokens": cached_input_tokens,
                            }
                            if model_rounds > req.maxModelRounds:
                                terminal = "limit"
                                error_message = (
                                    f"model round limit exceeded (maxModelRounds={req.maxModelRounds})"
                                )
                                break
                        elif event_type == "tool_call_chunk":
                            call_id = event.get("id")
                            if isinstance(call_id, str) and call_id and call_id not in seen_tool_ids:
                                seen_tool_ids.add(call_id)
                                tool_calls += 1
                                if tool_calls > req.maxToolCalls:
                                    terminal = "limit"
                                    error_message = (
                                        f"tool call limit exceeded (maxToolCalls={req.maxToolCalls})"
                                    )
                                    break
                        elif event_type == "tool_result":
                            messages = event.get("messages")
                            if isinstance(messages, list):
                                for message in messages:
                                    if isinstance(message, dict):
                                        call_id = message.get("tool_call_id")
                                    else:
                                        call_id = getattr(message, "tool_call_id", None)
                                    if isinstance(call_id, str) and call_id and call_id not in seen_tool_ids:
                                        seen_tool_ids.add(call_id)
                                        tool_calls += 1
                                        if tool_calls > req.maxToolCalls:
                                            terminal = "limit"
                                            error_message = (
                                                f"tool call limit exceeded (maxToolCalls={req.maxToolCalls})"
                                            )
                                            break
                                if terminal is not None:
                                    break
                        elif event_type == "hitl_required":
                            terminal = "error"
                            error_message = "interactive input is not supported by this runtime"
                            break
                    if natural_end and terminal is None:
                        if active.cancel_event.is_set():
                            terminal = "cancelled"
                            error_message = "run cancelled"
                        elif time.monotonic() > deadline:
                            terminal = "timeout"
                            error_message = _timeout_message(req.timeoutSeconds)
                        elif model_rounds < 1:
                            terminal = "error"
                            error_message = "run ended without a model usage event"
    except Exception as exc:
        terminal = "error"
        error_message = _safe_error(exc, req.runToken)
        logger.warning("run %s failed: %s", req.runId, error_message)
    finally:
        cleanup_task = asyncio.create_task(_cleanup())
        try:
            await asyncio.shield(cleanup_task)
        except asyncio.CancelledError:
            # The HTTP client went away mid-cleanup. Keep the cleanup task
            # alive so its finally always closes the agent and workspace.
            _track_background(cleanup_task)
            raise
        except Exception as exc:
            logger.warning("cleanup failed for run %s: %s", req.runId, _safe_error(exc, req.runToken))

    if terminal is not None:
        yield {"type": "error", "message": error_message or "run failed"}
        finish_reason = terminal if terminal in ("limit", "timeout") else "error"
        status = "error"
    elif natural_end:
        finish_reason = "complete"
        status = "success"
    else:
        yield {"type": "error", "message": "run ended unexpectedly"}
        finish_reason = "error"
        status = "error"

    logger.info(
        "run %s finished status=%s finish=%s rounds=%s tool_calls=%s elapsed_ms=%d",
        req.runId,
        status,
        finish_reason,
        model_rounds,
        tool_calls,
        int((time.monotonic() - started_at) * 1000),
    )
    yield {"type": "done", "status": status, "finishReason": finish_reason}
