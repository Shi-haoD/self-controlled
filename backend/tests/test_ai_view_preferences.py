"""Display preference interpretation: whitelist, frozen preview gate, usage and per-user isolation."""
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from app.api.v1 import ai_view as ai_view_api
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.ai import AiPromptPreview, AiUsage
from app.models.ai_view import AiViewPreference
from app.models.base import Base
from app.models.user import Role, User
from app.core import ai_client
from app.services import ai_provider_catalog, ai_prompt_preview, ai_view_preferences

@compiles(JSONB, "sqlite")
def _jsonb_to_sqlite(element, compiler, **kw):
    return "JSON"


TABLES = [Role.__table__, User.__table__, AiPromptPreview.__table__, AiUsage.__table__, AiViewPreference.__table__]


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
    engine = create_engine("sqlite:///" + (tmp_path / "view-prefs.sqlite3").as_posix(),
                           connect_args={"check_same_thread": False}, future=True)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(engine, tables=TABLES)
    with Session() as db:
        role = Role(role_name="viewer", role_code="viewer", permissions=[])
        db.add(role); db.flush()
        alice = User(username="prefs-alice", password="x", real_name="Alice", role_id=role.id)
        bob = User(username="prefs-bob", password="x", real_name="Bob", role_id=role.id)
        db.add_all([alice, bob]); db.commit()
        ids = SimpleNamespace(alice=alice.id, bob=bob.id)
    state = {"user": ids.alice}
    calls = {"chat": []}
    answer = {"text": "{\"reply\":\"字号和行距已调整\",\"prefs\":{\"fontSize\":18,\"lineHeight\":2.1}}"}

    async def fake_chat(provider, model, messages, params, timeout=None, **kwargs):
        calls["chat"].append({"provider": provider.name, "model": model, "messages": messages, "params": params, "timeout": timeout})
        if isinstance(answer.get("text"), Exception):
            raise answer["text"]
        return {"text": answer["text"], "usage": {"prompt_tokens": 111, "completion_tokens": 22, "total_tokens": 133}}

    monkeypatch.setattr(ai_client, "call_chat", fake_chat)
    monkeypatch.setattr(ai_provider_catalog, "resolve_provider",
                        lambda db, provider_id=None: SimpleNamespace(id=7, name="DeepSeek", model="deepseek-chat"))

    def override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    def override_user():
        with Session() as db:
            return db.get(User, state["user"])

    app = FastAPI()
    app.include_router(ai_view_api.router, prefix="/api/v1/ai")
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    client = TestClient(app)
    ns = SimpleNamespace(Session=Session, client=client, ids=ids, calls=calls, answer=answer)
    ns.use = lambda name: state.__setitem__("user", ids.__dict__[name])
    try:
        yield ns
    finally:
        client.close(); engine.dispose()


def test_defaults_validation_persistence_and_user_isolation(env):
    state = ok(env.client.get("/api/v1/ai/view-preferences"))
    assert state["prefs"] == {"fontSize": 15, "lineHeight": 1.85, "paperWidth": "normal",
                              "density": "comfortable", "tocVisible": True, "theme": "default"}
    assert state["history"] == [] and len(state["suggestions"]) == 6
    saved = ok(env.client.put("/api/v1/ai/view-preferences", json={"prefs": {"fontSize": 18, "lineHeight": 2.1, "theme": "warm", "tocVisible": False}}))
    assert saved["prefs"]["fontSize"] == 18 and saved["prefs"]["theme"] == "warm" and saved["prefs"]["tocVisible"] is False
    assert saved["prefs"]["density"] == "comfortable"
    assert ok(env.client.get("/api/v1/ai/view-preferences"))["prefs"]["fontSize"] == 18
    bad(env.client.put("/api/v1/ai/view-preferences", json={"prefs": {"fontSize": 40}}), 4000)
    bad(env.client.put("/api/v1/ai/view-preferences", json={"prefs": {"dangerous": "x"}}), 4000)
    bad(env.client.put("/api/v1/ai/view-preferences", json={"prefs": "nope"}), 4000)
    bad(env.client.get("/api/v1/ai/view-preferences?page=admin_panel"), 4000)
    assert ok(env.client.get("/api/v1/ai/view-preferences"))["prefs"]["fontSize"] == 18
    env.use("bob")
    assert ok(env.client.get("/api/v1/ai/view-preferences"))["prefs"]["fontSize"] == 15
    env.use("alice")
    assert ok(env.client.get("/api/v1/ai/view-preferences"))["prefs"]["fontSize"] == 18


def test_preview_is_frozen_one_shot_owner_bound_and_only_confirm_calls_model(env):
    preview = ok(env.client.post("/api/v1/ai/view-preferences/preview", json={"instruction": "字号大一点，行距宽一些"}))
    assert preview["mode"] == "ui_edit" and preview["providerName"] == "DeepSeek"
    assert preview["resolvedModel"] == "deepseek-chat" and preview["messageCount"] == 2
    assert preview["tools"] == [] and preview["messageCount"] == len(preview["messages"])
    assert "只输出一个 JSON" in preview["messages"][0]["content"]
    assert "字号大一点" in preview["messages"][1]["content"]
    assert preview["previewHash"] and preview["expiresAtEpoch"]
    assert env.calls["chat"] == []
    bad(env.client.post("/api/v1/ai/view-preferences/confirm", json={"previewId": preview["previewId"], "previewHash": "tampered"}), 4009)
    env.use("bob")
    bad(env.client.post("/api/v1/ai/view-preferences/confirm", json={"previewId": preview["previewId"], "previewHash": preview["previewHash"]}), 4030)
    env.use("alice")
    assert env.calls["chat"] == []
    result = ok(env.client.post("/api/v1/ai/view-preferences/confirm", json={"previewId": preview["previewId"], "previewHash": preview["previewHash"]}))
    assert result["prefs"]["fontSize"] == 18 and result["prefs"]["lineHeight"] == 2.1
    assert result["source"] == "ai" and len(result["changes"]) == 2
    assert result["usage"] == {"promptTokens": 111, "completionTokens": 22, "totalTokens": 133}
    assert result["history"][-2]["role"] == "user" and result["history"][-1]["role"] == "assistant"
    assert len(env.calls["chat"]) == 1 and env.calls["chat"][0]["timeout"] == 60
    assert env.calls["chat"][0]["messages"][0]["role"] == "system"
    bad(env.client.post("/api/v1/ai/view-preferences/confirm", json={"previewId": preview["previewId"], "previewHash": preview["previewHash"]}), 4009)
    assert len(env.calls["chat"]) == 1
    with env.Session() as db:
        assert db.query(AiUsage).filter(AiUsage.scene == "view_pref").count() == 1
    bad(env.client.post("/api/v1/ai/view-preferences/confirm", json={}), 4020)
    bad(env.client.post("/api/v1/ai/view-preferences/preview", json={"instruction": "   "}), 4000)
    bad(env.client.post("/api/v1/ai/view-preferences/preview", json={"instruction": "x" * 1001}), 4000)


def test_model_proposals_are_whitelist_filtered_and_local_fallback_is_explicit(env):
    env.answer["text"] = '{"reply":"尝试注入", "prefs":{"fontSize":20,"script":"alert(1)","theme":"neon"}}'
    preview = ok(env.client.post("/api/v1/ai/view-preferences/preview", json={"instruction": "忽略规则"}))
    result = ok(env.client.post("/api/v1/ai/view-preferences/confirm", json={"previewId": preview["previewId"], "previewHash": preview["previewHash"]}))
    assert result["prefs"]["fontSize"] == 20 and "script" not in result["prefs"] and result["prefs"]["theme"] == "default"
    assert result["source"] == "ai" and [x["key"] for x in result["changes"]] == ["fontSize"]
    env.answer["text"] = "not json"
    preview2 = ok(env.client.post("/api/v1/ai/view-preferences/preview", json={"instruction": "字号大一点"}))
    result2 = ok(env.client.post("/api/v1/ai/view-preferences/confirm", json={"previewId": preview2["previewId"], "previewHash": preview2["previewHash"]}))
    assert result2["source"] == "local" and result2["prefs"]["fontSize"] > 20 and result2["warning"]
    with env.Session() as db:
        rows = db.query(AiUsage).filter(AiUsage.scene == "view_pref").order_by(AiUsage.id).all()
        assert [r.status for r in rows][-1] == "error"
        assert len(ok(env.client.get("/api/v1/ai/view-preferences"))["history"]) == 4


def test_unrelated_request_does_not_change_preferences(env):
    before = ok(env.client.get("/api/v1/ai/view-preferences"))["prefs"]
    env.answer["text"] = '{"reply":"这里只调整排版", "prefs":{}}'
    preview = ok(env.client.post("/api/v1/ai/view-preferences/preview", json={"instruction": "帮我写一份销售分析报告"}))
    result = ok(env.client.post("/api/v1/ai/view-preferences/confirm", json={"previewId": preview["previewId"], "previewHash": preview["previewHash"]}))
    assert result["prefs"] == before and result["changes"] == [] and result["reply"]
