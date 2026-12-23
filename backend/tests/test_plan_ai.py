"""Frozen preview → confirmed draft → selective apply → undo tests for annual-plan AI (R11)."""

import json
from datetime import date
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker


@compiles(JSONB, "sqlite")
def _jsonb_to_sqlite(element, compiler, **kw):
    return "JSON"


from app.api.v1 import plan as plan_api
from app.api.v1 import ai as ai_api
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.ai import AiConfig, AiPromptPreview, AiProvider, AiUsage
from app.models.base import Base
from app.models.biz import BizDaily, BizPlan
from app.models.plan_ai import PlanAiDraft
from app.models.user import Role, User


PLAN_TABLES = [
    Role.__table__, User.__table__, BizDaily.__table__, BizPlan.__table__,
    AiProvider.__table__, AiConfig.__table__, AiPromptPreview.__table__,
    AiUsage.__table__, PlanAiDraft.__table__,
]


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


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_file = (tmp_path / "plan-ai.sqlite3").as_posix()
    engine = create_engine("sqlite:///" + db_file, connect_args={"check_same_thread": False}, future=True)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(engine, tables=PLAN_TABLES)
    with Session() as db:
        admin_role = Role(role_name="超级管理员", role_code="admin", permissions=[])
        viewer_role = Role(role_name="计划只读", role_code="plan_viewer", permissions=["work.plan.view"])
        db.add_all([admin_role, viewer_role])
        db.flush()
        admin = User(username="plan-admin", password="x", real_name="管理员", role_id=admin_role.id)
        viewer = User(username="plan-viewer", password="x", real_name="只读用户", role_id=viewer_role.id)
        db.add_all([admin, viewer])
        db.flush()
        prov = AiProvider(name="Plan Test Provider", base_url="https://plan.example.test/v1", api_key="test",
                          protocol="openai", model="plan-model", enabled=1, is_default=1,
                          models_json=json.dumps(["plan-model", "alt-model"]))
        db.add(prov)
        db.commit()
        ids = SimpleNamespace(admin=admin.id, viewer=viewer.id, provider=prov.id)

    state = {"user_id": ids.admin}

    def override_get_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    def override_user():
        with Session() as db:
            return db.get(User, state["user_id"])

    app = FastAPI()
    app.include_router(plan_api.router, prefix="/api/v1/plan")
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_user
    client = TestClient(app)
    ns = SimpleNamespace(Session=Session, engine=engine, client=client, ids=ids, state=state)
    ns.use = lambda who: state.__setitem__("user_id", ids.__dict__[who])
    try:
        yield ns
    finally:
        client.close()
        engine.dispose()


def seed_plan_data(env):
    with env.Session() as db:
        db.add_all([
            BizPlan(year=2026, month=1, category="工作计划", title="已完成项目", result="完成",
                    goal="上线", node_estimate="Q1", difficulty="中"),
            BizPlan(year=2026, month=2, category="工作计划", title="尚未完成项目", result="未开始",
                    goal="继续", node_estimate="Q2", difficulty="高"),
            BizPlan(year=2027, month=1, category="工作计划", title="已有年度项", result="未开始",
                    goal="旧目标", node_estimate="旧节点", difficulty="低"),
            BizPlan(year=2027, month=2, category="工作计划", title="保持项", result="未开始",
                    goal="保持目标", node_estimate="二月", difficulty="中"),
            BizDaily(user_id=1, work_date=date(2026, 3, 1), project="项目甲", content="实现规划功能",
                     work_type="开发", actual_hours=3.5, rest_hours=0),
            BizDaily(user_id=1, work_date=date(2026, 3, 2), project="项目乙", content="修复缺陷",
                     work_type="修复", actual_hours=1.5, rest_hours=0),
        ])
        db.commit()


def preview(env, kind="generate", year=2027, source_year=2026, model="plan-model", **extra):
    body = {"kind": kind, "year": year, "sourceYear": source_year,
            "providerId": env.ids.provider, "model": model}
    body.update(extra)
    return ok(env.client.post("/api/v1/plan/ai/preview", json=body))


def fake_upstream(monkeypatch, items, calls=None):
    async def fake(provider, payload):
        if calls is not None:
            calls.append(payload)
        return json.dumps(items, ensure_ascii=False), {
            "prompt_tokens": 11, "completion_tokens": 22, "total_tokens": 33,
        }

    monkeypatch.setattr(ai_api, "_upstream_chat", fake)


def confirm(env, p, mode="plan_generate"):
    return env.client.post("/api/v1/plan/ai/confirm", json={
        "previewId": p["previewId"], "previewHash": p["previewHash"], "mode": mode,
    })


def test_plan_ai_preview_confirm_is_immutable_and_non_destructive(env, monkeypatch):
    seed_plan_data(env)
    p = preview(env)
    assert p["mode"] == "plan_generate"
    assert p["engine"] == "plan-ai"
    assert p["providerName"] == "Plan Test Provider" and p["model"] == "plan-model"
    assert p["allowedToolNames"] == [] and p["tools"] == [] and p["toolCount"] == 0
    assert p["messageCount"] == 2 and len(p["messages"]) == 2
    assert p["messages"][0]["role"] == "system" and p["messages"][1]["role"] == "user"
    assert "2026" in p["messages"][1]["content"] and "项目甲" in p["messages"][1]["content"]
    assert p["plan"]["year"] == 2027 and p["plan"]["sourceYear"] == 2026
    assert p["plan"]["workRecords"] == 2 and p["plan"]["planCount"] == 2
    assert p["params"].get("temperature") is not None
    assert p["params"].get("max_tokens") == 4096

    with env.Session() as db:
        assert db.query(PlanAiDraft).count() == 0
        assert db.query(BizPlan).count() == 4
        frozen = db.query(AiPromptPreview).filter(AiPromptPreview.preview_id == p["previewId"]).one()
        assert frozen is not None and frozen.used_at is None
        assert frozen.snapshot["digest"]["上一年度"] == 2026

    calls = []
    items = [
        {"month": 4, "category": "学习计划", "title": "新年度计划", "goal": "新目标",
         "node_estimate": "四月", "difficulty": "中", "reason": "补齐能力"},
        {"month": 3, "category": "学习计划", "title": "已有年度项", "goal": "新目标",
         "node_estimate": "新节点", "difficulty": "中", "reason": "更新安排"},
        {"month": 2, "category": "工作计划", "title": "保持项", "goal": "保持目标",
         "node_estimate": "二月", "difficulty": "中", "reason": "保持不变"},
    ]
    fake_upstream(monkeypatch, items, calls)

    bad(env.client.post("/api/v1/plan/ai/confirm", json={
        "previewId": p["previewId"], "previewHash": "wrong", "mode": "plan_generate"}), 4009)
    bad(env.client.post("/api/v1/plan/ai/confirm", json={
        "previewId": p["previewId"], "previewHash": p["previewHash"], "mode": "plan_advice"}), 4009)

    d = ok(confirm(env, p))
    assert d["status"] == "draft" and d["counts"] == {"new": 1, "update": 1, "keep": 1}
    assert d["beforeCount"] == 2
    assert d["warnings"] and d["digest"]["上一年度"] == 2026
    actions = {it["title"]: it["action"] for it in d["items"]}
    assert actions == {"新年度计划": "new", "已有年度项": "update", "保持项": "keep"}
    assert len(calls) == 1 and calls[0]["model"] == "plan-model"
    assert calls[0]["messages"][0]["role"] == "system"

    with env.Session() as db:
        assert db.query(PlanAiDraft).count() == 1
        assert db.query(BizPlan).filter(BizPlan.year == 2027).count() == 2
        old = db.query(BizPlan).filter_by(year=2027, title="已有年度项").one()
        assert old.goal == "旧目标"
        assert db.query(AiUsage).filter(AiUsage.scene == "plan").count() == 1

    bad(confirm(env, p), 4009)
    detail = ok(env.client.get(f"/api/v1/plan/ai/drafts/{d['id']}"))
    assert detail["beforeSnapshot"] and len(detail["beforeSnapshot"]) == 2

    env.use("viewer")
    bad(env.client.get(f"/api/v1/plan/ai/drafts/{d['id']}"), 4004)
    assert env.client.post(f"/api/v1/plan/ai/drafts/{d['id']}/apply", json={"itemKeys": ["i0"]}).status_code == 403


def test_plan_ai_selective_apply_undo_and_edit_guard(env, monkeypatch):
    seed_plan_data(env)
    items = [
        {"month": 4, "category": "学习计划", "title": "新年度计划", "goal": "新目标",
         "node_estimate": "四月", "difficulty": "中", "reason": "补齐能力"},
        {"month": 3, "category": "学习计划", "title": "已有年度项", "goal": "新目标",
         "node_estimate": "新节点", "difficulty": "中", "reason": "更新安排"},
        {"month": 2, "category": "工作计划", "title": "保持项", "goal": "保持目标",
         "node_estimate": "二月", "difficulty": "中", "reason": "保持不变"},
    ]
    fake_upstream(monkeypatch, items)
    d = ok(confirm(env, preview(env)))
    by_action = {it["action"]: it for it in d["items"]}
    chosen = [by_action["new"]["key"], by_action["update"]["key"]]
    assert "keep" not in chosen

    applied = ok(env.client.post(f"/api/v1/plan/ai/drafts/{d['id']}/apply", json={"itemKeys": chosen}))
    assert applied["status"] == "applied" and applied["applied"] == {"created": 1, "updated": 1}
    with env.Session() as db:
        rows = db.query(BizPlan).filter(BizPlan.year == 2027).order_by(BizPlan.id).all()
        assert len(rows) == 3
        new = next(r for r in rows if r.title == "新年度计划")
        upd = next(r for r in rows if r.title == "已有年度项")
        assert new.result == "未开始" and new.remark == "AI 草案，经用户确认后应用"
        assert upd.goal == "新目标" and upd.month == 3 and upd.node_estimate == "新节点"
        assert any(r.title == "保持项" and r.goal == "保持目标" for r in rows)
        assert db.query(BizPlan).filter(BizPlan.title == "保持项").one().goal == "保持目标"

    undone = ok(env.client.post(f"/api/v1/plan/ai/drafts/{d['id']}/undo", json={}))
    assert undone["status"] == "undone" and undone["restored"] == 1 and undone["removed"] == 1
    with env.Session() as db:
        rows = db.query(BizPlan).filter(BizPlan.year == 2027).order_by(BizPlan.id).all()
        assert len(rows) == 2 and all(r.title != "新年度计划" for r in rows)
        old = next(r for r in rows if r.title == "已有年度项")
        assert old.goal == "旧目标" and old.month == 1 and old.node_estimate == "旧节点"
    bad(env.client.post(f"/api/v1/plan/ai/drafts/{d['id']}/apply", json={"itemKeys": chosen}), 4009)

    # A second draft: apply a new row, manually edit it, then undo must refuse.
    fake_upstream(monkeypatch, [{"month": 7, "category": "工作计划", "title": "会被手动改的计划",
                                 "goal": "待办", "node_estimate": "七月", "difficulty": "低"}])
    d2 = ok(confirm(env, preview(env)))
    it = d2["items"][0]
    ok(env.client.post(f"/api/v1/plan/ai/drafts/{d2['id']}/apply", json={"itemKeys": [it["key"]]}))
    with env.Session() as db:
        row = db.query(BizPlan).filter_by(year=2027, title="会被手动改的计划").one()
        row.goal = "用户手工改过"
        db.commit()
        row_id = row.id
    res = bad(env.client.post(f"/api/v1/plan/ai/drafts/{d2['id']}/undo", json={}), 4009)
    assert "手动修改" in res.get("message", "")
    with env.Session() as db:
        assert db.get(BizPlan, row_id).goal == "用户手工改过"
        assert db.get(PlanAiDraft, d2["id"]).status == "applied"


def test_plan_ai_legacy_direct_routes_are_retired_and_inputs_are_validated(env):
    seed_plan_data(env)
    for path in ("/api/v1/plan/ai", "/api/v1/plan/adopt", "/api/v1/plan/ai-generate"):
        res = bad(env.client.post(path, json={"year": 2027, "sourceYear": 2026, "items": []}), 410)
        assert "停用" in res.get("message", "")
    with env.Session() as db:
        assert db.query(PlanAiDraft).count() == 0
        assert db.query(BizPlan).count() == 4

    bad(env.client.post("/api/v1/plan/ai/preview", json={"kind": "x", "year": 2027}), 4000)
    bad(env.client.post("/api/v1/plan/ai/preview", json={
        "kind": "generate", "year": 2027, "providerId": env.ids.provider, "model": "not-a-model"}), 4003)

    env.use("viewer")
    v = ok(env.client.post("/api/v1/plan/ai/preview", json={
        "kind": "generate", "year": 2027, "providerId": env.ids.provider, "model": "plan-model"}))
    assert v["mode"] == "plan_generate"
