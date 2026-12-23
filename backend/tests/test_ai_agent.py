"""Offline unit/integration tests for the native read-only agent loop."""

import asyncio
import copy
import json
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker


@compiles(JSONB, "sqlite")
def _compile_jsonb_for_sqlite(element, compiler, **kw):
    return "JSON"


from app.api.v1 import ai_tools
from app.models.ai import (
    AiApproval,
    AiApprovalLease,
    AiConfig,
    AiConversation,
    AiEvalAttempt,
    AiEvalCase,
    AiKnowledgeDoc,
    AiMessage,
    AiProvider,
    AiQuestion,
    AiRun,
    AiRunEvent,
    AiRunLease,
    AiRunStep,
    AiSchedule,
    AiScheduleRun,
    AiSkill,
    AiSkillVersion,
    AiTeam,
    AiUsage,
    AiWriteAction,
)
from app.models.ai import AiArtifact, AiExpert, AiExpertVersion, AiRunContext
from app.models.ai import AiPromptPreference
from app.models.ai import (
    AiExpertSkill,
    AiExpertSkillConfig,
    AiExpertSkillConfigRevision,
    AiExpertSkillPackage,
    AiRunSkillManifest,
    AiSkillPackage,
    AiSkillPackageItem,
)
from app.models.ai import AiRun as AgentRun
from app.models.base import Base
from app.models.biz import BizAiTask
from app.models.user import Role, User
from app.services import ai_agent


READONLY_NAMES = [
    "project_overview",
    "list_tables",
    "describe_table",
    "list_datasets",
    "preview_dataset",
    "report_history",
    "api_routes",
    "list_issues",
    "search_knowledge",
    "get_knowledge_doc",
    "generate_document",
    "ls",
    "read_file",
    "glob",
    "grep",
    "current_time",
    "write_todos",
    "ask_user_question",
    "send_file_to_user",
]


class AgentTestEnv:
    def __init__(self, engine, Session, user_id, conversation_id, ctx, audit_calls):
        self.engine = engine
        self.Session = Session
        self.user_id = user_id
        self.conversation_id = conversation_id
        self.ctx = ctx
        self.audit_calls = audit_calls

    def session(self):
        return self.Session()


@pytest.fixture
def env(tmp_path, monkeypatch):
    from app.api.v1 import ai as ai_api

    db_file = (tmp_path / "agent-unit.sqlite3").as_posix()
    engine = create_engine(
        "sqlite:///" + db_file,
        connect_args={"check_same_thread": False},
        future=True,
    )
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(
        engine,
        tables=[
            User.__table__,
            Role.__table__,
            AiConfig.__table__,
            AiProvider.__table__,
            AiConversation.__table__,
            AiMessage.__table__,
            AiUsage.__table__,
            AiRun.__table__,
            AiRunStep.__table__,
            AiRunEvent.__table__,
            AiPromptPreference.__table__,
            AiApproval.__table__,
            AiApprovalLease.__table__,
            AiQuestion.__table__,
            AiWriteAction.__table__,
            AiRunLease.__table__,
            AiEvalAttempt.__table__,
            AiEvalCase.__table__,
            AiKnowledgeDoc.__table__,
            AiSchedule.__table__,
            AiScheduleRun.__table__,
            AiSkill.__table__,
            AiSkillVersion.__table__,
            AiTeam.__table__,
            AiExpert.__table__,
            AiExpertVersion.__table__,
            AiSkillPackage.__table__,
            AiSkillPackageItem.__table__,
            AiExpertSkill.__table__,
            AiExpertSkillPackage.__table__,
            AiExpertSkillConfig.__table__,
            AiExpertSkillConfigRevision.__table__,
            AiRunSkillManifest.__table__,
            AiRunContext.__table__,
            AiArtifact.__table__,
            BizAiTask.__table__,
        ],
    )
    with Session() as db:
        user = User(username="agent-unit", password="not-a-real-password", real_name="Agent Unit")
        db.add(user)
        db.flush()
        conv = AiConversation(user_id=user.id, title="agent-unit-conversation")
        db.add(conv)
        db.commit()
        user_id = user.id
        conversation_id = conv.id

    ctx = SimpleNamespace(permissions=["report.tools.use"], superuser=False)
    audit_calls = []

    def fake_is_superuser(user, db=None):
        return bool(ctx.superuser)

    def fake_get_user_permissions(db, user):
        return list(ctx.permissions)

    def fake_audit(*args, **kwargs):
        audit_calls.append((args, kwargs))

    monkeypatch.setattr(ai_agent, "SessionLocal", Session)
    monkeypatch.setattr(ai_agent, "is_superuser", fake_is_superuser)
    monkeypatch.setattr(ai_agent, "get_user_permissions", fake_get_user_permissions)
    monkeypatch.setattr(ai_tools, "_audit", fake_audit)
    monkeypatch.setattr(ai_api, "success_response", ai_api.success_response)
    monkeypatch.delenv("SC_ALLOW_QUERY", raising=False)
    return AgentTestEnv(engine, Session, user_id, conversation_id, ctx, audit_calls)


def _provider(secret="sk-unit-secret-123"):
    return SimpleNamespace(
        id=77,
        name="Unit Provider",
        base_url="http://unit.invalid",
        protocol="openai",
        api_key=secret,
        model="unit-model",
    )


def _turn(text="", calls=None, usage=None):
    return {
        "text": text,
        "calls": list(calls or []),
        "usage": dict(usage or {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}),
    }


class ScriptedStream:
    """Async callable that stands in for ai_client.stream_chat without network."""

    def __init__(self, turns):
        self.turns = list(turns)
        self.calls = []

    async def __call__(self, provider, model, messages, params, *, timeout=None, tools=None, tool_choice=None):
        index = len(self.calls)
        self.calls.append(
            {
                "provider": provider,
                "model": model,
                "messages": copy.deepcopy(messages),
                "params": copy.deepcopy(params),
                "timeout": timeout,
                "tools": copy.deepcopy(tools),
                "tool_choice": tool_choice,
            }
        )
        if index >= len(self.turns):
            raise AssertionError("unexpected extra model round")
        turn = self.turns[index]
        text = turn.get("text") or ""
        if text:
            yield {"type": "text_delta", "text": text}
        calls = copy.deepcopy(turn.get("calls") or [])
        yield {
            "type": "finish",
            "text": text,
            "tool_calls": calls,
            "usage": copy.deepcopy(turn.get("usage") or {}),
            "finish_reason": "tool_calls" if calls else "stop",
            "stop_reason": "tool_use" if calls else "end_turn",
        }


async def _collect_events(generator):
    return [event async for event in generator]


def test_agent_whitelist_and_query_gate(env, monkeypatch):
    user = SimpleNamespace(id=env.user_id)
    names = ai_agent.agent_tool_names(None, user)
    assert names == READONLY_NAMES
    assert "tail_logs" not in names
    assert "query_readonly" not in names

    monkeypatch.setenv("SC_ALLOW_QUERY", "1")
    names_with_query = ai_agent.agent_tool_names(None, user)
    assert set(names_with_query) == set(READONLY_NAMES) | {"query_readonly"}
    assert "tail_logs" not in names_with_query

    env.ctx.permissions = []
    assert ai_agent.agent_tool_names(None, user) == []
    env.ctx.superuser = True
    assert "query_readonly" in ai_agent.agent_tool_names(None, user)
    monkeypatch.delenv("SC_ALLOW_QUERY", raising=False)
    env.ctx.permissions = ["report.tools.use"]
    env.ctx.superuser = False
    schemas = ai_agent.build_tool_schemas(ai_agent.agent_tool_names(None, user))
    assert {s["function"]["name"] for s in schemas} == set(READONLY_NAMES)
    assert all(s["function"]["parameters"]["additionalProperties"] is False for s in schemas)


def test_validate_tool_args_and_truncate():
    args, error = ai_agent.validate_tool_args("describe_table", json.dumps({"table": "biz_daily"}))
    assert error is None and args == {"table": "biz_daily"}
    assert "未知工具" in ai_agent.validate_tool_args("drop_table", {})[1]
    assert "缺少必填参数" in ai_agent.validate_tool_args("describe_table", {})[1]
    assert "缺少必填参数" in ai_agent.validate_tool_args("describe_table", {"table": "   "})[1]
    assert "不是合法的 JSON" in ai_agent.validate_tool_args("describe_table", "{broken")[1]
    assert "JSON 对象" in ai_agent.validate_tool_args("describe_table", "[1]")[1]
    assert "未知参数" in ai_agent.validate_tool_args("describe_table", {"table": "t", "x": 1})[1]
    assert "必须是字符串" in ai_agent.validate_tool_args("describe_table", {"table": 123})[1]
    assert "过长" in ai_agent.validate_tool_args("describe_table", {"table": "x" * 8001})[1]
    assert "必须是数字" in ai_agent.validate_tool_args("preview_dataset", {"code": "c", "limit": True})[1]
    assert "有限数字" in ai_agent.validate_tool_args("preview_dataset", {"code": "c", "limit": "Infinity"})[1]
    args, error = ai_agent.validate_tool_args("preview_dataset", {"code": "c", "limit": "2"})
    assert error is None and args == {"code": "c", "limit": 2}
    assert "未知参数" in ai_agent.validate_tool_args("list_tables", {"nope": "x"})[1]

    assert ai_agent.truncate_tool_result("short") == "short"
    long_text = "中" * 20000
    cut = ai_agent.truncate_tool_result(long_text)
    assert len(cut.encode("utf-8")) <= 16384
    assert "已截断" in cut and "原文共 60000 字节" in cut
    assert cut.startswith("中")
    serialized = ai_agent.serialize_tool_result({"value": "中文"})
    assert json.loads(serialized) == {"value": "中文"}


def test_tool_execution_rechecks_permission_on_every_call(env, monkeypatch):
    called = []

    def fake_list_tables(db, user, args):
        called.append((user.id, args))
        return {"tables": ["biz_daily"]}

    monkeypatch.setitem(ai_tools.DISPATCH, "list_tables", fake_list_tables)
    env.ctx.permissions = []
    denied = ai_agent._run_tool_sync(env.user_id, "list_tables", "{}")
    assert denied["ok"] is False
    assert "report.tools.use" in denied["error"]
    assert called == []

    env.ctx.permissions = ["report.tools.use"]
    allowed = ai_agent._run_tool_sync(env.user_id, "list_tables", "{}")
    assert allowed["ok"] is True and len(called) == 1
    assert json.loads(allowed["result"]) == {"tables": ["biz_daily"]}
    assert env.audit_calls

    env.ctx.permissions = []
    again = ai_agent._run_tool_sync(env.user_id, "list_tables", "{}")
    assert again["ok"] is False and len(called) == 1

    env.ctx.superuser = True
    super_ok = ai_agent._run_tool_sync(env.user_id, "list_tables", "{}")
    assert super_ok["ok"] is True and len(called) == 2
    env.ctx.superuser = False
    env.ctx.permissions = ["report.tools.use"]

    gate_off = ai_agent._run_tool_sync(env.user_id, "query_readonly", json.dumps({"sql": "select 1"}))
    assert gate_off["ok"] is False and "未开启" in gate_off["error"]
    monkeypatch.setenv("SC_ALLOW_QUERY", "1")
    monkeypatch.setitem(ai_tools.DISPATCH, "query_readonly", lambda db, user, args: {"rows": [args]})
    gate_on = ai_agent._run_tool_sync(env.user_id, "query_readonly", json.dumps({"sql": "select 1"}))
    assert gate_on["ok"] is True
    tail = ai_agent._run_tool_sync(env.user_id, "tail_logs", json.dumps({"lines": 10}))
    assert tail["ok"] is False and "未开放" in tail["error"]


def test_tool_exception_becomes_failure_text(env, monkeypatch):
    def broken(db, user, args):
        raise RuntimeError("db boom")

    monkeypatch.setitem(ai_tools.DISPATCH, "list_tables", broken)
    out = ai_agent._run_tool_sync(env.user_id, "list_tables", "{}")
    assert out["ok"] is False
    assert "RuntimeError: db boom" in out["error"]
    assert out["result"].startswith("工具调用失败：")
    assert "db boom" in out["result"]


def test_tool_timeout_is_bounded(env, monkeypatch):
    monkeypatch.setattr(ai_agent, "TOOL_TIMEOUT_SECONDS", 0.01)

    def slow(user_id, name, raw_args):
        time.sleep(0.05)
        return {"ok": True, "result": "too late", "error": None, "durationMs": 50}

    monkeypatch.setattr(ai_agent, "_run_tool_sync", slow)
    out = asyncio.run(ai_agent._execute_tool_async(env.user_id, "list_tables", "{}"))
    assert out["ok"] is False
    assert "超时" in out["error"]
    assert out["result"].startswith("工具调用失败：")


def test_agent_success_stream_contract_context_and_persistence(env, monkeypatch):
    dispatch_args = []

    def fake_describe(db, user, args):
        dispatch_args.append((user.id, args))
        return {"table": args["table"], "columns": [{"name": "id", "type": "int"}]}

    monkeypatch.setitem(ai_tools.DISPATCH, "describe_table", fake_describe)
    usage1 = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    usage2 = {"prompt_tokens": 20, "completion_tokens": 7, "total_tokens": 27}
    script = ScriptedStream(
        [
            _turn(
                text="我先查一下。",
                calls=[
                    {
                        "id": "c-1",
                        "name": "describe_table",
                        "arguments": json.dumps({"table": "biz_daily"}),
                    }
                ],
                usage=usage1,
            ),
            _turn(text="最终结论：表可用。", usage=usage2),
        ]
    )
    user_content = "当前问题：有哪些表？"
    original = [
        {"role": "system", "content": "原系统提示"},
        {"role": "user", "content": "上一轮问题"},
        {"role": "assistant", "content": "上一轮回答"},
        {"role": "user", "content": user_content},
    ]
    messages = ai_agent.append_agent_system_prompt(original)
    initial_messages = copy.deepcopy(messages)
    assert ai_agent.AGENT_SYSTEM_PROMPT in messages[0]["content"]
    assert messages[0]["content"].startswith("原系统提示")
    assert len(messages) == len(original)
    params = {"temperature": 0.15}
    provider = _provider()
    events = asyncio.run(
        _collect_events(
            ai_agent.run_agent_events(
                user_id=env.user_id,
                conversation_id=env.conversation_id,
                provider=provider,
                model="unit-model",
                messages=messages,
                params=params,
                user_content=user_content,
                provider_id=77,
                provider_name="Unit Provider",
                stream_fn=script,
            )
        )
    )
    assert [e["type"] for e in events] == [
        "run_start",
        "delta",
        "tool_start",
        "tool_result",
        "delta",
        "done",
    ]
    assert set(events[0]) == {
        "type", "runId", "mode", "conversationId", "engine", "engineVersion", "traceId",
    }
    assert events[0]["engine"] == "legacy" and events[0]["engineVersion"] is None
    assert events[0]["traceId"] is None
    assert events[0]["mode"] == "agent"
    assert events[0]["conversationId"] == env.conversation_id
    assert events[1] == {"type": "delta", "delta": "我先查一下。"}
    tool_start = events[2]
    assert set(tool_start) == {"type", "stepId", "name", "title", "args"}
    assert tool_start["name"] == "describe_table"
    assert isinstance(tool_start["title"], str) and tool_start["title"]
    assert tool_start["args"] == {"table": "biz_daily"}
    assert isinstance(tool_start["stepId"], int)
    tool_result = events[3]
    assert set(tool_result) == {"type", "stepId", "ok", "result", "durationMs"}
    assert tool_result["stepId"] == tool_start["stepId"]
    assert tool_result["ok"] is True
    assert json.loads(tool_result["result"]) == {
        "table": "biz_daily",
        "columns": [{"name": "id", "type": "int"}],
    }
    assert isinstance(tool_result["durationMs"], int) and tool_result["durationMs"] >= 0
    assert events[4] == {"type": "delta", "delta": "最终结论：表可用。"}
    assert [e["delta"] for e in events if e["type"] == "delta"] == ["我先查一下。", "最终结论：表可用。"]
    done = events[5]
    assert set(done) == {"type", "done", "conversationId", "latencyMs", "usage"}
    assert done["done"] is True
    assert done["conversationId"] == env.conversation_id
    assert isinstance(done["latencyMs"], int) and done["latencyMs"] >= 0
    assert done["usage"] == {"prompt_tokens": 30, "completion_tokens": 12, "total_tokens": 42}
    assert provider.api_key not in json.dumps(events, ensure_ascii=False)

    assert len(script.calls) == 2
    first_call = script.calls[0]
    assert first_call["messages"] == initial_messages
    assert first_call["model"] == "unit-model"
    assert first_call["timeout"] == ai_agent.MODEL_TIMEOUT_SECONDS
    assert first_call["params"] == params
    assert first_call["tool_choice"] == "auto"
    assert {t["function"]["name"] for t in first_call["tools"]} == set(READONLY_NAMES)
    assert all(t["function"]["parameters"]["additionalProperties"] is False for t in first_call["tools"])

    second_messages = script.calls[1]["messages"]
    assert len(second_messages) == len(initial_messages) + 2
    assistant_ctx = second_messages[-2]
    tool_ctx = second_messages[-1]
    assert assistant_ctx["role"] == "assistant"
    assert assistant_ctx["content"] == "我先查一下。"
    assert assistant_ctx["tool_calls"][0]["id"] == "c-1"
    assert assistant_ctx["tool_calls"][0]["function"]["name"] == "describe_table"
    assert tool_ctx["role"] == "tool"
    assert tool_ctx["tool_call_id"] == "c-1"
    assert json.loads(tool_ctx["content"]) == json.loads(tool_result["result"])
    assert tool_ctx["is_error"] is False
    assert dispatch_args == [(env.user_id, {"table": "biz_daily"})]

    wire = "".join(ai_agent.sse_event(e) for e in events)
    chunks = [part for part in wire.split("\n\n") if part]
    parsed_wire = [json.loads(part.removeprefix("data: ")) for part in chunks]
    assert parsed_wire == events

    with env.session() as db:
        run = db.query(AiRun).one()
        assert run.status == "success"
        assert run.mode == "agent"
        assert run.model == "unit-model"
        assert run.finish_time is not None
        assert run.error is None
        assert run.conversation_id == env.conversation_id
        assert run.id == events[0]["runId"]
        steps = db.query(AiRunStep).order_by(AiRunStep.id).all()
        assert len(steps) == 1
        step = steps[0]
        assert step.run_id == run.id
        assert step.id == tool_start["stepId"]
        assert step.seq == 1
        assert step.name == "describe_table"
        assert step.title == tool_start["title"]
        assert step.args == {"table": "biz_daily"}
        assert step.result == tool_result["result"]
        assert step.ok is True
        assert step.error is None
        assert step.duration_ms == tool_result["durationMs"]
        msgs = db.query(AiMessage).order_by(AiMessage.id).all()
        assert [(m.role, m.content) for m in msgs] == [
            ("user", user_content),
            ("assistant", "我先查一下。最终结论：表可用。"),
        ]
        assert run.assistant_message_id == msgs[-1].id
        assert msgs[-1].tokens == 12
        conv = db.get(AiConversation, env.conversation_id)
        assert conv.message_count == 2
        usage_row = db.query(AiUsage).one()
        assert usage_row.scene == "agent" and usage_row.status == "success"
        assert usage_row.prompt_tokens == 30
        assert usage_row.completion_tokens == 12
        assert usage_row.total_tokens == 42
        assert usage_row.provider_name == "Unit Provider"

        # R6: legacy loop emits the same trace vocabulary, one completed round per model call.
        from app.services import ai_run_trace as _trace
        trace_events = _trace.events_for_run(db, run.id)
        assert [e["seq"] for e in trace_events] == list(range(1, len(trace_events) + 1))
        assert [e["type"] for e in trace_events] == [
            "run_started", "model_round_started", "model_round_completed",
            "tool_call", "tool_result", "model_round_started", "model_round_completed",
            "run_finished",
        ], [e["type"] for e in trace_events]
        rounds = [e for e in trace_events if e["type"] == "model_round_completed"]
        assert [e["round"] for e in rounds] == [1, 2]
        assert rounds[0]["payload"]["output"] == "我先查一下。"
        assert rounds[0]["payload"]["usage"]["total_tokens"] == 15
        assert rounds[0]["payload"]["toolCalls"][0]["name"] == "describe_table"
        assert rounds[1]["payload"]["output"] == "最终结论：表可用。"
        assert rounds[1]["payload"]["usage"]["total_tokens"] == 27
        tc = next(e for e in trace_events if e["type"] == "tool_call")
        tr = next(e for e in trace_events if e["type"] == "tool_result")
        assert tc["payload"]["name"] == "describe_table" and tc["toolCallId"]
        assert tr["status"] == "ok" and tr["round"] == 1
        assert tr["detail"] == tool_result["result"][:300] or bool(tr["detail"])
        summary = _trace.trace_summary(trace_events, run)
        assert summary["modelRoundCount"] == 2 and summary["toolCallCount"] == 1
        assert summary["finished"] is True and summary["legacy"] is False
        assert summary["usage"]["total_tokens"] == 42
    assert len(env.audit_calls) == 1


def _table_call(call_id, table):
    return {"id": call_id, "name": "describe_table", "arguments": json.dumps({"table": table})}


def test_agent_enforces_round_and_per_round_limits(env, monkeypatch):
    assert ai_agent.MAX_MODEL_ROUNDS == 4
    assert ai_agent.MAX_CALLS_PER_ROUND == 2
    assert ai_agent.MAX_CALLS_PER_RUN == 8
    assert ai_agent.TOOL_TIMEOUT_SECONDS == 10.0
    monkeypatch.setitem(
        ai_tools.DISPATCH, "describe_table", lambda db, user, args: {"table": args["table"]}
    )
    turns = []
    for index in range(4):
        if index == 0:
            ids = ["r1-1", "r1-2", "r1-3"]
            table_names = ["t1", "t2", "t3"]
        else:
            ids = [f"r{index + 1}-1", f"r{index + 1}-2"]
            start = 4 + (index - 1) * 2
            table_names = [f"t{start}", f"t{start + 1}"]
        turns.append(
            _turn(
                text=f"第{index}轮。",
                calls=[_table_call(cid, table_name) for cid, table_name in zip(ids, table_names)],
                usage={"prompt_tokens": index + 1, "completion_tokens": 1, "total_tokens": index + 2},
            )
        )
    script = ScriptedStream(turns)
    events = asyncio.run(
        _collect_events(
            ai_agent.run_agent_events(
                user_id=env.user_id,
                conversation_id=env.conversation_id,
                provider=_provider(),
                model="unit-model",
                messages=[{"role": "user", "content": "请连续查表"}],
                params={},
                user_content="请连续查表",
                stream_fn=script,
            )
        )
    )
    kinds = [e["type"] for e in events]
    assert len(script.calls) == 4
    assert kinds.count("delta") == 4
    assert kinds.count("tool_start") == 8
    assert kinds.count("tool_result") == 8
    assert kinds[-2:] == ["error", "done"]
    assert "最大模型轮次" in events[-2]["error"] and "4" in events[-2]["error"]
    assert events[-2]["conversationId"] == env.conversation_id
    starts = [e for e in events if e["type"] == "tool_start"]
    assert len({e["stepId"] for e in starts}) == 8

    after_round_one = script.calls[1]["messages"]
    round_one_tools = [m for m in after_round_one if m.get("role") == "tool"]
    assert len(round_one_tools) == 3
    rejected = next(m for m in round_one_tools if m.get("tool_call_id") == "r1-3")
    assert "本轮工具调用超过上限" in rejected["content"]
    assert rejected["is_error"] is True
    assert "多" in rejected["content"] or "2" in rejected["content"]

    assert events[-1]["usage"] == {"prompt_tokens": 10, "completion_tokens": 4, "total_tokens": 14}
    with env.session() as db:
        run = db.query(AiRun).one()
        assert run.status == "error"
        assert "最大模型轮次" in (run.error or "")
        steps = db.query(AiRunStep).order_by(AiRunStep.seq).all()
        assert len(steps) == 8
        assert [s.seq for s in steps] == list(range(1, 9))
        assert [s.args["table"] for s in steps] == ["t1", "t2", "t4", "t5", "t6", "t7", "t8", "t9"]
        assert all(s.ok is True for s in steps)
        msgs = db.query(AiMessage).order_by(AiMessage.id).all()
        assert msgs[-1].content == "第0轮。第1轮。第2轮。第3轮。"
        assert msgs[-1].role == "assistant"
        assert run.assistant_message_id == msgs[-1].id
        usage_row = db.query(AiUsage).one()
        assert usage_row.status == "error"
    assert len(env.audit_calls) == 8


def test_agent_total_call_cap_blocks_extra_calls_and_allows_final_answer(env, monkeypatch):
    monkeypatch.setattr(ai_agent, "MAX_CALLS_PER_RUN", 3)
    monkeypatch.setitem(
        ai_tools.DISPATCH, "describe_table", lambda db, user, args: {"table": args["table"]}
    )
    script = ScriptedStream(
        [
            _turn(text="a", calls=[_table_call("t1", "a1")], usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}),
            _turn(text="b", calls=[_table_call("t2", "a2")], usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}),
            _turn(
                text="c",
                calls=[_table_call("t3", "a3"), _table_call("t4", "a4")],
                usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            ),
            _turn(text="最终回答", usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}),
        ]
    )
    events = asyncio.run(
        _collect_events(
            ai_agent.run_agent_events(
                user_id=env.user_id,
                conversation_id=env.conversation_id,
                provider=_provider(),
                model="unit-model",
                messages=[{"role": "user", "content": "查表"}],
                params={},
                user_content="查表",
                stream_fn=script,
            )
        )
    )
    kinds = [e["type"] for e in events]
    assert "error" not in kinds
    assert kinds.count("tool_start") == 3
    assert kinds.count("tool_result") == 3
    assert kinds[-1] == "done"
    assert len(script.calls) == 4
    fourth_messages = script.calls[3]["messages"]
    blocked = next(m for m in fourth_messages if m.get("role") == "tool" and m.get("tool_call_id") == "t4")
    assert "总数超过上限" in blocked["content"]
    assert blocked["is_error"] is True
    with env.session() as db:
        assert db.query(AiRun).one().status == "success"
        assert db.query(AiRunStep).count() == 3
        msgs = db.query(AiMessage).order_by(AiMessage.id).all()
        assert msgs[-1].content == "abc最终回答"


def test_invalid_and_disabled_tool_calls_become_tool_failure_text(env, monkeypatch):
    saw_tail_logs = []
    monkeypatch.setitem(
        ai_tools.DISPATCH,
        "tail_logs",
        lambda db, user, args: saw_tail_logs.append(args) or {"lines": []},
    )
    script = ScriptedStream(
        [
            _turn(
                text="尝试调用。",
                calls=[
                    {"id": "bad1", "name": "tail_logs", "arguments": json.dumps({"lines": 20})},
                    {"id": "bad2", "name": "describe_table", "arguments": "{broken"},
                ],
                usage={"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6},
            ),
            _turn(text="这两个工具不可用，我据实说明。", usage={"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}),
        ]
    )
    events = asyncio.run(
        _collect_events(
            ai_agent.run_agent_events(
                user_id=env.user_id,
                conversation_id=env.conversation_id,
                provider=_provider(),
                model="unit-model",
                messages=[{"role": "user", "content": "看日志"}],
                params={},
                user_content="看日志",
                stream_fn=script,
            )
        )
    )
    assert [e["type"] for e in events] == [
        "run_start",
        "delta",
        "tool_start",
        "tool_result",
        "tool_start",
        "tool_result",
        "delta",
        "done",
    ]
    results = [e for e in events if e["type"] == "tool_result"]
    assert all(e["ok"] is False for e in results)
    assert all(e["result"].startswith("工具调用失败：") for e in results)
    assert "未开放" in results[0]["result"] and "tail_logs" in results[0]["result"]
    assert "JSON" in results[1]["result"]
    assert saw_tail_logs == []
    context_tools = [m for m in script.calls[1]["messages"] if m.get("role") == "tool"]
    assert [m.get("tool_call_id") for m in context_tools] == ["bad1", "bad2"]
    assert all(m.get("is_error") is True for m in context_tools)
    assert results[0]["result"] in context_tools[0]["content"]
    with env.session() as db:
        run = db.query(AiRun).one()
        assert run.status == "success"
        assert db.query(AiRunStep).count() == 2
        steps = db.query(AiRunStep).order_by(AiRunStep.seq).all()
        assert [s.ok for s in steps] == [False, False]
        assert steps[0].args == {"lines": 20}
        assert steps[1].args == {"_raw": "{broken"}
        assert steps[0].error and steps[1].error
        assert steps[0].result and steps[1].result


def test_busy_agent_returns_sse_error_without_second_run(env):
    with env.session() as db:
        db.add(
            AiRun(
                conversation_id=env.conversation_id,
                user_id=env.user_id,
                mode="agent",
                status="running",
                model="old-model",
            )
        )
        db.commit()
    script = ScriptedStream([])
    events = asyncio.run(
        _collect_events(
            ai_agent.run_agent_events(
                user_id=env.user_id,
                conversation_id=env.conversation_id,
                provider=_provider(),
                model="unit-model",
                messages=[{"role": "user", "content": "hi"}],
                params={},
                user_content="hi",
                stream_fn=script,
            )
        )
    )
    assert [e["type"] for e in events] == ["error", "done"]
    assert "已有 Agent 任务正在运行" in events[0]["error"]
    assert events[0]["conversationId"] == env.conversation_id
    assert events[1]["done"] is True
    assert events[1]["conversationId"] == env.conversation_id
    assert events[1]["usage"] == {}
    assert script.calls == []
    with env.session() as db:
        assert db.query(AiRun).count() == 1
        assert db.query(AiRun).one().status == "running"
        assert db.query(AiMessage).count() == 0


def test_client_disconnect_cancels_and_finalizes_partial_answer(env):
    async def scenario():
        entered = asyncio.Event()

        async def stalled_stream(provider, model, messages, params, **kwargs):
            yield {"type": "text_delta", "text": "部分回答"}
            entered.set()
            await asyncio.Event().wait()

        generator = ai_agent.run_agent_events(
            user_id=env.user_id,
            conversation_id=env.conversation_id,
            provider=_provider(),
            model="unit-model",
            messages=[{"role": "user", "content": "断开测试"}],
            params={},
            user_content="断开测试",
            stream_fn=stalled_stream,
        )
        first = await anext(generator)
        second = await anext(generator)
        pending = asyncio.create_task(anext(generator))
        await asyncio.wait_for(entered.wait(), timeout=1.0)
        await asyncio.sleep(0)
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        await generator.aclose()
        return first, second

    first, second = asyncio.run(scenario())
    assert first["type"] == "run_start" and second["type"] == "delta"
    assert second["delta"] == "部分回答"
    with env.session() as db:
        run = db.query(AiRun).one()
        assert run.status == "cancelled"
        assert "客户端已断开连接" in (run.error or "")
        assert run.finish_time is not None
        msgs = db.query(AiMessage).order_by(AiMessage.id).all()
        assert [m.role for m in msgs] == ["user", "assistant"]
        assert msgs[1].content == "部分回答"
        assert run.assistant_message_id == msgs[1].id
        assert db.query(AiUsage).one().status == "error"
        assert db.query(AiRunStep).count() == 0


def test_model_exception_redacts_secret_and_marks_run_error(env):
    secret = "sk-topsecret-ABC123"
    provider = _provider(secret)

    async def failing_stream(provider_arg, model, messages, params, **kwargs):
        raise RuntimeError("upstream rejected api key " + secret)
        yield {
            "type": "finish",
            "text": "never",
            "tool_calls": [],
            "usage": {},
        }

    events = asyncio.run(
        _collect_events(
            ai_agent.run_agent_events(
                user_id=env.user_id,
                conversation_id=env.conversation_id,
                provider=provider,
                model="unit-model",
                messages=[{"role": "user", "content": "hi"}],
                params={},
                user_content="hi",
                stream_fn=failing_stream,
            )
        )
    )
    assert [e["type"] for e in events] == ["run_start", "error", "done"]
    assert "模型调用失败" in events[1]["error"]
    assert events[1]["conversationId"] == env.conversation_id
    assert "[已隐藏]" in events[1]["error"]
    assert secret not in json.dumps(events, ensure_ascii=False)
    with env.session() as db:
        run = db.query(AiRun).one()
        assert run.status == "error"
        assert secret not in (run.error or "")
        assert run.finish_time is not None
        assert db.query(AiMessage).count() == 2
        assert db.query(AiUsage).one().status == "error"
        assert db.query(AiRunStep).count() == 0


def test_model_timeout_yields_error_event_and_finalizes(env, monkeypatch):
    monkeypatch.setattr(ai_agent, "MODEL_TIMEOUT_SECONDS", 0.02)

    async def slow_stream(provider, model, messages, params, **kwargs):
        await asyncio.sleep(0.2)
        yield {"type": "finish", "text": "late", "tool_calls": [], "usage": {}}

    events = asyncio.run(
        _collect_events(
            ai_agent.run_agent_events(
                user_id=env.user_id,
                conversation_id=env.conversation_id,
                provider=_provider(),
                model="unit-model",
                messages=[{"role": "user", "content": "hi"}],
                params={},
                user_content="hi",
                stream_fn=slow_stream,
            )
        )
    )
    assert [e["type"] for e in events] == ["run_start", "error", "done"]
    assert "模型调用超时" in events[1]["error"]
    assert events[1]["conversationId"] == env.conversation_id
    with env.session() as db:
        run = db.query(AiRun).one()
        assert run.status == "error"
        assert "模型调用超时" in (run.error or "")
        assert run.finish_time is not None


def test_get_conversation_steps_and_delete_cleans_runs(env):
    from app.api.v1 import ai as ai_api

    with env.session() as db:
        user_message = AiMessage(
            conversation_id=env.conversation_id, user_id=env.user_id, role="user", content="问题"
        )
        assistant_message = AiMessage(
            conversation_id=env.conversation_id, user_id=env.user_id, role="assistant", content="回答"
        )
        old_assistant = AiMessage(
            conversation_id=env.conversation_id, user_id=env.user_id, role="assistant", content="旧回答"
        )
        db.add_all([user_message, assistant_message, old_assistant])
        db.flush()
        run = AiRun(
            conversation_id=env.conversation_id,
            user_id=env.user_id,
            assistant_message_id=assistant_message.id,
            mode="agent",
            status="success",
            model="unit-model",
        )
        db.add(run)
        db.flush()
        first_step = AiRunStep(
            run_id=run.id,
            name="describe_table",
            title="查看表结构",
            args={"table": "biz_daily"},
            result="结果文本",
            ok=True,
            error=None,
            duration_ms=12,
            seq=1,
        )
        second_step = AiRunStep(
            run_id=run.id,
            name="list_tables",
            title="列出表",
            args={},
            result="失败文本",
            ok=False,
            error="失败原因",
            duration_ms=3,
            seq=2,
        )
        db.add_all([first_step, second_step])
        db.commit()
        ids = (user_message.id, assistant_message.id, old_assistant.id, first_step.id, second_step.id)

    with env.session() as db:
        payload = ai_api.get_conversation(
            env.conversation_id, db=db, current_user=db.get(User, env.user_id)
        )
    assert payload["code"] == 0
    messages_by_id = {m["id"]: m for m in payload["data"]["messages"]}
    assert "steps" not in messages_by_id[ids[0]]
    assistant_view = messages_by_id[ids[1]]
    assert assistant_view["runStatus"] == "success"
    assert assistant_view["steps"] == [
        {
            "id": ids[3],
            "name": "describe_table",
            "title": "查看表结构",
            "args": {"table": "biz_daily"},
            "result": "结果文本",
            "ok": True,
            "error": None,
            "durationMs": 12,
            "citations": [],
                "approvalId": None,
                "questionId": None,
        },
        {
            "id": ids[4],
            "name": "list_tables",
            "title": "列出表",
            "args": {},
            "result": "失败文本",
            "ok": False,
            "error": "失败原因",
            "durationMs": 3,
            "citations": [],
                "approvalId": None,
                "questionId": None,
        },
    ]
    old_view = messages_by_id[ids[2]]
    assert old_view["steps"] == []
    assert old_view["runStatus"] is None
    assert old_view["runError"] is None

    with env.session() as db:
        deleted = ai_api.delete_conversation(
            env.conversation_id, db=db, current_user=db.get(User, env.user_id)
        )
    assert deleted["code"] == 0
    with env.session() as db:
        assert db.query(AiConversation).filter(AiConversation.id == env.conversation_id).count() == 0
        assert db.query(AiMessage).count() == 0
        assert db.query(AiRun).count() == 0
        assert db.query(AiRunStep).count() == 0


def test_cross_user_conversation_is_not_readable_and_run_slots_are_per_user(env):
    from app.api.v1 import ai as ai_api

    with env.session() as db:
        other = User(username="agent-unit-other", password="x", real_name="Other User")
        db.add(other)
        db.commit()
        other_id = other.id
        new_conv = ai_api._ensure_conversation(
            db,
            other,
            {"conversationId": env.conversation_id, "content": "other user input"},
            SimpleNamespace(id=77),
            "unit-model",
        )
        assert new_conv.id != env.conversation_id
        assert new_conv.user_id == other_id
        assert ai_api.get_conversation(env.conversation_id, db=db, current_user=other)["code"] == 4004
        other_conv_id = new_conv.id

    with env.session() as db:
        db.add(
            AiRun(
                conversation_id=env.conversation_id,
                user_id=env.user_id,
                mode="agent",
                status="running",
                model="old-model",
            )
        )
        db.commit()
    with pytest.raises(ai_agent.AgentRunBusy):
        ai_agent.claim_run(
            user_id=env.user_id, conversation_id=env.conversation_id, model="unit-model"
        )
    other_run_id = ai_agent.claim_run(
        user_id=other_id, conversation_id=other_conv_id, model="unit-model"
    )
    assert isinstance(other_run_id, int)
    with env.session() as db:
        assert db.query(AiRun).filter(AiRun.user_id == other_id).count() == 1
        previous = db.query(AiRun).filter(AiRun.user_id == env.user_id).one()
        previous.status = "success"
        db.commit()
    new_run_id = ai_agent.claim_run(
        user_id=env.user_id, conversation_id=env.conversation_id, model="unit-model"
    )
    assert new_run_id != previous.id
    with env.engine.connect() as conn:
        indexes = conn.exec_driver_sql("PRAGMA index_list('ai_run')").fetchall()
    assert any(row[1] == "uq_ai_run_running_user" and int(row[2]) == 1 for row in indexes)


def test_chat_mode_dispatch_preserves_legacy_path_and_rejects_bad_mode(env):
    from app.api.v1 import ai as ai_api

    with env.session() as db:
        user = db.get(User, env.user_id)
        for body in (
            {"content": "hi"},
            {"mode": "chat", "content": "hi"},
            {"mode": " CHAT ", "content": "hi"},
        ):
            result = asyncio.run(ai_api.chat_stream(body, db=db, current_user=user))
            assert result["code"] == 4002
            assert "还没有配置可用的服务商" in result["message"]
        bad = asyncio.run(
            ai_api.chat_stream({"mode": "unknown", "content": "hi"}, db=db, current_user=user)
        )
        assert bad["code"] == 4000
        assert db.query(AiRun).count() == 0



def test_legacy_chat_stream_error_includes_conversation_id(env, monkeypatch):
    from app.api.v1 import ai as ai_api
    from app.core import ai_client, database

    async def failing_upstream(*args, **kwargs):
        raise RuntimeError("upstream down")
        yield None  # pragma: no cover

    monkeypatch.setattr(ai_client, "stream", failing_upstream)
    monkeypatch.setattr(database, "SessionLocal", env.Session)

    async def scenario(db, user):
        response = await ai_api.chat_stream(
            {"mode": "chat", "content": "legacy failure"}, db=db, current_user=user
        )
        chunks = []
        async for chunk in response.body_iterator:
            chunks.append(chunk.decode() if isinstance(chunk, bytes) else chunk)
        return "".join(chunks)

    with env.session() as db:
        db.add(
            AiProvider(
                name="Legacy Unit Provider",
                base_url="http://unit.invalid",
                api_key="sk-unit",
                protocol="openai",
                model="unit-model",
                enabled=1,
                is_default=1,
            )
        )
        db.commit()
        wire = asyncio.run(scenario(db, db.get(User, env.user_id)))

    events = [
        json.loads(line[len("data: ") :])
        for line in wire.splitlines()
        if line.startswith("data: ")
    ]
    error = next(e for e in events if e.get("error"))
    done = next(e for e in events if e.get("done"))
    assert "upstream down" in error["error"]
    assert error["conversationId"] == done["conversationId"]
    with env.session() as db:
        assert db.get(AiConversation, error["conversationId"]) is not None
        assert db.query(AiConversation).count() == 2


def test_agent_route_wrapper_error_includes_conversation_id(env, monkeypatch):
    from app.api.v1 import ai as ai_api

    async def broken_events(**kwargs):
        raise RuntimeError("agent wrapper failed")
        yield None  # pragma: no cover

    monkeypatch.setattr(ai_agent, "run_agent_events", broken_events)

    async def scenario(db, user):
        response = await ai_api.chat_stream(
            {"mode": "agent", "content": "agent wrapper failure"}, db=db, current_user=user
        )
        chunks = []
        async for chunk in response.body_iterator:
            chunks.append(chunk.decode() if isinstance(chunk, bytes) else chunk)
        return "".join(chunks)

    with env.session() as db:
        db.add(
            AiProvider(
                name="Agent Wrapper Unit Provider",
                base_url="http://unit.invalid",
                api_key="sk-unit",
                protocol="openai",
                model="unit-model",
                enabled=1,
                is_default=1,
            )
        )
        db.commit()
        wire = asyncio.run(scenario(db, db.get(User, env.user_id)))

    events = [
        json.loads(line[len("data: ") :])
        for line in wire.splitlines()
        if line.startswith("data: ")
    ]
    error = next(e for e in events if e["type"] == "error")
    done = next(e for e in events if e["type"] == "done")
    assert "agent wrapper failed" in error["error"]
    assert error["conversationId"] == done["conversationId"]
    with env.session() as db:
        assert db.get(AiConversation, error["conversationId"]) is not None
        assert db.query(AiConversation).count() == 2
        assert db.query(AiRun).count() == 0


def test_report_history_is_scoped_for_non_admin(env):
    from app.api.v1 import ai as ai_api

    with env.session() as db:
        admin_role = Role(role_name="管理员", role_code="admin", permissions=[], status=1)
        db.add(admin_role)
        db.flush()
        admin = User(
            username="admin", password="x", real_name="Admin", role_id=admin_role.id
        )
        db.add(admin)
        db.flush()
        own = BizAiTask(
            task_id="task-own",
            user_id=env.user_id,
            username="agent-unit",
            mode="report",
            kind="monthly",
            status="done",
            period="2026-12",
            title="自己的报告",
            content="own body",
            create_time=datetime.now(),
        )
        other = BizAiTask(
            task_id="task-other",
            user_id=99999,
            username="someone-else",
            mode="report",
            kind="monthly",
            status="done",
            period="2026-12",
            title="别人的报告",
            content="other body",
            create_time=datetime.now(),
        )
        admin_task = BizAiTask(
            task_id="task-admin",
            user_id=admin.id,
            username="admin",
            mode="report",
            kind="monthly",
            status="done",
            period="2026-12",
            title="管理员的报告",
            content="admin body",
            create_time=datetime.now(),
        )
        db.add_all([own, other, admin_task])
        db.commit()
        user = db.get(User, env.user_id)
        admin_user = db.get(User, admin.id)

        visible = ai_tools._history(db, user, {"limit": 100})
        assert [item["taskId"] for item in visible["items"]] == ["task-own"]
        assert visible["total"] == 1

        admin_view = ai_tools._history(db, admin_user, {"limit": 100})
        assert {item["taskId"] for item in admin_view["items"]} == {
            "task-own",
            "task-other",
            "task-admin",
        }
        assert admin_view["total"] == 3


def test_delete_conversation_refuses_while_agent_run_is_running(env):
    from app.api.v1 import ai as ai_api

    with env.session() as db:
        run = AiRun(
            conversation_id=env.conversation_id,
            user_id=env.user_id,
            mode="agent",
            status="running",
            model="unit-model",
        )
        db.add(run)
        db.flush()
        db.add(
            AiRunEvent(
                run_id=run.id,
                seq=1,
                event_type="run_started",
                dedupe_key="unit:run_started",
                title="unit event",
            )
        )
        db.commit()

    with env.session() as db:
        blocked = ai_api.delete_conversation(
            env.conversation_id, db=db, current_user=db.get(User, env.user_id)
        )
        assert blocked["code"] == 409
        assert "正在生成" in blocked["message"]
    with env.session() as db:
        assert db.get(AiConversation, env.conversation_id) is not None
        run = db.query(AiRun).one()
        assert run.status == "running"
        run.status = "cancelled"
        db.commit()

    with env.session() as db:
        deleted = ai_api.delete_conversation(
            env.conversation_id, db=db, current_user=db.get(User, env.user_id)
        )
        assert deleted["code"] == 0
    with env.session() as db:
        assert db.query(AiRun).count() == 0
        assert db.query(AiRunEvent).count() == 0
        assert db.query(AiMessage).count() == 0


def test_get_conversation_exposes_failed_run_error(env):
    from app.api.v1 import ai as ai_api

    with env.session() as db:
        message = AiMessage(
            conversation_id=env.conversation_id,
            user_id=env.user_id,
            role="assistant",
            content="",
        )
        db.add(message)
        db.flush()
        db.add(
            AiRun(
                conversation_id=env.conversation_id,
                user_id=env.user_id,
                assistant_message_id=message.id,
                mode="agent",
                status="error",
                error="模型调用超时（超过 120 秒）",
                model="unit-model",
            )
        )
        db.commit()
        message_id = message.id

    with env.session() as db:
        payload = ai_api.get_conversation(
            env.conversation_id, db=db, current_user=db.get(User, env.user_id)
        )
    view = next(m for m in payload["data"]["messages"] if m["id"] == message_id)
    assert view["runStatus"] == "error"
    assert view["runError"] == "模型调用超时（超过 120 秒）"
    assert view["steps"] == []


def test_claim_run_requires_owned_conversation(env):
    with pytest.raises(RuntimeError, match="会话不存在或已删除"):
        ai_agent.claim_run(
            user_id=env.user_id, conversation_id=999999, model="unit-model"
        )
    with env.session() as db:
        assert db.query(AiRun).count() == 0



def test_claim_run_reclaims_stale_run(env):
    with env.session() as db:
        stale = AiRun(
            conversation_id=env.conversation_id,
            user_id=env.user_id,
            mode="agent",
            status="running",
            model="old-model",
            create_time=datetime.now()
            - timedelta(seconds=ai_agent.RUN_STALE_SECONDS + 10),
        )
        db.add(stale)
        db.commit()
        stale_id = stale.id

    new_run_id = ai_agent.claim_run(
        user_id=env.user_id, conversation_id=env.conversation_id, model="unit-model"
    )
    assert new_run_id != stale_id
    with env.session() as db:
        old = db.get(AiRun, stale_id)
        assert old.status == "error"
        assert "运行超时" in (old.error or "")
        assert db.get(AiRun, new_run_id).status == "running"
