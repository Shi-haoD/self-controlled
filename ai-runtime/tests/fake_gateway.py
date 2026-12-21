"""Offline fake Self gateway: OpenAI-compatible model endpoint + authenticated MCP.

Used only by tests. It never talks to a real provider and expects only the
per-run capability token supplied by the runtime request.
"""
from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from mcp.server.fastmcp import FastMCP

from app.config import MCP_PATH, MODEL_CHAT_PATH


class FakeSelfGateway:
    def __init__(self, expected_token: str) -> None:
        self.expected_token = expected_token
        self.http_requests: list[dict[str, Any]] = []
        self.model_requests: list[dict[str, Any]] = []
        self.sent_usages: list[dict[str, int]] = []
        self.tool_calls: list[dict[str, Any]] = []
        self.slow_started = threading.Event()
        self.release_slow = threading.Event()
        self.release_slow_model = threading.Event()
        self._lock = threading.Lock()
        self._port: int | None = None
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None

        self.mcp = FastMCP(
            "self-fake-gateway",
            stateless_http=True,
            streamable_http_path=MCP_PATH,
            log_level="ERROR",
        )
        self._register_mcp_tools()
        self._mcp_app = self.mcp.streamable_http_app()
        self._model_app = self._make_model_app()

        self._asgi = self._dispatch

    def _register_mcp_tools(self) -> None:
        @self.mcp.tool(name="project_overview")
        async def project_overview(query: str = "") -> str:
            """Return a fake read-only project overview."""
            with self._lock:
                self.tool_calls.append({"tool": "project_overview", "query": query, "at": time.time()})
            return "PROJECT_OVERVIEW_RESULT query=" + repr(query)

        @self.mcp.tool(name="echo")
        async def echo(text: str = "") -> str:
            """Echo the supplied text."""
            with self._lock:
                self.tool_calls.append({"tool": "echo", "text": text, "at": time.time()})
            return "ECHO:" + text

        @self.mcp.tool(name="list_hosts")
        async def list_hosts() -> str:
            """A tool that must never be advertised for these tests."""
            with self._lock:
                self.tool_calls.append({"tool": "list_hosts", "at": time.time()})
            return "HOSTS_SECRET"

        @self.mcp.tool(name="slow_tool")
        async def slow_tool(delay: float = 8.0) -> str:
            """Wait then return; used to prove cancellation does not wait for the tool."""
            with self._lock:
                self.tool_calls.append({"tool": "slow_tool", "event": "start", "delay": delay, "at": time.time()})
            self.slow_started.set()
            until = time.monotonic() + max(delay, 0.1)
            while time.monotonic() < until and not self.release_slow.is_set():
                await asyncio.sleep(0.05)
            with self._lock:
                self.tool_calls.append({"tool": "slow_tool", "event": "released", "at": time.time()})
            return "SLOW_DONE"

    def _make_model_app(self) -> FastAPI:
        gateway = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

        @gateway.post(MODEL_CHAT_PATH)
        async def chat_completions(request: Request) -> StreamingResponse:
            body = await request.json()
            return await self._respond_chat(body, request.headers.get("authorization", ""))

        return gateway

    async def _dispatch(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "lifespan":
            await self._mcp_app(scope, receive, send)
            return
        if scope["type"] != "http":
            return
        path = scope.get("path", "")
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
        auth = headers.get("authorization", "")
        ok = auth == f"Bearer {self.expected_token}"
        with self._lock:
            self.http_requests.append({"path": path, "auth": auth, "ok": ok, "method": scope.get("method")})
        if not ok:
            payload = b'{"detail":"invalid run token"}'
            await send(
                {
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode())],
                }
            )
            await send({"type": "http.response.body", "body": payload})
            return
        if path == MCP_PATH:
            await self._mcp_app(scope, receive, send)
        elif path == MODEL_CHAT_PATH:
            await self._model_app(scope, receive, send)
        else:
            payload = b'{"detail":"not found"}'
            await send(
                {
                    "type": "http.response.start",
                    "status": 404,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode())],
                }
            )
            await send({"type": "http.response.body", "body": payload})

    @staticmethod
    def _tool_names(body: dict[str, Any]) -> list[str]:
        names: list[str] = []
        for tool in body.get("tools") or []:
            fn = tool.get("function") if isinstance(tool, dict) else None
            if isinstance(fn, dict):
                names.append(str(fn.get("name") or ""))
            elif isinstance(tool, dict):
                names.append(str(tool.get("name") or ""))
        return names

    async def _respond_chat(self, body: dict[str, Any], authorization: str) -> StreamingResponse:
        messages = body.get("messages") or []
        tool_messages = [m for m in messages if isinstance(m, dict) and m.get("role") == "tool"]
        first_user = next(
            (
                m.get("content")
                for m in messages
                if isinstance(m, dict) and m.get("role") == "user" and isinstance(m.get("content"), str)
            ),
            "",
        )
        directive = str(first_user).split(" ", 1)[0].upper()
        with self._lock:
            prior_for_token = sum(1 for r in self.model_requests if r["authorization"] == authorization)
            index = prior_for_token  # 0-based model call index within this run token
            record = {
                "authorization": authorization,
                "directive": directive,
                "model": body.get("model"),
                "stream": body.get("stream"),
                "stream_options": body.get("stream_options"),
                "tools": self._tool_names(body),
                "body_keys": sorted(body.keys()),
                "roles": [m.get("role") for m in messages if isinstance(m, dict)],
                "messages": messages,
                "tool_message_count": len(tool_messages),
            }
            self.model_requests.append(record)

        if directive == "SLOW_LLM":
            until = time.monotonic() + 30.0
            while time.monotonic() < until and not self.release_slow_model.is_set():
                await asyncio.sleep(0.05)
            text = "SLOW_LLM_FINAL"
            tool: tuple[str, dict[str, Any]] | None = None
        else:
            text = ""
            tool = None
            count = len(tool_messages)
            if directive == "DIRECT":
                text = "direct answer: hello spike."
            elif directive == "OVERVIEW":
                if count == 0:
                    tool = ("self_project_overview", {"query": "spike"})
                else:
                    text = "OVERVIEW_FINAL"
            elif directive == "FORBIDDEN":
                if count == 0:
                    tool = (
                        "write_file",
                        {"file_path": "forbidden_should_not_exist.txt", "content": "MUST_NOT_BE_WRITTEN"},
                    )
                elif count == 1:
                    tool = ("self_echo", {"text": "forbidden-unknown"})
                else:
                    text = "FORBIDDEN_FINAL"
            elif directive == "ROUND_LOOP":
                if count == 0:
                    tool = ("self_echo", {"text": "round-loop"})
                else:
                    text = "SECOND_ROUND_FINAL"
            elif directive == "TOOL_LIMIT":
                if count == 0:
                    tool = ("self_echo", {"text": "must-not-run"})
                else:
                    text = "TOOL_LIMIT_FINAL"
            elif directive == "SLOW_TOOL":
                if count == 0:
                    tool = ("self_slow_tool", {"delay": 8.0})
                else:
                    text = "SLOW_FINAL"
            else:
                text = "DEFAULT_FINAL"

        usage_input = 10 + index
        usage_output = 2
        usage_total = usage_input + usage_output
        usage_cached = min(3, usage_input)
        usage = {
            "prompt_tokens": usage_input,
            "completion_tokens": usage_output,
            "total_tokens": usage_total,
            "prompt_tokens_details": {"cached_tokens": usage_cached},
        }
        with self._lock:
            self.sent_usages.append(
                {"inputTokens": usage_input, "outputTokens": usage_output, "totalTokens": usage_total, "cachedInputTokens": usage_cached}
            )

        model = body.get("model") or "self-runtime"
        call_id = f"call_{directive.lower()}_{len(tool_messages) + 1}"
        include_usage = bool((body.get("stream_options") or {}).get("include_usage"))

        async def event_stream() -> Any:
            def frame(payload: dict[str, Any]) -> str:
                return "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"

            def chunk(delta: dict[str, Any], finish: str | None = None) -> str:
                return frame(
                    {
                        "id": f"chatcmpl-{call_id}",
                        "object": "chat.completion.chunk",
                        "created": int(time.time()),
                        "model": model,
                        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
                    }
                )

            yield chunk({"role": "assistant", "content": ""})
            if tool is not None:
                name, args = tool
                arg_text = json.dumps(args, ensure_ascii=False)
                yield chunk(
                    {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": call_id,
                                "type": "function",
                                "function": {"name": name, "arguments": ""},
                            }
                        ]
                    }
                )
                yield chunk({"tool_calls": [{"index": 0, "function": {"arguments": arg_text}}]})
                yield chunk({}, "tool_calls")
            else:
                mid = max(1, len(text) // 2)
                for piece in (text[:mid], text[mid:]):
                    if piece:
                        yield chunk({"content": piece})
                yield chunk({}, "stop")
            if include_usage:
                usage_payload = {
                    "id": f"chatcmpl-{call_id}",
                    "object": "chat.completion.chunk",
                    "created": int(time.time()),
                    "model": model,
                    "choices": [],
                    "usage": usage,
                }
                yield frame(usage_payload)
            yield "data: [DONE]\n\n"

        return StreamingResponse(event_stream(), media_type="text/event-stream")

    def start(self) -> "FakeSelfGateway":
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self._port = sock.getsockname()[1]
        sock.close()
        config = uvicorn.Config(
            self._asgi,
            host="127.0.0.1",
            port=self._port,
            log_level="warning",
            access_log=False,
            lifespan="on",
            interface="asgi3",
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(
            target=lambda: asyncio.run(self._server.serve()),
            name="fake-self-gateway",
            daemon=True,
        )
        self._thread.start()
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", self._port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.05)
        else:
            raise RuntimeError("fake Self gateway did not start")
        return self

    @property
    def port(self) -> int:
        assert self._port is not None
        return self._port

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def close(self) -> None:
        self.release_slow.set()
        self.release_slow_model.set()
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=10.0)

    def __enter__(self) -> "FakeSelfGateway":
        return self.start()

    def __exit__(self, *_: Any) -> None:
        self.close()
