"""Offline tests for C4 backend: long-term memory, read-only delegation, cronjob tools."""

import asyncio
import copy
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker


@compiles(JSONB, "sqlite")
def _compile_jsonb_for_sqlite(element, compiler, **kw):
    return "JSON"


from app.api.v1 import ai_control, ai_platform, ai_tools
from app.api.v1 import ai_c4 as ai_c4_api
from app.core import perms as app_perms
from app.models.ai import (
    AiApproval,
    AiApprovalLease,
    AiConfig,
    AiConversation,
    AiDelegation,
    AiExpert,
    AiExpertSkill,
    AiExpertSkillConfig,
    AiExpertSkillConfigRevision,
    AiExpertSkillPackage,
    AiMemory,
    AiMessage,
    AiProvider,
    AiRun,
    AiRunEvent,
    AiRunStep,
    AiSchedule,
    AiScheduleRun,
    AiSkill,
    AiSkillPackage,
    AiSkillPackageItem,
    AiUsage,
    AiWriteAction,
)
from app.models.base import Base
from app.models.user import Role, User
from app.services import ai_agent, ai_c4, ai_runtime, ai_scheduler


C4_PERMS = [
    "report.tools.use",
    "ai.chat.view",
    "ai.chat.write",
    "ai.chat.approve",
    "ai.chat.memory",
    "ai.chat.delegate",
    "ai.chat.schedule",
]


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_file = (tmp_path / "c4-unit.sqlite3").as_posix()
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
            AiApproval.__table__,
            AiApprovalLease.__table__,
            AiWriteAction.__table__,
            AiSkill.__table__,
            AiExpert.__table__,
            AiSkillPackage.__table__,
            AiSkillPackageItem.__table__,
            AiExpertSkill.__table__,
            AiExpertSkillPackage.__table__,
            AiExpertSkillConfig.__table__,
            AiExpertSkillConfigRevision.__table__,
            AiSchedule.__table__,
            AiScheduleRun.__table__,
            AiMemory.__table__,
            AiDelegation.__table__,
        ],
    )
    db = Session()
    owner = User(username="c4-owner", password="not-a-real-password", real_name="C4 Owner")
    other = User(username="c4-other", password="not-a-real-password", real_name="C4 Other")
    db.add_all([owner, other])
    db.flush()
    provider = AiProvider(
        name="C4 Provider",
        base_url="http://unit.invalid",
        protocol="openai",
        api_key="sk-c4-secret-123",
        model="provider-model",
        enabled=1,
        is_default=1,
    )
    db.add(provider)
    db.flush()
    conv = AiConversation(user_id=owner.id, title="C4", provider_id=provider.id)
    db.add(conv)
    db.flush()
    run = AiRun(conversation_id=conv.id, user_id=owner.id, status="running", model="run-model")
    db.add(run)
    db.commit()

    ctx = SimpleNamespace(permissions=list(C4_PERMS), superuser=False)
    environment = SimpleNamespace(
        Session=Session,
        engine=engine,
        db=db,
        owner_id=owner.id,
        other_id=other.id,
        run_id=run.id,
        conversation_id=conv.id,
        provider_id=provider.id,
        ctx=ctx,
        audit_calls=[],
    )

    def fake_is_superuser(user, db_=None):
        return bool(ctx.superuser)

    def fake_get_user_permissions(db_arg, user_arg):
        return list(ctx.permissions)

    monkeypatch.setattr(ai_agent, "SessionLocal", Session)
    monkeypatch.setattr(ai_agent, "is_superuser", fake_is_superuser)
    monkeypatch.setattr(ai_agent, "get_user_permissions", fake_get_user_permissions)
    monkeypatch.setattr(ai_control, "is_superuser", fake_is_superuser)
    monkeypatch.setattr(ai_c4, "is_admin_user", lambda db_arg, user_arg: bool(ctx.superuser))
    monkeypatch.setattr(ai_tools, "_audit", lambda *a, **k: environment.audit_calls.append((a, k)))
    monkeypatch.delenv("SC_ALLOW_QUERY", raising=False)
    yield environment
    db.close()
    engine.dispose()


def _user(env, which="owner"):
    return SimpleNamespace(id=env.owner_id if which == "owner" else env.other_id)


def _add_memory(env, *, user_id=None, title="", content="content", tags=None):
    db = env.db
    now = datetime.now()
    row = AiMemory(
        user_id=user_id if user_id is not None else env.owner_id,
        title=title or content[:40],
        content=content,
        tags=list(tags or []),
        source="agent",
        create_time=now,
        update_time=now,
    )
    db.add(row)
    db.commit()
    return row


def _approve(env, name, args, *, user_id=None):
    db = env.db
    approval = AiApproval(
        run_id=env.run_id,
        user_id=user_id if user_id is not None else env.owner_id,
        conversation_id=env.conversation_id,
        tool_name=name,
        args=args,
        summary="c4 test",
        status="approved",
        expires_at=datetime.now() + timedelta(minutes=10),
    )
    db.add(approval)
    db.commit()
    db.refresh(approval)
    return approval.id


def _write(env, name, args):
    approval_id = _approve(env, name, args)
    result = asyncio.run(
        ai_agent._execute_tool_async(env.owner_id, name, json.dumps(args), approval_id=approval_id)
    )
    return approval_id, result


# ---------------------------------------------------------------------------
# Permissions and tool discovery
# ---------------------------------------------------------------------------
def test_c4_permission_codes_and_labels_are_registered():
    assert {"memory", "delegate", "schedule"} <= set(app_perms.ACTION_LABEL)
    assert app_perms.ACTION_LABEL["memory"] == "长期记忆"
    assert app_perms.ACTION_LABEL["delegate"] == "委派子任务"
    assert app_perms.ACTION_LABEL["schedule"] == "定时任务"
    assert {"ai.chat.memory", "ai.chat.delegate", "ai.chat.schedule"} <= set(app_perms.ALL_CODES)


def test_c4_tool_discovery_is_dynamic_and_runtime_keeps_only_authorised(env):
    user = _user(env)
    env.ctx.permissions = ["report.tools.use"]
    base = set(ai_agent.agent_tool_names(None, user))
    assert not (base & set(ai_agent.C4_TOOL_NAMES))

    # ai.chat.write alone must not expose any C4 tool (read or write).
    env.ctx.permissions = ["report.tools.use", "ai.chat.write"]
    names = set(ai_agent.agent_tool_names(None, user))
    assert not (names & set(ai_agent.C4_TOOL_NAMES))
    assert "create_issue" in names and "write_file" in names

    env.ctx.permissions = ["report.tools.use", "ai.chat.memory"]
    names = set(ai_agent.agent_tool_names(None, user))
    assert {"memory_search", "memory_get", "memory_save"} <= names
    assert "ask_agent" not in names and "cronjob_create" not in names
    runtime_names = set(ai_runtime._filter_runtime_tool_names(list(names), None))
    assert {"memory_search", "memory_get", "memory_save"} <= runtime_names
    assert not (runtime_names & {"task", "agent_list", "cronjob_list", "cronjob_create"})

    env.ctx.permissions = ["report.tools.use", "ai.chat.delegate"]
    names = set(ai_agent.agent_tool_names(None, user))
    assert {"agent_list", "ask_agent", "task"} <= names
    assert "memory_save" not in names and "cronjob_list" not in names

    env.ctx.permissions = ["report.tools.use", "ai.chat.schedule"]
    names = set(ai_agent.agent_tool_names(None, user))
    assert {"cronjob_list", "cronjob_get", "cronjob_create", "cronjob_update", "cronjob_delete"} <= names
    assert "ask_agent" not in names and "memory_save" not in names

    # Superuser always gets all C4 tools.
    env.ctx.permissions = ["report.tools.use"]
    env.ctx.superuser = True
    super_names = set(ai_agent.agent_tool_names(None, user))
    assert set(ai_agent.C4_TOOL_NAMES) <= super_names
    for code in ("ai.chat.memory", "ai.chat.delegate", "ai.chat.schedule"):
        assert ai_agent.has_ai_permission(None, user, code)
    env.ctx.superuser = False

    env.ctx.permissions = list(C4_PERMS)
    all_names = ai_agent.agent_tool_names(None, user)
    assert set(ai_agent.C4_TOOL_NAMES) <= set(all_names)
    filtered = ai_runtime._filter_runtime_tool_names(all_names, [])
    assert set(ai_agent.C4_TOOL_NAMES) <= set(filtered)

    for name in ai_agent.C4_TOOL_NAMES:
        assert name in ai_tools.TOOL_MAP and name in ai_tools.DISPATCH
    schemas = ai_agent.build_tool_schemas(list(ai_agent.C4_TOOL_NAMES))
    assert {s["function"]["name"] for s in schemas} == set(ai_agent.C4_TOOL_NAMES)
    assert all(s["function"]["parameters"]["additionalProperties"] is False for s in schemas)

    # No capability: the runtime filter must not preserve C4 names either.
    env.ctx.permissions = ["report.tools.use"]
    names_no = ai_agent.agent_tool_names(None, user)
    assert not (
        set(ai_runtime._filter_runtime_tool_names(names_no, None)) & set(ai_agent.C4_TOOL_NAMES)
    )


# ---------------------------------------------------------------------------
# Long-term memory
# ---------------------------------------------------------------------------
def test_memory_validation_quota_weighting_and_owner_isolation(env, monkeypatch):
    db = env.db
    owner = _user(env)
    other = _user(env, "other")
    assert ai_c4.MEMORY_LIMIT_PER_USER == 200

    env.ctx.permissions = ["report.tools.use"]
    for func, args in (
        (ai_c4.memory_save, {"content": "x"}),
        (ai_c4.memory_get, {"id": 1}),
        (ai_c4.memory_search, {"query": "x"}),
    ):
        with pytest.raises(PermissionError):
            func(db, owner, args)
    env.ctx.permissions = list(C4_PERMS)

    saved = ai_c4.memory_save(
        db, owner, {"content": " Alpha preference: concise answers. ", "tags": [" Work ", "Work", "c4"]}
    )
    snap = saved["after"]
    assert saved["targetType"] == "memory" and saved["targetId"] == snap["id"]
    assert saved["before"] is None
    assert snap["title"] == "Alpha preference: concise answers."
    assert snap["tags"] == ["Work", "c4"]
    assert snap["source"] == "agent" and snap["runId"] == env.run_id
    assert snap["createTime"] and snap["updateTime"]
    db.commit()
    assert ai_c4.memory_get(db, owner, {"id": snap["id"]}) == snap

    # Validation errors never add rows.
    before_count = db.query(AiMemory).filter_by(user_id=env.owner_id).count()
    for bad in (
        {"content": "   "},
        {"content": "x" * 4001},
        {"content": "valid", "title": "t" * 121},
        {"content": "valid", "tags": ["a", "b", "c", "d", "e", "f"]},
        {"content": "valid", "tags": ["t" * 25]},
        {"content": "valid", "tags": "not-a-list"},
    ):
        with pytest.raises(ValueError):
            ai_c4.memory_save(db, owner, bad)
    assert db.query(AiMemory).filter_by(user_id=env.owner_id).count() == before_count

    # Quota is enforced per user (shrunk for the test).
    monkeypatch.setattr(ai_c4, "MEMORY_LIMIT_PER_USER", 1)
    with pytest.raises(ValueError, match="最多"):
        ai_c4.memory_save(db, owner, {"content": "over quota"})
    assert db.query(AiMemory).filter_by(user_id=env.owner_id).count() == 1

    other_mem = _add_memory(env, user_id=env.other_id, title="机密", content="other alpha secret", tags=["alpha"])
    with pytest.raises(PermissionError):
        ai_c4.memory_get(db, owner, {"id": other_mem.id})
    with pytest.raises(PermissionError):
        ai_c4.memory_get(db, other, {"id": snap["id"]})
    env.ctx.superuser = True
    with pytest.raises(PermissionError):
        ai_c4.memory_get(db, owner, {"id": other_mem.id})
    env.ctx.superuser = False

    found = ai_c4.memory_search(db, owner, {"query": "alpha"})
    ids = {item["id"] for item in found["items"]}
    assert snap["id"] in ids and other_mem.id not in ids
    env.ctx.superuser = True
    found_admin = ai_c4.memory_search(db, owner, {"query": "alpha"})
    assert other_mem.id not in {item["id"] for item in found_admin["items"]}
    env.ctx.superuser = False

    # Title match outranks content match.
    title_hit = _add_memory(env, title="needle in title", content="zzz")
    content_hit = _add_memory(env, title="unrelated", content="needle in content")
    ranked = ai_c4.memory_search(db, owner, {"query": "needle"})
    ranked_ids = [item["id"] for item in ranked["items"]]
    assert ranked_ids[0] == title_hit.id
    assert ranked_ids.index(title_hit.id) < ranked_ids.index(content_hit.id)
    assert ranked["total"] >= 2
    limited = ai_c4.memory_search(db, owner, {"query": "needle", "limit": 1})
    assert len(limited["items"]) == 1 and limited["items"][0]["id"] == title_hit.id
    empty = ai_c4.memory_search(db, owner, {"query": "no-such-token-xyz"})
    assert empty["items"] == [] and empty["total"] == 0


def test_memory_api_lists_and_deletes_own_only_even_without_capability(env):
    db = env.db
    mine = _add_memory(env, title="mine", content="owner memory alpha", tags=["t"])
    theirs = _add_memory(env, user_id=env.other_id, title="theirs", content="other memory secret")
    env.ctx.permissions = []  # capability revoked: manual management must still work

    app = FastAPI()
    app.include_router(ai_c4_api.router, prefix="/api/v1/ai")
    holder = {"user": _user(env)}
    app.dependency_overrides[ai_c4_api.get_db] = lambda: env.Session()
    app.dependency_overrides[ai_c4_api.get_current_user] = lambda: holder["user"]
    client = TestClient(app)

    response = client.get("/api/v1/ai/memories")
    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 0
    data = body["data"]
    assert data["total"] == 1
    assert [item["id"] for item in data["items"]] == [mine.id]
    item = data["items"][0]
    assert {"id", "title", "content", "tags", "source", "runId", "createTime", "updateTime"} <= set(item)
    assert "secret" not in json.dumps(data, ensure_ascii=False)

    filtered = client.get("/api/v1/ai/memories", params={"query": "nomatch"})
    assert filtered.json()["data"] == {"items": [], "total": 0}
    filtered = client.get("/api/v1/ai/memories", params={"query": "alpha", "limit": 1, "offset": 0})
    assert [i["id"] for i in filtered.json()["data"]["items"]] == [mine.id]

    admin = SimpleNamespace(id=env.other_id)
    holder["user"] = admin  # an admin's own view still only contains that user's rows
    other_view = client.get("/api/v1/ai/memories").json()["data"]
    assert [item["id"] for item in other_view["items"]] == [theirs.id]
    holder["user"] = _user(env)

    forbidden = client.delete("/api/v1/ai/memories/%d" % theirs.id)
    assert forbidden.status_code == 200 and forbidden.json()["code"] == 4004
    assert db.get(AiMemory, theirs.id) is not None
    missing = client.delete("/api/v1/ai/memories/999999")
    assert missing.json()["code"] == 4004

    mine_id = mine.id
    deleted = client.delete("/api/v1/ai/memories/%d" % mine_id)
    assert deleted.status_code == 200 and deleted.json()["code"] == 0
    db.expire_all()
    assert db.get(AiMemory, mine_id) is None
    assert db.get(AiMemory, theirs.id) is not None


def test_memory_save_requires_memory_and_write_approval_then_rollback_deletes(env):
    db = env.db
    owner = _user(env)
    other = _user(env, "other")
    # write-only user cannot call memory_save.
    env.ctx.permissions = ["report.tools.use", "ai.chat.write", "ai.chat.approve"]
    assert "memory_save" not in ai_agent.agent_tool_names(None, owner)
    with pytest.raises(PermissionError):
        ai_c4.memory_save(db, owner, {"content": "x"})
    env.ctx.permissions = list(C4_PERMS)

    args = {"title": "From approval", "content": "approved memory", "tags": ["approval"]}
    approval_id, result = _write(env, "memory_save", args)
    assert result["ok"] is True, result
    db.expire_all()
    assert db.get(AiApproval, approval_id).status == "executed"
    action = db.query(AiWriteAction).filter_by(approval_id=approval_id).one()
    assert action.target_type == "memory" and action.target_id
    assert action.before_json is None and action.after_json["title"] == "From approval"
    memory = db.get(AiMemory, action.target_id)
    assert memory is not None and memory.content == "approved memory" and memory.user_id == env.owner_id

    # Another user cannot roll someone else's approval back.
    r = ai_control.rollback_approval(approval_id, db=db, current_user=other)
    assert r["code"] == 4004
    db.expire_all()
    assert db.get(AiApproval, approval_id).status == "executed"

    r = ai_control.rollback_approval(approval_id, db=db, current_user=owner)
    assert r["code"] == 0, r
    db.expire_all()
    assert db.get(AiMemory, action.target_id) is None
    action = db.query(AiWriteAction).filter_by(approval_id=approval_id).one()
    assert action.undone is True
    assert db.get(AiApproval, approval_id).status == "rolled_back"
    assert ai_control.rollback_approval(approval_id, db=db, current_user=owner)["code"] == 4000

    # A user-modified memory is a conflict: keep the record and report 409.
    approval2, result2 = _write(env, "memory_save", {"title": "Conflict", "content": "will change"})
    assert result2["ok"] is True, result2
    action2 = db.query(AiWriteAction).filter_by(approval_id=approval2).one()
    row = db.get(AiMemory, action2.target_id)
    row.content = "changed by user"
    db.commit()
    conflict = ai_control.rollback_approval(approval2, db=db, current_user=owner)
    assert conflict["code"] == 409
    db.expire_all()
    assert db.get(AiApproval, approval2).status == "executed"
    assert db.get(AiMemory, action2.target_id) is not None


# ---------------------------------------------------------------------------
# Read-only delegation
# ---------------------------------------------------------------------------
def test_agent_list_and_delegation_audit_without_tools(env, monkeypatch):
    db = env.db
    db.add_all(
        [
            AiExpert(
                code="expert-b", name="专家B", tagline="B tag", description="B desc",
                instructions="SECRET-B-INSTRUCTIONS", enabled=True, builtin=True, sort_order=2,
            ),
            AiExpert(
                code="expert-a", name="专家A", tagline="A tag", description="A desc",
                instructions="SECRET-A-INSTRUCTIONS", enabled=True, builtin=True, sort_order=1,
            ),
            AiExpert(
                code="expert-off", name="停用", tagline="off", description="off desc",
                instructions="OFF-SECRET", enabled=False, builtin=True, sort_order=0,
            ),
        ]
    )
    db.commit()
    user = _user(env)
    env.ctx.permissions = ["report.tools.use"]
    for func, args in (
        (ai_c4.agent_list, {}),
        (ai_c4.ask_agent, {"agent": "expert-a", "question": "hi"}),
        (ai_c4.task, {"description": "hi"}),
    ):
        with pytest.raises(PermissionError):
            func(db, user, args)
    env.ctx.permissions = list(C4_PERMS)

    listed = ai_c4.agent_list(db, user, {})
    assert [item["code"] for item in listed["items"]] == ["expert-a", "expert-b"]
    assert listed["total"] == 2
    assert all(set(item) == {"code", "name", "tagline", "description"} for item in listed["items"])
    assert "SECRET" not in json.dumps(listed, ensure_ascii=False)

    calls = []

    async def fake_call(provider, model, messages, params, timeout=None):
        calls.append(
            {
                "provider": provider,
                "model": model,
                "messages": copy.deepcopy(messages),
                "params": copy.deepcopy(params),
                "timeout": timeout,
            }
        )
        return ("  delegated answer  ", {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20})

    monkeypatch.setattr(ai_c4.ai_client, "call", fake_call)

    result = ai_c4.task(db, user, {"description": "summarize this", "context": "some context"})
    assert result["kind"] == "task" and result["answer"] == "delegated answer"
    assert result["delegationId"] and result["model"] == "run-model"
    assert len(calls) == 1
    first = calls[0]
    assert first["model"] == "run-model"
    assert first["provider"].id == env.provider_id
    assert first["provider"].api_key == "sk-c4-secret-123"
    assert first["params"] == {"temperature": 0.3, "max_tokens": 1500}
    assert "tools" not in first["params"] and "tool_choice" not in first["params"]
    assert first["timeout"] == ai_c4.DELEGATION_TIMEOUT_SECONDS and first["timeout"] <= 90
    messages = first["messages"]
    assert [m["role"] for m in messages] == ["system", "user"]
    assert "没有任何工具" in messages[0]["content"] and "不得声称" in messages[0]["content"]
    assert messages[1]["content"] == "summarize this\n\n【补充上下文】\nsome context"

    row = db.get(AiDelegation, result["delegationId"])
    assert row.user_id == env.owner_id and row.run_id == env.run_id
    assert row.kind == "task" and row.target_expert_code is None
    assert row.status == "success" and row.response == "delegated answer" and row.error is None
    assert row.model == "run-model" and row.provider_id == env.provider_id
    assert row.usage == {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20}
    assert "summarize this" in row.prompt and "some context" in row.prompt
    usage = db.query(AiUsage).filter_by(scene="delegate").all()
    assert len(usage) == 1
    assert usage[0].status == "success" and usage[0].total_tokens == 20 and usage[0].user_id == env.owner_id

    result2 = ai_c4.ask_agent(db, user, {"agent": "expert-a", "question": "What?", "context": "Ctx"})
    assert result2["kind"] == "expert" and result2["expert"] == "expert-a" and result2["expertName"] == "专家A"
    assert len(calls) == 2
    system_prompt = calls[1]["messages"][0]["content"]
    assert "SECRET-A-INSTRUCTIONS" in system_prompt and ai_c4.DELEGATION_GUARD in system_prompt
    assert calls[1]["messages"][1]["content"] == "What?\n\n【补充上下文】\nCtx"
    row2 = db.get(AiDelegation, result2["delegationId"])
    assert row2.kind == "expert" and row2.target_expert_code == "expert-a" and row2.status == "success"

    # Disabled and unknown experts never reach the model and leave an error audit row.
    with pytest.raises(PermissionError):
        ai_c4.ask_agent(db, user, {"agent": "expert-off", "question": "hi"})
    with pytest.raises(ValueError):
        ai_c4.ask_agent(db, user, {"agent": "missing-expert", "question": "hi"})
    assert len(calls) == 2
    db.expire_all()
    error_rows = db.query(AiDelegation).filter(AiDelegation.status == "error").all()
    assert {r.target_expert_code for r in error_rows} == {"expert-off", "missing-expert"}
    assert all(r.response == "" for r in error_rows)

    # Length limits reject before any model call.
    with pytest.raises(ValueError):
        ai_c4.task(db, user, {"description": "x" * 4001})
    with pytest.raises(ValueError):
        ai_c4.ask_agent(db, user, {"agent": "expert-a", "question": "hi", "context": "x" * 4001})
    assert len(calls) == 2

    # Answers are capped at 8000 characters.
    async def long_call(provider, model, messages, params, timeout=None):
        return ("a" * 9000, {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3})

    monkeypatch.setattr(ai_c4.ai_client, "call", long_call)
    truncated = ai_c4.task(db, user, {"description": "long answer"})
    assert len(truncated["answer"]) == 8000

    # A disabled conversation provider is refused before the model is called (as in the runtime gateway).
    provider_row = db.get(AiProvider, env.provider_id)
    provider_row.enabled = 0
    db.commit()
    with pytest.raises(ValueError, match="已停用"):
        ai_c4.task(db, user, {"description": "must not reach a disabled provider"})
    assert len(calls) == 2
    provider_row.enabled = 1
    original_base_url = provider_row.base_url
    provider_row.base_url = ""
    db.commit()
    with pytest.raises(ValueError, match="配置不完整"):
        ai_c4.task(db, user, {"description": "incomplete provider must not reach a fallback vendor"})
    assert len(calls) == 2
    provider_row.base_url = original_base_url
    db.commit()


def test_delegation_failure_is_safe_audited_and_recorded_as_step_error(env, monkeypatch):
    db = env.db
    user = _user(env)

    async def failing_call(provider, model, messages, params, timeout=None):
        raise RuntimeError("upstream error key sk-c4-secret-123")

    monkeypatch.setattr(ai_c4.ai_client, "call", failing_call)
    with pytest.raises(RuntimeError) as excinfo:
        ai_c4.task(db, user, {"description": "will fail"})
    message = str(excinfo.value)
    assert "委派调用失败" in message and "sk-c4-secret-123" not in message
    db.expire_all()
    row = db.query(AiDelegation).one()
    assert row.status == "error" and row.response == ""
    assert "***" in row.error and "sk-c4-secret-123" not in row.error
    assert row.user_id == env.owner_id and row.kind == "task"
    usage = db.query(AiUsage).filter_by(scene="delegate").one()
    assert usage.status == "error"
    assert not (usage.error_msg and "sk-c4-secret-123" in usage.error_msg)

    # Through the shared tool path the failure is returned (not raised) with a safe error.
    result = asyncio.run(
        ai_agent._execute_tool_async(env.owner_id, "task", json.dumps({"description": "again"}))
    )
    assert result["ok"] is False
    assert result.get("error") and "sk-c4-secret-123" not in result["error"]
    db.expire_all()
    assert db.query(AiDelegation).filter(AiDelegation.status == "error").count() == 2


# ---------------------------------------------------------------------------
# Cronjob tools
# ---------------------------------------------------------------------------
def test_cronjob_create_validation_default_paused_enabled_and_skill(env):
    db = env.db
    owner = _user(env)
    skill = AiSkill(code="c4-own-skill", title="Own Skill", enabled=True, builtin=False, owner_id=env.owner_id)
    other_skill = AiSkill(
        code="c4-other-skill", title="Other Skill", enabled=True, builtin=False, owner_id=env.other_id
    )
    disabled_skill = AiSkill(
        code="c4-disabled-skill", title="Disabled Skill", enabled=False, builtin=False, owner_id=env.owner_id
    )
    db.add_all([skill, other_skill, disabled_skill])
    db.commit()

    # default paused: disabled and next_run_at is None (never computed).
    paused = ai_c4.cronjob_create(
        db, owner, {"name": "paused weekly", "prompt": "p", "scheduleType": "weekly", "time": "07:05", "weekday": 2}
    )
    snap = paused["after"]
    assert paused["targetType"] == "ai_schedule" and paused["targetId"] == snap["id"]
    assert snap["enabled"] is False and snap["notify"] is True
    assert snap["config"] == {"time": "07:05", "weekday": 2}
    assert snap["nextRunAt"] == "" and snap["skillId"] is None
    row = db.get(AiSchedule, snap["id"])
    assert row.next_run_at is None and row.enabled is False
    db.commit()

    # enabled + next_run_at computed from interval.
    created_at = datetime.now()
    enabled = ai_c4.cronjob_create(
        db, owner, {"name": "every30", "prompt": "p", "scheduleType": "interval", "intervalMinutes": 30,
                    "enabled": True, "notify": False, "skillId": skill.id}
    )
    esnap = enabled["after"]
    assert esnap["enabled"] is True and esnap["notify"] is False and esnap["skillId"] == skill.id
    assert esnap["nextRunAt"] != ""
    erow = db.get(AiSchedule, esnap["id"])
    db.refresh(erow)
    assert erow.next_run_at is not None
    assert timedelta(minutes=29) <= erow.next_run_at - created_at <= timedelta(minutes=31)
    db.commit()

    invalid_cases = [
        {"name": " ", "prompt": "p", "scheduleType": "daily", "time": "08:00"},
        {"name": "x", "prompt": " ", "scheduleType": "daily", "time": "08:00"},
        {"name": "x", "prompt": "p", "scheduleType": "monthly"},
        {"name": "x", "prompt": "p", "scheduleType": "interval", "intervalMinutes": 4},
        {"name": "x", "prompt": "p", "scheduleType": "interval", "intervalMinutes": 1441},
        {"name": "x", "prompt": "p", "scheduleType": "interval"},
        {"name": "x", "prompt": "p", "scheduleType": "daily", "time": "24:00"},
        {"name": "x", "prompt": "p", "scheduleType": "daily", "time": "noon"},
        {"name": "x", "prompt": "p", "scheduleType": "weekly", "time": "08:00"},
        {"name": "x", "prompt": "p", "scheduleType": "weekly", "time": "08:00", "weekday": 7},
        {"name": "x" * 201, "prompt": "p", "scheduleType": "daily", "time": "08:00"},
        {"name": "x", "prompt": "p" * 50001, "scheduleType": "daily", "time": "08:00"},
        {"name": "x", "prompt": "p", "scheduleType": "daily", "time": "08:00", "skillId": other_skill.id},
        {"name": "x", "prompt": "p", "scheduleType": "daily", "time": "08:00", "skillId": disabled_skill.id},
    ]
    for bad in invalid_cases:
        with pytest.raises(ValueError):
            ai_c4.cronjob_create(db, owner, bad)
    assert db.query(AiSchedule).count() == 2


def test_cronjob_ownership_list_and_get(env):
    db = env.db
    owner = _user(env)
    other_schedule = AiSchedule(
        user_id=env.other_id,
        name="other schedule",
        prompt="secret other prompt",
        schedule_type="interval",
        config={"intervalMinutes": 15},
        enabled=False,
        notify=True,
    )
    db.add(other_schedule)
    db.commit()

    created = ai_c4.cronjob_create(
        db, owner, {"name": "mine", "prompt": "p", "scheduleType": "daily", "time": "06:00"}
    )
    mine_id = created["targetId"]
    db.commit()

    listed = ai_c4.cronjob_list(db, owner, {})
    assert listed["total"] == 1 and [s["id"] for s in listed["items"]] == [mine_id]
    got = ai_c4.cronjob_get(db, owner, {"id": mine_id})
    assert got["recentRuns"] == []
    for key in (
        "id", "name", "prompt", "scheduleType", "config", "enabled", "notify",
        "nextRunAt", "skillId", "intervalMinutes", "time", "weekday",
    ):
        assert key in got

    with pytest.raises(PermissionError):
        ai_c4.cronjob_get(db, owner, {"id": other_schedule.id})
    with pytest.raises(PermissionError):
        ai_c4.cronjob_update(db, owner, {"id": other_schedule.id, "name": "hacked"})
    with pytest.raises(PermissionError):
        ai_c4.cronjob_delete(db, owner, {"id": other_schedule.id})

    # Even a superuser cannot read/modify another user's cronjobs via C4 tools.
    env.ctx.superuser = True
    with pytest.raises(PermissionError):
        ai_c4.cronjob_get(db, owner, {"id": other_schedule.id})
    with pytest.raises(PermissionError):
        ai_c4.cronjob_update(db, owner, {"id": other_schedule.id, "name": "hacked"})
    with pytest.raises(PermissionError):
        ai_c4.cronjob_delete(db, owner, {"id": other_schedule.id})
    env.ctx.superuser = False
    db.expire_all()
    assert db.get(AiSchedule, other_schedule.id).name == "other schedule"

    env.ctx.permissions = ["report.tools.use"]
    with pytest.raises(PermissionError):
        ai_c4.cronjob_list(db, owner, {})
    with pytest.raises(PermissionError):
        ai_c4.cronjob_get(db, owner, {"id": mine_id})


def test_cronjob_approval_create_update_rollback_and_conflict(env):
    db = env.db
    owner = _user(env)
    create_args = {"name": "orig", "prompt": "do daily", "scheduleType": "daily", "time": "09:00", "enabled": True}
    approval_id, result = _write(env, "cronjob_create", create_args)
    assert result["ok"] is True, result
    db.expire_all()
    action = db.query(AiWriteAction).filter_by(approval_id=approval_id).one()
    assert action.target_type == "ai_schedule" and action.target_id
    assert action.before_json is None and action.after_json["name"] == "orig"
    schedule_id = action.target_id
    row = db.get(AiSchedule, schedule_id)
    assert row.name == "orig" and row.enabled is True and row.next_run_at is not None
    assert db.get(AiApproval, approval_id).status == "executed"

    update_args = {"id": schedule_id, "name": "renamed", "enabled": False}
    approval2, result2 = _write(env, "cronjob_update", update_args)
    assert result2["ok"] is True, result2
    db.expire_all()
    row = db.get(AiSchedule, schedule_id)
    assert row.name == "renamed" and row.enabled is False and row.next_run_at is None
    action2 = db.query(AiWriteAction).filter_by(approval_id=approval2).one()
    assert action2.before_json["name"] == "orig" and action2.after_json["name"] == "renamed"
    assert action2.before_json["enabled"] is True and action2.after_json["enabled"] is False

    rolled = ai_control.rollback_approval(approval2, db=db, current_user=owner)
    assert rolled["code"] == 0, rolled
    db.expire_all()
    row = db.get(AiSchedule, schedule_id)
    assert row is not None and row.name == "orig" and row.enabled is True and row.next_run_at is not None
    assert db.get(AiApproval, approval2).status == "rolled_back"

    # After restoring the before snapshot, the create action can be rolled back too.
    rolled = ai_control.rollback_approval(approval_id, db=db, current_user=owner)
    assert rolled["code"] == 0, rolled
    db.expire_all()
    assert db.get(AiSchedule, schedule_id) is None
    assert db.get(AiApproval, approval_id).status == "rolled_back"

    # Conflict: a user modified the created schedule after execution -> 409, no data loss.
    approval3, result3 = _write(
        env, "cronjob_create", {"name": "conflict", "prompt": "p", "scheduleType": "interval", "intervalMinutes": 10}
    )
    assert result3["ok"] is True, result3
    action3 = db.query(AiWriteAction).filter_by(approval_id=approval3).one()
    row = db.get(AiSchedule, action3.target_id)
    row.name = "user changed"
    db.commit()
    conflict = ai_control.rollback_approval(approval3, db=db, current_user=owner)
    assert conflict["code"] == 409
    db.expire_all()
    assert db.get(AiSchedule, action3.target_id) is not None
    assert db.get(AiApproval, approval3).status == "executed"
    assert db.query(AiWriteAction).filter_by(approval_id=approval3).one().undone is False


def test_cronjob_delete_rollback_restores_schedule_and_runs(env):
    db = env.db
    owner = _user(env)
    created = ai_c4.cronjob_create(
        db, owner, {"name": "weekly report", "prompt": "write report", "scheduleType": "weekly",
                    "time": "10:15", "weekday": 4, "enabled": True, "notify": False}
    )
    schedule_id = created["targetId"]
    db.flush()
    db.add_all(
        [
            AiScheduleRun(schedule_id=schedule_id, user_id=env.owner_id, conversation_id=123, run_id=456,
                          status="success", summary="done", error="", create_time=datetime(2026, 1, 2, 3, 4, 5)),
            AiScheduleRun(schedule_id=schedule_id, user_id=env.owner_id, status="error", summary="",
                          error="boom", create_time=datetime(2026, 1, 3, 3, 4, 5)),
        ]
    )
    db.commit()

    approval_id, result = _write(env, "cronjob_delete", {"id": schedule_id})
    assert result["ok"] is True, result
    db.expire_all()
    assert db.get(AiSchedule, schedule_id) is None
    assert db.query(AiScheduleRun).filter_by(schedule_id=schedule_id).count() == 0
    action = db.query(AiWriteAction).filter_by(approval_id=approval_id).one()
    assert action.target_type == "ai_schedule" and action.target_id == schedule_id
    before = action.before_json
    assert len(before["runs"]) == 2 and before["name"] == "weekly report"

    rolled = ai_control.rollback_approval(approval_id, db=db, current_user=owner)
    assert rolled["code"] == 0, rolled
    db.expire_all()
    restored = db.get(AiSchedule, action.target_id)
    assert restored is not None
    assert restored.name == "weekly report" and restored.enabled is True
    assert restored.schedule_type == "weekly" and restored.notify is False
    assert restored.config == {"time": "10:15", "weekday": 4}
    assert restored.next_run_at is not None
    assert restored.next_run_at.strftime("%Y-%m-%d %H:%M:%S") == before["nextRunAt"]
    runs = db.query(AiScheduleRun).filter_by(schedule_id=restored.id).all()
    assert len(runs) == 2
    assert {(r.status, r.summary, r.error) for r in runs} == {("success", "done", ""), ("error", "", "boom")}
    assert any(r.conversation_id == 123 and r.run_id == 456 for r in runs)
    assert db.get(AiApproval, approval_id).status == "rolled_back"


def test_no_approval_paths_still_exclude_c4_writes(env):
    db = env.db
    owner = _user(env)
    for name in ai_agent.C4_WRITE_TOOL_NAMES:
        assert name in ai_tools.WRITE_TOOL_NAMES
    names = ai_agent.agent_tool_names(None, owner)
    assert set(ai_agent.C4_WRITE_TOOL_NAMES) <= set(names)

    # The eval path filters the same WRITE_TOOL_NAMES set.
    eval_allowed = [n for n in names if n not in ai_tools.WRITE_TOOL_NAMES]
    assert not (set(eval_allowed) & set(ai_agent.C4_WRITE_TOOL_NAMES))

    # Team allowedTools validation rejects C4 write names but accepts permitted reads.
    with pytest.raises(ValueError) as excinfo:
        ai_platform._validate_team_tools(db, owner, ["memory_save", "memory_search"])
    assert "memory_save" in str(excinfo.value)
    assert ai_platform._validate_team_tools(db, owner, ["memory_search"]) == ["memory_search"]

    # The scheduler strips ALL write names but keeps permitted C4 read tools.
    created = ai_c4.cronjob_create(
        db, owner, {"name": "sched filter", "prompt": "run", "scheduleType": "daily", "time": "06:00",
                    "enabled": False}
    )
    db.commit()
    prepared = ai_scheduler._prepare_schedule(env.Session, created["targetId"])
    assert prepared is not None
    allowed = prepared["allowed_tool_names"]
    assert {"memory_search", "ask_agent", "cronjob_list"} <= set(allowed)
    assert not (set(allowed) & set(ai_tools.WRITE_TOOL_NAMES))
    assert not (set(allowed) & set(ai_agent.C4_WRITE_TOOL_NAMES))
