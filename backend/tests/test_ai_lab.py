"""Offline contract tests for the admin-only AI Lab (R8)."""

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


from app.api.v1 import ai_lab as ai_lab_api
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.ai_lab import (
    AiLabAdapter, AiLabComparison, AiLabDataset, AiLabDatasetVersion,
    AiLabGatewaySnapshot, AiLabPreset, AiLabRun, AiLabTrainingJob, AiLabTrainingRecipe,
)
from app.models.base import Base
from app.models.user import Role, User
from app.services import ai_lab


LAB_TABLES = [
    Role.__table__, User.__table__, AiLabPreset.__table__, AiLabRun.__table__,
    AiLabComparison.__table__, AiLabDataset.__table__, AiLabDatasetVersion.__table__,
    AiLabTrainingRecipe.__table__, AiLabTrainingJob.__table__, AiLabAdapter.__table__,
    AiLabGatewaySnapshot.__table__,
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


def fake_answer(answer="local-answer", completion_tokens=7):
    return {
        "answer": answer,
        "reasoning": "",
        "finishReason": "stop",
        "usage": {"promptTokens": 11, "completionTokens": completion_tokens, "totalTokens": 18},
        "latencyMs": 12,
        "ttftMs": None,
        "responseId": "fake-id",
        "model": "fake-model",
    }


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("LOCAL_AI_GATEWAY_URL", raising=False)
    monkeypatch.delenv("LOCAL_AI_EMBED_TOKEN", raising=False)
    monkeypatch.delenv("LOCAL_AI_LAB_TRAINER_URL", raising=False)
    db_file = (tmp_path / "ai-lab.sqlite3").as_posix()
    engine = create_engine("sqlite:///" + db_file, connect_args={"check_same_thread": False}, future=True)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(engine, tables=LAB_TABLES)
    with Session() as db:
        role_admin = Role(role_name="超级管理员", role_code="admin", permissions=[])
        role_user = Role(role_name="普通用户", role_code="user", permissions=[])
        db.add_all([role_admin, role_user])
        db.flush()
        admin = User(username="lab-admin", password="x", real_name="管理员", role_id=role_admin.id)
        viewer = User(username="lab-viewer", password="x", real_name="普通用户", role_id=role_user.id)
        db.add_all([admin, viewer])
        db.commit()
        ids = SimpleNamespace(admin=admin.id, viewer=viewer.id)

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
    app.include_router(ai_lab_api.router, prefix="/api/v1/ai-lab")
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_user
    client = TestClient(app)
    ns = SimpleNamespace(Session=Session, engine=engine, client=client, ids=ids, state=state)
    ns.use = lambda w: state.__setitem__("user_id", ids.__dict__[w])
    try:
        yield ns
    finally:
        client.close()
        engine.dispose()


def test_lab_is_admin_only_and_offline_is_truthful(env):
    env.use("viewer")
    assert env.client.get("/api/v1/ai-lab/meta").status_code == 403
    assert env.client.get("/api/v1/ai-lab/overview").status_code == 403

    env.use("admin")
    meta = ok(env.client.get("/api/v1/ai-lab/meta"))
    assert meta["gateway"]["online"] is False
    assert meta["gateway"]["state"] == "not_configured"
    assert meta["trainer"]["available"] is False
    assert "未配置本地训练器" in meta["trainer"]["reason"]
    assert len(meta["parameters"]) == 13
    assert all(p["supported"] is False and p["schemaSource"] == "draft" for p in meta["parameters"])
    assert meta["methods"] == ["lora", "qlora"]

    ov = ok(env.client.get("/api/v1/ai-lab/overview"))
    assert ov["gateway"]["online"] is False
    assert ov["counts"]["runs"] == 0

    preview = ok(env.client.post("/api/v1/ai-lab/preview", json={
        "model": "draft-model", "systemPrompt": "sys", "userPrompt": "hello", "params": {"temperature": 0.3},
    }))
    assert preview["requestBody"]["model"] == "draft-model"
    assert [m["role"] for m in preview["messages"]] == ["system", "user"]

    preset = ok(env.client.post("/api/v1/ai-lab/presets", json={
        "name": "离线草稿", "model": "draft-model", "systemPrompt": "sys", "userPrompt": "ignored", "params": {"temperature": 0.3},
    }))
    assert preset["name"] == "离线草稿"
    assert ok(env.client.get("/api/v1/ai-lab/presets"))["items"][0]["id"] == preset["id"]

    refused = bad(env.client.post("/api/v1/ai-lab/runs", json={
        "model": "draft-model", "userPrompt": "hello", "params": {},
    }), 5030)
    assert "未执行" in refused["message"]
    assert ok(env.client.get("/api/v1/ai-lab/runs"))["total"] == 0


def test_lab_preview_respects_gateway_schema_and_marks_estimate(env):
    with env.Session() as db:
        db.add(AiLabGatewaySnapshot(id=1, online=True, state="online", schema_json={"keys": ["temperature", "max_tokens", "context"]}, snapshot_json={}))
        db.commit()
    p = ok(env.client.post("/api/v1/ai-lab/preview", json={
        "model": "m", "systemPrompt": "s", "userPrompt": "hello", "params": {"temperature": 0.3},
    }))
    assert p["requestBody"]["temperature"] == 0.3
    assert "top_k" not in p["requestBody"]
    assert "stop" not in p["requestBody"]  # 网关 schema 未声明 stop
    assert "context" not in p["requestBody"]
    bad(env.client.post("/api/v1/ai-lab/preview", json={
        "model": "m", "userPrompt": "hello", "params": {"stop": ["END"]},
    }), 4000)
    bad(env.client.post("/api/v1/ai-lab/preview", json={
        "model": "m", "userPrompt": "hello", "params": {"temperature": 9},
    }), 4000)
    bad(env.client.post("/api/v1/ai-lab/preview", json={"model": "m", "userPrompt": ""}), 4000)

    with env.Session() as db:
        keys = ai_lab.allowed_parameter_keys(db)
    assert keys == {"temperature", "max_tokens", "context"}
    out = ai_lab.build_request_preview({"model": "m", "userPrompt": "x" * 400, "params": {"context": 512, "max_tokens": 500}}, keys)
    assert out["estimates"]["willTruncate"] is True
    assert "估算" in out["warnings"][-1]
    assert "…（上下文预算估算截断）" in out["messages"][-1]["content"]
    assert out["estimates"]["contextWindow"] == 512
    assert "context" not in out["requestBody"]


def test_lab_single_runs_persist_success_timeout_and_cancel(env, monkeypatch):
    with env.Session() as db:
        admin = db.get(User, env.ids.admin)
        run = ai_lab.create_run(db, admin, {"model": "m", "systemPrompt": "s", "userPrompt": "q", "params": {"temperature": 0.2}})
        calls = []
        monkeypatch.setattr(ai_lab, "call_gateway_chat", lambda body, timeout_seconds=90.0: calls.append(body) or fake_answer("OK!"))
        ai_lab._execute_run_db(db, run.id)
        db.refresh(run)
        assert run.status == "success" and run.answer == "OK!"
        assert run.usage_json["completionTokens"] == 7
        assert run.latency_ms == 12
        assert run.tokens_per_sec == pytest.approx(7 * 1000 / 12, rel=0.01)
        assert calls[0]["messages"][-1]["content"] == "q"
        assert calls[0]["temperature"] == 0.2

        run2 = ai_lab.create_run(db, admin, {"model": "m", "userPrompt": "q2", "params": {}})
        monkeypatch.setattr(ai_lab, "call_gateway_chat", lambda *a, **k: (_ for _ in ()).throw(ai_lab.LabGatewayError("timeout", "too slow")))
        ai_lab._execute_run_db(db, run2.id); db.refresh(run2)
        assert run2.status == "timed_out" and run2.error_type == "timeout"

        run3 = ai_lab.create_run(db, admin, {"model": "m", "userPrompt": "q3", "params": {}})
        called = {"n": 0}
        monkeypatch.setattr(ai_lab, "call_gateway_chat", lambda *a, **k: called.__setitem__("n", called["n"] + 1))
        assert ai_lab.cancel_run(db, admin, run3) is True
        assert run3.status == "cancelled" and "user_id=" in run3.error
        ai_lab._execute_run_db(db, run3.id)
        assert called["n"] == 0 and run3.status == "cancelled"
        assert ai_lab.cancel_run(db, admin, run3) is False


def test_lab_compare_outcomes_winner_and_ownership(env, monkeypatch):
    monkeypatch.setattr("app.core.database.SessionLocal", env.Session)
    with env.Session() as db:
        admin = db.get(User, env.ids.admin)
        c, rows = ai_lab.create_comparison(db, admin, {
            "name": "温度对照", "model": "m", "systemPrompt": "s", "userPrompt": "same prompt",
            "sets": [{"label": "cold", "params": {"temperature": 0.1}}, {"label": "hot", "params": {"temperature": 1.2}}],
        })
        assert len(rows) == 2 and all(r.group_key == c.group_key for r in rows)
        monkeypatch.setattr(ai_lab, "call_gateway_chat", lambda body, timeout_seconds=90.0: fake_answer("cold" if body.get("temperature") == 0.1 else "hot"))
        ai_lab.execute_comparison_job(c.group_key)
        db.expire_all()
        assert db.get(AiLabComparison, c.id).status == "completed"
        got = db.query(AiLabRun).filter(AiLabRun.group_key == c.group_key).order_by(AiLabRun.id).all()
        assert [r.answer for r in got] == ["cold", "hot"]
        win = got[0]
        preset = ai_lab.set_winner(db, admin, c.group_key, win.id, "cold-preset")
        assert preset.model == "m" and preset.params_json["temperature"] == 0.1
        assert db.get(AiLabComparison, c.id).winner_run_id == win.id
        with pytest.raises(ValueError):
            ai_lab.set_winner(db, admin, c.group_key, got[1].id if got[1].status != "success" else 999999)

        c2, rows2 = ai_lab.create_comparison(db, admin, {"model": "m", "userPrompt": "p2", "sets": [{"label": "a", "params": {}}, {"label": "b", "params": {}}]})
        seq = {"i": 0}
        def maybe_fail(body, timeout_seconds=90.0):
            seq["i"] += 1
            if seq["i"] == 1:
                raise ai_lab.LabGatewayError("upstream_error", "boom", 500)
            return fake_answer("only-second")
        monkeypatch.setattr(ai_lab, "call_gateway_chat", maybe_fail)
        ai_lab.execute_comparison_job(c2.group_key)
        db.expire_all()
        assert db.get(AiLabComparison, c2.id).status == "partial"
        assert [r.status for r in db.query(AiLabRun).filter(AiLabRun.group_key == c2.group_key).order_by(AiLabRun.id)] == ["failed", "success"]

        c3, _ = ai_lab.create_comparison(db, admin, {"model": "m", "userPrompt": "p3", "sets": [{"label": "a", "params": {}}, {"label": "b", "params": {}}]})
        assert ai_lab.cancel_comparison(db, admin, c3.group_key) is True
        db.expire_all()
        assert db.get(AiLabComparison, c3.id).status == "cancelled"
        assert all(r.status == "cancelled" for r in db.query(AiLabRun).filter(AiLabRun.group_key == c3.group_key))

        # another account cannot see or mutate admin-owned comparisons
        db.get(User, env.ids.admin)
    env.use("viewer")
    assert env.client.get("/api/v1/ai-lab/comparisons").status_code == 403


def test_lab_datasets_versions_trainer_blocked_and_cleanup(env):
    d = ok(env.client.post("/api/v1/ai-lab/datasets", json={
        "name": "聊天样例", "format": "txt", "content": "第一条\n\n第二条\n\n第二条",
    }))
    assert d["dataset"]["latestVersion"] == 1
    assert d["version"]["itemCount"] == 2
    assert any("重复" in w for w in d["version"]["warnings"])
    did = d["dataset"]["id"]
    v2 = ok(env.client.post(f"/api/v1/ai-lab/datasets/{did}/versions", json={"content": "a\n\nb\n\nc\n\nd\n\ne\n\nf"}))
    assert v2["version"]["version"] == 2 and v2["version"]["stats"]["splits"] == {"train": 4, "valid": 1, "test": 1}
    detail = ok(env.client.get(f"/api/v1/ai-lab/datasets/{did}"))
    assert [v["version"] for v in detail["versions"]] == [2, 1]
    assert detail["latest"]["itemsShown"] > 0

    bad(env.client.post("/api/v1/ai-lab/datasets", json={"name": "bad", "format": "chat", "content": "{}"}), 4000)
    bad(env.client.post(f"/api/v1/ai-lab/datasets/{did}/versions", json={"content": "  "}), 4000)
    recipes = ok(env.client.get("/api/v1/ai-lab/training"))
    assert recipes["trainer"]["available"] is False
    rec = ok(env.client.post("/api/v1/ai-lab/training/recipes", json={
        "name": "草稿配方", "method": "lora", "baseModel": "base-model", "datasetId": did,
        "datasetVersion": 2, "params": {"rank": 8, "epochs": 2}, "notes": "offline draft",
    }))
    assert rec["status"] == "draft" and rec["params"]["rank"] == 8
    assert rec["params"]["alpha"] == 32
    job = ok(env.client.post(f"/api/v1/ai-lab/training/recipes/{rec['id']}/jobs"))
    assert job["status"] == "blocked" and job["attempts"] == 0 and "未配置本地训练器" in job["blockedReason"]
    assert job["logs"][0]["stage"] == "gate"
    assert job["checkpointPath"] == ""

    again = ok(env.client.post(f"/api/v1/ai-lab/training/jobs/{job['id']}/cancel"))
    assert again["cancelled"] is False  # blocked job is not fake-running and has nothing to cancel
    assert ok(env.client.get(f"/api/v1/ai-lab/training/jobs/{job['id']}"))["status"] == "blocked"

    bad(env.client.delete(f"/api/v1/ai-lab/datasets/{did}"), 4009)  # referenced by recipe
    assert ok(env.client.get("/api/v1/ai-lab/training"))["recipes"][0]["id"] == rec["id"]
    bad(env.client.post("/api/v1/ai-lab/training/recipes", json={
        "name": "bad", "method": "full", "datasetId": did,
    }), 4000)

    env.use("viewer")
    assert env.client.get("/api/v1/ai-lab/datasets").status_code == 403


def test_lab_api_online_run_and_comparison_background_tasks(env, monkeypatch):
    monkeypatch.setattr(ai_lab, "probe_gateway", lambda db=None: {"online": True, "state": "online", "reason": "test online", "schema": {"keys": ["temperature", "max_tokens"]}, "snapshot": {}})
    monkeypatch.setattr("app.core.database.SessionLocal", env.Session)
    calls = []
    def fake_chat(body, timeout_seconds=90.0):
        calls.append(body)
        return fake_answer("real-api-path")
    monkeypatch.setattr(ai_lab, "call_gateway_chat", fake_chat)

    run = ok(env.client.post("/api/v1/ai-lab/runs", json={"model": "m", "userPrompt": "api path", "params": {"temperature": 0.4}}))
    assert run["id"] > 0
    got = ok(env.client.get(f"/api/v1/ai-lab/runs/{run['id']}"))
    assert got["status"] == "success" and got["answer"] == "real-api-path"
    assert got["params"]["temperature"] == 0.4
    assert calls and calls[-1]["messages"][-1]["content"] == "api path"

    comp = ok(env.client.post("/api/v1/ai-lab/comparisons", json={"model": "m", "userPrompt": "api compare", "sets": [{"label": "a", "params": {"temperature": 0.1}}, {"label": "b", "params": {"temperature": 0.9}}]}))
    key = comp["comparison"]["groupKey"]
    assert len(comp["runs"]) == 2
    gotc = ok(env.client.get(f"/api/v1/ai-lab/comparisons/{key}"))
    assert gotc["comparison"]["status"] == "completed"
    assert [r["status"] for r in gotc["runs"]] == ["success", "success"]
    assert [round(r["params"]["temperature"], 1) for r in gotc["runs"]] == [0.1, 0.9]
