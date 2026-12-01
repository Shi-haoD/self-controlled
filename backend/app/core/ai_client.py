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


def build_request(
    provider: Any,
    model: str,
    messages: List[Dict[str, str]],
    params: Dict[str, Any],
    stream: bool = False,
) -> Tuple[str, Dict[str, str], Dict[str, Any]]:
    """按 provider.protocol 组装 (url, headers, body)"""
    base = (provider.base_url or "").rstrip("/")
    protocol = (getattr(provider, "protocol", None) or "openai").lower()

    if protocol == "anthropic":
        url = f"{base}/v1/messages"
        headers = {
            "Content-Type": "application/json",
            "x-api-key": provider.api_key,
            "anthropic-version": ANTHROPIC_VERSION,
        }
        system, msgs = _split_system(messages)
        # thinking 模型会先消耗输出 token，给足预算
        max_tokens = int(params.get("max_tokens") or 1024)
        body: Dict[str, Any] = {
            "model": model,
            "messages": msgs,
            "max_tokens": max(max_tokens, 1024),
            "stream": stream,
        }
        if system:
            body["system"] = system
        for src, dst in (("temperature", "temperature"), ("top_p", "top_p"), ("top_k", "top_k")):
            if params.get(src) is not None:
                body[dst] = params[src]
        return url, headers, body

    url = f"{base}/v1/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {provider.api_key}",
    }
    body = {"model": model, "messages": messages, "stream": stream}
    body.update({k: v for k, v in params.items() if v is not None})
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
