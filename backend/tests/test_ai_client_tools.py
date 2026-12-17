"""Offline tests for protocol adapters and legacy client compatibility."""

import inspect
import json
from types import SimpleNamespace

import pytest

from app.core import ai_client


def _provider(protocol="openai"):
    return SimpleNamespace(
        id=1,
        name="unit-provider",
        base_url="http://unit.invalid",
        protocol=protocol,
        api_key="sk-unit-key",
        model="unit-model",
    )


def _tools():
    return [
        {
            "type": "function",
            "function": {
                "name": "describe_table",
                "description": "查看表结构",
                "parameters": {
                    "type": "object",
                    "properties": {"table": {"type": "string"}},
                    "required": ["table"],
                    "additionalProperties": False,
                },
            },
        }
    ]


def test_openai_accumulator_collects_text_and_partial_tool_arguments():
    acc = ai_client.ChatStreamAccumulator("openai")
    args_json = json.dumps({"table": "biz_daily"})
    events = []
    events += acc.feed({"choices": [{"delta": {"content": "你好"}}]})
    events += acc.feed(
        {
            "choices": [
                {
                    "delta": {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call_a",
                                "type": "function",
                                "function": {
                                    "name": "describe_table",
                                    "arguments": args_json[:7],
                                },
                            }
                        ]
                    }
                }
            ]
        }
    )
    events += acc.feed(
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": args_json[7:]}}]}}]}
    )
    events += acc.feed(
        {"choices": [{"delta": {"tool_calls": [{"index": 1, "id": "call_b", "function": {"name": "list_tables", "arguments": "{}"}}]}}]}
    )
    events += acc.feed(
        {
            "choices": [{"delta": {}, "finish_reason": "tool_calls"}],
            "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10},
        }
    )
    assert "".join(e.get("text", "") for e in events if e["type"] == "text_delta") == "你好"
    arg_pieces = "".join(
        e.get("arguments", "")
        for e in events
        if e["type"] == "tool_call_delta" and e.get("index") == 0
    )
    assert arg_pieces == args_json
    result = acc.result()
    assert result["text"] == "你好"
    assert result["tool_calls"] == [
        {"id": "call_a", "name": "describe_table", "arguments": args_json},
        {"id": "call_b", "name": "list_tables", "arguments": "{}"},
    ]
    assert result["usage"] == {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}
    assert result["finish_reason"] == "tool_calls"
    assert result["stop_reason"] == "tool_use"


def test_anthropic_accumulator_collects_text_tool_input_and_stop_reason():
    acc = ai_client.ChatStreamAccumulator("anthropic")
    events = []
    events += acc.feed({"type": "message_start", "message": {"usage": {"input_tokens": 12, "output_tokens": 0}}})
    events += acc.feed(
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": "查表"}}
    )
    events += acc.feed(
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "中"}}
    )
    events += acc.feed(
        {
            "type": "content_block_start",
            "index": 1,
            "content_block": {
                "type": "tool_use",
                "id": "toolu_1",
                "name": "describe_table",
                "input": {},
            },
        }
    )
    pieces = [json.dumps({"table": "biz_daily"})[:8], json.dumps({"table": "biz_daily"})[8:]]
    for piece in pieces:
        events += acc.feed(
            {
                "type": "content_block_delta",
                "index": 1,
                "delta": {"type": "input_json_delta", "partial_json": piece},
            }
        )
    events += acc.feed(
        {
            "type": "message_delta",
            "delta": {"stop_reason": "tool_use"},
            "usage": {"output_tokens": 4},
        }
    )
    result = acc.result()
    assert result["text"] == "查表中"
    assert result["tool_calls"] == [
        {
            "id": "toolu_1",
            "name": "describe_table",
            "arguments": json.dumps({"table": "biz_daily"}),
        }
    ]
    assert result["usage"] == {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16}
    assert result["finish_reason"] == "tool_calls"
    assert result["stop_reason"] == "tool_use"
    assert any(e.get("name") == "describe_table" for e in events if e["type"] == "tool_call_delta")
    with pytest.raises(RuntimeError, match="overloaded"):
        acc.feed({"type": "error", "error": {"message": "overloaded"}})


def test_build_request_adds_tools_and_tool_results_for_both_protocols():
    tools = _tools()
    messages = [
        {"role": "system", "content": "sys prompt"},
        {"role": "user", "content": "hi"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "describe_table", "arguments": json.dumps({"table": "biz_daily"})},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "c1", "content": "ok", "is_error": False},
    ]
    params = {"temperature": 0.2}
    url, headers, body = ai_client.build_request(
        _provider("openai"), "unit-model", messages, params, stream=True, tools=tools, tool_choice="auto"
    )
    assert url == "http://unit.invalid/v1/chat/completions"
    assert headers["Authorization"] == "Bearer sk-unit-key"
    assert body["tools"] == tools
    assert body["tool_choice"] == "auto"
    assert body["stream"] is True
    assert body["temperature"] == 0.2
    assert body["messages"][-1] == {"role": "tool", "tool_call_id": "c1", "content": "ok"}
    assert body["messages"][-2]["tool_calls"][0]["function"]["name"] == "describe_table"
    assert params == {"temperature": 0.2}
    assert "tools" not in params

    url, headers, body = ai_client.build_request(
        _provider("anthropic"), "unit-model", messages, params, stream=False, tools=tools, tool_choice="auto"
    )
    assert url == "http://unit.invalid/v1/messages"
    assert headers["x-api-key"] == "sk-unit-key"
    assert headers["anthropic-version"] == ai_client.ANTHROPIC_VERSION
    assert body["system"] == "sys prompt"
    assert body["tools"] == [
        {
            "name": "describe_table",
            "description": "查看表结构",
            "input_schema": tools[0]["function"]["parameters"],
        }
    ]
    assert body["tool_choice"] == {"type": "auto"}
    assert body["messages"][0] == {"role": "user", "content": "hi"}
    assistant = next(m for m in body["messages"] if m["role"] == "assistant")
    tool_use = next(b for b in assistant["content"] if b["type"] == "tool_use")
    assert tool_use["id"] == "c1"
    assert tool_use["input"] == {"table": "biz_daily"}
    tool_result = body["messages"][-1]
    assert tool_result["role"] == "user"
    assert tool_result["content"][0]["type"] == "tool_result"
    assert tool_result["content"][0]["tool_use_id"] == "c1"
    assert tool_result["content"][0]["content"] == "ok"


def test_parse_chat_response_returns_tool_calls_for_both_protocols():
    openai_data = {
        "choices": [
            {
                "message": {
                    "content": "先查表",
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "describe_table", "arguments": json.dumps({"table": "t"})},
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6},
    }
    parsed = ai_client.parse_chat_response(_provider("openai"), openai_data)
    assert parsed["text"] == "先查表"
    assert parsed["tool_calls"][0]["name"] == "describe_table"
    assert parsed["tool_calls"][0]["arguments"] == json.dumps({"table": "t"})
    assert parsed["finish_reason"] == "tool_calls"
    assert parsed["stop_reason"] == "tool_use"

    anth_data = {
        "content": [
            {"type": "text", "text": "先查"},
            {"type": "tool_use", "id": "toolu_1", "name": "describe_table", "input": {"table": "t"}},
        ],
        "stop_reason": "tool_use",
        "usage": {"input_tokens": 4, "output_tokens": 2},
    }
    parsed = ai_client.parse_chat_response(_provider("anthropic"), anth_data)
    assert parsed["text"] == "先查"
    assert parsed["tool_calls"] == [
        {"id": "toolu_1", "name": "describe_table", "arguments": json.dumps({"table": "t"})}
    ]
    assert parsed["usage"] == {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6}
    assert parsed["finish_reason"] == "tool_calls"
    assert parsed["stop_reason"] == "tool_use"


def test_legacy_chat_signatures_and_build_contract_are_unchanged():
    legacy_stream = list(inspect.signature(ai_client.stream).parameters)
    legacy_call = list(inspect.signature(ai_client.call).parameters)
    assert legacy_stream == ["provider", "model", "messages", "params", "timeout"]
    assert legacy_call == ["provider", "model", "messages", "params", "timeout"]
    assert "tools" in inspect.signature(ai_client.stream_chat).parameters
    assert "tools" in inspect.signature(ai_client.call_chat).parameters

    p = _provider("openai")
    messages = [{"role": "system", "content": "sys"}, {"role": "user", "content": "hello"}]
    url, headers, body = ai_client.build_request(p, "legacy", messages, {"temperature": 0.3}, stream=False)
    assert url == "http://unit.invalid/v1/chat/completions"
    assert headers["Authorization"] == "Bearer sk-unit-key"
    assert body == {
        "model": "legacy",
        "messages": messages,
        "stream": False,
        "temperature": 0.3,
    }
    assert "tools" not in body
    text, usage = ai_client.parse_response(
        p, {"choices": [{"message": {"content": "world"}}], "usage": {"prompt_tokens": 2, "completion_tokens": 3, "total_tokens": 5}}
    )
    assert text == "world"
    assert usage == {"prompt_tokens": 2, "completion_tokens": 3, "total_tokens": 5}
