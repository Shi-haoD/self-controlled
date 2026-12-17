"""
AI 上游协议适配

支持两种协议：
  openai     POST {base}/v1/chat/completions   Authorization: Bearer xxx
             （DeepSeek、OpenAI、vLLM、Ollama 等）
  anthropic  POST {base}/v1/messages           x-api-key + anthropic-version
             （火山引擎 ARK coding、Claude 兼容网关）

两种协议在这里被抹平成统一的 (text, usage) 结果。
"""

import json
from typing import Any, AsyncGenerator, Dict, List, Optional, Tuple

import httpx

ANTHROPIC_VERSION = "2023-06-01"


def _split_system(messages: List[Dict[str, str]]) -> Tuple[Optional[str], List[Dict[str, str]]]:
    """Anthropic 的 system 是顶层字段，不能放在 messages 里"""
    system_parts = [m["content"] for m in messages if m.get("role") == "system"]
    rest = [m for m in messages if m.get("role") in ("user", "assistant")]
    system = "\n".join(system_parts) if system_parts else None
    return system, rest


def _as_text(value: Any) -> str:
    """把 content（字符串或分段 list）转成纯文本。"""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: List[str] = []
        for part in value:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and part.get("type") == "text":
                parts.append(str(part.get("text") or ""))
        return "".join(parts)
    return str(value)


def _parse_tool_input(raw_args: Any) -> Dict[str, Any]:
    """把 tool_call 的 arguments（JSON 字符串或对象）转成 Anthropic 的 input。"""
    if isinstance(raw_args, dict):
        return raw_args
    if isinstance(raw_args, str) and raw_args.strip():
        try:
            parsed = json.loads(raw_args)
            if isinstance(parsed, dict):
                return parsed
        except (ValueError, TypeError):
            pass
    return {}


def _openai_messages(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """只保留 OpenAI 协议已定义的消息字段，避免 is_error 等内部字段外泄。"""
    out: List[Dict[str, Any]] = []
    for message in messages or []:
        if not isinstance(message, dict):
            continue
        item: Dict[str, Any] = {"role": message.get("role") or "user"}
        for key in ("content", "tool_calls", "tool_call_id", "name"):
            if message.get(key) is not None:
                item[key] = message[key]
        out.append(item)
    return out


def _anthropic_messages(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """把带 tool_calls / tool 结果的内部历史转成 Anthropic content blocks。"""
    out: List[Dict[str, Any]] = []
    for message in messages or []:
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        if role == "tool":
            block: Dict[str, Any] = {
                "type": "tool_result",
                "tool_use_id": str(message.get("tool_call_id") or ""),
                "content": _as_text(message.get("content")),
            }
            if message.get("is_error"):
                block["is_error"] = True
            prev = out[-1] if out else None
            if prev is not None and prev.get("_tool_result_turn") and prev.get("role") == "user":
                prev["content"].append(block)
            else:
                out.append({"role": "user", "content": [block], "_tool_result_turn": True})
            continue
        if role == "assistant":
            tool_calls = message.get("tool_calls") or []
            if tool_calls:
                blocks: List[Dict[str, Any]] = []
                if message.get("content"):
                    blocks.append({"type": "text", "text": _as_text(message.get("content"))})
                for index, call in enumerate(tool_calls):
                    if not isinstance(call, dict):
                        continue
                    fn = call.get("function") or {}
                    blocks.append(
                        {
                            "type": "tool_use",
                            "id": str(call.get("id") or f"call_{index + 1}"),
                            "name": fn.get("name") or "",
                            "input": _parse_tool_input(fn.get("arguments")),
                        }
                    )
                out.append({"role": "assistant", "content": blocks})
                continue
            out.append({"role": "assistant", "content": _as_text(message.get("content"))})
            continue
        if role == "user":
            content = message.get("content")
            out.append({"role": "user", "content": "" if content is None else content})
        # system 在 Anthropic 里是顶层字段，不进入 messages
    for message in out:
        message.pop("_tool_result_turn", None)
    return out


def _anthropic_tool_definitions(tools: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """OpenAI function 工具定义 -> Anthropic tools。"""
    out: List[Dict[str, Any]] = []
    for tool in tools or []:
        if not isinstance(tool, dict):
            continue
        fn = tool.get("function") if tool.get("type") == "function" else None
        if isinstance(fn, dict):
            out.append(
                {
                    "name": fn.get("name") or "",
                    "description": fn.get("description") or "",
                    "input_schema": fn.get("input_schema") or fn.get("parameters") or {
                        "type": "object",
                        "properties": {},
                    },
                }
            )
        elif tool.get("name"):
            item = dict(tool)
            if "input_schema" not in item and "parameters" in item:
                item["input_schema"] = item.pop("parameters")
            out.append(item)
    return out


def _anthropic_tool_choice(tool_choice: Any) -> Optional[Dict[str, Any]]:
    if tool_choice is None:
        return None
    if isinstance(tool_choice, str):
        return {
            "auto": {"type": "auto"},
            "any": {"type": "any"},
            "required": {"type": "any"},
            "none": {"type": "none"},
        }.get(tool_choice)
    if isinstance(tool_choice, dict):
        if tool_choice.get("type") == "function":
            name = (tool_choice.get("function") or {}).get("name")
            return {"type": "tool", "name": name} if name else None
        if tool_choice.get("type") in ("auto", "any", "none", "tool"):
            return dict(tool_choice)
    return None


def build_request(
    provider: Any,
    model: str,
    messages: List[Dict[str, Any]],
    params: Dict[str, Any],
    stream: bool = False,
    tools: Optional[List[Dict[str, Any]]] = None,
    tool_choice: Any = None,
) -> Tuple[str, Dict[str, str], Dict[str, Any]]:
    """按 provider.protocol 组装 (url, headers, body)。旧调用方式保持兼容。"""
    base = (provider.base_url or "").rstrip("/")
    protocol = (getattr(provider, "protocol", None) or "openai").lower()
    params = dict(params or {})
    if tools is None:
        tools = params.pop("tools", None)
    else:
        params.pop("tools", None)
    if tool_choice is None:
        tool_choice = params.pop("tool_choice", None)
    else:
        params.pop("tool_choice", None)

    if protocol == "anthropic":
        url = f"{base}/v1/messages"
        headers = {
            "Content-Type": "application/json",
            "x-api-key": provider.api_key,
            "anthropic-version": ANTHROPIC_VERSION,
        }
        system, _ = _split_system(messages)
        # thinking 模型会先消耗输出 token，给足预算
        max_tokens = int(params.get("max_tokens") or 1024)
        body: Dict[str, Any] = {
            "model": model,
            "messages": _anthropic_messages(messages),
            "max_tokens": max(max_tokens, 1024),
            "stream": stream,
        }
        if system:
            body["system"] = system
        for src, dst in (("temperature", "temperature"), ("top_p", "top_p"), ("top_k", "top_k")):
            if params.get(src) is not None:
                body[dst] = params[src]
        if tools:
            body["tools"] = _anthropic_tool_definitions(tools)
        anthropic_choice = _anthropic_tool_choice(tool_choice)
        if anthropic_choice is not None:
            body["tool_choice"] = anthropic_choice
        return url, headers, body

    url = f"{base}/v1/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {provider.api_key}",
    }
    body = {"model": model, "messages": _openai_messages(messages), "stream": stream}
    body.update({k: v for k, v in params.items() if v is not None})
    if tools:
        body["tools"] = tools
    if tool_choice is not None:
        body["tool_choice"] = tool_choice
    return url, headers, body


def parse_response(provider: Any, data: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    """把两种协议的响应抹平成 (text, usage)"""
    protocol = (getattr(provider, "protocol", None) or "openai").lower()

    if protocol == "anthropic":
        texts = []
        thinking = []
        for block in data.get("content") or []:
            if block.get("type") == "text":
                texts.append(block.get("text") or "")
            elif block.get("type") == "thinking":
                thinking.append(block.get("thinking") or "")
        usage_raw = data.get("usage") or {}
        usage = {
            "prompt_tokens": usage_raw.get("input_tokens", 0),
            "completion_tokens": usage_raw.get("output_tokens", 0),
            "total_tokens": (usage_raw.get("input_tokens", 0) or 0)
            + (usage_raw.get("output_tokens", 0) or 0),
        }
        text = "".join(texts).strip()
        if not text and thinking:
            # 模型把 token 都花在思考上，正文为空
            text = (
                "（模型只输出了思考过程，没有正文。可调大 max_tokens 或换模型）\n\n"
                + thinking[-1][:300]
            )
        return text, usage

    try:
        text = data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        text = ""
    usage = data.get("usage") or {}
    return text, usage


async def call(
    provider: Any,
    model: str,
    messages: List[Dict[str, str]],
    params: Dict[str, Any],
    timeout: float = 180.0,
) -> Tuple[str, Dict[str, Any]]:
    url, headers, body = build_request(provider, model, messages, params, stream=False)
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(url, headers=headers, json=body)
        if resp.status_code >= 400:
            raise RuntimeError(f"上游返回 {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
    return parse_response(provider, data)


async def stream(
    provider: Any,
    model: str,
    messages: List[Dict[str, str]],
    params: Dict[str, Any],
    timeout: float = 300.0,
) -> AsyncGenerator[Tuple[str, Optional[Dict[str, Any]]], None]:
    """逐段产出 (delta, usage)，结束时 usage 非空"""
    url, headers, body = build_request(provider, model, messages, params, stream=True)
    protocol = (getattr(provider, "protocol", None) or "openai").lower()
    headers["Accept"] = "text/event-stream"

    usage: Optional[Dict[str, Any]] = None
    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream("POST", url, headers=headers, json=body) as resp:
            if resp.status_code >= 400:
                text = (await resp.aread()).decode("utf-8", "replace")
                raise RuntimeError(f"上游返回 {resp.status_code}: {text[:300]}")

            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                chunk = line[5:].strip()
                if not chunk or chunk == "[DONE]":
                    continue
                try:
                    obj = json.loads(chunk)
                except json.JSONDecodeError:
                    continue

                if protocol == "anthropic":
                    etype = obj.get("type")
                    if etype == "content_block_delta":
                        delta = obj.get("delta") or {}
                        if delta.get("type") == "text_delta" and delta.get("text"):
                            yield delta["text"], None
                    elif etype == "message_delta":
                        u = obj.get("usage") or {}
                        if u:
                            usage = {
                                "prompt_tokens": u.get("input_tokens", 0),
                                "completion_tokens": u.get("output_tokens", 0),
                                "total_tokens": (u.get("input_tokens", 0) or 0)
                                + (u.get("output_tokens", 0) or 0),
                            }
                    elif etype == "message_start":
                        u = (obj.get("message") or {}).get("usage") or {}
                        if u:
                            usage = {
                                "prompt_tokens": u.get("input_tokens", 0),
                                "completion_tokens": u.get("output_tokens", 0),
                                "total_tokens": (u.get("input_tokens", 0) or 0)
                                + (u.get("output_tokens", 0) or 0),
                            }
                    elif etype == "error":
                        raise RuntimeError(str(obj.get("error")))
                else:
                    if obj.get("usage"):
                        usage = obj["usage"]
                    delta = (
                        obj.get("choices", [{}])[0].get("delta", {}).get("content")
                    )
                    if delta:
                        yield delta, None

    yield "", usage


# ---------------------------------------------------------------------------
# 工具调用（tools / tool_calls）扩展
#
# 以下函数与旧 call/stream/parse_response 并存，不改旧函数签名与返回值。
# 统一后的消息：
#   {"role": "assistant", "content": "...", "tool_calls": [
#       {"id": "call_1", "type": "function",
#        "function": {"name": "list_tables", "arguments": "{}"}}]}
#   {"role": "tool", "tool_call_id": "call_1", "content": "..."}
# ---------------------------------------------------------------------------


def _anthropic_finish_reason(stop_reason: Optional[str]) -> str:
    return {
        "tool_use": "tool_calls",
        "end_turn": "stop",
        "stop_sequence": "stop",
        "max_tokens": "length",
        "pause_turn": "stop",
        "refusal": "content_filter",
    }.get(stop_reason or "", stop_reason or "stop")


def _openai_stop_reason(finish_reason: Optional[str]) -> str:
    return {
        "tool_calls": "tool_use",
        "stop": "end_turn",
        "length": "max_tokens",
        "content_filter": "refusal",
    }.get(finish_reason or "", finish_reason or "end_turn")


def _openai_usage(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, dict) or not raw:
        return {}
    prompt = int(raw.get("prompt_tokens") or 0)
    completion = int(raw.get("completion_tokens") or 0)
    total = raw.get("total_tokens")
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": int(total) if total is not None else prompt + completion,
    }


def _anthropic_usage(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, dict) or not raw:
        return {}
    prompt = int(raw.get("input_tokens") or 0)
    completion = int(raw.get("output_tokens") or 0)
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": prompt + completion,
    }


class ChatStreamAccumulator:
    """按 OpenAI / Anthropic 协议累计流式增量。

    feed(obj) 返回可立即转发的增量事件（text_delta / tool_call_delta），
    result() 返回合并后的完整消息（text / tool_calls / usage / 结束原因）。
    """

    def __init__(self, protocol: str = "openai") -> None:
        self.protocol = (protocol or "openai").lower()
        self._text_parts: List[str] = []
        self._calls: Dict[int, Dict[str, str]] = {}
        self._last_index = -1
        self._usage: Dict[str, Any] = {}
        self._input_tokens = 0
        self._output_tokens = 0
        self.finish_reason: Optional[str] = None
        self.stop_reason: Optional[str] = None

    @property
    def text(self) -> str:
        return "".join(self._text_parts)

    def _slot(self, index: int, call_id: Optional[str] = None, name: Optional[str] = None) -> Dict[str, str]:
        slot = self._calls.get(index)
        if slot is None:
            slot = {"id": "", "name": "", "arguments": ""}
            self._calls[index] = slot
        if call_id and not slot["id"]:
            slot["id"] = str(call_id)
        if name:
            current = slot["name"]
            if name == current:
                pass
            elif current and name.startswith(current):
                # 有的网关会把已累计的完整名字再发一遍
                slot["name"] = name
            else:
                slot["name"] = current + name
        return slot

    def feed(self, obj: Any) -> List[Dict[str, Any]]:
        if not isinstance(obj, dict):
            return []
        if self.protocol == "anthropic":
            return self._feed_anthropic(obj)
        return self._feed_openai(obj)

    def _feed_openai(self, obj: Dict[str, Any]) -> List[Dict[str, Any]]:
        events: List[Dict[str, Any]] = []
        if obj.get("usage"):
            self._usage = _openai_usage(obj.get("usage"))
        choices = obj.get("choices") or []
        if not choices:
            return events
        choice = choices[0] or {}
        delta = choice.get("delta") or {}
        content = _as_text(delta.get("content"))
        if content:
            self._text_parts.append(content)
            events.append({"type": "text_delta", "text": content})
        for call in delta.get("tool_calls") or []:
            if not isinstance(call, dict):
                continue
            index = call.get("index")
            call_id = call.get("id")
            fn = call.get("function") or {}
            if not isinstance(index, int):
                if call_id:
                    index = max(self._calls.keys()) + 1 if self._calls else 0
                elif self._last_index >= 0:
                    index = self._last_index
                else:
                    index = 0
            self._last_index = index
            name = fn.get("name") or None
            slot = self._slot(index, call_id, name)
            args_piece = fn.get("arguments")
            if args_piece is None:
                args_piece = ""
            if not isinstance(args_piece, str):
                args_piece = json.dumps(args_piece, ensure_ascii=False, default=str)
            if args_piece:
                slot["arguments"] += args_piece
            event: Dict[str, Any] = {"type": "tool_call_delta", "index": index}
            if call_id:
                event["id"] = str(call_id)
            if name:
                event["name"] = name
            if args_piece:
                event["arguments"] = args_piece
            events.append(event)
        finish = choice.get("finish_reason")
        if finish:
            self.finish_reason = str(finish)
        return events

    def _merge_anthropic_usage(self, raw: Any) -> None:
        if not isinstance(raw, dict) or not raw:
            return
        if raw.get("input_tokens") is not None:
            self._input_tokens = int(raw.get("input_tokens") or 0)
        if raw.get("output_tokens") is not None:
            self._output_tokens = int(raw.get("output_tokens") or 0)

    def _feed_anthropic(self, obj: Dict[str, Any]) -> List[Dict[str, Any]]:
        events: List[Dict[str, Any]] = []
        etype = obj.get("type")
        if etype == "message_start":
            message = obj.get("message") or {}
            self._merge_anthropic_usage(message.get("usage"))
            if message.get("stop_reason"):
                self.stop_reason = str(message.get("stop_reason"))
        elif etype == "content_block_start":
            index = obj.get("index", 0)
            block = obj.get("content_block") or {}
            if block.get("type") == "text":
                text = block.get("text") or ""
                if text:
                    self._text_parts.append(text)
                    events.append({"type": "text_delta", "text": text})
            elif block.get("type") == "tool_use":
                slot = self._slot(index, block.get("id"), block.get("name") or None)
                initial = block.get("input")
                if isinstance(initial, dict) and initial:
                    slot["arguments"] = json.dumps(initial, ensure_ascii=False, default=str)
                events.append(
                    {
                        "type": "tool_call_delta",
                        "index": index,
                        "id": block.get("id") or "",
                        "name": block.get("name") or "",
                    }
                )
        elif etype == "content_block_delta":
            index = obj.get("index", 0)
            delta = obj.get("delta") or {}
            if delta.get("type") == "text_delta":
                text = delta.get("text") or ""
                if text:
                    self._text_parts.append(text)
                    events.append({"type": "text_delta", "text": text})
            elif delta.get("type") == "input_json_delta":
                piece = delta.get("partial_json") or ""
                if piece:
                    slot = self._slot(index)
                    slot["arguments"] += piece
                    events.append({"type": "tool_call_delta", "index": index, "arguments": piece})
        elif etype == "message_delta":
            delta = obj.get("delta") or {}
            if delta.get("stop_reason"):
                self.stop_reason = str(delta.get("stop_reason"))
            self._merge_anthropic_usage(obj.get("usage"))
        elif etype == "error":
            err = obj.get("error")
            if isinstance(err, dict):
                raise RuntimeError(str(err.get("message") or err))
            raise RuntimeError(str(err))
        return events

    def result(self) -> Dict[str, Any]:
        calls: List[Dict[str, str]] = []
        for index in sorted(self._calls):
            slot = self._calls[index]
            calls.append(
                {
                    "id": slot["id"] or f"call_{index + 1}",
                    "name": slot["name"],
                    "arguments": slot["arguments"] or "{}",
                }
            )
        if self.protocol == "anthropic":
            finish = (
                _anthropic_finish_reason(self.stop_reason)
                if self.stop_reason
                else ("tool_calls" if calls else "stop")
            )
            stop = self.stop_reason or ("tool_use" if calls else "end_turn")
            usage = (
                {
                    "prompt_tokens": self._input_tokens,
                    "completion_tokens": self._output_tokens,
                    "total_tokens": self._input_tokens + self._output_tokens,
                }
                if (self._input_tokens or self._output_tokens)
                else {}
            )
        else:
            finish = self.finish_reason or ("tool_calls" if calls else "stop")
            stop = _openai_stop_reason(finish)
            usage = dict(self._usage)
        return {
            "text": self.text,
            "tool_calls": calls,
            "usage": usage,
            "finish_reason": finish,
            "stop_reason": stop,
        }


def parse_chat_response(provider: Any, data: Dict[str, Any]) -> Dict[str, Any]:
    """parse_response 的工具版：额外返回 tool_calls/finish_reason/stop_reason。"""
    protocol = (getattr(provider, "protocol", None) or "openai").lower()
    if protocol == "anthropic":
        texts: List[str] = []
        calls: List[Dict[str, str]] = []
        for index, block in enumerate(data.get("content") or []):
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text":
                texts.append(block.get("text") or "")
            elif block.get("type") == "tool_use":
                raw_input = block.get("input")
                arguments = (
                    raw_input
                    if isinstance(raw_input, str)
                    else json.dumps(raw_input if raw_input is not None else {}, ensure_ascii=False, default=str)
                )
                calls.append(
                    {
                        "id": block.get("id") or f"call_{index + 1}",
                        "name": block.get("name") or "",
                        "arguments": arguments,
                    }
                )
        stop_reason = data.get("stop_reason")
        return {
            "text": "".join(texts),
            "tool_calls": calls,
            "usage": _anthropic_usage(data.get("usage")),
            "finish_reason": _anthropic_finish_reason(stop_reason)
            if stop_reason
            else ("tool_calls" if calls else "stop"),
            "stop_reason": stop_reason or ("tool_use" if calls else "end_turn"),
        }

    choices = data.get("choices") or []
    choice = choices[0] if choices and isinstance(choices[0], dict) else {}
    message = choice.get("message") or {}
    calls = []
    for index, call in enumerate(message.get("tool_calls") or []):
        if not isinstance(call, dict):
            continue
        fn = call.get("function") or {}
        raw_args = fn.get("arguments")
        arguments = (
            raw_args
            if isinstance(raw_args, str)
            else json.dumps(raw_args if raw_args is not None else {}, ensure_ascii=False, default=str)
        )
        calls.append(
            {
                "id": call.get("id") or f"call_{index + 1}",
                "name": fn.get("name") or "",
                "arguments": arguments,
            }
        )
    finish = choice.get("finish_reason") or ("tool_calls" if calls else "stop")
    return {
        "text": _as_text(message.get("content")),
        "tool_calls": calls,
        "usage": _openai_usage(data.get("usage")),
        "finish_reason": finish,
        "stop_reason": _openai_stop_reason(finish),
    }


async def call_chat(
    provider: Any,
    model: str,
    messages: List[Dict[str, Any]],
    params: Dict[str, Any],
    timeout: float = 180.0,
    tools: Optional[List[Dict[str, Any]]] = None,
    tool_choice: Any = None,
) -> Dict[str, Any]:
    """非流式工具调用。返回结构同 parse_chat_response。"""
    url, headers, body = build_request(
        provider, model, messages, params, stream=False, tools=tools, tool_choice=tool_choice
    )
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(url, headers=headers, json=body)
        if resp.status_code >= 400:
            raise RuntimeError(f"上游返回 {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
    return parse_chat_response(provider, data)


async def stream_chat(
    provider: Any,
    model: str,
    messages: List[Dict[str, Any]],
    params: Dict[str, Any],
    timeout: float = 300.0,
    tools: Optional[List[Dict[str, Any]]] = None,
    tool_choice: Any = None,
) -> AsyncGenerator[Dict[str, Any], None]:
    """流式工具调用。

    逐段产出 {"type": "text_delta", "text": ...} /
    {"type": "tool_call_delta", ...}，最后产出 {"type": "finish", ...完整聚合结果...}。
    """
    url, headers, body = build_request(
        provider, model, messages, params, stream=True, tools=tools, tool_choice=tool_choice
    )
    protocol = (getattr(provider, "protocol", None) or "openai").lower()
    headers["Accept"] = "text/event-stream"
    accumulator = ChatStreamAccumulator(protocol)
    event_name: Optional[str] = None

    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream("POST", url, headers=headers, json=body) as resp:
            if resp.status_code >= 400:
                text = (await resp.aread()).decode("utf-8", "replace")
                raise RuntimeError(f"上游返回 {resp.status_code}: {text[:300]}")

            async for line in resp.aiter_lines():
                if line.startswith("event:"):
                    event_name = line[6:].strip()
                    continue
                if not line or not line.startswith("data:"):
                    continue
                chunk = line[5:].strip()
                if not chunk or chunk == "[DONE]":
                    continue
                try:
                    obj = json.loads(chunk)
                except json.JSONDecodeError:
                    continue
                if (
                    protocol == "anthropic"
                    and isinstance(obj, dict)
                    and not obj.get("type")
                    and event_name
                ):
                    obj = dict(obj)
                    obj["type"] = event_name
                for event in accumulator.feed(obj):
                    yield event

    final = accumulator.result()
    final["type"] = "finish"
    yield final
