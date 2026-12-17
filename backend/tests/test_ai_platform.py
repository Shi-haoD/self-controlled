"""Offline API/service tests for AI assistant P1/P2 backend."""

import asyncio
import copy
import json
import threading
import time
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker


@compiles(JSONB, "sqlite")
def _compile_jsonb_for_sqlite(element, compiler, **kw):
    return "JSON"


from app.api.v1 import ai as ai_api
from app.api.v1 import ai_control, ai_platform, ai_tools
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.ai import (
    AiApproval, AiApprovalLease, AiConfig, AiConversation, AiEvalAttempt, AiEvalCase,
    AiKnowledgeDoc, AiMessage, AiProvider, AiRun, AiRunLease, AiRunStep, AiSchedule,
    AiScheduleRun, AiSkill, AiSkillVersion, AiTeam, AiUsage, AiWriteAction,
)
from app.models.base import Base
from app.models.biz import BizAiTask, BizIssue, SysDict, SysDictItem
from app.models.host import ManagedHost
from app.models.notification import SysMessage
from app.models.system import SystemMonitorSample, SystemMonitorSetting
from app.models.user import Role, User
from app.services import ai_agent, ai_scheduler


ALL_TABLES = [
    User.__table__, Role.__table__, AiConfig.__table__, AiProvider.__table__,
    AiConversation.__table__, AiMessage.__table__, AiUsage.__table__,
    AiRun.__table__, AiRunStep.__table__, AiApproval.__table__,
    AiApprovalLease.__table__, AiRunLease.__table__, AiWriteAction.__table__, AiEvalAttempt.__table__, AiEvalCase.__table__,
    AiKnowledgeDoc.__table__, AiSchedule.__table__, AiScheduleRun.__table__,
    AiSkill.__table__, AiSkillVersion.__table__, AiTeam.__table__,
    BizAiTask.__table__, BizIssue.__table__, SysDict.__table__,
    SysDictItem.__table__, ManagedHost.__table__,
    SystemMonitorSample.__table__, SystemMonitorSetting.__table__,
    SysMessage.__table__,
]

BASE_TOOLS = [
    "project_overview", "list_tables", "describe_table", "list_datasets",
    "preview_dataset", "report_history", "api_routes", "list_issues",
    "search_knowledge", "get_knowledge_doc",
]
HOST_TOOLS = ["list_hosts", "host_monitor_status"]
WRITE_TOOLS = ["create_issue", "update_issue_status"]


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_file = (tmp_path / "ai-platform.sqlite3").as_posix()
    engine = create_engine(
        "sqlite:///" + db_file,
        connect_args={"check_same_thread": False},
        future=True,
    )
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(engine, tables=ALL_TABLES)

    with Session() as db:
        role_admin = Role(role_name="超级管理员", role_code="admin", permissions=[])
        role_full = Role(role_name="完整权限", role_code="full", permissions=[
            "ai.chat.view", "ai.chat.write", "ai.chat.approve", "report.tools.use",
        ])
        role_writer = Role(role_name="仅写审批", role_code="writer", permissions=[
            "ai.chat.view", "ai.chat.write", "ai.chat.approve",
        ])
        role_viewer = Role(role_name="只读用户", role_code="viewer", permissions=["ai.chat.view"])
        role_other = Role(role_name="其他报告用户", role_code="other_report", permissions=["ai.chat.view", "report.tools.use"])
        db.add_all([role_admin, role_full, role_writer, role_viewer, role_other])
        db.flush()
        users = {
            "admin": User(username="admin", password="x", real_name="管理员", role_id=role_admin.id),
            "full": User(username="full", password="x", real_name="完整用户", role_id=role_full.id),
            "writer": User(username="writer", password="x", real_name="无报告权限", role_id=role_writer.id),
            "viewer": User(username="viewer", password="x", real_name="只读用户", role_id=role_viewer.id),
            "other": User(username="other", password="x", real_name="其他用户", role_id=role_other.id),
        }
        db.add_all(list(users.values()))
        db.flush()
        cfg = AiConfig(id=1, system_prompt="你是测试助手。", model="test-model")
        provider = AiProvider(
            name="stub-provider", base_url="http://unit.invalid", protocol="openai",
            api_key="sk-unit-secret-123", model="test-model", enabled=1, is_default=1,
        )
        db.add_all([cfg, provider])
        db.commit()
        ids = SimpleNamespace(**{k: v.id for k, v in users.items()})
        ids.viewer_role = role_viewer.id
        ids.other_role = role_other.id
        ids.full_role = role_full.id
        ids.provider = provider.id
        ids.cfg = cfg.id

    state = {"user_id": ids.full}

    def override_get_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    def override_get_current_user():
        db = Session()
        try:
            return db.get(User, state["user_id"])
        finally:
            db.close()

    app = FastAPI()
    app.include_router(ai_api.router, prefix="/api/v1/ai")
    app.include_router(ai_platform.router, prefix="/api/v1/ai")
    app.include_router(ai_control.router, prefix="/api/v1/ai")
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_get_current_user
    client = TestClient(app)

    audit_calls = []
    monkeypatch.setattr(ai_agent, "SessionLocal", Session)
    monkeypatch.setattr(ai_platform, "SessionLocal", Session)
    monkeypatch.setattr(ai_tools, "_audit", lambda *a, **k: audit_calls.append((a, k)))
    monkeypatch.delenv("SC_ALLOW_QUERY", raising=False)

    env = SimpleNamespace(
        Session=Session, engine=engine, ids=ids, state=state, client=client,
        audit_calls=audit_calls, app=app,
    )
    env.use = lambda name: state.__setitem__("user_id", getattr(ids, name))

    def get(path, **kw):
        return client.get("/api/v1/ai" + path, **kw)

    def post(path, **kw):
        return client.post("/api/v1/ai" + path, **kw)

    def put(path, **kw):
        return client.put("/api/v1/ai" + path, **kw)

    def delete(path, **kw):
        return client.delete("/api/v1/ai" + path, **kw)

    env.get = get
    env.post = post
    env.put = put
    env.delete = delete
    try:
        yield env
    finally:
        client.close()
        engine.dispose()


def ok(resp):
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body.get("code") == 0, body
    return body.get("data")


def bad(resp, *codes):
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body.get("code") in tuple(codes), body
    return body


class ScriptedStream:
    """Offline stub for ai_client.stream_chat."""

    def __init__(self, turns):
        self.turns = list(turns)
        self.calls = []

    async def __call__(self, provider, model, messages, params, *, timeout=None, tools=None, tool_choice=None):
        index = len(self.calls)
        self.calls.append({
            "provider": provider, "model": model,
            "messages": copy.deepcopy(messages), "params": copy.deepcopy(params),
            "timeout": timeout, "tools": copy.deepcopy(tools),
            "tool_choice": tool_choice,
        })
        if index >= len(self.turns):
            raise AssertionError("unexpected extra model round")
        turn = self.turns[index]
        text = turn.get("text") or ""
        if text:
            yield {"type": "text_delta", "text": text}
        calls = copy.deepcopy(turn.get("calls") or [])
        yield {
            "type": "finish", "text": text, "tool_calls": calls,
            "usage": copy.deepcopy(turn.get("usage") or {}),
            "finish_reason": "tool_calls" if calls else "stop",
            "stop_reason": "tool_use" if calls else "end_turn",
        }


def tool_call(call_id, name, args):
    return {"id": call_id, "name": name, "arguments": json.dumps(args, ensure_ascii=False)}


async def collect(agen):
    return [event async for event in agen]


def install_stream(env, monkeypatch, turns):
    stream = ScriptedStream(turns)
    monkeypatch.setattr(ai_agent.ai_client, "stream_chat", stream)
    return stream


def test_agent_tools_and_skill_crud(env):
    env.use("full")
    tools = ok(env.get("/agent/tools"))
    by_name = {t["name"]: t for t in tools}
    assert set(BASE_TOOLS + WRITE_TOOLS).issubset(by_name)
    assert "host_monitor_status" not in by_name
    assert "query_readonly" not in by_name
    assert by_name["list_issues"]["write"] is False
    assert by_name["create_issue"]["write"] is True
    assert by_name["list_issues"]["title"] and by_name["list_issues"]["description"]
    assert "list_hosts" not in by_name

    env.use("admin")
    admin_by_name = {t["name"]: t for t in ok(env.get("/agent/tools"))}
    assert "host_monitor_status" in admin_by_name
    assert admin_by_name["host_monitor_status"]["requiresSuperuser"] is True
    assert "query_readonly" not in admin_by_name

    env.use("full")
    created = ok(env.post("/skills", json={
        "title": "我的只读技能", "description": "版本测试", "instructions": "先查问题",
        "allowedTools": ["list_issues", "search_knowledge"],
    }))
    sid = created["id"]
    assert created["version"] == 1 and created["owned_by" if False else "enabled"] is True
    assert created["builtin"] is False and created["shared"] is False
    assert created["ownerId"] == env.ids.full and created["editable"] is True
    assert created["allowedTools"] == ["list_issues", "search_knowledge"]

    listed = ok(env.get("/skills"))
    assert listed["total"] == len(listed["items"])
    builtin_codes = {s["code"] for s in listed["items"] if s["builtin"]}
    assert {"builtin_ops_overview", "builtin_host_health", "builtin_knowledge_research"}.issubset(builtin_codes)
    assert any(s["id"] == sid for s in listed["items"])
    again = ok(env.get("/skills"))
    assert again["total"] == listed["total"]

    updated = ok(env.put("/skills/%d" % sid, json={
        "title": "我的只读技能 v2", "allowedTools": ["list_issues"],
    }))
    assert updated["version"] == 2 and updated["title"] == "我的只读技能 v2"
    versions = ok(env.get("/skills/%d/versions" % sid))
    assert [v["version"] for v in versions["items"]] == [2, 1]
    assert versions["total"] == 2

    forbidden = env.post("/skills", json={
        "title": "越权技能", "instructions": "x", "allowedTools": ["host_monitor_status"],
    })
    bad(forbidden, 4000)
    env.use("viewer")
    denied = env.post("/skills", json={
        "title": "无权限技能", "instructions": "x", "allowedTools": ["list_issues"],
    })
    bad(denied, 4000)
    assert all(s["id"] != sid for s in ok(env.get("/skills"))["items"])
    env.use("other")
    bad(env.put("/skills/%d" % sid, json={"title": "越权修改"}), 4003)
    bad(env.get("/skills/%d/versions" % sid), 4004)

    env.use("admin")
    shared = ok(env.post("/skills", json={
        "title": "管理员共享技能", "instructions": "只读巡检",
        "allowedTools": ["list_hosts"], "shared": True,
    }))
    assert shared["builtin"] is True and shared["shared"] is True and shared["ownerId"] is None

    builtin_id = shared["id"]
    bad(env.delete("/skills/%d" % builtin_id), 4000)

    env.use("full")
    hidden = ok(env.post("/skills", json={
        "title": "停用技能", "instructions": "x", "allowedTools": ["list_issues"],
        "enabled": False,
    }))
    visible_ids = {s["id"] for s in ok(env.get("/skills"))["items"]}
    assert hidden["id"] not in visible_ids
    with_disabled = {s["id"] for s in ok(env.get("/skills?includeDisabled=1"))["items"]}
    assert hidden["id"] in with_disabled
    ok(env.delete("/skills/%d" % hidden["id"]))
    assert hidden["id"] not in {s["id"] for s in ok(env.get("/skills?includeDisabled=1"))["items"]}

    ok(env.delete("/skills/%d" % sid))
    assert sid not in {s["id"] for s in ok(env.get("/skills"))["items"]}


def _seed_knowledge(env):
    with env.Session() as db:
        docs = {
            "own_private": AiKnowledgeDoc(title="本人私有 alpha", content="alpha 私有内容仅本人可见", visibility="private", owner_id=env.ids.full, enabled=True),
            "other_private": AiKnowledgeDoc(title="他人私有 alpha", content="alpha 他人私有机密内容", visibility="private", owner_id=env.ids.other, enabled=True),
            "team": AiKnowledgeDoc(title="团队 alpha", content="alpha 全员团队知识", visibility="team", owner_id=env.ids.admin, enabled=True),
            "full_role": AiKnowledgeDoc(title="完整角色 alpha", content="alpha 完整角色知识", visibility="role", role_id=env.ids.full_role, owner_id=env.ids.admin, enabled=True),
            "viewer_role": AiKnowledgeDoc(title="只读角色 alpha", content="alpha 只读角色知识", visibility="role", role_id=env.ids.viewer_role, owner_id=env.ids.admin, enabled=True),
            "other_role": AiKnowledgeDoc(title="其他角色 alpha", content="alpha 其他角色知识", visibility="role", role_id=env.ids.other_role, owner_id=env.ids.admin, enabled=True),
            "disabled": AiKnowledgeDoc(title="已停用 alpha", content="alpha 停用内容", visibility="team", enabled=False),
        }
        db.add_all(list(docs.values()))
        db.commit()
        return SimpleNamespace(**{k: v.id for k, v in docs.items()})


def test_knowledge_visibility_crud_and_citations(env, monkeypatch):
    ids = _seed_knowledge(env)

    env.use("full")
    listed = ok(env.get("/knowledge"))
    item_ids = {d["id"] for d in listed["items"]}
    assert listed["total"] == len(listed["items"])
    assert {ids.own_private, ids.team, ids.full_role, ids.disabled}.issubset(item_ids)
    assert ids.other_private not in item_ids and ids.viewer_role not in item_ids
    assert all("content" not in d for d in listed["items"])
    assert all("preview" in d for d in listed["items"])

    detail = ok(env.get("/knowledge/%d" % ids.team))
    assert detail["content"].startswith("alpha 全员团队知识")
    bad(env.get("/knowledge/%d" % ids.other_private), 4004)
    bad(env.get("/knowledge/%d" % ids.viewer_role), 4004)

    env.use("other")
    other_ids = {d["id"] for d in ok(env.get("/knowledge"))["items"]}
    assert {ids.other_private, ids.team, ids.other_role}.issubset(other_ids)
    assert ids.own_private not in other_ids and ids.full_role not in other_ids and ids.viewer_role not in other_ids

    env.use("admin")
    admin_ids = {d["id"] for d in ok(env.get("/knowledge"))["items"]}
    assert set(ids.__dict__.values()).issubset(admin_ids)

    env.use("full")
    created = ok(env.post("/knowledge", json={
        "title": "新建团队文档", "content": "新建内容 alpha", "visibility": "team",
        "tags": ["ops", "runbook"], "enabled": True,
    }))
    new_id = created["id"]
    assert created["visibility"] == "team" and created["ownerId"] == env.ids.full
    assert created["tags"] == ["ops", "runbook"] and created["enabled"] is True
    assert created["roleId"] is None
    # PostgreSQL JSONB tags cannot use ILIKE directly; keyword search must still match the text form.
    tagged = ok(env.get("/knowledge", params={"q": "runbook"}))
    assert [d["id"] for d in tagged["items"]] == [new_id]
    env.use("full")
    tagged_out = ai_agent._run_tool_sync(env.ids.full, "search_knowledge", {"query": "runbook"})
    assert tagged_out["ok"] is True, tagged_out
    assert [c["docId"] for c in json.loads(tagged_out["result"])["citations"]] == [new_id]
    updated = ok(env.put("/knowledge/%d" % new_id, json={"title": "改名团队文档"}))
    assert updated["title"] == "改名团队文档"
    env.use("other")
    bad(env.put("/knowledge/%d" % new_id, json={"title": "越权"}), 4003, 4004)
    bad(env.delete("/knowledge/%d" % new_id), 4003, 4004)

    env.use("full")
    role_doc = ok(env.post("/knowledge", json={
        "title": "角色默认文档", "content": "仅角色的内容", "visibility": "role",
    }))
    assert role_doc["roleId"] == env.ids.full_role
    ok(env.delete("/knowledge/%d" % new_id))
    ok(env.delete("/knowledge/%d" % role_doc["id"]))

    # search_knowledge is SQL-filtered, enabled-only, and returns sanitized citations.
    out = ai_agent._run_tool_sync(env.ids.full, "search_knowledge", {"query": "alpha", "limit": 50})
    assert out["ok"] is True, out
    payload = json.loads(out["result"])
    result_ids = {d["docId"] for d in payload["items"]}
    assert result_ids == {ids.own_private, ids.team, ids.full_role}
    assert ids.disabled not in result_ids and ids.other_private not in result_ids
    assert payload["citations"]
    assert set(payload["citations"][0]) == {"docId", "title", "source"}
    assert out.get("citations") == payload["citations"]

    denied = ai_agent._run_tool_sync(env.ids.full, "get_knowledge_doc", {"doc_id": ids.other_private})
    assert denied["ok"] is False
    assert "alpha 他人私有机密内容" not in json.dumps(denied, ensure_ascii=False)
    allowed = ai_agent._run_tool_sync(env.ids.full, "get_knowledge_doc", {"doc_id": ids.team})
    assert allowed["ok"] is True
    doc_payload = json.loads(allowed["result"])
    assert doc_payload["docId"] == ids.team and "alpha 全员团队知识" in doc_payload["content"]
    assert doc_payload["citations"][0]["docId"] == ids.team

    env.use("other")
    other_out = ai_agent._run_tool_sync(env.ids.other, "search_knowledge", {"query": "alpha", "limit": 50})
    other_result_ids = {d["docId"] for d in json.loads(other_out["result"])["items"]}
    assert other_result_ids == {ids.other_private, ids.team, ids.other_role}
    assert ids.full_role not in other_result_ids and ids.viewer_role not in other_result_ids

    # The P0 conversation detail endpoint surfaces explicit citations.
    env.use("full")
    with env.Session() as db:
        conv = AiConversation(user_id=env.ids.full, title="citations conversation")
        db.add(conv)
        db.commit()
        conv_id = conv.id
    stream = install_stream(env, monkeypatch, [
        {"text": "", "calls": [tool_call("c1", "search_knowledge", {"query": "alpha", "limit": 5})]},
        {"text": "已查阅团队知识。"},
    ])
    with env.Session() as db:
        provider = ai_agent.snapshot_provider(db.get(AiProvider, env.ids.provider))
    events = asyncio.run(collect(ai_agent.run_agent_events(
        user_id=env.ids.full, conversation_id=conv_id, provider=provider,
        model="test-model", messages=[{"role": "user", "content": "查 alpha"}],
        params={}, user_content="查 alpha", stream_fn=stream,
    )))
    assert events[-1]["type"] == "done"
    tool_result = [e for e in events if e["type"] == "tool_result"][0]
    assert tool_result["ok"] is True and tool_result["citations"]
    run_id = events[0]["runId"]
    run_detail = ok(env.get("/runs/%d" % run_id))
    assert run_detail["steps"][0]["citations"] == tool_result["citations"]
    assert all(set(c) == {"docId", "title", "source"} for c in run_detail["steps"][0]["citations"])

    conv_detail = ok(env.get("/conversations/%d" % conv_id))
    assistant_msg = [m for m in conv_detail["messages"] if m["role"] == "assistant"][-1]
    assert assistant_msg["runId"] == run_id
    cited_step = [s for s in assistant_msg["steps"] if s["citations"]]
    assert cited_step and cited_step[0]["citations"] == tool_result["citations"]

    assert cited_step and cited_step[0]["citations"] == tool_result["citations"]


def _seed_ops(env):
    with env.Session() as db:
        issue1 = BizIssue(title="登录接口 500", category="缺陷", severity="高", status="待处理", project="门户", reporter="种子")
        issue2 = BizIssue(title="报表导出卡顿", category="性能", severity="中", status="处理中", project="报表", reporter="种子")
        host = ManagedHost(
            name="prod-node-1", host="10.20.0.5", port=22, username="root",
            os_type="linux", auth_type="password",
            password_enc="super-secret-password", key_enc="super-secret-key",
            remark="unit host", enabled=True, last_status="online",
            last_check_at=datetime.now(), last_message="ok",
        )
        sample = SystemMonitorSample(
            ts=datetime.now(), cpu=12.5, mem_used=1024, mem_total=4096,
            swap_used=0, swap_total=2048, load1=0.12, load5=0.2, load15=0.3,
            net_up=10, net_down=20, disk_read=3, disk_write=4,
            disk_used=100, disk_total=500,
            top_json=[{"name": "proc%d" % i, "cpu": i} for i in range(12)],
        )
        db.add_all([
            issue1, issue2, host, sample,
            SystemMonitorSetting(key="interval", value="10"),
            SystemMonitorSetting(key="retention_days", value="7"),
            SysDict(name="问题状态", code="issue_status"),
        ])
        db.flush()
        db.add(SysDictItem(dict_code="issue_status", label="暂停中", value="暂停中", sort=9))
        db.commit()
        return SimpleNamespace(issue1=issue1.id, issue2=issue2.id, host=host.id, sample=sample.id)


def test_new_read_tools_permissions_and_host_masking(env):
    ops = _seed_ops(env)

    out = ai_agent._run_tool_sync(env.ids.full, "list_issues", {"limit": 1})
    assert out["ok"] is True, out
    payload = json.loads(out["result"])
    assert payload["count"] == 1 and payload["items"][0]["id"] == ops.issue2
    assert payload["items"][0]["title"] == "报表导出卡顿"
    out = ai_agent._run_tool_sync(env.ids.full, "list_issues", {})
    assert json.loads(out["result"])["count"] == 2

    denied_viewer = ai_agent._run_tool_sync(env.ids.viewer, "list_issues", {})
    assert denied_viewer["ok"] is False
    assert "报表导出卡顿" not in str(denied_viewer.get("result"))

    denied_host = ai_agent._run_tool_sync(env.ids.full, "list_hosts", {})
    assert denied_host["ok"] is False
    assert "prod-node-1" not in json.dumps(denied_host, ensure_ascii=False)
    denied_monitor = ai_agent._run_tool_sync(env.ids.full, "host_monitor_status", {})
    assert denied_monitor["ok"] is False

    admin_hosts = ai_agent._run_tool_sync(env.ids.admin, "list_hosts", {})
    assert admin_hosts["ok"] is True, admin_hosts
    host_text = admin_hosts["result"]
    assert "prod-node-1" in host_text and "10.20.0.5" in host_text
    for leaked in ("password_enc", "key_enc", "super-secret-password", "super-secret-key"):
        assert leaked not in host_text and leaked not in json.dumps(admin_hosts, ensure_ascii=False)
    host_payload = json.loads(host_text)
    assert set(host_payload["items"][0]) == {
        "id", "name", "host", "port", "username", "os_type", "enabled",
        "last_status", "last_check_at", "last_message", "remark",
    }

    monitor = ai_agent._run_tool_sync(env.ids.admin, "host_monitor_status", {})
    assert monitor["ok"] is True, monitor
    monitor_payload = json.loads(monitor["result"])
    assert monitor_payload["latest"]["cpu"] == 12.5
    assert len(monitor_payload["latest"]["top"]) == 8
    assert monitor_payload["settings"]["retentionDays"] == 7
    assert "super-secret" not in monitor["result"]

    # A write tool call without an approval record must not touch the database.
    before = None
    with env.Session() as db:
        before = db.query(BizIssue).count()
    rejected = ai_agent._run_tool_sync(env.ids.full, "create_issue", {"title": "无审批写入"})
    assert rejected["ok"] is False
    with env.Session() as db:
        assert db.query(BizIssue).count() == before
        assert db.query(BizIssue).filter(BizIssue.title == "无审批写入").first() is None
    restricted = ai_agent._run_tool_sync(
        env.ids.full, "create_issue", {"title": "技能越权写入"}, allowed_names=["list_issues"],
    )
    assert restricted["ok"] is False
    with env.Session() as db:
        assert db.query(BizIssue).filter(BizIssue.title == "技能越权写入").first() is None


def _new_conversation(env, user_id, title="test conversation"):
    with env.Session() as db:
        conv = AiConversation(user_id=user_id, title=title)
        db.add(conv)
        db.commit()
        return conv.id


def _snapshot_provider(env):
    with env.Session() as db:
        return ai_agent.snapshot_provider(db.get(AiProvider, env.ids.provider))


async def _drive_agent(env, stream, conv_id, on_approval=None, user_id=None, content="请执行操作", lease_token=None):
    uid = env.ids.full if user_id is None else user_id
    events = []
    agen = ai_agent.run_agent_events(
        user_id=uid, conversation_id=conv_id, provider=_snapshot_provider(env),
        model="test-model", messages=[{"role": "user", "content": content}],
        params={}, user_content=content, stream_fn=stream, run_lease_token=lease_token,
    )
    try:
        async for event in agen:
            events.append(event)
            if event["type"] == "approval_required" and on_approval is not None:
                on_approval(event)
    finally:
        await agen.aclose()
    return events


def _set_full_approve(env, enabled):
    with env.Session() as db:
        role = db.get(Role, env.ids.full_role)
        perms = [p for p in (role.permissions or []) if p != "ai.chat.approve"]
        if enabled:
            perms.append("ai.chat.approve")
        role.permissions = perms
        db.commit()


def test_write_approval_approved_and_rollback(env, monkeypatch):
    env.use("full")
    conv_id = _new_conversation(env, env.ids.full)
    stream = install_stream(env, monkeypatch, [
        {"text": "", "calls": [tool_call("c1", "create_issue", {
            "title": "审批创建的问题", "category": "缺陷", "severity": "高",
            "project": "门户", "remark": "来自审批测试",
        })]},
        {"text": "问题已创建。"},
    ])
    seen = []
    def on_approval(event):
        aid = event["approvalId"]
        seen.append(aid)
        with env.Session() as db:
            approval = db.get(AiApproval, aid)
            assert approval.status == "pending" and approval.user_id == env.ids.full
            assert approval.tool_name == "create_issue"
            assert approval.args["title"] == "审批创建的问题"
            assert db.query(BizIssue).filter(BizIssue.title == "审批创建的问题").first() is None
            assert db.query(AiWriteAction).count() == 0
        assert event["riskLevel"] == "medium" and "创建问题" in event["summary"]

        env.use("other")
        bad(env.post("/approvals/%d/decision" % aid, json={"decision": "approved"}), 4004)
        env.use("full")
        _set_full_approve(env, False)
        bad(env.post("/approvals/%d/decision" % aid, json={"decision": "approved"}), 4003)
        _set_full_approve(env, True)
        with env.Session() as db:
            assert db.get(AiApproval, aid).status == "pending"

        decided = ok(env.post("/approvals/%d/decision" % aid, json={"decision": "approved"}))
        assert decided["status"] == "approved" and decided["decidedBy"] == env.ids.full
        assert decided["decidedAt"] is not None
        bad(env.post("/approvals/%d/decision" % aid, json={"decision": "approved"}), 4000)

    events = asyncio.run(_drive_agent(env, stream, conv_id, on_approval, content="请新建问题"))
    assert len(seen) == 1
    aid = seen[0]
    types = [e["type"] for e in events]
    assert types.count("approval_required") == 1
    assert types.count("approval_resolved") == 2
    resolved = [e for e in events if e["type"] == "approval_resolved"]
    assert [e["status"] for e in resolved] == ["approved", "executed"]
    tool_result = [e for e in events if e["type"] == "tool_result"][0]
    assert tool_result["ok"] is True
    assert events[-1]["type"] == "done"
    run_id = events[0]["runId"]

    with env.Session() as db:
        approval = db.get(AiApproval, aid)
        assert approval.status == "executed" and approval.run_id == run_id
        issues = db.query(BizIssue).filter(BizIssue.title == "审批创建的问题").all()
        assert len(issues) == 1
        issue = issues[0]
        assert issue.status == "待处理" and issue.reporter == "完整用户"
        action = db.query(AiWriteAction).filter(AiWriteAction.approval_id == aid).one()
        assert action.undone is False and action.target_type == "issue"
        assert action.target_id == issue.id
        assert action.before_json is None
        assert action.after_json["title"] == "审批创建的问题"
        issue_pk = issue.id

    env.use("full")
    own_list = ok(env.get("/approvals?status=executed"))
    assert any(a["id"] == aid for a in own_list["items"])
    env.use("other")
    other_list = ok(env.get("/approvals?status=executed"))
    assert all(a["id"] != aid for a in other_list["items"])
    env.use("admin")
    admin_list = ok(env.get("/approvals?scope=all&status=executed"))
    assert any(a["id"] == aid for a in admin_list["items"])

    env.use("full")
    conv_detail = ok(env.get("/conversations/%d" % conv_id))
    assert any(a["id"] == aid for a in conv_detail.get("approvals", []))
    assistant = [m for m in conv_detail["messages"] if m["role"] == "assistant"][-1]
    assert any(s["approvalId"] == aid for s in assistant["steps"])

    rolled = ok(env.post("/approvals/%d/rollback" % aid))
    assert rolled["status"] == "rolled_back"
    with env.Session() as db:
        assert db.get(BizIssue, issue_pk) is None
        assert db.get(AiApproval, aid).status == "rolled_back"
        assert db.query(AiWriteAction).filter(AiWriteAction.approval_id == aid).one().undone is True
    bad(env.post("/approvals/%d/rollback" % aid), 4000)


def test_write_approval_update_rollback_conflict(env, monkeypatch):
    ops = _seed_ops(env)
    env.use("full")
    conv_id = _new_conversation(env, env.ids.full)
    stream = install_stream(env, monkeypatch, [
        {"text": "", "calls": [tool_call("c2", "update_issue_status", {
            "issue_id": ops.issue1, "status": "处理中",
        })]},
        {"text": "状态已更新。"},
    ])
    def on_approval(event):
        ok(env.post("/approvals/%d/decision" % event["approvalId"], json={"decision": "approved"}))
    events = asyncio.run(_drive_agent(env, stream, conv_id, on_approval, content="更新问题状态"))
    aid = [e for e in events if e["type"] == "approval_required"][0]["approvalId"]
    with env.Session() as db:
        assert db.get(BizIssue, ops.issue1).status == "处理中"
        action = db.query(AiWriteAction).filter(AiWriteAction.approval_id == aid).one()
        assert action.before_json["status"] == "待处理" and action.after_json["status"] == "处理中"
        assert action.after_json["id"] == ops.issue1
        assert action.after_json["title"] == "登录接口 500"
        assert action.after_json["update_time"]

    # If any field (including update_time) changed after execution, undo is rejected.
    with env.Session() as db:
        issue = db.get(BizIssue, ops.issue1)
        issue.status = "已解决"
        db.commit()
    conflict = bad(env.post("/approvals/%d/rollback" % aid), 409)
    with env.Session() as db:
        assert db.get(BizIssue, ops.issue1).status == "已解决"
        assert db.get(AiApproval, aid).status == "executed"
        assert db.query(AiWriteAction).filter(AiWriteAction.approval_id == aid).one().undone is False

    # Restoring only the status is not enough: the later write advanced update_time.
    with env.Session() as db:
        issue = db.get(BizIssue, ops.issue1)
        issue.status = "处理中"
        db.commit()
    bad(env.post("/approvals/%d/rollback" % aid), 409)
    with env.Session() as db:
        assert db.get(BizIssue, ops.issue1).status == "处理中"
        assert db.get(AiApproval, aid).status == "executed"

    # A fresh untouched write can still be rolled back with the full snapshot.
    conv2 = _new_conversation(env, env.ids.full)
    stream2 = install_stream(env, monkeypatch, [
        {"text": "", "calls": [tool_call("c2b", "update_issue_status", {
            "issue_id": ops.issue1, "status": "已解决",
        })]},
        {"text": "状态已更新。"},
    ])
    def on_approval2(event):
        ok(env.post("/approvals/%d/decision" % event["approvalId"], json={"decision": "approved"}))
    events2 = asyncio.run(_drive_agent(env, stream2, conv2, on_approval2, content="再次更新问题状态"))
    aid2 = [e for e in events2 if e["type"] == "approval_required"][0]["approvalId"]
    rolled = ok(env.post("/approvals/%d/rollback" % aid2))
    assert rolled["status"] == "rolled_back"
    with env.Session() as db:
        assert db.get(BizIssue, ops.issue1).status == "处理中"
        assert db.query(AiWriteAction).filter(AiWriteAction.approval_id == aid2).one().undone is True


def test_write_approval_tampered_args_and_rejected(env, monkeypatch):
    env.use("full")
    conv_id = _new_conversation(env, env.ids.full)
    stream = install_stream(env, monkeypatch, [
        {"text": "", "calls": [tool_call("c3", "create_issue", {"title": "原始标题"})]},
        {"text": "未执行。"},
    ])
    def on_approval(event):
        aid = event["approvalId"]
        with env.Session() as db:
            approval = db.get(AiApproval, aid)
            approval.args = dict(approval.args, title="被篡改标题")
            db.commit()
        ok(env.post("/approvals/%d/decision" % aid, json={"decision": "approved"}))
    events = asyncio.run(_drive_agent(env, stream, conv_id, on_approval, content="创建问题"))
    tool_result = [e for e in events if e["type"] == "tool_result"][0]
    assert tool_result["ok"] is False
    assert "参数" in tool_result["result"] or "参数" in (tool_result.get("error") or "")
    tampered_id = [e for e in events if e["type"] == "approval_required"][0]["approvalId"]
    with env.Session() as db:
        tampered = db.get(AiApproval, tampered_id)
        assert tampered.status == "failed" and "参数" in (tampered.result or "")
        assert db.query(BizIssue).filter(BizIssue.title.in_(["原始标题", "被篡改标题"])).count() == 0
        assert db.query(AiWriteAction).count() == 0
    resolved_tampered = [e for e in events if e["type"] == "approval_resolved"]
    assert [e["status"] for e in resolved_tampered] == ["approved", "failed"]
    assert events[-1]["type"] == "done"

    # Rejection must not execute and a fresh approval can still be granted afterwards.
    conv2 = _new_conversation(env, env.ids.full)
    stream2 = install_stream(env, monkeypatch, [
        {"text": "", "calls": [tool_call("c4", "create_issue", {"title": "被拒绝的问题"})]},
        {"text": "已拒绝，未执行。"},
    ])
    def on_reject(event):
        data = ok(env.post("/approvals/%d/decision" % event["approvalId"], json={"decision": "rejected", "reason": "测试拒绝"}))
        assert data["status"] == "rejected" and data["reason"] == "测试拒绝"
    rejected_events = asyncio.run(_drive_agent(env, stream2, conv2, on_reject, content="创建问题"))
    rr = [e for e in rejected_events if e["type"] == "approval_resolved"]
    assert [e["status"] for e in rr] == ["rejected"]
    assert [e for e in rejected_events if e["type"] == "tool_result"][0]["ok"] is False
    with env.Session() as db:
        assert db.query(BizIssue).filter(BizIssue.title == "被拒绝的问题").count() == 0

    conv3 = _new_conversation(env, env.ids.full)
    stream3 = install_stream(env, monkeypatch, [
        {"text": "", "calls": [tool_call("c5", "create_issue", {"title": "重试成功的问题"})]},
        {"text": "重试创建成功。"},
    ])
    def on_retry(event):
        ok(env.post("/approvals/%d/decision" % event["approvalId"], json={"decision": "approved"}))
    retry_events = asyncio.run(_drive_agent(env, stream3, conv3, on_retry, content="重试创建问题"))
    assert [e for e in retry_events if e["type"] == "tool_result"][0]["ok"] is True
    with env.Session() as db:
        assert db.query(BizIssue).filter(BizIssue.title == "重试成功的问题").count() == 1


def test_write_approval_expired_and_disconnect_cancelled(env, monkeypatch):
    env.use("full")
    conv_id = _new_conversation(env, env.ids.full)
    stream = install_stream(env, monkeypatch, [
        {"text": "", "calls": [tool_call("c6", "create_issue", {"title": "过期不执行"})]},
        {"text": "审批过期，未执行。"},
    ])
    def on_expired(event):
        aid = event["approvalId"]
        with env.Session() as db:
            approval = db.get(AiApproval, aid)
            approval.expires_at = datetime.now() - timedelta(seconds=1)
            db.commit()
        bad(env.post("/approvals/%d/decision" % aid, json={"decision": "approved"}), 409)
        with env.Session() as db:
            assert db.get(AiApproval, aid).status == "expired"
    events = asyncio.run(_drive_agent(env, stream, conv_id, on_expired, content="创建问题"))
    rr = [e for e in events if e["type"] == "approval_resolved"]
    assert [e["status"] for e in rr] == ["expired"]
    assert [e for e in events if e["type"] == "tool_result"][0]["ok"] is False
    with env.Session() as db:
        assert db.query(BizIssue).filter(BizIssue.title == "过期不执行").count() == 0

    conv2 = _new_conversation(env, env.ids.full)
    stream2 = install_stream(env, monkeypatch, [
        {"text": "", "calls": [tool_call("c7", "create_issue", {"title": "断连取消"})]},
        {"text": "不应到达"},
    ])
    async def disconnect():
        pending = None
        agen = ai_agent.run_agent_events(
            user_id=env.ids.full, conversation_id=conv2, provider=_snapshot_provider(env),
            model="test-model", messages=[{"role": "user", "content": "创建问题"}],
            params={}, user_content="创建问题", stream_fn=stream2,
        )
        async for event in agen:
            if event["type"] == "approval_required":
                pending = event["approvalId"]
                break
        assert pending is not None
        await agen.aclose()
        return pending
    pending = asyncio.run(disconnect())
    with env.Session() as db:
        assert db.get(AiApproval, pending).status == "cancelled"
        assert db.query(BizIssue).filter(BizIssue.title == "断连取消").count() == 0


def test_write_approval_commit_failure_rolls_back(env, monkeypatch):
    ops = _seed_ops(env)
    env.use("full")
    conv_id = _new_conversation(env, env.ids.full)
    original_dispatch = ai_tools.DISPATCH["update_issue_status"]

    def failing_dispatch(db, user, args):
        original_dispatch(db, user, args)
        raise RuntimeError("模拟提交失败")

    monkeypatch.setitem(ai_tools.DISPATCH, "update_issue_status", failing_dispatch)
    stream = install_stream(env, monkeypatch, [
        {"text": "", "calls": [tool_call("c8", "update_issue_status", {
            "issue_id": ops.issue1, "status": "已解决",
        })]},
        {"text": "更新失败，已回滚。"},
    ])
    def on_approval(event):
        ok(env.post("/approvals/%d/decision" % event["approvalId"], json={"decision": "approved"}))
    events = asyncio.run(_drive_agent(env, stream, conv_id, on_approval, content="更新问题状态"))
    aid = [e for e in events if e["type"] == "approval_required"][0]["approvalId"]
    result = [e for e in events if e["type"] == "tool_result"][0]
    assert result["ok"] is False
    assert "模拟提交失败" in result["result"]
    resolved = [e for e in events if e["type"] == "approval_resolved"]
    assert resolved[-1]["status"] == "failed"
    with env.Session() as db:
        assert db.get(BizIssue, ops.issue1).status == "待处理"
        approval = db.get(AiApproval, aid)
        assert approval.status == "failed"
        assert db.query(AiWriteAction).filter(AiWriteAction.approval_id == aid).count() == 0
        assert db.query(AiWriteAction).count() == 0

    assert events[-1]["type"] == "done"

def test_run_filters_detail_redaction_and_scope(env):
    now = datetime.now()
    d1 = now - timedelta(days=2)
    d2 = now - timedelta(days=1)
    d3 = now
    with env.Session() as db:
        c1 = AiConversation(user_id=env.ids.full, title="登录问题排查", message_count=2,
                            create_time=d1, update_time=d1)
        c2 = AiConversation(user_id=env.ids.full, title="定时巡检", message_count=2,
                            create_time=d2, update_time=d2)
        c3 = AiConversation(user_id=env.ids.other, title="别人的会话", message_count=2,
                            create_time=d3, update_time=d3)
        db.add_all([c1, c2, c3])
        db.flush()
        u1 = AiMessage(conversation_id=c1.id, user_id=env.ids.full, role="user",
                       content="分析登录问题 sk-unit-secret-123", create_time=d1)
        a1 = AiMessage(conversation_id=c1.id, user_id=env.ids.full, role="assistant",
                       content="根因是连接池耗尽 sk-unit-secret-123",
                       create_time=d1 + timedelta(seconds=2))
        u2 = AiMessage(conversation_id=c2.id, user_id=env.ids.full, role="user",
                       content="巡检一下", create_time=d2)
        a2 = AiMessage(conversation_id=c2.id, user_id=env.ids.full, role="assistant",
                       content="巡检失败", create_time=d2 + timedelta(seconds=1))
        u3 = AiMessage(conversation_id=c3.id, user_id=env.ids.other, role="user",
                       content="其他人的问题", create_time=d3)
        a3 = AiMessage(conversation_id=c3.id, user_id=env.ids.other, role="assistant",
                       content="其他人的回答", create_time=d3 + timedelta(seconds=1))
        db.add_all([u1, a1, u2, a2, u3, a3])
        db.flush()
        r1 = AiRun(conversation_id=c1.id, user_id=env.ids.full, assistant_message_id=a1.id,
                   mode="agent", status="success", model="test-model", create_time=d1,
                   finish_time=d1 + timedelta(milliseconds=1200), error="")
        r2 = AiRun(conversation_id=c2.id, user_id=env.ids.full, assistant_message_id=a2.id,
                   mode="agent", status="error", model="other-model", create_time=d2,
                   finish_time=d2 + timedelta(milliseconds=800),
                   error="上游错误：sk-unit-secret-123 鉴权失败")
        r3 = AiRun(conversation_id=c3.id, user_id=env.ids.other, assistant_message_id=a3.id,
                   mode="agent", status="success", model="test-model", create_time=d3,
                   finish_time=d3 + timedelta(milliseconds=500), error="")
        db.add_all([r1, r2, r3])
        db.flush()
        st1 = AiRunStep(run_id=r1.id, name="search_knowledge", title="搜索知识库",
                        args={"query": "sk-unit-secret-123"}, seq=1, ok=True,
                        result=json.dumps({
                            "items": [],
                            "citations": [{"docId": 7, "title": "知识标题", "source": "手册",
                                           "secret": "跳过这个字段"}],
                        }, ensure_ascii=False), duration_ms=120)
        st2 = AiRunStep(run_id=r2.id, name="list_issues", title="查看问题", args={}, seq=1,
                        ok=False, result="错误结果 sk-unit-secret-123",
                        error="步骤错误 sk-unit-secret-123", duration_ms=50)
        db.add_all([st1, st2])
        db.commit()
        ids = SimpleNamespace(r1=r1.id, r2=r2.id, r3=r3.id)

    env.use("full")
    listed = ok(env.get("/runs"))
    assert listed["total"] == 2
    assert {x["id"] for x in listed["items"]} == {ids.r1, ids.r2}
    assert listed["items"][0]["id"] == ids.r2  # newest first

    assert [x["id"] for x in ok(env.get("/runs", params={"status": "error"}))["items"]] == [ids.r2]
    assert [x["id"] for x in ok(env.get("/runs", params={"model": "other-model"}))["items"]] == [ids.r2]
    assert [x["id"] for x in ok(env.get("/runs", params={"q": "登录问题排查"}))["items"]] == [ids.r1]
    assert [x["id"] for x in ok(env.get("/runs", params={"q": "上游错误"}))["items"]] == [ids.r2]
    assert [x["id"] for x in ok(env.get("/runs", params={"q": "搜索知识库"}))["items"]] == [ids.r1]
    day1 = d1.strftime("%Y-%m-%d")
    assert [x["id"] for x in ok(env.get("/runs", params={"dateFrom": day1, "dateTo": day1}))["items"]] == [ids.r1]
    page = ok(env.get("/runs", params={"limit": 1}))
    assert len(page["items"]) == 1 and page["total"] == 2

    bad(env.get("/runs", params={"status": "bogus"}), 4000)
    bad(env.get("/runs", params={"dateFrom": "2026/01/01"}), 4000)
    bad(env.get("/runs", params={"dateTo": "bad-date"}), 4000)
    bad(env.get("/runs", params={"limit": 0}), 4000)
    bad(env.get("/runs", params={"offset": -1}), 4000)
    assert ok(env.get("/runs", params={"scope": "all"}))["total"] == 2

    env.use("admin")
    assert ok(env.get("/runs", params={"scope": "all"}))["total"] == 3
    env.use("other")
    assert {x["id"] for x in ok(env.get("/runs"))["items"]} == {ids.r3}
    bad(env.get("/runs/%d" % ids.r1), 4004)

    env.use("full")
    detail = ok(env.get("/runs/%d" % ids.r1))
    assert detail["id"] == ids.r1 and detail["stepCount"] == 1
    assert detail["steps"][0]["name"] == "search_knowledge"
    assert detail["steps"][0]["citations"] == [{"docId": 7, "title": "知识标题", "source": "手册"}]
    assert detail["input"].startswith("分析登录问题") and detail["answer"].startswith("根因是")
    raw = json.dumps(detail, ensure_ascii=False)
    assert "sk-unit-secret-123" not in raw and "[已隐藏]" in raw
    listed_raw = json.dumps(ok(env.get("/runs")), ensure_ascii=False)
    assert "sk-unit-secret-123" not in listed_raw and "[已隐藏]" in listed_raw
    bad(env.get("/runs/%d" % ids.r3), 4004)
    bad(env.get("/runs/999999"), 4004)
    env.use("admin")
    assert ok(env.get("/runs/%d" % ids.r1))["id"] == ids.r1


def test_eval_cases_crud_scoring_and_attempts(env, monkeypatch):
    env.use("full")
    case = ok(env.post("/eval/cases", json={
        "name": "登录问题评测", "prompt": "请查登录问题", "requiredTools": ["list_issues"],
    }))
    cid = case["id"]
    assert case["ownerId"] == env.ids.full
    assert case["requiredTools"] == ["list_issues"] and case["enabled"] is True

    bad(env.post("/eval/cases", json={"name": "坏工具", "prompt": "x", "requiredTools": ["nope"]}), 4000)
    bad(env.post("/eval/cases", json={"name": "坏技能", "prompt": "x", "skillId": 999999}), 4000)
    bad(env.post("/eval/cases", json={"name": "坏预期", "prompt": "x", "expectedContains": 12}), 4000)

    env.use("other")
    assert cid not in {c["id"] for c in ok(env.get("/eval/cases"))["items"]}
    bad(env.post("/eval/cases/%d/run" % cid, json={}), 4004)
    bad(env.get("/eval/cases/%d/attempts" % cid), 4004)
    bad(env.put("/eval/cases/%d" % cid, json={"name": "越权"}), 4004)
    bad(env.delete("/eval/cases/%d" % cid), 4004)

    env.use("full")
    updated = ok(env.put("/eval/cases/%d" % cid, json={"expectedContains": "登录接口"}))
    assert updated["expectedContains"] == "登录接口"

    # Passing run: required tool called, expected output text present.
    install_stream(env, monkeypatch, [
        {"text": "", "calls": [tool_call("ev1", "list_issues", {"limit": 2})]},
        {"text": "发现登录接口问题，需要继续排查。"},
    ])
    attempt = ok(env.post("/eval/cases/%d/run" % cid, json={"model": "override-eval-model"}))
    assert attempt["passed"] is True and attempt["score"] == 1.0
    assert attempt["status"] == "success" and attempt["caseId"] == cid
    assert attempt["ownerId"] == env.ids.full and attempt["runId"] and attempt["conversationId"]
    assert attempt["detail"]["actualTools"] == ["list_issues"]
    assert attempt["detail"]["missingTools"] == [] and attempt["detail"]["expectedMatched"] is True
    assert attempt["detail"]["status"] == "success" and "登录接口" in attempt["output"]
    with env.Session() as db:
        run = db.get(AiRun, attempt["runId"])
        assert run.model == "override-eval-model" and run.status == "success"
    attempts = ok(env.get("/eval/cases/%d/attempts" % cid))
    assert attempts["total"] == 1 and attempts["items"][0]["id"] == attempt["id"]
    assert set(attempts["items"][0]) >= {"id", "caseId", "ownerId", "runId", "conversationId",
                                         "status", "passed", "score", "output", "detail",
                                         "latencyMs", "createTime"}

    # Build a case from the successful run; the prompt is the user's input.
    from_case = ok(env.post("/eval/cases/from-run/%d" % attempt["runId"], json={
        "name": "来自运行", "expectedContains": "登录接口", "requiredTools": ["list_issues"],
    }))
    assert from_case["prompt"] == "请查登录问题" and from_case["model"] == "override-eval-model"
    assert from_case["ownerId"] == env.ids.full and from_case["requiredTools"] == ["list_issues"]
    bad(env.post("/eval/cases/from-run/999999", json={}), 4004)
    env.use("other")
    bad(env.post("/eval/cases/from-run/%d" % attempt["runId"], json={}), 4004)
    env.use("full")

    # Missing required tool still finishes but scores 0 and records detail.
    missing_case = ok(env.post("/eval/cases", json={
        "name": "缺工具", "prompt": "只回答不查工具", "requiredTools": ["list_issues"],
    }))
    install_stream(env, monkeypatch, [{"text": "没有调用任何工具，仅作回答。"}])
    miss = ok(env.post("/eval/cases/%d/run" % missing_case["id"], json={}))
    assert miss["passed"] is False and miss["score"] == 0.0 and miss["status"] == "success"
    assert miss["detail"]["missingTools"] == ["list_issues"] and miss["detail"]["actualTools"] == []
    assert "未调用必需工具" in miss["detail"]["reason"]

    # Expected text mismatch scores 0 without reporting a missing tool.
    mismatch_case = ok(env.post("/eval/cases", json={
        "name": "预期不匹配", "prompt": "给我一个答案", "expectedContains": "绝不包含的字样",
        "requiredTools": [],
    }))
    install_stream(env, monkeypatch, [{"text": "这里是无关答案。"}])
    mismatch = ok(env.post("/eval/cases/%d/run" % mismatch_case["id"], json={}))
    assert mismatch["passed"] is False and mismatch["score"] == 0.0
    assert mismatch["detail"]["missingTools"] == [] and mismatch["detail"]["expectedMatched"] is False
    assert "输出未包含预期内容" in mismatch["detail"]["reason"]

    # A failed model run is persisted as an error attempt (not an HTTP error).
    err_case = ok(env.post("/eval/cases", json={"name": "上游失败", "prompt": "触发异常"}))
    async def boom_stream(*args, **kwargs):
        raise RuntimeError("模拟上游失败 sk-unit-secret-123")
        yield {}  # pragma: no cover - makes this an async generator
    monkeypatch.setattr(ai_agent.ai_client, "stream_chat", boom_stream)
    err_attempt = ok(env.post("/eval/cases/%d/run" % err_case["id"], json={}))
    assert err_attempt["status"] == "error" and err_attempt["passed"] is False and err_attempt["score"] == 0.0
    assert err_attempt["detail"]["status"] == "error" and "运行失败" in err_attempt["detail"]["reason"]
    assert "sk-unit-secret-123" not in json.dumps(err_attempt, ensure_ascii=False)
    assert err_attempt["runId"] is not None

    env.use("admin")
    all_cases = ok(env.get("/eval/cases", params={"scope": "all"}))
    assert cid in {c["id"] for c in all_cases["items"]}
    assert all_cases["total"] == len(all_cases["items"])

    env.use("full")
    ok(env.delete("/eval/cases/%d" % missing_case["id"]))
    bad(env.get("/eval/cases/%d/attempts" % missing_case["id"]), 4004)
def test_review_approval_timeout_fences_late_writer(env, monkeypatch):
    env.use("full")
    conv_id = _new_conversation(env, env.ids.full)
    entered = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    original = ai_tools.DISPATCH["create_issue"]

    def slow_create(db, user, args):
        entered.set()
        if not release.wait(20):
            raise RuntimeError("测试等待释放超时")
        try:
            return original(db, user, args)
        finally:
            finished.set()

    monkeypatch.setitem(ai_tools.DISPATCH, "create_issue", slow_create)
    monkeypatch.setattr(ai_agent, "TOOL_TIMEOUT_SECONDS", 0.15)
    stream = install_stream(env, monkeypatch, [
        {"text": "", "calls": [tool_call("rf1", "create_issue", {"title": "超时围栏问题"})]},
        {"text": "超时后回答。"},
    ])
    events = []

    async def scenario():
        agen = ai_agent.run_agent_events(
            user_id=env.ids.full, conversation_id=conv_id, provider=_snapshot_provider(env),
            model="test-model", messages=[{"role": "user", "content": "创建问题"}], params={},
            user_content="创建问题", stream_fn=stream,
        )
        try:
            async for event in agen:
                events.append(event)
                if event["type"] == "approval_required":
                    ok(env.post("/approvals/%d/decision" % event["approvalId"], json={"decision": "approved"}))
                elif event["type"] == "approval_resolved" and event["status"] == "failed":
                    release.set()
                    await asyncio.wait_for(asyncio.to_thread(finished.wait, 20), 30)
        finally:
            release.set()
            await agen.aclose()

    asyncio.run(scenario())
    assert entered.is_set() and finished.is_set()
    approval_id = [e for e in events if e["type"] == "approval_required"][0]["approvalId"]
    assert [e["status"] for e in events if e["type"] == "approval_resolved"] == ["approved", "failed"]
    result = [e for e in events if e["type"] == "tool_result"][0]
    assert result["ok"] is False and "超时" in result["result"]
    assert events[-1]["type"] == "done"
    with env.Session() as db:
        assert db.get(AiApproval, approval_id).status == "failed"
        assert db.query(BizIssue).filter(BizIssue.title == "超时围栏问题").count() == 0
        assert db.query(AiWriteAction).count() == 0
        assert db.query(AiApprovalLease).count() == 0


def test_review_approval_cancellation_fences_executing_writer(env, monkeypatch):
    env.use("full")
    conv_id = _new_conversation(env, env.ids.full)
    entered = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    original = ai_tools.DISPATCH["create_issue"]

    def slow_create(db, user, args):
        entered.set()
        if not release.wait(20):
            raise RuntimeError("测试等待释放超时")
        try:
            return original(db, user, args)
        finally:
            finished.set()

    monkeypatch.setitem(ai_tools.DISPATCH, "create_issue", slow_create)
    monkeypatch.setattr(ai_agent, "TOOL_TIMEOUT_SECONDS", 5.0)
    stream = install_stream(env, monkeypatch, [
        {"text": "", "calls": [tool_call("rc1", "create_issue", {"title": "取消围栏问题"})]},
        {"text": "不应达到的后续回答。"},
    ])
    events = []

    async def scenario():
        async def consume():
            agen = ai_agent.run_agent_events(
                user_id=env.ids.full, conversation_id=conv_id, provider=_snapshot_provider(env),
                model="test-model", messages=[{"role": "user", "content": "创建问题"}], params={},
                user_content="创建问题", stream_fn=stream,
            )
            try:
                async for event in agen:
                    events.append(event)
                    if event["type"] == "approval_required":
                        ok(env.post("/approvals/%d/decision" % event["approvalId"], json={"decision": "approved"}))
            finally:
                await agen.aclose()

        task = asyncio.create_task(consume())
        deadline = time.time() + 10
        while not entered.is_set():
            if time.time() > deadline:
                raise AssertionError("写工具没有进入阻塞的 dispatch")
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        release.set()
        await asyncio.wait_for(asyncio.to_thread(finished.wait, 20), 30)

    asyncio.run(scenario())
    assert entered.is_set() and finished.is_set()
    with env.Session() as db:
        approval = db.query(AiApproval).order_by(AiApproval.id.desc()).first()
        assert approval is not None and approval.status == "failed"
        assert "取消" in (approval.result or "")
        run = db.query(AiRun).order_by(AiRun.id.desc()).first()
        assert run is not None and run.status == "cancelled"
        assert db.query(BizIssue).filter(BizIssue.title == "取消围栏问题").count() == 0
        assert db.query(AiWriteAction).count() == 0
        assert db.query(AiApprovalLease).count() == 0


def test_review_approval_rechecks_permission_after_approval(env, monkeypatch):
    env.use("full")
    conv_id = _new_conversation(env, env.ids.full)
    stream = install_stream(env, monkeypatch, [
        {"text": "", "calls": [tool_call("rp1", "create_issue", {"title": "批准后撤权问题"})]},
        {"text": "撤权后未执行。"},
    ])

    def on_approval(event):
        ok(env.post("/approvals/%d/decision" % event["approvalId"], json={"decision": "approved"}))
        _set_full_approve(env, False)

    events = asyncio.run(_drive_agent(env, stream, conv_id, on_approval, content="创建问题"))
    approval_id = [e for e in events if e["type"] == "approval_required"][0]["approvalId"]
    result = [e for e in events if e["type"] == "tool_result"][0]
    assert result["ok"] is False
    assert [e["status"] for e in events if e["type"] == "approval_resolved"] == ["approved", "failed"]
    assert events[-1]["type"] == "done"
    with env.Session() as db:
        approval = db.get(AiApproval, approval_id)
        assert approval.status == "failed"
        assert "审批后复核失败" in (approval.result or "")
        assert db.query(BizIssue).filter(BizIssue.title == "批准后撤权问题").count() == 0
        assert db.query(AiWriteAction).count() == 0
        assert db.query(AiApprovalLease).count() == 0


def test_review_delete_blocks_write_audit_and_create_snapshot_conflicts(env, monkeypatch):
    env.use("full")

    def create_issue_flow(title):
        conv_id = _new_conversation(env, env.ids.full)
        stream = install_stream(env, monkeypatch, [
            {"text": "", "calls": [tool_call("rd-" + title, "create_issue", {"title": title})]},
            {"text": "问题已创建。"},
        ])

        def on_approval(event):
            ok(env.post("/approvals/%d/decision" % event["approvalId"], json={"decision": "approved"}))

        events = asyncio.run(_drive_agent(env, stream, conv_id, on_approval, content="创建问题"))
        assert events[-1]["type"] == "done"
        return conv_id, [e for e in events if e["type"] == "approval_required"][0]["approvalId"]

    conv_id, aid = create_issue_flow("审计留存问题")
    with env.Session() as db:
        action = db.query(AiWriteAction).filter(AiWriteAction.approval_id == aid).one()
        issue_id = action.target_id
        after = copy.deepcopy(action.after_json)
        assert set(after) == set(ai_tools._ISSUE_SNAPSHOT_FIELDS)
        assert after["assignee"] is None and after["root_cause"] is None
        assert ai_tools._issue_snapshot_matches(db.get(BizIssue, issue_id), after)
        assert db.get(AiApproval, aid).status == "executed"

    body = bad(env.delete("/conversations/%d" % conv_id), 409)
    assert "审批写记录不可删" in json.dumps(body, ensure_ascii=False)
    with env.Session() as db:
        assert db.get(AiConversation, conv_id) is not None
        assert db.get(AiApproval, aid) is not None
        assert db.get(AiWriteAction, action.id) is not None
        assert db.get(BizIssue, issue_id) is not None

    rolled = ok(env.post("/approvals/%d/rollback" % aid))
    assert rolled["status"] == "rolled_back"
    with env.Session() as db:
        assert db.get(BizIssue, issue_id) is None
        assert db.get(AiApproval, aid).status == "rolled_back"
        assert db.query(AiWriteAction).filter(AiWriteAction.approval_id == aid).one().undone is True
    ok(env.get("/conversations/%d" % conv_id))
    bad(env.delete("/conversations/%d" % conv_id), 409)

    _, aid2 = create_issue_flow("改派后不可回滚")
    with env.Session() as db:
        action2 = db.query(AiWriteAction).filter(AiWriteAction.approval_id == aid2).one()
        issue2 = db.get(BizIssue, action2.target_id)
        issue2.assignee = "另一处理人"
        db.commit()
    body2 = bad(env.post("/approvals/%d/rollback" % aid2), 409)
    assert "修改" in json.dumps(body2, ensure_ascii=False)
    with env.Session() as db:
        assert db.get(BizIssue, action2.target_id) is not None
        assert db.get(AiApproval, aid2).status == "executed"
        assert db.query(AiWriteAction).filter(AiWriteAction.approval_id == aid2).one().undone is False

    _, aid3 = create_issue_flow("根因变更后不可回滚")
    with env.Session() as db:
        action3 = db.query(AiWriteAction).filter(AiWriteAction.approval_id == aid3).one()
        issue3 = db.get(BizIssue, action3.target_id)
        issue3.root_cause = "人工补充的根因"
        db.commit()
    bad(env.post("/approvals/%d/rollback" % aid3), 409)
    with env.Session() as db:
        assert db.get(BizIssue, action3.target_id) is not None
        assert db.get(AiApproval, aid3).status == "executed"
        assert db.query(AiWriteAction).filter(AiWriteAction.approval_id == aid3).one().undone is False


def test_review_scheduler_rechecks_current_view_permission(env, monkeypatch):
    with env.Session() as db:
        role = db.get(Role, env.ids.full_role)
        role.permissions = [p for p in (role.permissions or []) if p != "ai.chat.view"]
        schedule = AiSchedule(
            user_id=env.ids.full, name="撤权定时任务", prompt="汇总当前问题",
            provider_id=env.ids.provider, schedule_type="interval",
            config={"intervalMinutes": 5}, enabled=True, notify=True,
            next_run_at=datetime.now() - timedelta(minutes=1),
        )
        db.add(schedule)
        db.commit()
        sid = schedule.id

    called = []

    async def forbidden(*args, **kwargs):
        called.append(True)
        yield {"type": "done"}

    monkeypatch.setattr(ai_agent, "run_agent_events", forbidden)
    with env.Session() as db:
        before = db.query(AiConversation).count()
    claimed = asyncio.run(ai_scheduler.tick(env.Session))
    assert claimed == [sid]
    assert called == []
    with env.Session() as db:
        runs = db.query(AiScheduleRun).filter(AiScheduleRun.schedule_id == sid).all()
        assert len(runs) == 1 and runs[0].status == "error"
        assert "ai.chat.view" in (runs[0].error or "")
        assert db.query(AiConversation).count() == before == 0
        refreshed = db.get(AiSchedule, sid)
        assert refreshed.next_run_at is not None and refreshed.next_run_at > datetime.now()
        assert refreshed.last_status == "error"
        assert db.query(SysMessage).filter(SysMessage.msg_type == "ai_schedule").count() == 1


def test_review_wait_approval_does_not_overwrite_concurrent_decision(env, monkeypatch):
    env.use("full")
    conv_id = _new_conversation(env, env.ids.full)
    with env.Session() as db:
        run = AiRun(conversation_id=conv_id, user_id=env.ids.full, mode="agent", status="running", model="test-model")
        db.add(run)
        db.flush()
        approval = AiApproval(
            run_id=run.id, user_id=env.ids.full, conversation_id=conv_id,
            tool_name="create_issue", args={"title": "并发边界"}, status="pending",
            expires_at=datetime.now() - timedelta(seconds=1),
        )
        db.add(approval)
        db.commit()
        aid = approval.id

    base_session = env.Session.class_
    state = {"raced": False}

    class RaceSession(base_session):
        def get(self, entity, ident, **kwargs):
            obj = super().get(entity, ident, **kwargs)
            if (entity is AiApproval and not state["raced"] and obj is not None
                    and getattr(obj, "status", None) == "pending"):
                state["raced"] = True
                self.execute(text("UPDATE ai_approval SET status='approved' WHERE id=:id"), {"id": ident})
                self.commit()
            return obj

    monkeypatch.setattr(
        ai_agent,
        "SessionLocal",
        sessionmaker(bind=env.Session.kw["bind"], autoflush=False, expire_on_commit=False, class_=RaceSession),
    )
    decision = asyncio.run(asyncio.wait_for(ai_agent._wait_approval(aid), 5))
    assert decision == "approved" and state["raced"] is True
    with env.Session() as db:
        assert db.get(AiApproval, aid).status == "approved"


def test_review_team_lease_blocks_interleaving_and_releases(env, monkeypatch):
    env.use("full")
    team = ok(env.post("/teams", json={
        "name": "顺序只读团队", "members": [
            {"name": "甲", "role": "分析", "allowedTools": ["list_issues"]},
            {"name": "乙", "role": "整理", "allowedTools": ["list_issues"]},
        ],
    }))
    stream = install_stream(env, monkeypatch, [{"text": "成员一答复。"}, {"text": "成员二答复。"}])
    with env.client.stream("POST", "/api/v1/ai/teams/%d/run" % team["id"], json={"content": "开始团队分析"}) as response:
        assert response.status_code == 200
        raw = "".join(response.iter_text())
    events = [json.loads(line[5:].strip()) for line in raw.splitlines() if line.startswith("data:") and line[5:].strip()]
    types = [e["type"] for e in events]
    assert types[0] == "team_start" and types[-2:] == ["team_done", "done"]
    assert types[-1] == "done"
    member_done = [e for e in events if e["type"] == "member_done"]
    assert [(e["memberIndex"], e["status"]) for e in member_done] == [(0, "success"), (1, "success")]
    team_done = [e for e in events if e["type"] == "team_done"][0]
    assert team_done["status"] == "success" and team_done["answer"] == "成员二答复。"
    ms0 = next(i for i, e in enumerate(events) if e["type"] == "member_start" and e["memberIndex"] == 0)
    md0 = next(i for i, e in enumerate(events) if e["type"] == "member_done" and e["memberIndex"] == 0)
    ms1 = next(i for i, e in enumerate(events) if e["type"] == "member_start" and e["memberIndex"] == 1)
    md1 = next(i for i, e in enumerate(events) if e["type"] == "member_done" and e["memberIndex"] == 1)
    assert ms0 < md0 < ms1 < md1
    assert len(stream.calls) == 2
    assert "成员一答复" in json.dumps(stream.calls[1]["messages"], ensure_ascii=False)
    with env.Session() as db:
        assert db.query(AiRunLease).count() == 0
        assert db.query(AiRun).count() == 2
        assert {r.status for r in db.query(AiRun).all()} == {"success"}

    conv_id = _new_conversation(env, env.ids.full)
    token = ai_agent.acquire_team_lease(env.ids.full)
    try:
        with pytest.raises(ai_agent.AgentRunBusy):
            ai_agent.acquire_team_lease(env.ids.full)
        with pytest.raises(ai_agent.AgentRunBusy):
            ai_agent.claim_run(user_id=env.ids.full, conversation_id=conv_id, model="test-model")
        with pytest.raises(ai_agent.AgentRunBusy):
            ai_agent.claim_run(user_id=env.ids.full, conversation_id=conv_id, model="test-model", lease_token="wrong-token")
        stream2 = install_stream(env, monkeypatch, [{"text": "持有租约第一次回答。"}, {"text": "持有租约第二次回答。"}])
        e1 = asyncio.run(_drive_agent(env, stream2, conv_id, content="成员一", lease_token=token))
        e2 = asyncio.run(_drive_agent(env, stream2, conv_id, content="成员二", lease_token=token))
        assert e1[-1]["type"] == "done" and e2[-1]["type"] == "done"
        with env.Session() as db:
            assert db.query(AiRunLease).count() == 1
            assert [r.status for r in db.query(AiRun).filter(AiRun.conversation_id == conv_id).all()] == ["success", "success"]
        busy_stream = install_stream(env, monkeypatch, [])
        busy = asyncio.run(_drive_agent(env, busy_stream, conv_id, content="插队请求"))
        assert busy[0]["type"] == "error" and "已有 Agent 任务" in busy[0]["error"]
        assert busy[-1]["type"] == "done"
        with env.Session() as db:
            assert db.query(AiRun).filter(AiRun.conversation_id == conv_id).count() == 2
    finally:
        ai_agent.release_team_lease(env.ids.full, token)
    with env.Session() as db:
        assert db.query(AiRunLease).count() == 0
    stream3 = install_stream(env, monkeypatch, [{"text": "释放后可运行。"}])
    e3 = asyncio.run(_drive_agent(env, stream3, conv_id, content="释放后再试"))
    assert e3[-1]["type"] == "done"
    with env.Session() as db:
        assert db.query(AiRun).filter(AiRun.conversation_id == conv_id).count() == 3


def test_review_reserved_skill_code_and_admin_edit_owner(env):
    env.use("full")
    body = bad(env.post("/skills", json={
        "title": "抢注内置", "instructions": "不应成功", "code": "builtin_ops_overview",
        "allowedTools": ["list_issues"],
    }), 4003)
    assert "保留" in json.dumps(body, ensure_ascii=False)
    with env.Session() as db:
        hijack = AiSkill(
            code="builtin_ops_overview", title="抢注内置", description="", instructions="绕过",
            allowed_tools=["host_monitor_status"], version=1, enabled=False, builtin=False,
            owner_id=env.ids.full,
        )
        db.add(hijack)
        db.commit()
        hid = hijack.id
    env.use("admin")
    items = ok(env.get("/skills"))["items"]
    fixed = next(s for s in items if s["id"] == hid)
    canonical = next(s for s in ai_platform.BUILTIN_SKILLS if s["code"] == "builtin_ops_overview")
    assert fixed["builtin"] is True and fixed["shared"] is True and fixed["ownerId"] is None
    assert fixed["title"] == canonical["title"] and fixed["instructions"] == canonical["instructions"]
    assert fixed["allowedTools"] == canonical["allowed_tools"]
    assert fixed["enabled"] is True and fixed["version"] >= 2
    with env.Session() as db:
        row = db.get(AiSkill, hid)
        assert row.builtin is True and row.owner_id is None
        versions = db.query(AiSkillVersion).filter(AiSkillVersion.skill_id == hid).order_by(AiSkillVersion.version.desc()).all()
        assert versions[0].version == row.version and versions[0].created_by is None

    env.use("full")
    own = ok(env.post("/skills", json={
        "title": "他人私有技能", "instructions": "只读检查", "allowedTools": ["list_issues"],
    }))
    oid = own["id"]
    assert own["ownerId"] == env.ids.full and own["builtin"] is False
    env.use("admin")
    edited = ok(env.put("/skills/%d" % oid, json={"description": "管理员修订", "shared": False}))
    assert edited["ownerId"] == env.ids.full and edited["builtin"] is False
    edited2 = ok(env.put("/skills/%d" % oid, json={"instructions": "管理员仅继续编辑"}))
    assert edited2["ownerId"] == env.ids.full and edited2["builtin"] is False
    shared = ok(env.put("/skills/%d" % oid, json={"shared": True}))
    assert shared["builtin"] is True and shared["shared"] is True and shared["ownerId"] is None

def test_review_timeout_racing_committed_write_returns_success(env, monkeypatch):
    """wait_for 超时时写线程已提交 executed：回头读真实结果，不误报超时。"""
    env.use("full")
    conv_id = _new_conversation(env, env.ids.full)
    entered = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    original = ai_tools.DISPATCH["create_issue"]

    def slow_create(db, user, args):
        entered.set()
        if not release.wait(20):
            raise RuntimeError("测试等待释放超时")
        try:
            return original(db, user, args)
        finally:
            finished.set()

    monkeypatch.setitem(ai_tools.DISPATCH, "create_issue", slow_create)
    monkeypatch.setattr(ai_agent, "TOOL_TIMEOUT_SECONDS", 0.15)
    original_fence = ai_agent._fence_unfinished_approval
    fence_calls = []

    def wait_for_commit_then_fence(approval_id, message):
        fence_calls.append(approval_id)
        # 不阻止写线程：让它先完成业务写入并把审批提交为 executed，
        # 再让原本的 fence 观察到已提交终态（条件 UPDATE 不会覆盖它）。
        release.set()
        deadline = time.time() + 20
        while time.time() < deadline:
            with env.Session() as check_db:
                row = check_db.get(AiApproval, approval_id)
                if row is not None and row.status == "executed":
                    break
            time.sleep(0.01)
        else:
            raise AssertionError("写线程未按预期提交 executed")
        return original_fence(approval_id, message)

    monkeypatch.setattr(ai_agent, "_fence_unfinished_approval", wait_for_commit_then_fence)
    stream = install_stream(env, monkeypatch, [
        {"text": "", "calls": [tool_call("commit-race-1", "create_issue", {"title": "已提交竞态问题"})]},
        {"text": "问题已创建。"},
    ])
    events = asyncio.run(_drive_agent(
        env, stream, conv_id,
        on_approval=lambda e: ok(env.post("/approvals/%d/decision" % e["approvalId"], json={"decision": "approved"})),
        content="请创建问题",
    ))
    assert entered.is_set() and finished.is_set()
    assert len(fence_calls) == 1
    aid = [e for e in events if e["type"] == "approval_required"][0]["approvalId"]
    assert [e["status"] for e in events if e["type"] == "approval_resolved"] == ["approved", "executed"]
    results = [e for e in events if e["type"] == "tool_result"]
    assert len(results) == 1 and results[0]["ok"] is True
    assert "已创建问题" in results[0]["result"]
    assert "工具调用超时" not in results[0]["result"]
    assert events[-1]["type"] == "done"
    second_round_tools = [m for m in stream.calls[1]["messages"] if m.get("role") == "tool"]
    assert second_round_tools and second_round_tools[-1].get("is_error") is False
    assert "已创建问题" in second_round_tools[-1]["content"]
    with env.Session() as db:
        issue = db.query(BizIssue).filter(BizIssue.title == "已提交竞态问题").one()
        approval = db.get(AiApproval, aid)
        assert approval.status == "executed" and approval.result == results[0]["result"]
        action = db.query(AiWriteAction).filter(AiWriteAction.approval_id == aid).one()
        assert action.target_id == issue.id and action.undone is False
        assert db.query(AiApprovalLease).count() == 0
        run = db.query(AiRun).order_by(AiRun.id.desc()).first()
        assert run is not None and run.status == "success"


def test_review_claim_run_fences_approvals_left_by_stale_run(env):
    env.use("full")
    conv_id = _new_conversation(env, env.ids.full)
    with env.Session() as db:
        stale = AiRun(
            conversation_id=conv_id,
            user_id=env.ids.full,
            mode="agent",
            status="running",
            model="old-model",
            create_time=datetime.now() - timedelta(seconds=ai_agent.RUN_STALE_SECONDS + 30),
        )
        db.add(stale)
        db.flush()
        stale_id = stale.id
        approvals = {}
        for status in ("pending", "approved", "executing", "executed"):
            row = AiApproval(
                run_id=stale_id,
                user_id=env.ids.full,
                conversation_id=conv_id,
                tool_name="create_issue",
                args={"title": "过期审批 " + status},
                status=status,
                result="已经完成" if status == "executed" else None,
                expires_at=datetime.now() + timedelta(minutes=5),
            )
            db.add(row)
            db.flush()
            approvals[status] = row.id
        db.add(AiApprovalLease(approval_id=approvals["executing"], token="stale-lease-token"))
        db.commit()

    new_run_id = ai_agent.claim_run(
        user_id=env.ids.full, conversation_id=conv_id, model="new-model"
    )
    assert new_run_id != stale_id
    with env.Session() as db:
        old = db.get(AiRun, stale_id)
        assert old.status == "error" and old.finish_time is not None
        assert "运行超时" in (old.error or "")
        pending = db.get(AiApproval, approvals["pending"])
        approved = db.get(AiApproval, approvals["approved"])
        executing = db.get(AiApproval, approvals["executing"])
        executed = db.get(AiApproval, approvals["executed"])
        assert pending.status == "cancelled" and pending.result is None
        assert approved.status == "cancelled" and "审批未执行" in (approved.result or "")
        assert executing.status == "failed" and "未提交" in (executing.result or "")
        assert executed.status == "executed" and executed.result == "已经完成"
        assert db.query(AiApprovalLease).count() == 0
        assert db.get(AiRun, new_run_id).status == "running"


def test_review_stacked_rollback_restores_update_time_and_unlocks_create(env, monkeypatch):
    """Inverse-order rollback of two approved writes must work like a stack."""
    env.use("full")
    approvals = []

    def approve(event):
        approvals.append(event["approvalId"])
        ok(env.post("/approvals/%d/decision" % event["approvalId"], json={"decision": "approved"}))

    conv_create = _new_conversation(env, env.ids.full)
    stream_create = install_stream(env, monkeypatch, [
        {"text": "", "calls": [tool_call("stack-c", "create_issue", {"title": "栈式回滚验收问题"})]},
        {"text": "创建完成。"},
    ])
    events = asyncio.run(_drive_agent(env, stream_create, conv_create, approve, content="创建问题"))
    assert [e["type"] for e in events].count("tool_result") == 1
    create_aid = approvals[-1]
    with env.Session() as db:
        issue = db.query(BizIssue).filter(BizIssue.title == "栈式回滚验收问题").one()
        issue_id = issue.id
        created_time = issue.update_time
        assert created_time is not None

    conv_update = _new_conversation(env, env.ids.full)
    stream_update = install_stream(env, monkeypatch, [
        {"text": "", "calls": [tool_call("stack-u", "update_issue_status", {"issue_id": issue_id, "status": "处理中"})]},
        {"text": "更新完成。"},
    ])
    events2 = asyncio.run(_drive_agent(env, stream_update, conv_update, approve, content="更新状态"))
    assert [e["type"] for e in events2].count("tool_result") == 1
    update_aid = approvals[-1]
    with env.Session() as db:
        issue = db.get(BizIssue, issue_id)
        assert issue.status == "处理中" and issue.update_time > created_time

    # Undo the later change: it must restore the whole before snapshot, not only status.
    assert ok(env.post("/approvals/%d/rollback" % update_aid))["status"] == "rolled_back"
    with env.Session() as db:
        issue = db.get(BizIssue, issue_id)
        action = db.query(AiWriteAction).filter(AiWriteAction.approval_id == create_aid).one()
        assert issue.status == "待处理"
        assert issue.update_time == created_time
        assert ai_tools._issue_snapshot_matches(issue, action.after_json)

    # Now undo the earlier creation; before the fix this was a 409 timestamp conflict.
    assert ok(env.post("/approvals/%d/rollback" % create_aid))["status"] == "rolled_back"
    with env.Session() as db:
        assert db.get(BizIssue, issue_id) is None
