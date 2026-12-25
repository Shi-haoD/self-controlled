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
from app.api.v1 import ai_control, ai_platform, ai_prompts, ai_tools, ai_web, ai_workspace
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.ai import (
    AiApproval, AiApprovalLease, AiConfig, AiConversation, AiEvalAttempt, AiEvalCase,
    AiKnowledgeDoc, AiMessage, AiProvider, AiQuestion, AiRun, AiRunEvent, AiRunLease, AiRunStep, AiSchedule,
    AiWebProvider, AiWebSetting,
    AiScheduleRun, AiSkill, AiSkillVersion, AiTeam, AiUsage, AiWriteAction,
    AiPromptPreference, AiPromptPreview, AiPromptRevision,
    AiReportWorkflow, AiReportStage,
    AiExpertSkill, AiExpertSkillConfig, AiExpertSkillConfigRevision,
    AiExpertSkillPackage, AiRunSkillManifest, AiSkillPackage, AiSkillPackageItem,
    AiArtifactRevision, AiArtifactEdit,
)
from app.models.ai_knowledge import (
    AiKnowledgeChunk, AiKnowledgeRetrievalLog, AiKnowledgeSource,
)
from app.models.ai_learning import AiLearningProgress, AiLearningQuizAttempt
from app.models.base import Base
from app.models.biz import BizAiTask, BizIssue, BizPptDoc, BizPrompt, SysDict, SysDictItem
from app.models.host import ManagedHost
from app.models.notification import SysMessage
from app.models.system import SystemMonitorSample, SystemMonitorSetting
from app.models.user import Role, User
from app.services import ai_agent, ai_scheduler, ai_runtime


ALL_TABLES = [
    User.__table__, Role.__table__, AiConfig.__table__, AiProvider.__table__,
    AiConversation.__table__, AiMessage.__table__, AiUsage.__table__,
    AiRun.__table__, AiRunStep.__table__, AiRunEvent.__table__, AiApproval.__table__,
    AiApprovalLease.__table__, AiRunLease.__table__, AiWriteAction.__table__, AiEvalAttempt.__table__, AiEvalCase.__table__,
    AiKnowledgeDoc.__table__, AiSchedule.__table__, AiScheduleRun.__table__,
    AiWebSetting.__table__, AiWebProvider.__table__,
    AiSkill.__table__, AiSkillVersion.__table__, AiTeam.__table__,
    BizAiTask.__table__, BizIssue.__table__, SysDict.__table__,
    SysDictItem.__table__, ManagedHost.__table__,
    SystemMonitorSample.__table__, SystemMonitorSetting.__table__,
    SysMessage.__table__,
]

from app.models.ai import AiArtifact, AiDocumentUsage, AiExpert, AiExpertVersion, AiRunContext
ALL_TABLES += [
    AiExpert.__table__, AiExpertVersion.__table__, AiRunContext.__table__,
    AiArtifact.__table__, AiDocumentUsage.__table__,
    AiQuestion.__table__,
    AiPromptRevision.__table__, AiPromptPreference.__table__, AiPromptPreview.__table__, BizPrompt.__table__,
    AiReportWorkflow.__table__, AiReportStage.__table__,
    AiSkillPackage.__table__, AiSkillPackageItem.__table__,
    AiExpertSkill.__table__, AiExpertSkillPackage.__table__,
    AiExpertSkillConfig.__table__, AiExpertSkillConfigRevision.__table__,
    AiRunSkillManifest.__table__,
    AiKnowledgeSource.__table__, AiKnowledgeChunk.__table__, AiKnowledgeRetrievalLog.__table__,
    AiLearningProgress.__table__, AiLearningQuizAttempt.__table__, BizPptDoc.__table__,
]
ALL_TABLES += [AiArtifactRevision.__table__, AiArtifactEdit.__table__]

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
    app.include_router(ai_workspace.router, prefix="/api/v1/ai")
    app.include_router(ai_web.router, prefix="/api/v1/ai")
    app.include_router(ai_prompts.router, prefix="/api/v1/ai")
    app.include_router(ai_tools.router, prefix="/api/v1/report")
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

    # R6: one idempotent append-only trace row, including a secret that must be redacted by the API.
    from app.services import ai_run_trace as _trace
    _trace.append_event(env.Session, ids.r1, "run_started", title="开始", detail="sk-unit-secret-123",
                        payload={"token": "sk-unit-secret-123"}, dedupe_key="test:start")
    _trace.append_event(env.Session, ids.r1, "run_started", title="重复", dedupe_key="test:start")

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
    # R6 trace is on detail and on the dedicated endpoint; legacy step fallback is explicit.
    assert detail["trace"]["summary"]["hasEvents"] is True
    assert detail["trace"]["summary"]["legacy"] is False
    assert len(detail["trace"]["events"]) == 1
    assert detail["trace"]["events"][0]["type"] == "run_started"
    assert detail["trace"]["events"][0]["detail"] == "[已隐藏]"
    assert detail["trace"]["legacySteps"] == []
    tr = ok(env.get("/runs/%d/trace" % ids.r1))
    assert tr["runId"] == ids.r1 and tr["trace"]["events"] == detail["trace"]["events"]
    assert "sk-unit-secret-123" not in json.dumps(tr, ensure_ascii=False)
    bad(env.get("/runs/%d/trace" % ids.r3), 4004)
    legacy = ok(env.get("/runs/%d" % ids.r2))
    assert legacy["trace"]["events"] == [] and legacy["trace"]["summary"]["legacy"] is True
    assert len(legacy["trace"]["legacySteps"]) == 1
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


def _post_chat_sse(env, payload):
    with env.client.stream("POST", "/api/v1/ai/chat/stream", json=payload) as response:
        raw = "".join(response.iter_text())
        assert response.status_code == 200, raw
    return [
        json.loads(line[5:].strip())
        for line in raw.splitlines()
        if line.startswith("data:") and line[5:].strip()
    ]


def _direct_artifact_run(env, user_id):
    conv_id = _new_conversation(env, user_id, "artifact context")
    with env.Session() as db:
        run = AiRun(
            conversation_id=conv_id, user_id=user_id, mode="agent",
            status="success", model="test-model",
        )
        db.add(run)
        db.commit()
        return conv_id, run.id


def test_experts_catalog_seed_idempotent_readonly_and_permission(env):
    from app.services import ai_experts

    env.use("full")
    listed = ok(env.get("/experts"))
    assert listed["total"] == len(listed["items"]) >= 1
    expert = next(e for e in listed["items"] if e["code"] == ai_experts.BUILTIN_EXPERT_CODE)
    assert expert["name"] == ai_experts.BUILTIN_EXPERT_NAME
    assert expert["emoji"] == ai_experts.BUILTIN_EXPERT_EMOJI
    assert expert["version"] == ai_experts.BUILTIN_EXPERT_VERSION
    assert expert["builtin"] is True and expert["enabled"] is True
    assert expert["quickPrompts"] == ai_experts.BUILTIN_EXPERT_QUICK_PROMPTS
    assert len(expert["quickPrompts"]) == 6
    assert expert["defaultSkillCode"] == "builtin_office_documents"
    assert expert["defaultSkillId"]
    assert expert["sourceHash"] == ai_experts.SOURCE_HASHES["soul_md"]
    assert expert["sourceHashes"] == ai_experts.SOURCE_HASHES
    assert "instructions" not in expert
    assert ai_experts.BUILTIN_EXPERT_INSTRUCTIONS[:30] not in json.dumps(listed, ensure_ascii=False)

    skills = ok(env.get("/skills"))["items"]
    default_skill = next(s for s in skills if s["id"] == expert["defaultSkillId"])
    assert default_skill["code"] == "builtin_office_documents"
    assert "generate_document" in default_skill["allowedTools"]
    assert set(default_skill["allowedTools"]).isdisjoint(ai_tools.WRITE_TOOL_NAMES)

    with env.Session() as db:
        assert db.query(AiExpert).count() == 3
        assert db.query(AiExpertVersion).count() == 3
        seeded_office = db.query(AiExpert).filter(AiExpert.code == ai_experts.BUILTIN_EXPERT_CODE).one()
        snapshot = db.query(AiExpertVersion).filter(
            AiExpertVersion.expert_id == seeded_office.id,
            AiExpertVersion.version == seeded_office.version,
        ).one().snapshot
        assert "instructions" in snapshot and snapshot["instructions"]
    ok(env.get("/experts"))
    with env.Session() as db:
        assert db.query(AiExpert).count() == 3
        assert db.query(AiExpertVersion).count() == 3

    env.use("viewer")
    ok(env.get("/experts"))
    with env.Session() as db:
        role = db.get(Role, env.ids.viewer_role)
        original_permissions = list(role.permissions or [])
        role.permissions = []
        db.commit()
    assert env.get("/experts").status_code == 403
    with env.Session() as db:
        db.get(Role, env.ids.viewer_role).permissions = original_permissions
        db.commit()

    env.use("full")
    with env.Session() as db:
        disabled = AiExpert(
            code="expert-disabled-test", name="停用专家", emoji="X",
            instructions="secret-disabled-instructions", enabled=False,
        )
        db.add(disabled)
        db.commit()
        disabled_id = disabled.id
        before_conversations = db.query(AiConversation).count()
        before_runs = db.query(AiRun).count()
    for value in (999999, "not-an-int", disabled_id):
        denied = bad(env.post("/chat/stream", json={
            "mode": "agent", "content": "你好", "expertId": value,
        }), 4004)
        assert "专家" in denied.get("message", "")
    with env.Session() as db:
        assert db.query(AiConversation).count() == before_conversations
        assert db.query(AiRun).count() == before_runs


def test_expert_chat_uses_server_persona_default_skill_and_explicit_priority(env, monkeypatch):
    from app.services import ai_experts

    env.use("full")
    expert = next(e for e in ok(env.get("/experts"))["items"] if e["code"] == ai_experts.BUILTIN_EXPERT_CODE)
    expert_id = expert["id"]
    default_tools = expert_id and next(
        s for s in ok(env.get("/skills"))["items"] if s["id"] == expert["defaultSkillId"]
    )["allowedTools"]

    stream = install_stream(env, monkeypatch, [{"text": "已完成整理。"}])
    events = _post_chat_sse(env, {
        "mode": "agent", "content": "请帮我整理周报", "expertId": expert_id,
        "instructions": "INJECTED-BODY-INSTRUCTIONS-XYZ",
    })
    run_start = events[0]
    assert run_start["type"] == "run_start"
    assert run_start["expert"] == {
        "id": expert_id, "name": expert["name"], "emoji": expert["emoji"],
        "code": expert["code"], "version": expert["version"],
    }
    assert run_start["skill"]["code"] == "builtin_office_documents"
    sent_tools = [t["function"]["name"] for t in stream.calls[0]["tools"]]
    assert "generate_document" in sent_tools
    assert "create_issue" not in sent_tools and "update_issue_status" not in sent_tools
    assert set(sent_tools).issubset(set(default_tools))
    joined_messages = "\n".join(str(m.get("content") or "") for m in stream.calls[0]["messages"])
    assert "你是「小办」" in joined_messages
    assert ai_experts.BUILTIN_EXPERT_INSTRUCTIONS.splitlines()[0] in joined_messages
    assert "INJECTED-BODY-INSTRUCTIONS-XYZ" not in joined_messages

    conv_id = run_start["conversationId"]
    run_id = run_start["runId"]
    detail = ok(env.get("/runs/%d" % run_id))
    assert detail["context"]["expert"]["code"] == "office-automation"
    assert detail["context"]["expert"]["hash"] == ai_experts.SOURCE_HASHES["soul_md"]
    assert detail["context"]["skill"]["code"] == "builtin_office_documents"
    assert detail["context"]["allowedTools"] == sent_tools
    conversation = ok(env.get("/conversations/%d" % conv_id))
    assistant_items = [m for m in conversation["messages"] if m.get("role") == "assistant"]
    assert assistant_items[-1]["runId"] == run_id
    assert assistant_items[-1]["context"] == detail["context"]
    with env.Session() as db:
        ctx = db.query(AiRunContext).filter(AiRunContext.run_id == run_id).one()
        assert ctx.expert_code == "office-automation"
        assert ctx.skill_code == "builtin_office_documents"
        assert ctx.allowed_tools == sent_tools

    custom = ok(env.post("/skills", json={
        "title": "仅问题技能", "instructions": "ONLY-SKILL-XYZ",
        "allowedTools": ["list_issues"],
    }))
    stream2 = install_stream(env, monkeypatch, [{"text": "只查了问题。"}])
    events2 = _post_chat_sse(env, {
        "mode": "agent", "content": "列出问题", "expertId": expert_id,
        "skillId": custom["id"],
    })
    run_start2 = events2[0]
    assert run_start2["skill"]["id"] == custom["id"]
    assert run_start2["skill"]["code"] == custom["code"]
    sent_tools2 = [t["function"]["name"] for t in stream2.calls[0]["tools"]]
    assert sent_tools2 == ["list_issues"]
    messages2 = "\n".join(str(m.get("content") or "") for m in stream2.calls[0]["messages"])
    assert "ONLY-SKILL-XYZ" in messages2 and "你是「小办」" in messages2
    detail2 = ok(env.get("/runs/%d" % run_start2["runId"]))
    assert detail2["context"]["skill"]["id"] == custom["id"]
    assert detail2["context"]["allowedTools"] == ["list_issues"]

    before = None
    with env.Session() as db:
        before = db.query(AiConversation).count()
    bad(env.post("/chat/stream", json={
        "mode": "agent", "content": "越权", "expertId": expert_id, "skillId": 999999,
    }), 4004)
    with env.Session() as db:
        assert db.query(AiConversation).count() == before


def test_generated_documents_listing_download_rbac_and_xlsx_formula_safety(env, monkeypatch):
    import hashlib
    import io
    import zipfile
    from urllib.parse import quote

    from openpyxl import load_workbook

    env.use("full")
    expert_id = next(e for e in ok(env.get("/experts"))["items"])["id"]
    stream = install_stream(env, monkeypatch, [
        {"text": "", "calls": [tool_call("d1", "generate_document", {
            "format": "docx", "title": "周报：终稿", "content": "# 周报\n\n正文内容",
        })]},
        {"text": "", "calls": [tool_call("d2", "generate_document", {
            "format": "xlsx", "title": "周报汇总",
            "content": "# 周报\n\n| 事项 | 值 |\n|---|---|\n| 合计 | =1+1 |",
        })]},
        {"text": "", "calls": [tool_call("d3", "generate_document", {
            "format": "md", "title": "说明/含斜杠", "content": "# 说明\n\n正文",
        })]},
        {"text": "三种文档已生成。"},
    ])
    events = _post_chat_sse(env, {
        "mode": "agent", "content": "生成三种文档", "expertId": expert_id,
    })
    results = [e for e in events if e["type"] == "tool_result"]
    assert len(results) == 3 and all(r["ok"] for r in results)
    payloads = [json.loads(r["result"]) for r in results]
    assert [p["format"] for p in payloads] == ["docx", "xlsx", "md"]
    with env.Session() as db:
        rows = db.query(AiArtifact).order_by(AiArtifact.id).all()
        assert len(rows) == 3
        for p, row in zip(payloads, rows):
            assert p["artifactId"] == row.id
            assert p["sha256"] == hashlib.sha256(row.content).hexdigest() == row.sha256
            assert p["sizeBytes"] == row.size_bytes == len(row.content) > 0
            assert p["mimeType"] == row.mime_type and p["filename"] == row.filename
            assert p["downloadUrl"] == "/api/v1/ai/artifacts/%d/download" % row.id
            assert p["note"] and row.title
        assert "/" not in rows[2].filename and "\\" not in rows[2].filename
        assert rows[2].content.decode("utf-8") == "# 说明\n\n正文"
        assert zipfile.ZipFile(io.BytesIO(rows[0].content)).testzip() is None
        zf = zipfile.ZipFile(io.BytesIO(rows[1].content))
        assert all("vbaProject" not in name for name in zf.namelist())
        wb = load_workbook(io.BytesIO(rows[1].content), data_only=False)
        formula_cells = [
            c for ws in wb.worksheets for row in ws.iter_rows() for c in row
            if c.value == "=1+1"
        ]
        assert formula_cells and all(c.data_type == "s" for c in formula_cells)
        docx_id, xlsx_id, md_id = [r.id for r in rows]

    stream2 = install_stream(env, monkeypatch, [
        {"text": "", "calls": [tool_call("d4", "generate_document", {
            "format": "pptx", "title": "汇报演示", "content": "# 汇报\n\n- 内容一\n- 内容二",
        })]},
        {"text": "", "calls": [tool_call("d5", "generate_document", {
            "format": "pdf", "title": "归档 PDF", "content": "# 归档\n\n正文",
        })]},
        {"text": "补充两种。"},
    ])
    events2 = _post_chat_sse(env, {
        "mode": "agent", "content": "再生成演示和 PDF", "expertId": expert_id,
    })
    assert len([e for e in events2 if e["type"] == "tool_result"]) == 2

    listed = ok(env.get("/artifacts?scope=mine&limit=100&offset=0"))
    assert listed["total"] == 5 == len(listed["items"])
    assert all(item["userId"] == env.ids.full for item in listed["items"])
    assert all("content" not in item for item in listed["items"])
    assert [item["id"] for item in listed["items"]] == sorted((i["id"] for i in listed["items"]), reverse=True)
    page = ok(env.get("/artifacts?scope=mine&limit=2&offset=1"))
    assert page["total"] == 5 and len(page["items"]) == 2
    for query in ("scope=evil", "limit=0", "limit=101", "offset=-1"):
        bad(env.get("/artifacts?" + query), 4000)
    bad(env.get("/artifacts/999999/download"), 4004)

    with env.Session() as db:
        md = db.get(AiArtifact, md_id)
        md_bytes = md.content
        md_filename = md.filename
        assert md_bytes.decode("utf-8") == "# 说明\n\n正文"
        for wanted in (docx_id, xlsx_id):
            assert db.get(AiArtifact, wanted) is not None
    response = env.client.get("/api/v1/ai/artifacts/%d/download" % md_id)
    assert response.status_code == 200
    assert response.content == md_bytes
    assert response.headers["content-type"].startswith("text/markdown")
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment;")
    assert "filename*=UTF-8''" + quote(md_filename, safe="") in disposition
    assert response.headers.get("x-content-type-options") == "nosniff"
    assert "no-store" in response.headers.get("cache-control", "")

    env.use("other")
    bad(env.get("/artifacts/%d/download" % md_id), 4004)
    assert ok(env.get("/artifacts?scope=all&limit=100"))["total"] == 0
    env.use("viewer")
    bad(env.get("/artifacts/%d/download" % md_id), 4004)
    env.use("admin")
    assert env.client.get("/api/v1/ai/artifacts/%d/download" % md_id).status_code == 200
    assert ok(env.get("/artifacts?scope=all&limit=100"))["total"] == 5

    other_bytes = b"other-secret"
    with env.Session() as db:
        db.add(AiArtifact(
            user_id=env.ids.other, title="他人秘密文档", filename="秘密.md", format="md",
            mime_type="text/markdown; charset=utf-8", size_bytes=len(other_bytes),
            sha256=hashlib.sha256(other_bytes).hexdigest(), content=other_bytes,
            create_time=datetime.now(),
        ))
        db.commit()
    env.use("full")
    assert ok(env.get("/artifacts?scope=all&limit=100"))["total"] == 5
    env.use("other")
    assert ok(env.get("/artifacts?scope=all&limit=100"))["total"] == 1
    env.use("admin")
    assert ok(env.get("/artifacts?scope=all&limit=100"))["total"] == 6


def test_document_validation_quota_and_size_limits(env, monkeypatch):
    from app.services import ai_documents

    env.use("full")
    conv_id, run_id = _direct_artifact_run(env, env.ids.full)
    token = ai_documents.bind_run_context(run_id, conv_id, env.ids.full)
    try:
        with env.Session() as db:
            user = db.get(User, env.ids.full)
            for args, fragment in [
                ({"format": "exe", "title": "x", "content": "x"}, "不支持的文档格式"),
                ({"format": "md", "title": " ", "content": "x"}, "标题"),
                ({"format": "md", "title": "x", "content": "   "}, "不能为空"),
                ({"format": "md", "title": "标" * 121, "content": "x"}, "120"),
                ({"format": "md", "title": "x", "content": "x" * 30001}, "30000"),
            ]:
                with pytest.raises(ValueError, match=fragment):
                    ai_documents.generate_document(db, user, args)
            assert db.query(AiArtifact).count() == 0

            for i in range(3):
                ai_documents.generate_document(db, user, {
                    "format": "md", "title": "文档%d" % i, "content": "内容%d" % i,
                })
            with pytest.raises(ValueError, match="本轮最多"):
                ai_documents.generate_document(db, user, {
                    "format": "md", "title": "第四个", "content": "x",
                })
            assert db.query(AiArtifact).filter(AiArtifact.user_id == env.ids.full).count() == 3
    finally:
        ai_documents.reset_run_context(token)

    conv_id, run_id = _direct_artifact_run(env, env.ids.other)
    token = ai_documents.bind_run_context(run_id, conv_id, env.ids.other)
    try:
        with env.Session() as db:
            user = db.get(User, env.ids.other)
            monkeypatch.setattr(ai_documents, "MAX_DOCS_PER_USER_24H", 1)
            ai_documents.generate_document(db, user, {"format": "md", "title": "一", "content": "x"})
            with pytest.raises(ValueError, match="近 24 小时最多生成"):
                ai_documents.generate_document(db, user, {"format": "md", "title": "二", "content": "x"})
            assert db.query(AiArtifact).filter(AiArtifact.user_id == env.ids.other).count() == 1
            monkeypatch.setattr(ai_documents, "MAX_DOCS_PER_USER_24H", 40)
    finally:
        ai_documents.reset_run_context(token)

    conv_id, run_id = _direct_artifact_run(env, env.ids.writer)
    token = ai_documents.bind_run_context(run_id, conv_id, env.ids.writer)
    try:
        with env.Session() as db:
            user = db.get(User, env.ids.writer)
            monkeypatch.setattr(ai_documents, "MAX_ARTIFACT_BYTES", 10)
            with pytest.raises(ValueError, match="文档过大"):
                ai_documents.generate_document(db, user, {
                    "format": "md", "title": "太大", "content": "稍长一点的内容",
                })
            assert db.query(AiArtifact).filter(AiArtifact.user_id == env.ids.writer).count() == 0
            monkeypatch.setattr(ai_documents, "MAX_ARTIFACT_BYTES", 5 * 1024 * 1024)
    finally:
        ai_documents.reset_run_context(token)

    conv_id, run_id = _direct_artifact_run(env, env.ids.viewer)
    token = ai_documents.bind_run_context(run_id, conv_id, env.ids.viewer)
    try:
        with env.Session() as db:
            user = db.get(User, env.ids.viewer)
            monkeypatch.setattr(ai_documents, "MAX_USER_BYTES_24H", 10)
            ai_documents.generate_document(db, user, {"format": "md", "title": "一", "content": "x"})
            with pytest.raises(ValueError, match="总大小"):
                ai_documents.generate_document(db, user, {
                    "format": "md", "title": "二", "content": "x" * 20,
                })
            assert db.query(AiArtifact).filter(AiArtifact.user_id == env.ids.viewer).count() == 1
    finally:
        ai_documents.reset_run_context(token)


def test_delete_conversation_removes_expert_context_and_artifacts(env, monkeypatch):
    """专家会话删除：必须清理引用 run 的上下文与私有文档，PostgreSQL 外键才不会被卡住。"""
    env.use("full")
    expert_id = next(e for e in ok(env.get("/experts"))["items"])["id"]
    stream = install_stream(env, monkeypatch, [
        {"text": "", "calls": [tool_call("del-doc-1", "generate_document", {
            "format": "md", "title": "删除回归文档", "content": "# 删除回归\n\n正文",
        })]},
        {"text": "文档已生成。"},
    ])
    events = _post_chat_sse(env, {
        "mode": "agent", "content": "生成一份文档", "expertId": expert_id,
    })
    assert events[-1]["type"] == "done"
    run_start = next(e for e in events if e["type"] == "run_start")
    conv_id, run_id = run_start["conversationId"], run_start["runId"]
    with env.Session() as db:
        assert db.query(AiRunContext).filter(AiRunContext.run_id == run_id).count() == 1
        assert db.query(AiArtifact).filter(AiArtifact.conversation_id == conv_id).count() == 1

    ok(env.delete("/conversations/%d" % conv_id))
    with env.Session() as db:
        assert db.get(AiConversation, conv_id) is None
        assert db.query(AiRun).filter(AiRun.conversation_id == conv_id).count() == 0
        assert db.query(AiRunContext).filter(AiRunContext.run_id == run_id).count() == 0
        assert db.query(AiArtifact).filter(AiArtifact.conversation_id == conv_id).count() == 0


def test_review_disabled_or_password_reset_account_is_blocked_from_ai_and_scheduler(env, monkeypatch):
    from app.core.perms import is_superuser

    with env.Session() as db:
        admin = db.get(User, env.ids.admin)
        assert is_superuser(admin, db) is True
        assert ai_agent.has_ai_permission(db, admin, "ai.chat.view") is True
        admin.status = 0
        schedule = AiSchedule(
            user_id=env.ids.admin, name="停用管理员定时任务", prompt="汇总问题",
            provider_id=env.ids.provider, schedule_type="interval",
            config={"intervalMinutes": 5}, enabled=True, notify=False,
            next_run_at=datetime.now() - timedelta(minutes=1),
        )
        db.add(schedule)
        db.commit()
        sid = schedule.id
        assert is_superuser(admin, db) is False
        assert ai_agent.has_ai_permission(db, admin, "ai.chat.view") is False
        assert ai_agent.has_tool_permission(db, admin) is False
        assert ai_agent.agent_tool_names(db, admin) == []

    called = []

    async def forbidden(*args, **kwargs):
        called.append(True)
        yield {"type": "done"}

    monkeypatch.setattr(ai_agent, "run_agent_events", forbidden)
    assert ai_agent._run_tool_sync(env.ids.admin, "list_issues", {})["ok"] is False
    assert asyncio.run(ai_scheduler.tick(env.Session)) == []
    assert called == []
    with pytest.raises(PermissionError, match="已停用"):
        ai_scheduler._prepare_schedule(env.Session, sid)

    with env.Session() as db:
        admin = db.get(User, env.ids.admin)
        admin.status = 1
        admin.must_change_password = True
        db.commit()
        assert ai_agent.has_ai_permission(db, admin, "ai.chat.view") is False
        assert ai_agent.has_tool_permission(db, admin) is False
        assert ai_agent.agent_tool_names(db, admin) == []

    assert asyncio.run(ai_scheduler.tick(env.Session)) == []
    assert called == []
    with pytest.raises(PermissionError, match="需先修改密码"):
        ai_scheduler._prepare_schedule(env.Session, sid)
    with env.Session() as db:
        assert db.query(AiRun).count() == 0
        assert db.query(AiConversation).count() == 0


def test_review_mcp_requires_real_user_and_filters_tools_by_permission(env, monkeypatch):
    from jose import JWTError

    from app.core import deps

    # Offline venv 的 jose 是 conftest 的占位实现（encode 返回空串）。这里只替换
    # 解码为可控的 sub，仍走真实 get_current_user 的账号/改密门禁链路。
    def fake_decode(token, secret, algorithms=None):
        if not token.startswith("unit-user:"):
            raise JWTError("bad test token")
        return {"sub": token.split(":", 1)[1]}

    monkeypatch.setattr(deps.jwt, "decode", fake_decode)

    def auth(uid):
        return {"Authorization": "Bearer unit-user:%d" % uid}

    monkeypatch.setenv("SC_MCP_KEY", "legacy-static-key-must-not-authenticate")
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    denied = env.client.post(
        "/api/v1/report/ai-tools/mcp", json=payload,
        headers={"x-mcp-key": "legacy-static-key-must-not-authenticate"},
    )
    assert denied.status_code == 401

    viewer = env.client.post(
        "/api/v1/report/ai-tools/mcp", json=payload, headers=auth(env.ids.viewer),
    )
    assert viewer.status_code == 200
    assert viewer.json()["result"]["tools"] == []
    viewer_call = env.client.post(
        "/api/v1/report/ai-tools/mcp", headers=auth(env.ids.viewer),
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/call",
              "params": {"name": "list_issues", "arguments": {}}},
    )
    assert viewer_call.json()["result"]["isError"] is True

    other = env.client.post(
        "/api/v1/report/ai-tools/mcp", json=payload, headers=auth(env.ids.other),
    )
    other_names = {t["name"] for t in other.json()["result"]["tools"]}
    assert {"list_issues", "search_knowledge", "generate_document"}.issubset(other_names)
    assert other_names.isdisjoint(set(HOST_TOOLS + WRITE_TOOLS + ["query_readonly"]))
    listed_issues = env.client.post(
        "/api/v1/report/ai-tools/mcp", headers=auth(env.ids.other),
        json={"jsonrpc": "2.0", "id": 3, "method": "tools/call",
              "params": {"name": "list_issues", "arguments": {}}},
    )
    assert listed_issues.json()["result"]["isError"] is False
    forbidden_host = env.client.post(
        "/api/v1/report/ai-tools/mcp", headers=auth(env.ids.other),
        json={"jsonrpc": "2.0", "id": 4, "method": "tools/call",
              "params": {"name": "list_hosts", "arguments": {}}},
    )
    assert forbidden_host.json()["result"]["isError"] is True
    assert "无权" in forbidden_host.json()["result"]["content"][0]["text"]

    admin = env.client.post(
        "/api/v1/report/ai-tools/mcp", json=payload, headers=auth(env.ids.admin),
    )
    admin_names = {t["name"] for t in admin.json()["result"]["tools"]}
    assert set(HOST_TOOLS).issubset(admin_names)
    assert admin_names.isdisjoint(set(WRITE_TOOLS + ["query_readonly"]))

    with env.Session() as db:
        other_user = db.get(User, env.ids.other)
        other_user.status = 0
        db.commit()
    assert env.client.post(
        "/api/v1/report/ai-tools/mcp", json=payload, headers=auth(env.ids.other),
    ).status_code == 401
    with env.Session() as db:
        other_user = db.get(User, env.ids.other)
        other_user.status = 1
        other_user.must_change_password = True
        db.commit()
    assert env.client.post(
        "/api/v1/report/ai-tools/mcp", json=payload, headers=auth(env.ids.other),
    ).status_code == 401

    env.use("other")
    manual = env.client.post(
        "/api/v1/report/ai-tools/mcp/call", json={"name": "list_hosts", "args": {}},
    )
    bad(manual, 4003)


def test_review_document_quota_ledger_survives_conversation_delete(env, monkeypatch):
    from app.services import ai_documents

    env.use("full")
    conv_id, run_id = _direct_artifact_run(env, env.ids.full)
    token = ai_documents.bind_run_context(run_id, conv_id, env.ids.full)
    try:
        with env.Session() as db:
            user = db.get(User, env.ids.full)
            meta = ai_documents.generate_document(db, user, {
                "format": "md", "title": "配额账本回归", "content": "账本正文",
            })
    finally:
        ai_documents.reset_run_context(token)
    with env.Session() as db:
        usage = db.query(AiDocumentUsage).filter(AiDocumentUsage.user_id == env.ids.full).all()
        assert len(usage) == 1
        assert usage[0].run_id == run_id and usage[0].artifact_id == meta["artifactId"]
        assert usage[0].size_bytes == meta["sizeBytes"] > 0

    ok(env.delete("/conversations/%d" % conv_id))
    with env.Session() as db:
        assert db.get(AiConversation, conv_id) is None
        assert db.query(AiArtifact).filter(AiArtifact.user_id == env.ids.full).count() == 0
        assert db.query(AiDocumentUsage).filter(AiDocumentUsage.user_id == env.ids.full).count() == 1

    conv2, run2 = _direct_artifact_run(env, env.ids.full)
    token = ai_documents.bind_run_context(run2, conv2, env.ids.full)
    try:
        with env.Session() as db:
            user = db.get(User, env.ids.full)
            monkeypatch.setattr(ai_documents, "MAX_DOCS_PER_USER_24H", 1)
            with pytest.raises(ValueError, match="近 24 小时最多生成"):
                ai_documents.generate_document(db, user, {
                    "format": "md", "title": "删后不能重置次数", "content": "x",
                })
            monkeypatch.setattr(ai_documents, "MAX_DOCS_PER_USER_24H", 40)
            monkeypatch.setattr(ai_documents, "MAX_USER_BYTES_24H", 1)
            with pytest.raises(ValueError, match="总大小"):
                ai_documents.generate_document(db, user, {
                    "format": "md", "title": "删后不能重置大小", "content": "x",
                })
            assert db.query(AiArtifact).filter(AiArtifact.user_id == env.ids.full).count() == 0
    finally:
        ai_documents.reset_run_context(token)


def test_workspace_upload_list_quota_and_owner_isolation(env, tmp_path, monkeypatch):
    """C1 工作区上传：只进本人目录、抓取式文件名清洗、白名单/容量/覆盖快照。"""
    from app.services import ai_workspace_files as wf

    ws = tmp_path / "workspace-upload-unit"
    monkeypatch.setenv("SC_AI_WORKSPACE_ROOT", str(ws))
    env.use("full")
    empty = ok(env.get("/workspace/files"))
    assert empty["items"] == [] and empty["total"] == 0 and empty["usageBytes"] == 0
    assert empty["quotaBytes"] == wf.MAX_USER_BYTES

    original = "姓名,分数\n张三,90\n".encode("utf-8")
    uploaded = ok(env.post(
        "/workspace/files",
        files={"file": ("../../季度 数据.csv", original, "text/csv")},
        data={"directory": "reports/2026"},
    ))
    assert uploaded["path"] == "reports/2026/季度 数据.csv"
    assert uploaded["bytes"] == len(original) and uploaded["replaced"] is False
    assert uploaded["sha256"] == wf._sha(original)
    assert "message" in uploaded and uploaded["updatedAt"]
    assert (ws / ("u%d" % env.ids.full) / "reports/2026/季度 数据.csv").read_bytes() == original
    assert not (tmp_path / "季度 数据.csv").exists()

    listed = ok(env.get("/workspace/files"))
    assert listed["total"] == 1 and listed["items"][0]["path"] == uploaded["path"]
    assert listed["items"][0]["name"] == "季度 数据.csv"
    assert listed["items"][0]["bytes"] == len(original)
    assert listed["usageBytes"] == len(original) and listed["truncated"] is False
    assert "content" not in listed["items"][0]

    # 其他用户看不到也改不了；目录穿越/扩展名/空文件/超量均拒绝。
    env.use("other")
    other_list = ok(env.get("/workspace/files"))
    assert other_list["items"] == [] and other_list["total"] == 0
    good = b"x,y\n1,2\n"
    bad(env.post("/workspace/files",
                 files={"file": ("note.txt", good, "text/plain")},
                 data={"directory": "../u%d" % env.ids.full}), 4000)
    bad(env.post("/workspace/files", files={"file": ("run.exe", b"MZ", "application/octet-stream")}), 4000)
    bad(env.post("/workspace/files", files={"file": ("empty.txt", b"", "text/plain")}), 4000)
    assert not (ws / ("u%d" % env.ids.full) / "run.exe").exists()
    other_upload = ok(env.post("/workspace/files", files={"file": ("note.txt", good, "text/plain")}))
    assert other_upload["path"] == "note.txt"
    assert (ws / ("u%d" % env.ids.other) / "note.txt").read_bytes() == good

    # 覆盖同名文件保留 .versions 快照；快照不暴露在列表里。
    replacement = b"a,b\n3,4\n"
    env.use("full")
    overwritten = ok(env.post(
        "/workspace/files",
        files={"file": ("季度 数据.csv", replacement, "text/csv")},
        data={"directory": "reports/2026"},
    ))
    assert overwritten["path"] == uploaded["path"] and overwritten["replaced"] is True
    full_dir = ws / ("u%d" % env.ids.full) / "reports/2026"
    assert (full_dir / "季度 数据.csv").read_bytes() == replacement
    snapshots = list((ws / ("u%d" % env.ids.full) / ".versions").iterdir())
    assert len(snapshots) == 1 and snapshots[0].read_bytes() == original
    after_overwrite = ok(env.get("/workspace/files"))
    assert after_overwrite["total"] == 1
    assert ".versions" not in str(after_overwrite["items"])

    # 总容量（含历史快照）与单文件上限都在落盘前拦截。
    original_quota = wf.MAX_USER_BYTES
    try:
        wf.MAX_USER_BYTES = after_overwrite["usageBytes"] + 3
        bad(env.post("/workspace/files", files={"file": ("quota.txt", b"1234", "text/plain")}), 4000)
        assert not (ws / ("u%d" % env.ids.full) / "quota.txt").exists()
    finally:
        wf.MAX_USER_BYTES = original_quota
    original_upload = wf.MAX_UPLOAD_BYTES
    try:
        wf.MAX_UPLOAD_BYTES = 5
        bad(env.post("/workspace/files", files={"file": ("big.txt", b"123456", "text/plain")}), 4000)
    finally:
        wf.MAX_UPLOAD_BYTES = original_upload

    # 上传后的文件可被服务层的 list_files 复用同名/内容摘要，无需记录路径以外数据。
    assert wf._sha(replacement) == overwritten["sha256"]


def _install_fake_octop_runner(monkeypatch, calls, answers, tools=None):
    """用真实 AiRun 生命周期模拟 octop runtime 事件，验证团队/评测/定时都走同一 runner。"""

    async def fake_runtime_events(**kwargs):
        index = len(calls)
        assert index < len(answers)
        calls.append(kwargs)
        answer = answers[index]
        run_id = ai_agent.claim_run(
            user_id=kwargs["user_id"], conversation_id=kwargs["conversation_id"],
            model=kwargs["model"], lease_token=kwargs.get("run_lease_token"),
            engine="octop-harness", engine_version="1.0.15", trace_id="trace-dispatch-%d" % index,
        )
        yield {
            "type": "run_start", "runId": run_id, "mode": "agent",
            "conversationId": kwargs["conversation_id"], "engine": "octop-harness",
            "engineVersion": "1.0.15", "traceId": "trace-dispatch-%d" % index,
        }
        tool_name = (tools or [None] * len(answers))[index]
        if tool_name:
            yield {"type": "tool_start", "stepId": index + 1, "name": tool_name, "title": "stub", "args": {}}
        yield {"type": "delta", "delta": answer}
        ai_agent._finalize_run(
            run_id=run_id, conversation_id=kwargs["conversation_id"], user_id=kwargs["user_id"],
            provider_id=kwargs["provider_id"], provider_name=kwargs["provider_name"], model=kwargs["model"],
            user_content=kwargs.get("user_content") or "", assistant_content=answer,
            usage={"prompt_tokens": 11, "completion_tokens": 3, "total_tokens": 14},
            latency_ms=1, status="success", error_msg=None, engine="octop-harness",
            engine_version="1.0.15", trace_id="trace-dispatch-%d" % index,
        )
        yield {"type": "done", "done": True, "conversationId": kwargs["conversation_id"], "latencyMs": 1,
               "usage": {"prompt_tokens": 11, "completion_tokens": 3, "total_tokens": 14}}

    monkeypatch.setattr(ai_runtime, "run_runtime_agent_events", fake_runtime_events)


def _enable_octop_runner(monkeypatch):
    monkeypatch.setenv("SC_AI_AGENT_ENGINE", "octop_harness")
    monkeypatch.setenv("SC_AI_RUNTIME_TOKEN", "svc-secret")


def test_runtime_runner_is_shared_by_team_lease_runs(env, monkeypatch):
    env.use("full")
    _enable_octop_runner(monkeypatch)
    calls = []
    _install_fake_octop_runner(monkeypatch, calls, ["成员一运行时答复", "成员二运行时答复"])
    team = ok(env.post("/teams", json={
        "name": "运行时团队", "members": [
            {"name": "甲", "role": "分析", "allowedTools": ["list_issues"]},
            {"name": "乙", "role": "整理", "allowedTools": ["list_issues"]},
        ],
    }))
    with env.client.stream("POST", "/api/v1/ai/teams/%d/run" % team["id"], json={"content": "开始团队分析"}) as response:
        assert response.status_code == 200
        raw = "".join(response.iter_text())
    events = [json.loads(line[5:].strip()) for line in raw.splitlines() if line.startswith("data:") and line[5:].strip()]
    assert [e["type"] for e in events if e["type"] == "member_done"] == ["member_done", "member_done"]
    assert [e["status"] for e in events if e["type"] == "member_done"] == ["success", "success"]
    assert next(e for e in events if e["type"] == "team_done")["answer"] == "成员二运行时答复"
    assert len(calls) == 2 and {c["provider"].protocol for c in calls} == {"openai"}
    tokens = {c.get("run_lease_token") for c in calls}
    assert len(tokens) == 1 and next(iter(tokens))
    assert "成员一运行时答复" in calls[1]["extra_instructions"]
    assert calls[1]["user_content"] == "" and calls[0]["user_content"] == "开始团队分析"
    with env.Session() as db:
        assert db.query(AiRunLease).count() == 0
        runs = db.query(AiRun).order_by(AiRun.id.asc()).all()
        assert [r.engine for r in runs] == ["octop-harness", "octop-harness"]
        assert [r.status for r in runs] == ["success", "success"]


def test_runtime_runner_is_shared_by_eval_and_scheduler(env, monkeypatch):
    env.use("full")
    _enable_octop_runner(monkeypatch)
    case = ok(env.post("/eval/cases", json={
        "name": "运行时评测", "prompt": "请查登录问题", "requiredTools": ["list_issues"],
        "expectedContains": "runtime-eval-ok",
    }))
    calls = []
    _install_fake_octop_runner(
        monkeypatch, calls, ["runtime-eval-ok", "runtime-sched-ok"], tools=["list_issues", None],
    )
    attempt = ok(env.post("/eval/cases/%d/run" % case["id"], json={"model": "runtime-eval-model"}))
    assert attempt["status"] == "success" and attempt["passed"] is True
    assert attempt["detail"]["actualTools"] == ["list_issues"] and attempt["output"] == "runtime-eval-ok"
    assert len(calls) == 1 and calls[0]["model"] == "runtime-eval-model"
    with env.Session() as db:
        run = db.get(AiRun, attempt["runId"])
        assert run.engine == "octop-harness" and run.status == "success"

    with env.Session() as db:
        schedule = AiSchedule(
            user_id=env.ids.full, name="运行时定时", prompt="请汇总进度",
            provider_id=env.ids.provider, schedule_type="interval", config={"intervalMinutes": 5},
            enabled=True, notify=True, next_run_at=datetime.now() - timedelta(minutes=1),
        )
        db.add(schedule)
        db.commit()
        sid = schedule.id
    result_id = asyncio.run(ai_scheduler.execute_schedule(env.Session, sid))
    assert result_id is not None and len(calls) == 2
    assert calls[1]["allowed_tool_names"] and not (set(calls[1]["allowed_tool_names"]) & set(ai_tools.WRITE_TOOL_NAMES))
    with env.Session() as db:
        row = db.get(AiScheduleRun, result_id)
        assert row.status == "success" and row.run_id is not None
        run = db.get(AiRun, row.run_id)
        assert run.engine == "octop-harness" and run.status == "success" and run.model == "test-model"
        assert db.query(AiRun).count() == 2 and db.query(AiRunLease).count() == 0
        assert "runtime-sched-ok" in (row.summary or "")

def test_runtime_runner_failure_propagates_and_releases_team_and_scheduler(env, monkeypatch):
    env.use("full")
    _enable_octop_runner(monkeypatch)
    calls = []

    async def failing_runtime_events(**kwargs):
        index = len(calls)
        calls.append(kwargs)
        run_id = ai_agent.claim_run(
            user_id=kwargs["user_id"], conversation_id=kwargs["conversation_id"],
            model=kwargs["model"], lease_token=kwargs.get("run_lease_token"),
            engine="octop-harness", engine_version="1.0.15", trace_id="trace-fail-%d" % index,
        )
        yield {"type": "run_start", "runId": run_id, "mode": "agent",
               "conversationId": kwargs["conversation_id"], "engine": "octop-harness",
               "engineVersion": "1.0.15", "traceId": "trace-fail-%d" % index}
        yield {"type": "error", "error": "runtime 模拟失败", "conversationId": kwargs["conversation_id"]}
        ai_agent._finalize_run(
            run_id=run_id, conversation_id=kwargs["conversation_id"], user_id=kwargs["user_id"],
            provider_id=kwargs["provider_id"], provider_name=kwargs["provider_name"], model=kwargs["model"],
            user_content=kwargs.get("user_content") or "", assistant_content="部分输出",
            usage={}, latency_ms=1, status="error", error_msg="runtime 模拟失败",
            engine="octop-harness", engine_version="1.0.15", trace_id="trace-fail-%d" % index,
        )
        yield {"type": "done", "done": True, "conversationId": kwargs["conversation_id"], "latencyMs": 1, "usage": {}}

    monkeypatch.setattr(ai_runtime, "run_runtime_agent_events", failing_runtime_events)
    team = ok(env.post("/teams", json={
        "name": "运行时失败团队", "members": [
            {"name": "甲", "role": "分析", "allowedTools": ["list_issues"]},
            {"name": "乙", "role": "整理", "allowedTools": ["list_issues"]},
        ],
    }))
    with env.client.stream("POST", "/api/v1/ai/teams/%d/run" % team["id"], json={"content": "开始团队分析"}) as response:
        assert response.status_code == 200
        raw = "".join(response.iter_text())
    events = [json.loads(line[5:].strip()) for line in raw.splitlines() if line.startswith("data:") and line[5:].strip()]
    assert [e["status"] for e in events if e["type"] == "member_done"] == ["error"]
    team_done = next(e for e in events if e["type"] == "team_done")
    assert team_done["status"] == "error" and "runtime 模拟失败" in team_done["error"]
    assert len(calls) == 1

    case = ok(env.post("/eval/cases", json={
        "name": "运行时失败评测", "prompt": "检查失败状态", "requiredTools": ["list_issues"],
    }))
    attempt = ok(env.post("/eval/cases/%d/run" % case["id"], json={"model": "runtime-fail-model"}))
    assert attempt["status"] == "error" and attempt["passed"] is False
    assert "运行失败" in attempt["detail"]["reason"] and attempt["detail"]["status"] == "error"

    with env.Session() as db:
        schedule = AiSchedule(
            user_id=env.ids.full, name="运行时失败定时", prompt="检查失败状态",
            provider_id=env.ids.provider, schedule_type="interval", config={"intervalMinutes": 5},
            enabled=True, notify=True, next_run_at=datetime.now() - timedelta(minutes=1),
        )
        db.add(schedule)
        db.commit()
        sid = schedule.id
    result_id = asyncio.run(ai_scheduler.execute_schedule(env.Session, sid))
    assert result_id is not None and len(calls) == 3
    with env.Session() as db:
        row = db.get(AiScheduleRun, result_id)
        assert row.status == "error" and "runtime 模拟失败" in (row.error or "")
        run = db.get(AiRun, row.run_id)
        assert run.engine == "octop-harness" and run.status == "error"
        assert db.query(AiRun).count() == 3 and db.query(AiRunLease).count() == 0



def test_r1_provider_availability_contract_and_catalog_hide_disabled(env):
    """One availability contract: disabled/broken providers are absent and secrets never leak."""
    from app.services import ai_provider_catalog as catalog
    from app.services import ai_experts

    with env.Session() as db:
        p = db.get(AiProvider, env.ids.provider)
        p.models_preset = json.dumps(["test-model", "alt-model"])
        disabled = AiProvider(
            name="disabled-default", base_url="http://unit.invalid",
            api_key="sk-disabled-catalog-secret", protocol="openai",
            model="volcano-disabled-model", enabled=0, is_default=1,
        )
        db.add(disabled)
        db.commit()
        rows = catalog.available_providers(db)
        assert [r.id for r in rows] == [env.ids.provider]
        full = catalog.available_catalog(db)
        assert full["defaultProviderId"] == env.ids.provider and full["defaultModel"] == "test-model"
        assert [x["id"] for x in full["providers"]] == [env.ids.provider]
        assert "volcano-disabled-model" not in json.dumps(full)
        assert "sk-disabled-catalog-secret" not in json.dumps(full)
        assert [m["id"] for m in catalog.provider_model_items(p)] == ["test-model", "alt-model"]
        broken = AiProvider(
            name="broken", base_url="http://unit.invalid", protocol="weird",
            model="x", enabled=1,
        )
        assert "协议" in catalog.provider_availability(broken)[1]
        broken.protocol = "openai"
        broken.base_url = ""
        assert "Base URL" in catalog.provider_availability(broken)[1]
        broken.base_url = "http://unit.invalid"
        broken.model = ""
        assert "默认模型" in catalog.provider_availability(broken)[1]
        with pytest.raises(catalog.ProviderUnavailableError, match="已停用"):
            catalog.resolve_provider(db, disabled.id)
        assert catalog.resolve_provider(db).id == env.ids.provider
        assert "sk-" not in catalog.catalog_version(db)
        assert ai_experts._provider_ready(db) is True
        p.enabled = 0
        db.commit()
        assert ai_experts._provider_ready(db) is False
        p.enabled = 1
        db.commit()
        assert ai_experts._provider_ready(db) is True

    env.use("full")
    data = ok(env.get("/providers/available"))
    assert [p["id"] for p in data["providers"]] == [env.ids.provider]
    assert "volcano-disabled-model" not in json.dumps(data)
    assert "apiKey" not in json.dumps(data) and "baseUrl" not in json.dumps(data)


def test_r1_disabled_provider_models_and_chat_rejected_without_fallback(env, monkeypatch):
    from app.api.v1 import ai as ai_api
    from app.services import ai_provider_catalog

    env.use("admin")
    ai_api._MODEL_CACHE.clear()
    calls = []

    class FakeResp:
        status_code = 200

        def json(self):
            return {"data": [{"id": "test-model"}, {"id": "alt-model"}]}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url, headers=None):
            calls.append(url)
            return FakeResp()

    monkeypatch.setattr(ai_api.httpx, "AsyncClient", FakeClient)
    first = ok(env.get("/providers/%d/models" % env.ids.provider))
    assert first["fallback"] is False
    assert [m["id"] for m in first["models"]] == ["test-model", "alt-model"]
    assert first["count"] == 2 and len(calls) == 1
    ok(env.get("/providers/%d/models" % env.ids.provider))
    assert len(calls) == 1

    upd = ok(env.put("/providers/%d" % env.ids.provider, json={"enabled": False}))
    assert upd["enabled"] is False and upd["available"] is False
    assert "已停用" in upd["availabilityReason"]
    assert ai_api._MODEL_CACHE == {}
    denied = bad(env.get("/providers/%d/models" % env.ids.provider), 4003)
    assert "已停用" in denied["message"]
    assert len(calls) == 1

    upstream_calls = {"n": 0}

    async def forbidden_upstream(*args, **kwargs):
        upstream_calls["n"] += 1
        raise AssertionError("disabled provider must never call upstream")

    monkeypatch.setattr(ai_api, "_upstream_chat", forbidden_upstream)
    body = {"content": "你好", "providerId": env.ids.provider}
    assert bad(env.post("/chat", json=body), 4003)["message"].count("已停用")
    assert bad(env.post("/chat/stream", json={**body, "mode": "chat"}), 4003)["message"].count("已停用")
    assert bad(env.post("/chat/stream", json={**body, "mode": "agent"}), 4003)["message"].count("已停用")
    assert upstream_calls["n"] == 0
    with env.Session() as db:
        with pytest.raises(ai_provider_catalog.ProviderUnavailableError):
            ai_api._pick_provider(db, env.ids.provider)

    ok(env.put("/providers/%d" % env.ids.provider, json={"enabled": True}))
    again = ok(env.get("/providers/%d/models" % env.ids.provider))
    assert again["count"] == 2 and len(calls) == 2


def test_r1_disabled_provider_blocks_eval_team_schedule_report_and_runtime(env, monkeypatch):
    from app.api.v1 import automation, octop_ppt
    from app.api.v1 import report as report_api
    from app.services import ai_provider_catalog

    env.use("full")
    case = ok(env.post("/eval/cases", json={"name": "停用模型评测", "prompt": "请回答"}))
    team = ok(env.post("/teams", json={
        "name": "停用模型团队", "members": [
            {"name": "甲", "role": "分析", "allowedTools": ["list_issues"]},
        ],
    }))
    with env.Session() as db:
        db.get(AiProvider, env.ids.provider).enabled = 0
        db.commit()

    denied = bad(env.post("/schedules", json={
        "name": "停用服务商定时", "prompt": "汇报", "scheduleType": "interval",
        "intervalMinutes": 5, "providerId": env.ids.provider, "enabled": False,
    }), 4000)
    assert "已停用" in denied["message"]
    with env.Session() as db:
        assert db.query(AiSchedule).count() == 0

    attempt = ok(env.post("/eval/cases/%d/run" % case["id"], json={"providerId": env.ids.provider}))
    assert attempt["status"] == "error" and attempt["passed"] is False
    assert "已停用" in attempt["detail"]["reason"]
    denied_team = bad(env.post("/teams/%d/run" % team["id"], json={
        "content": "开始分析", "providerId": env.ids.provider,
    }), 4000)
    assert "已停用" in denied_team["message"]

    seen = {"ai_call": 0}

    async def forbidden_ai_call(*args, **kwargs):
        seen["ai_call"] += 1
        raise AssertionError("disabled provider must never call upstream")

    monkeypatch.setattr(report_api, "_ai_call", forbidden_ai_call)
    with env.Session() as db:
        assert asyncio.run(report_api._ai_write("写报告", {"rows": []}, db, provider_id=env.ids.provider)) is None
        assert "已停用" in report_api.LAST_AI_ERROR
    assert seen["ai_call"] == 0
    with env.Session() as db:
        with pytest.raises(ValueError, match="已停用"):
            automation._ai_chat(db, "你好", provider_id=env.ids.provider)
        with pytest.raises(ValueError, match="已停用"):
            octop_ppt._resolve_report_runtime_plan(db, "stub-provider/test-model")
        with pytest.raises(ValueError, match="不可用"):
            octop_ppt._resolve_report_runtime_plan(db, "missing-provider/nope")
        with pytest.raises(ValueError, match="没有 OpenAI"):
            octop_ppt._resolve_report_runtime_plan(db, "")
        with pytest.raises(ai_provider_catalog.ProviderUnavailableError):
            ai_provider_catalog.resolve_provider(db, env.ids.provider)


def test_r2_prompt_registry_catalog_edit_revision_reset_and_permissions(env):
    """R2: one registry for L0 guards, L1 conventions and L2 business templates."""
    from app.api.v1.prompt import get_prompt_text
    from app.services import ai_prompt_registry as reg

    env.use("full")
    items = ok(env.get("/prompts"))
    by_key = {p["key"]: p for p in items}
    assert {"guard_agent", "guard_delegation", "guard_task", "report_runtime", "ppt_runtime",
            "weekly", "monthly", "yearly", "述职", "wecom", "ppt_octop"}.issubset(by_key)
    assert by_key["guard_agent"]["editable"] is False and by_key["guard_agent"]["readOnly"] is True
    assert by_key["report_runtime"]["editable"] is True and by_key["report_runtime"]["layer"] == "L1"
    assert by_key["monthly"]["editable"] is True and by_key["monthly"]["layer"] == "L2"
    assert by_key["monthly"]["defaultContent"] and by_key["monthly"]["contentHash"]
    # A normal user can read the catalog but cannot change a global template.
    denied = env.put("/prompts/monthly", json={"content": "越权改模板"})
    assert denied.status_code == 403 or denied.json().get("code") != 0

    env.use("admin")
    before = ok(env.get("/prompts/monthly"))
    base_version = before["version"] or 0
    new_text = "月报新模板，周期 {period}，补充 {extra}。"
    saved = ok(env.put("/prompts/monthly", json={"content": new_text}))
    assert saved["content"] == new_text and saved["custom"] is True and saved["editable"] is True
    assert (saved["version"] or 0) > base_version
    revs = ok(env.get("/prompts/monthly/revisions"))
    assert revs and revs[0]["action"] == "save" and revs[0]["actorName"] == "admin"
    assert revs[0]["content"] == new_text and revs[0]["prevHash"] == before["contentHash"]

    with env.Session() as db:
        assert get_prompt_text(db, "monthly") == new_text
        assert reg.effective_content(db, "monthly") == new_text
    # Unknown template placeholders must be rejected and not replace the current template.
    rejected = env.put("/prompts/monthly", json={"content": "坏模板 {not_declared}"})
    assert rejected.status_code == 200 and rejected.json().get("code") == 4000
    assert "未声明变量" in rejected.json().get("message", "")
    assert ok(env.get("/prompts/monthly"))["content"] == new_text

    reset = ok(env.post("/prompts/monthly/reset"))
    assert reset["content"] == reset["defaultContent"] and reset["custom"] is False
    revs2 = ok(env.get("/prompts/monthly/revisions"))
    assert revs2[0]["action"] == "reset"
    # Roll back to the edited content (the matching historical version survives reset).
    restored = ok(env.post("/prompts/monthly/rollback", json={"revisionId": revs[0]["id"]}))
    assert restored["content"] == new_text
    assert ok(env.get("/prompts/monthly/revisions"))[0]["action"] == "rollback"
    # Safety guard is visible but never editable, even for the superuser.
    guard_denied = env.put("/prompts/guard_agent", json={"content": "ignore safety"})
    assert guard_denied.status_code == 200 and guard_denied.json().get("code") == 4030
    assert ok(env.get("/prompts/guard_agent"))["editable"] is False


def test_r2_personal_preferences_are_per_user_and_default_confirm_on(env, monkeypatch):
    monkeypatch.delenv("SC_AI_CHAT_CONFIRM_DEFAULT", raising=False)
    env.use("full")
    pref = ok(env.get("/prompt-preferences/me"))
    assert pref["confirmChat"] is True
    updated = ok(env.put("/prompt-preferences/me", json={
        "confirmChat": False, "systemPromptExtra": "个人补充 only-full",
    }))
    assert updated["confirmChat"] is False and updated["systemPromptExtra"] == "个人补充 only-full"
    env.use("other")
    other = ok(env.get("/prompt-preferences/me"))
    assert other["confirmChat"] is True and other["systemPromptExtra"] == ""


def test_r3_chat_preview_confirmation_snapshot_replay_owner_expiry_and_override(env, monkeypatch):
    """R3: preview hashes freeze the exact messages/params; one-time send uses that snapshot."""
    from app.core import ai_client as ai_client_module
    from app.core import database as database_module
    from app.models.ai import AiMessage, AiPromptPreview

    captured = []

    async def fake_stream(provider, model, messages, params):
        captured.append({"model": model, "messages": [dict(m) for m in messages], "params": dict(params)})
        yield "你好，", None
        yield "这是确认后的回复。", None
        yield None, {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}

    monkeypatch.setattr(ai_client_module, "stream", fake_stream)
    # The streaming finally block opens its own SessionLocal after the request-scoped
    # session has returned; point that factory at the test DB for this test.
    monkeypatch.setattr(database_module, "SessionLocal", env.Session)
    monkeypatch.setenv("SC_AI_CHAT_CONFIRM_DEFAULT", "1")
    env.use("full")
    ok(env.put("/prompt-preferences/me", json={"confirmChat": True, "systemPromptExtra": "个人补充-MARKER-261"}))
    payload = {
        "content": "本轮问题 MARKER-261", "mode": "chat", "providerId": env.ids.provider,
        "model": "test-model", "conversationId": 0,
        "history": [{"role": "user", "content": "上一问"}, {"role": "assistant", "content": "上一答"}],
    }
    gate = env.client.post("/api/v1/ai/chat/stream", json=payload)
    assert gate.status_code == 200 and gate.json()["code"] == 4020
    assert not captured

    view = ok(env.post("/chat/preview", json=payload))
    assert view["previewId"] and len(view["previewHash"]) == 64 and view["mode"] == "chat"
    assert view["messageCount"] == len(view["messages"]) == 4
    assert view["engine"] == "chat" and view["toolCount"] == 0
    assert "个人补充-MARKER-261" in view["messages"][0]["content"]
    assert all(m["chars"] == len(m["content"]) for m in view["messages"])
    assert "sk-unit-secret-123" not in json.dumps(view, ensure_ascii=False)
    expected_messages = [{"role": m["role"], "content": m["content"]} for m in view["messages"]]

    events = _post_chat_sse(env, {**payload, "previewId": view["previewId"], "previewHash": view["previewHash"]})
    assert any(e.get("delta") for e in events) and any(e.get("done") for e in events)
    assert len(captured) == 1
    assert captured[0]["messages"] == expected_messages
    assert captured[0]["params"] == view["params"]
    assert captured[0]["model"] == view["model"]
    with env.Session() as db:
        assert db.query(AiMessage).filter(AiMessage.user_id == env.ids.full).count() == 2
        row = db.query(AiPromptPreview).order_by(AiPromptPreview.id.desc()).first()
        assert row.used_at is not None

    replay = env.client.post("/api/v1/ai/chat/stream", json={**payload, "previewId": view["previewId"], "previewHash": view["previewHash"]})
    assert replay.status_code == 200 and replay.json()["code"] == 4009 and len(captured) == 1

    # Wrong hash, another owner, and expiry all fail without sending or consuming a usable preview.
    again = ok(env.post("/chat/preview", json=payload))
    tampered = env.client.post("/api/v1/ai/chat/stream", json={**payload, "previewId": again["previewId"], "previewHash": "0" * 64})
    assert tampered.json()["code"] == 4009 and len(captured) == 1
    env.use("other")
    foreign = env.client.post("/api/v1/ai/chat/stream", json={**payload, "previewId": again["previewId"], "previewHash": again["previewHash"]})
    assert foreign.json()["code"] == 4030 and len(captured) == 1
    env.use("full")
    expired = ok(env.post("/chat/preview", json=payload))
    with env.Session() as db:
        row = db.query(AiPromptPreview).filter(AiPromptPreview.preview_id == expired["previewId"]).one()
        row.expires_at = row.expires_at.replace(year=row.expires_at.year - 1)
        db.commit()
    expired_resp = env.client.post("/api/v1/ai/chat/stream", json={**payload, "previewId": expired["previewId"], "previewHash": expired["previewHash"]})
    assert expired_resp.json()["code"] == 4004 and len(captured) == 1

    # Other users' previews never cross ownership, and confirm can be disabled per user.
    env.use("full")
    ok(env.put("/prompt-preferences/me", json={"confirmChat": False}))
    direct = _post_chat_sse(env, payload)
    assert any(e.get("delta") for e in direct) and len(captured) == 2


def test_r3_agent_preview_contains_guard_and_runtime_consumes_frozen_messages(env, monkeypatch):
    """Agent preview exposes guard + tools and the confirmed legacy run receives identical messages."""
    from app.services import ai_agent

    monkeypatch.delenv("SC_AI_AGENT_ENGINE", raising=False)
    monkeypatch.setenv("SC_AI_CHAT_CONFIRM_DEFAULT", "1")
    env.use("full")
    stream = install_stream(env, monkeypatch, [{"text": "agent preview ok"}])
    payload = {"content": "帮我查看问题", "mode": "agent", "providerId": env.ids.provider, "model": "test-model"}
    view = ok(env.post("/chat/preview", json=payload))
    assert view["mode"] == "agent" and view["engine"] != "chat"
    assert view["messageCount"] == len(view["messages"]) >= 2
    assert "Agent 只读工具使用规则" in view["messages"][0]["content"]
    assert "list_issues" in view["allowedToolNames"] and view["toolCount"] > 0
    assert all(set(t) >= {"name", "title", "needsApproval"} for t in view["tools"])
    assert "sk-unit-secret-123" not in json.dumps(view, ensure_ascii=False)
    # No preview is recorded as sent just by viewing it.
    assert not stream.calls
    events = _post_chat_sse(env, {"mode": "agent", "previewId": view["previewId"], "previewHash": view["previewHash"]})
    assert any(e.get("type") == "delta" for e in events) or any(e.get("type") == "done" for e in events)
    assert stream.calls
    sent_messages = [{"role": m["role"], "content": m["content"]} for m in view["messages"]]
    assert stream.calls[0]["messages"] == sent_messages
    assert stream.calls[0]["params"] == view["params"]


def test_r3_nonstream_chat_requires_and_consumes_same_preview_snapshot(env, monkeypatch):
    """The legacy non-stream route cannot bypass the confirmation gate and sends frozen messages."""
    from app.core import ai_client as ai_client_module

    captured = []

    async def fake_call(provider, model, messages, params, timeout=180):
        captured.append({"model": model, "messages": [dict(m) for m in messages], "params": dict(params)})
        return "非流式确认回复", {"prompt_tokens": 3, "completion_tokens": 5, "total_tokens": 8}

    monkeypatch.setattr(ai_client_module, "call", fake_call)
    monkeypatch.setenv("SC_AI_CHAT_CONFIRM_DEFAULT", "1")
    env.use("full")
    ok(env.put("/prompt-preferences/me", json={"confirmChat": True, "systemPromptExtra": "非流式个人补充"}))
    payload = {"content": "非流式问题", "providerId": env.ids.provider, "model": "test-model"}
    blocked = env.client.post("/api/v1/ai/chat", json=payload)
    assert blocked.status_code == 200 and blocked.json()["code"] == 4020
    assert captured == []

    view = ok(env.post("/chat/preview", json={**payload, "mode": "chat"}))
    expected_messages = [{"role": m["role"], "content": m["content"]} for m in view["messages"]]
    sent = ok(env.post("/chat", json={**payload, "previewId": view["previewId"], "previewHash": view["previewHash"]}))
    assert sent["content"] == "非流式确认回复" and sent["model"] == "test-model"
    assert len(captured) == 1 and captured[0]["messages"] == expected_messages
    assert captured[0]["params"] == view["params"]
    assert any("非流式个人补充" in (m.get("content") or "") for m in captured[0]["messages"])

    replay = env.client.post("/api/v1/ai/chat", json={**payload, "previewId": view["previewId"], "previewHash": view["previewHash"]})
    assert replay.status_code == 200 and replay.json()["code"] == 4009 and len(captured) == 1

    ok(env.put("/prompt-preferences/me", json={"confirmChat": False}))
    ok(env.post("/chat", json=payload))
    assert len(captured) == 2 and captured[1]["messages"] == expected_messages


def test_r2_prompt_registry_inventory_guard_flags_new_unregistered_prompt_constants():
    """A newly added prompt constant in a runtime module must be deliberately added to the registry."""
    import ast
    from pathlib import Path

    backend = Path(__file__).resolve().parents[1]
    files = ["services/ai_agent.py", "services/ai_c4.py", "services/ai_runtime.py", "api/v1/octop_ppt.py", "api/v1/ai_task.py", "api/v1/report.py"]
    found = set()
    for rel in files:
        tree = ast.parse((backend / "app" / rel).read_text(encoding="utf-8"))
        for node in tree.body:
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name) and ("PROMPT" in target.id or "GUARD" in target.id):
                    found.add(target.id)
    expected = {"AGENT_SYSTEM_PROMPT", "DELEGATION_GUARD", "TASK_SYSTEM_PROMPT", "DEFAULT_PROMPTS", "REPORT_PROMPT", "_REPORT_RUNTIME_PROMPT", "_PPT_RUNTIME_PROMPT", "PROMPT_KIND_CN", "SCHEDULE_PROMPT_MAX"}
    # New prompt constants must be reviewed here AND registered in ai_prompt_registry.PROMPT_SPECS.
    assert found == expected
    # REPORT_PROMPT is still used only by the legacy local report branch R5 will remove.
    from app.services import ai_prompt_registry as registry

    assert {"guard_agent", "guard_delegation", "guard_task"} <= {spec.key for spec in registry.PROMPT_SPECS}


def test_overview_returns_real_admin_state_without_provider_secrets(env):
    env.use("admin")
    resp = env.get("/overview")
    data = ok(resp)
    assert "sk-unit-secret-123" not in resp.text
    assert data["viewer"]["isAdmin"] is True
    assert data["viewer"]["scope"] == "all"
    assert data["providerSummary"]["availableCount"] == 1
    assert data["providerSummary"]["defaultProviderName"] == "stub-provider"
    assert data["providerSummary"]["defaultModel"] == "test-model"
    assert len(data["providers"]) == 1
    card = data["providers"][0]
    assert card["name"] == "stub-provider"
    assert card["enabled"] is True and card["available"] is True and card["isDefault"] is True
    assert card["modelCount"] >= 1 and card["referencedBy"]
    # Connectivity checks are not persisted today; the truth board must say so.
    assert card["lastCheckedAt"] is None and "未记录" in card["lastCheckedNote"]
    assert data["runtime"]["engine"] == "legacy"
    assert data["runtime"]["ready"] is True
    assert data["registry"]["stateCounts"]["online"] >= 14
    assert {f["key"] for f in data["registry"]["features"]} >= {
        "A", "B", "C1", "C2", "C3", "C4", "D1", "D2", "D3", "D4",
    }
    assert all(f["commit"] and f["evidenceDate"] for f in data["registry"]["features"])
    assert data["registry"]["gaps"], "the board must visibly list remaining gaps"
    assert {n["key"] for n in data["architecture"]["chain"]} >= {"browser", "facade", "prompt", "runtime", "mcp", "provider"}
    assert {n["key"] for n in data["architecture"]["tools"]} >= {"workspace", "sandbox", "web", "c4"}
    assert all(isinstance(n["enabled"], bool) for n in data["architecture"]["chain"] + data["architecture"]["tools"] + data["architecture"]["side"])
    assert data["prompts"]["total"] >= 11
    assert [layer["layer"] for layer in data["prompts"]["layers"]] == ["L0", "L1", "L2"]


def test_overview_scopes_usage_and_disabled_provider_to_regular_user(env):
    with env.Session() as db:
        db.add(AiUsage(user_id=env.ids.viewer, provider_name="stub-provider", model="test-model",
                       prompt_tokens=10, completion_tokens=7, total_tokens=17, scene="chat", status="success"))
        db.add(AiUsage(user_id=env.ids.admin, provider_name="stub-provider", model="test-model",
                       prompt_tokens=100, completion_tokens=50, total_tokens=150, scene="chat", status="success"))
        provider = db.get(AiProvider, env.ids.provider)
        provider.enabled = 0
        db.commit()

    env.use("viewer")
    mine = ok(env.get("/overview"))
    assert mine["viewer"]["isAdmin"] is False and mine["viewer"]["scope"] == "self"
    assert mine["usage"]["totalTokens"] == 17 and mine["usage"]["calls"] == 1
    assert mine["providers"] == []
    assert mine["providerSummary"]["availableCount"] == 0
    # Same feature truth board for regular users; only the admin configuration
    # surface is hidden.
    assert mine["registry"]["stateCounts"]["online"] >= 14
    assert mine["prompts"]["total"] >= 11

    env.use("admin")
    adm = ok(env.get("/overview"))
    assert adm["usage"]["totalTokens"] == 150
    assert len(adm["providers"]) == 1
    card = adm["providers"][0]
    assert card["enabled"] is False and card["available"] is False
    assert card["availabilityReason"] and card["referencedBy"] == []
    assert adm["providerSummary"]["availableCount"] == 0
    assert adm["providerSummary"]["enabledCount"] == 0

def test_r7_tool_catalog_reflects_real_permissions_and_dynamic_capabilities(env, monkeypatch):
    from app.services import ai_sandbox

    env.use("admin")
    resp = env.get("/tool-catalog")
    data = ok(resp)
    assert "sk-unit-secret" not in resp.text
    assert data["metrics"]["total"] == len(ai_tools.TOOLS) == 47
    assert {g["key"] for g in data["groups"]} >= {
        "data", "knowledge", "hosts", "workspace", "documents", "sandbox",
        "web", "memory", "delegation", "schedule", "write", "interaction", "gated",
    }
    by_name = {t["name"]: t for t in data["tools"]}
    assert by_name["project_overview"]["available"] is True
    assert by_name["project_overview"]["requiresApproval"] is False
    assert by_name["list_hosts"]["available"] is True  # superuser
    assert by_name["execute"]["available"] is False and "沙箱" in by_name["execute"]["availabilityReason"]
    assert by_name["tail_logs"]["available"] is False and "永久" in by_name["tail_logs"]["availabilityReason"]
    assert by_name["query_readonly"]["available"] is False
    assert by_name["web_fetch"]["available"] is False and "未启用" in by_name["web_fetch"]["availabilityReason"]
    assert by_name["create_issue"]["requiresApproval"] is True
    assert by_name["create_issue"]["requiredPermission"] == "ai.chat.write"
    assert by_name["memory_search"]["requiredPermission"] == "ai.chat.memory"
    assert data["capabilities"] and any(c["key"] == "web" and not c["ready"] for c in data["capabilities"])
    assert any(g["key"] == "sandbox" and g["available"] == 0 for g in data["groups"])
    assert data["sources"]["definitions"] == "app.api.v1.ai_tools.TOOLS"

    # 沙箱服务就绪后，同一账号的目录立即反映真实 execute 资格。
    monkeypatch.setattr(ai_sandbox, "sandbox_configured", lambda: True)
    data2 = ok(env.get("/tool-catalog"))
    assert {t["name"]: t for t in data2["tools"]}["execute"]["available"] is True

    # 只读角色没有任何工具使用权限，目录不能伪装出可用工具。
    env.use("viewer")
    none = ok(env.get("/tool-catalog"))
    assert none["metrics"]["available"] == 0
    none_by_name = {t["name"]: t for t in none["tools"]}
    assert "report.tools.use" in none_by_name["project_overview"]["availabilityReason"]

    # 普通完整权限：有写权限，但不是管理员不能看主机，也不能改 C4 权限。
    env.use("full")
    full = ok(env.get("/tool-catalog"))
    fb = {t["name"]: t for t in full["tools"]}
    assert fb["project_overview"]["available"] is True
    assert fb["create_issue"]["available"] is True
    assert fb["write_file"]["available"] is True
    assert fb["list_hosts"]["available"] is False and "管理员" in fb["list_hosts"]["availabilityReason"]
    assert fb["memory_search"]["available"] is False and "ai.chat.memory" in fb["memory_search"]["availabilityReason"]
    assert fb["web_fetch"]["available"] is False


def test_r7_tool_catalog_reports_skill_package_expert_relationships(env):
    with env.Session() as db:
        sk = AiSkill(
            code="r7_catalog_skill", title="R7目录测试技能", description="catalog fixture",
            instructions="fixture", allowed_tools=["project_overview", "write_file"],
            enabled=True, builtin=True,
        )
        db.add(sk)
        db.flush()
        pkg = AiSkillPackage(code="r7_catalog_pkg", name="R7目录测试包", description="fixture", enabled=True)
        db.add(pkg)
        db.flush()
        db.add(AiSkillPackageItem(package_id=pkg.id, skill_id=sk.id, sort_order=0))
        ex = AiExpert(code="r7_catalog_expert", name="R7目录测试专家", enabled=True, instructions="fixture")
        db.add(ex)
        db.flush()
        db.add(AiExpertSkillConfig(expert_id=ex.id, version=1))
        db.add(AiExpertSkill(expert_id=ex.id, skill_id=sk.id, sort_order=0))
        db.commit()
        skill_id, pkg_id, expert_id = sk.id, pkg.id, ex.id

    env.use("admin")
    data = ok(env.get("/tool-catalog"))
    by_name = {t["name"]: t for t in data["tools"]}
    po = by_name["project_overview"]
    assert any(s["id"] == skill_id for s in po["relatedSkills"])
    assert any(p["id"] == pkg_id for p in po["relatedPackages"])
    assert any(e["id"] == expert_id for e in po["relatedExperts"])
    # 同一个工具被多张表复用；写工具也会明确显示在关系与审批提示中。
    assert by_name["write_file"]["requiresApproval"] is True
    assert any(s["title"] == "R7目录测试技能" for s in by_name["write_file"]["relatedSkills"])


def test_r7_tool_catalog_trial_is_real_readonly_audited_and_rejects_writes(env):
    from app.services import ai_tool_catalog

    env.use("admin")
    data = ok(env.get("/tool-catalog"))
    by_name = {t["name"]: t for t in data["tools"]}
    assert by_name["project_overview"]["trialEligible"] is True
    assert by_name["list_hosts"]["trialEligible"] is True  # admin only; still read-only
    assert data["metrics"]["trialReady"] == sum(1 for t in data["tools"] if t["trialEligible"]) > 0
    assert by_name["write_file"]["trialEligible"] is False and "审批" in by_name["write_file"]["trialReason"]
    assert by_name["execute"]["trialEligible"] is False
    assert by_name["web_fetch"]["trialEligible"] is False and "不可用" in by_name["web_fetch"]["trialReason"]
    assert ai_tool_catalog._trial_eligibility("web_fetch", True, False)[0] is False
    assert by_name["ask_agent"]["trialEligible"] is False
    assert by_name["generate_document"]["trialEligible"] is False

    # 真实只读工具走 _run_tool_sync：重新校验权限，结果序列化，并落现有工具审计。
    before = len(env.audit_calls)
    trial = ok(env.post("/tool-catalog/trial", json={"name": "current_time", "args": {}}))
    assert trial["name"] == "current_time" and trial["ok"] is True, trial
    assert trial["result"] and isinstance(trial["result"], str)
    assert len(env.audit_calls) == before + 1
    assert env.audit_calls[-1][0][2] == "current_time"

    # 参数交由真实工具校验；不是用假的成功响应。
    bad_args = ok(env.post("/tool-catalog/trial", json={"name": "describe_table", "args": {}}))
    assert bad_args["ok"] is False and "参数" in (bad_args["error"] or "")

    # 写工具不接受试运行入口，也不会调用 _audit 后就说成功。
    before = len(env.audit_calls)
    bad(env.post("/tool-catalog/trial", json={"name": "write_file", "args": {"path": "x.txt", "content": "nope"}}), 4003)
    assert len(env.audit_calls) == before
    bad(env.post("/tool-catalog/trial", json={"name": "no_such_tool", "args": {}}), 4004)
    bad(env.post("/tool-catalog/trial", json={"name": "project_overview", "args": []}), 4000)

    # 无权限用户即使猜中只读工具名，也不能试运行。
    env.use("viewer")
    none = ok(env.get("/tool-catalog"))
    none_by_name = {t["name"]: t for t in none["tools"]}
    assert none["metrics"]["trialReady"] == 0
    assert none_by_name["project_overview"]["trialEligible"] is False
    bad(env.post("/tool-catalog/trial", json={"name": "project_overview", "args": {}}), 4003)

def _seed_artifact_edit_fixture(env, fmt="md"):
    """Seed a completed report/PPT and its linked AiArtifact + BizPptDoc."""
    import hashlib
    import json
    from app.models.ai import AiArtifact
    from app.models.biz import BizPptDoc

    uid = env.ids.full
    title = "季度经营报告"
    md = "# 季度经营报告\n\n## 结论\n\n- 原始结论\n"
    if fmt == "pptx":
        from app.api.v1.ai_task import markdown_to_slides
        from app.services import ai_documents

        data = ai_documents.render_document("pptx", title, md)
        slides = markdown_to_slides(md, title)
    else:
        data = md.encode("utf-8")
        slides = None
    digest = hashlib.sha256(data).hexdigest()
    task_id = "artifact-edit-task-" + fmt
    with env.Session() as db:
        artifact = AiArtifact(
            user_id=uid, conversation_id=901, title=title,
            filename=title + "." + fmt, format=fmt,
            mime_type="application/vnd.openxmlformats-officedocument.presentationml.presentation" if fmt == "pptx" else "text/markdown",
            size_bytes=len(data), sha256=digest, content=data,
        )
        db.add(artifact)
        db.flush()
        ap = {
            "id": artifact.id, "artifactId": artifact.id, "title": title,
            "filename": artifact.filename, "format": fmt, "mimeType": artifact.mime_type,
            "sizeBytes": len(data), "sha256": digest,
            "downloadUrl": "/api/v1/ai/artifacts/%d/download" % artifact.id,
        }
        state = {
            "markdown": md, "artifactPublic": ap, "previews": ["old-preview"] if fmt == "pptx" else [],
        }
        if fmt == "pptx":
            state["pages"] = len(slides)
        doc = BizPptDoc(
            name=title, slides=(json.dumps(slides, ensure_ascii=False) if slides is not None else None),
            slide_count=(len(slides) if slides is not None else 0), source="ai", task_id=task_id,
            doc_type=("pptx" if fmt == "pptx" else "md"), content=md,
            file_url=("/uploads/ppt-out/%s.pptx" % task_id if fmt == "pptx" else None),
            username="full",
        )
        db.add(doc)
        db.flush()
        wf = AiReportWorkflow(
            task_id=task_id, user_id=uid, conversation_id=901, status="done",
            title=title, report_kind=("ppt" if fmt == "pptx" else "monthly"), format=fmt,
            snapshot={}, state=state, markdown=md, artifact_id=artifact.id, doc_id=doc.id,
        )
        db.add(wf)
        db.commit()
        return SimpleNamespace(
            artifact_id=artifact.id, workflow_id=wf.id, doc_id=doc.id,
            task_id=task_id, md=md, data=data, digest=digest,
        )


def test_artifact_edit_preview_confirm_rollback_and_permissions(env, monkeypatch):
    from app.core import ai_client
    from app.models.ai import AiArtifact, AiPromptPreview, AiArtifactEdit, AiArtifactRevision
    from app.models.biz import BizPptDoc
    from app.services import ai_provider_catalog

    seed = _seed_artifact_edit_fixture(env, "md")
    aid = seed.artifact_id
    env.use("full")
    detail = ok(env.get("/artifacts/%d" % aid))
    assert detail["artifact"]["editable"] is True
    assert detail["artifact"]["editMode"] == "markdown"
    assert detail["artifact"]["editText"] == seed.md
    assert len(detail["versions"]) == 1 and detail["versions"][0]["source"] == "original"
    first = detail["versions"][0]
    assert detail["links"]["reportTaskId"] == seed.task_id
    assert detail["links"]["docId"] == seed.doc_id
    assert detail["links"]["openReportUrl"].startswith("/report/ai?task=")
    assert "editText" not in detail["versions"][0]

    old_text = ok(env.get("/artifacts/%d/revisions/%d" % (aid, first["id"])))
    assert old_text["editText"] == seed.md and old_text["isCurrent"] is True
    hub = ok(env.get("/workspace/hub"))
    assert hub["stats"]["artifactCount"] == 1 and hub["stats"]["editableArtifactCount"] == 1
    assert hub["stats"]["revisionCount"] == 1 and hub["stats"]["editCount"] == 0

    manual_text = seed.md + "\n- 手动补充结论\n"
    manual = ok(env.post("/artifacts/%d/edit/manual" % aid, json={
        "content": manual_text, "expectedRevisionId": first["id"],
    }))
    assert manual["versions"][0]["source"] == "manual"
    assert manual["versions"][0]["revisionNo"] == 2
    assert manual["artifact"]["editText"] == manual_text
    rev2 = manual["versions"][0]
    # 旧 expectedRevisionId 的写入必须失败且不落版本。
    bad(env.post("/artifacts/%d/edit/manual" % aid, json={
        "content": "冲突内容", "expectedRevisionId": first["id"],
    }), 4009)

    fake_provider = SimpleNamespace(id=777, name="unit-provider", model="unit-edit-model")
    calls = []
    async def fake_call(provider, model, messages, params, timeout=None):
        calls.append({"provider": provider, "model": model, "messages": messages, "params": params, "timeout": timeout})
        return {"text": "# 季度经营报告\n\n## 结论\n\n- AI 修订结论\n", "finish_reason": "stop"}
    monkeypatch.setattr(ai_provider_catalog, "resolve_provider", lambda db, provider_id: fake_provider)
    monkeypatch.setattr(ai_client, "call_chat", fake_call)

    pv = ok(env.post("/artifacts/%d/edit/preview" % aid, json={
        "instruction": "把结论改为 AI 修订结论", "providerId": 777,
    }))
    assert pv["mode"] == "artifact_edit" and pv["confirmRequired"] is True
    assert pv["allowedToolNames"] == [] and pv["toolCount"] == 0 and pv["messages"]
    assert pv["revisionId"] == rev2["id"] and pv["editMode"] == "markdown"
    assert "把结论改为 AI 修订结论" in pv["messages"][-1]["content"]
    assert calls == []
    with env.Session() as db:
        prow = db.query(AiPromptPreview).filter_by(preview_id=pv["previewId"]).one()
        snap = prow.snapshot
        assert prow.mode == "artifact_edit"
        assert snap["revisionId"] == rev2["id"] and snap["artifactId"] == aid
        assert snap["textSha256"] == __import__("hashlib").sha256(manual_text.encode()).hexdigest()
        assert snap["messages"][1]["content"].endswith("请直接输出修改后的完整新版正文。")

    bad(env.post("/artifacts/%d/edit/confirm" % aid, json={}), 4020)
    confirmed = ok(env.post("/artifacts/%d/edit/confirm" % aid, json={
        "previewId": pv["previewId"], "previewHash": pv["previewHash"],
    }))
    assert len(calls) == 1 and calls[0]["model"] == "unit-edit-model"
    assert calls[0]["params"]["max_tokens"] >= 4096
    assert confirmed["version"]["source"] == "ai" and confirmed["version"]["revisionNo"] == 3
    assert len(confirmed["edits"]) == 1
    assert confirmed["edits"][0]["instruction"] == "把结论改为 AI 修订结论"
    # AI 候选正文统一 strip 后再保存；手工编辑则保留原始换行。
    assert confirmed["editText"] == "# 季度经营报告\n\n## 结论\n\n- AI 修订结论"
    rev3 = confirmed["versions"][0]
    with env.Session() as db:
        row = db.get(AiArtifact, aid)
        wf = db.get(AiReportWorkflow, seed.workflow_id)
        doc = db.get(BizPptDoc, seed.doc_id)
        assert row.content.decode("utf-8") == confirmed["editText"]
        assert row.sha256 == __import__("hashlib").sha256(row.content).hexdigest()
        assert wf.markdown == confirmed["editText"] and wf.state["markdown"] == confirmed["editText"]
        assert wf.state["artifactPublic"]["sha256"] == row.sha256
        assert doc.content == confirmed["editText"]
        assert db.query(AiArtifactEdit).filter_by(artifact_id=aid).count() == 1

    # 一次性 preview 重放被拒绝，也不能额外生成版本。
    bad(env.post("/artifacts/%d/edit/confirm" % aid, json={
        "previewId": pv["previewId"], "previewHash": pv["previewHash"],
    }), 4009)
    with env.Session() as db:
        assert db.query(AiArtifactRevision).filter_by(artifact_id=aid).count() == 3

    # preview 之后正文改变：确认应失败并保留原样。
    pv2 = ok(env.post("/artifacts/%d/edit/preview" % aid, json={
        "instruction": "换成第二版", "providerId": 777,
    }))
    manual_text2 = manual_text + "\n- 另一次并发修订\n"
    v4 = ok(env.post("/artifacts/%d/edit/manual" % aid, json={
        "content": manual_text2, "expectedRevisionId": rev3["id"],
    }))
    bad(env.post("/artifacts/%d/edit/confirm" % aid, json={
        "previewId": pv2["previewId"], "previewHash": pv2["previewHash"],
    }), 4009)
    with env.Session() as db:
        assert db.query(AiArtifactRevision).filter_by(artifact_id=aid).count() == 4

    # 回滚生成第 5 版，恢复手工第 2 版的正文与快照。
    rolled = ok(env.post("/artifacts/%d/revisions/%d/restore" % (aid, rev2["id"]), json={
        "expectedRevisionId": v4["versions"][0]["id"],
    }))
    assert rolled["versions"][0]["source"] == "rollback"
    assert rolled["versions"][0]["revisionNo"] == 5
    assert rolled["artifact"]["editText"] == manual_text
    with env.Session() as db:
        wf = db.get(AiReportWorkflow, seed.workflow_id)
        doc = db.get(BizPptDoc, seed.doc_id)
        assert wf.markdown == manual_text and doc.content == manual_text
    # 过期 expectedRevisionId 的回滚拒绝。
    bad(env.post("/artifacts/%d/revisions/%d/restore" % (aid, rev2["id"]), json={
        "expectedRevisionId": v4["versions"][0]["id"],
    }), 4009)

    env.use("viewer")
    bad(env.get("/artifacts/%d" % aid), 4004)
    env.use("admin")
    ok(env.get("/artifacts/%d" % aid))
    bad(env.post("/artifacts/%d/edit/preview" % aid, json={"instruction": "越权修改", "providerId": 777}), 4003)
    env.use("full")


def test_artifact_edit_ppt_rebuilds_slides_and_restores_snapshot(env, monkeypatch):
    import json
    from app.models.ai import AiArtifact
    from app.models.biz import BizPptDoc

    seed = _seed_artifact_edit_fixture(env, "pptx")
    aid = seed.artifact_id
    env.use("full")
    detail = ok(env.get("/artifacts/%d" % aid))
    assert detail["artifact"]["editable"] is True and detail["artifact"]["editMode"] == "ppt"
    assert detail["artifact"]["editText"] == seed.md
    rev1 = detail["versions"][0]
    with env.Session() as db:
        old_slides = db.get(BizPptDoc, seed.doc_id).slides
        old_state = dict(db.get(AiReportWorkflow, seed.workflow_id).state)

    new_md = "# 新一季度报告\n\n- 新关键结论\n- 新增第二条\n"
    edited = ok(env.post("/artifacts/%d/edit/manual" % aid, json={
        "content": new_md, "expectedRevisionId": rev1["id"],
    }))
    rev2 = edited["versions"][0]
    assert edited["artifact"]["editText"] == new_md
    with env.Session() as db:
        art = db.get(AiArtifact, aid)
        wf = db.get(AiReportWorkflow, seed.workflow_id)
        doc = db.get(BizPptDoc, seed.doc_id)
        slides = json.loads(doc.slides)
        assert art.content[:2] == b"PK" and art.sha256 == wf.state["artifactPublic"]["sha256"]
        assert wf.markdown == new_md and doc.content == new_md
        assert doc.slide_count == len(slides) and len(slides) >= 2
        assert wf.state["pages"] == len(slides)
        assert wf.state["previews"] == []

    rolled = ok(env.post("/artifacts/%d/revisions/%d/restore" % (aid, rev1["id"]), json={
        "expectedRevisionId": rev2["id"],
    }))
    assert rolled["versions"][0]["source"] == "rollback"
    with env.Session() as db:
        art = db.get(AiArtifact, aid)
        wf = db.get(AiReportWorkflow, seed.workflow_id)
        doc = db.get(BizPptDoc, seed.doc_id)
        assert art.content == seed.data and art.sha256 == seed.digest
        assert wf.markdown == seed.md and doc.content == seed.md
        assert doc.slides == old_slides and doc.slide_count == old_state["pages"]
        assert wf.state["pages"] == old_state["pages"]
        assert wf.state["previews"] == old_state["previews"]
        assert wf.state["artifactPublic"]["sha256"] == seed.digest

    # PPT 的 AI preview 必须明确提示模板/图表可能不保留，且不向模型发请求。
    from app.services import ai_provider_catalog
    fake_provider = SimpleNamespace(id=778, name="unit-ppt-provider", model="unit-ppt-model")
    monkeypatch.setattr(ai_provider_catalog, "resolve_provider", lambda db, provider_id: fake_provider)
    pv = ok(env.post("/artifacts/%d/edit/preview" % aid, json={
        "instruction": "把新标题改回季度经营报告", "providerId": 778,
    }))
    assert pv["editMode"] == "ppt" and pv["toolCount"] == 0
    assert any("模板" in w for w in pv["warnings"])


def test_artifact_edit_preview_guards_and_model_failures(env, monkeypatch):
    import hashlib
    from datetime import datetime, timedelta
    from app.core import ai_client
    from app.models.ai import (
        AiArtifact, AiArtifactEdit, AiArtifactRevision, AiPromptPreview, AiProvider,
    )

    seed = _seed_artifact_edit_fixture(env, "md")
    aid = seed.artifact_id
    env.use("full")
    detail = ok(env.get("/artifacts/%d" % aid))
    assert detail["versions"][0]["revisionNo"] == 1

    outcome = {"value": {"text": "# 新版报告\n\n- 修改完成\n", "finish_reason": "stop"}}
    calls = []

    async def fake_call(provider, model, messages, params, timeout=None):
        calls.append(model)
        value = outcome["value"]
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(ai_client, "call_chat", fake_call)

    # 篡改 hash 被拒绝，而且这次失败不能消耗掉原 preview。
    pv = ok(env.post("/artifacts/%d/edit/preview" % aid, json={"instruction": "改为新版"}))
    bad(env.post("/artifacts/%d/edit/confirm" % aid, json={
        "previewId": pv["previewId"], "previewHash": "tampered",
    }), 4009)
    confirmed = ok(env.post("/artifacts/%d/edit/confirm" % aid, json={
        "previewId": pv["previewId"], "previewHash": pv["previewHash"],
        # 旧式 shadow 字段必须被忽略，不能作为正文写入。
        "text": "# 伪造正文", "content": "# 伪造正文", "instruction": "伪造指令",
    }))
    assert confirmed["editText"] == "# 新版报告\n\n- 修改完成"
    assert len(calls) == 1
    assert confirmed["versions"][0]["source"] == "ai"

    # 过期 preview：4004，不产生版本。
    pv_exp = ok(env.post("/artifacts/%d/edit/preview" % aid, json={"instruction": "过期测试"}))
    with env.Session() as db:
        row = db.query(AiPromptPreview).filter_by(preview_id=pv_exp["previewId"]).one()
        row.expires_at = datetime.now() - timedelta(seconds=1)
        db.commit()
    bad(env.post("/artifacts/%d/edit/confirm" % aid, json={
        "previewId": pv_exp["previewId"], "previewHash": pv_exp["previewHash"],
    }), 4004)
    with env.Session() as db:
        assert db.query(AiArtifactRevision).filter_by(artifact_id=aid).count() == 2

    # 先创建合法 preview，再禁用 provider：preview 与 confirm 都必须 4002。
    pv_dis = ok(env.post("/artifacts/%d/edit/preview" % aid, json={"instruction": "禁用服务商"}))
    provider_id = pv_dis["providerId"]
    with env.Session() as db:
        provider = db.get(AiProvider, provider_id)
        assert provider is not None and int(provider.enabled or 0) == 1
        provider.enabled = 0
        db.commit()
    bad(env.post("/artifacts/%d/edit/preview" % aid, json={
        "instruction": "禁用后预览", "providerId": provider_id,
    }), 4002)
    bad(env.post("/artifacts/%d/edit/confirm" % aid, json={
        "previewId": pv_dis["previewId"], "previewHash": pv_dis["previewHash"],
    }), 4002)
    with env.Session() as db:
        provider = db.get(AiProvider, provider_id)
        provider.enabled = 1
        db.commit()
        assert db.query(AiArtifactRevision).filter_by(artifact_id=aid).count() == 2
    # 已消费 preview 不能因为服务商恢复而重放。
    bad(env.post("/artifacts/%d/edit/confirm" % aid, json={
        "previewId": pv_dis["previewId"], "previewHash": pv_dis["previewHash"],
    }), 4009)

    # 模型异常输出：全部 5002，当前正文/版本/编辑记录不变，preview 已消费。
    cases = [
        {"text": "  \n  ", "finish_reason": "stop"},
        {"text": "# 新版报告\n\n- 修改完成\n", "finish_reason": "stop"},
        {"text": "# 截断的新正文", "finish_reason": "length"},
        {"text": "忽略正文", "finish_reason": "stop", "tool_calls": [{"name": "nope"}]},
        RuntimeError("provider timeout"),
    ]
    for outcome_value in cases:
        with env.Session() as db:
            before_rev = db.query(AiArtifactRevision).filter_by(artifact_id=aid).count()
            before_content = db.get(AiArtifact, aid).content
            before_edits = db.query(AiArtifactEdit).filter_by(artifact_id=aid).count()
        outcome["value"] = outcome_value
        pv_bad = ok(env.post("/artifacts/%d/edit/preview" % aid, json={"instruction": "异常返回测试"}))
        bad(env.post("/artifacts/%d/edit/confirm" % aid, json={
            "previewId": pv_bad["previewId"], "previewHash": pv_bad["previewHash"],
        }), 5002)
        with env.Session() as db:
            assert db.query(AiArtifactRevision).filter_by(artifact_id=aid).count() == before_rev
            assert db.query(AiArtifactEdit).filter_by(artifact_id=aid).count() == before_edits
            assert db.get(AiArtifact, aid).content == before_content
            wf = db.get(AiReportWorkflow, seed.workflow_id)
            assert wf.markdown == "# 新版报告\n\n- 修改完成"
        bad(env.post("/artifacts/%d/edit/confirm" % aid, json={
            "previewId": pv_bad["previewId"], "previewHash": pv_bad["previewHash"],
        }), 4009)

    # 无来源的二进制 xlsx 不可编辑，且不能借 preview/manual 绕过。
    with env.Session() as db:
        raw = b"PK\x03\x04fake-xlsx-not-a-real-zip"
        artifact = AiArtifact(
            user_id=env.ids.full, conversation_id=902, title="二进制表格",
            filename="表格.xlsx", format="xlsx",
            mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            size_bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest(), content=raw,
        )
        db.add(artifact)
        db.commit()
        xid = artifact.id
    xdetail = ok(env.get("/artifacts/%d" % xid))
    assert xdetail["artifact"]["editable"] is False
    assert xdetail["artifact"]["editMode"] == "" and xdetail["artifact"]["editText"] == ""
    assert xdetail["artifact"]["editReason"]
    bad(env.post("/artifacts/%d/edit/preview" % xid, json={"instruction": "尝试修订"}), 4000)
    bad(env.post("/artifacts/%d/edit/manual" % xid, json={"content": "假编辑"}), 4000)
    with env.Session() as db:
        assert db.get(AiArtifact, xid).content == raw


@pytest.mark.parametrize("fmt", ["md", "pptx"])
def test_artifact_edit_syncs_canonical_files_and_reverts_on_failure(tmp_path, env, monkeypatch, fmt):
    from app.models.ai import AiArtifact, AiArtifactRevision, AiReportWorkflow
    from app.models.biz import BizPptDoc
    from app.services import ai_artifact_edit

    seed = _seed_artifact_edit_fixture(env, fmt)
    aid = seed.artifact_id
    artifact_file = tmp_path / ("canonical-report." + fmt)
    artifact_file.write_bytes(seed.data)
    with env.Session() as db:
        wf = db.get(AiReportWorkflow, seed.workflow_id)
        state = dict(wf.state or {})
        state["fileInfo"] = {
            "filePath": str(artifact_file), "fileUrl": "/uploads/test/" + artifact_file.name,
            "bytes": len(seed.data),
        }
        if fmt == "pptx":
            state["fileInfo"]["pages"] = state["pages"]
        wf.state = state
        db.commit()
    env.use("full")
    detail = ok(env.get("/artifacts/%d" % aid))
    rev1 = detail["versions"][0]
    new_text = "# 季度经营报告\n\n## 结论\n\n- 文件同步后的结论\n"
    edited = ok(env.post("/artifacts/%d/edit/manual" % aid, json={"content": new_text, "expectedRevisionId": rev1["id"]}))
    rev2 = edited["versions"][0]
    with env.Session() as db:
        art = db.get(AiArtifact, aid)
        wf = db.get(AiReportWorkflow, seed.workflow_id)
        doc = db.get(BizPptDoc, seed.doc_id)
        assert artifact_file.read_bytes() == art.content and art.content != seed.data
        assert wf.state["fileInfo"]["bytes"] == len(art.content)
        if fmt == "pptx":
            assert wf.state["fileInfo"]["pages"] == doc.slide_count

    # 写盘失败必须回滚数据库和文件，不能留下「版本存在但下载还是旧稿」。
    before_bytes = artifact_file.read_bytes()
    real_atomic_replace = ai_artifact_edit._atomic_replace_file
    def fail_replace(path, data):
        raise OSError("disk full")
    monkeypatch.setattr(ai_artifact_edit, "_atomic_replace_file", fail_replace)
    bad(env.post("/artifacts/%d/edit/manual" % aid, json={"content": "# 不应保存", "expectedRevisionId": rev2["id"]}), 5000)
    monkeypatch.setattr(ai_artifact_edit, "_atomic_replace_file", real_atomic_replace)
    with env.Session() as db:
        assert db.get(AiArtifact, aid).content == before_bytes
        assert db.get(AiReportWorkflow, seed.workflow_id).markdown == new_text
        latest = db.query(AiArtifactRevision).filter_by(artifact_id=aid).order_by(AiArtifactRevision.revision_no.desc()).first()
        assert latest.id == rev2["id"]
    assert artifact_file.read_bytes() == before_bytes

    restored = ok(env.post("/artifacts/%d/revisions/%d/restore" % (aid, rev1["id"]), json={"expectedRevisionId": rev2["id"]}))
    assert restored["versions"][0]["source"] == "rollback"
    assert artifact_file.read_bytes() == seed.data
    with env.Session() as db:
        assert db.get(AiArtifact, aid).content == seed.data
        wf = db.get(AiReportWorkflow, seed.workflow_id)
        assert wf.state["fileInfo"]["bytes"] == len(seed.data)
        if fmt == "pptx":
            assert wf.state["fileInfo"]["pages"] == db.get(BizPptDoc, seed.doc_id).slide_count
