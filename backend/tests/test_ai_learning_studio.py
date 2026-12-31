"""Learning studio: frozen AI preview, revision history, rollback, explicit offline state and model-board checks."""
import json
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

from app.api.v1 import ai_learning as ai_learning_api
from app.api.v1 import ai_learning_studio as studio_api
from app.core import ai_client
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.ai import AiPromptPreview, AiUsage
from app.models.ai_learning import AiLearningRevision, AiModelBoardCheck
from app.models.base import Base
from app.models.biz import BizLearn
from app.models.user import Role, User
from app.services import ai_provider_catalog, ai_web_research

TABLES = [Role.__table__, User.__table__, BizLearn.__table__, AiLearningRevision.__table__,
          AiModelBoardCheck.__table__, AiPromptPreview.__table__, AiUsage.__table__]
PREFIX = "/api/v1/ai-learning"
OLD_CONTENT = "旧版正文：先阅读 PostgreSQL 官方的发布说明，再在测试数据库执行迁移。"
OLD_SOURCES = [{"title": "PostgreSQL 官方新闻归档", "url": "https://www.postgresql.org/about/newsarchive/pgsql/", "publisher": "PostgreSQL", "accessedAt": "2026-12-30"}]


def ok(resp):
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body.get("code") == 0, body
    return body["data"]


def bad(resp, *codes):
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body.get("code") in tuple(codes), body
    return body


def reply(title, content, **extra):
    value = {"title": title, "summary": "带来源说明的更新摘要", "content": content, "category": "数据库",
             "tags": "postgres,sql", "changeSummary": "补充可实操步骤并核对来源"}
    value.update(extra)
    return json.dumps(value, ensure_ascii=False)


@pytest.fixture
def env(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///" + (tmp_path / "learning-studio.sqlite3").as_posix(), connect_args={"check_same_thread": False}, future=True)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(engine, tables=TABLES)
    with Session() as db:
        admin_role = Role(role_name="管理员", role_code="admin", permissions=[])
        editor_role = Role(role_name="学习编辑", role_code="editor", permissions=["study.doc.view", "study.doc.create", "study.doc.update", "study.doc.delete"])
        viewer_role = Role(role_name="学习读者", role_code="viewer", permissions=["study.doc.view"])
        db.add_all([admin_role, editor_role, viewer_role]); db.flush()
        users = {"admin": User(username="ls-admin", password="x", real_name="Admin", role_id=admin_role.id),
                 "alice": User(username="ls-alice", password="x", real_name="Alice", role_id=editor_role.id),
                 "bob": User(username="ls-bob", password="x", real_name="Bob", role_id=viewer_role.id)}
        db.add_all(list(users.values())); db.flush()
        doc = BizLearn(category="后端", title="PostgreSQL 入门", doc_url="", level="入门", tags="postgres",
                       summary="旧摘要", content=OLD_CONTENT, sort_order=120)
        db.add(doc); db.flush()
        doc_id = doc.id
        db.add(AiLearningRevision(target_type="doc", target_id=str(doc_id), version=1, title=doc.title,
                                  summary=doc.summary, content=doc.content, tags=doc.tags, category=doc.category,
                                  sources_json=OLD_SOURCES, change_summary="初始导入", generated_by="seed"))
        db.commit()
        ids = {k: v.id for k, v in users.items()}
    state = {"user": ids["alice"]}
    calls = {"chat": []}
    answer = {"text": reply("PostgreSQL 实战", "这是重新生成的正文。" * 12)}
    web = {"enabled": True, "queries": [], "results": [
        {"title": "PostgreSQL 18.7 发布说明", "url": "https://www.postgresql.org/about/newsarchive/pgsql/", "snippet": "官方新闻归档：升级前阅读发布说明。"},
        {"title": "PostgreSQL 文档", "url": "https://www.postgresql.org/docs/18/index.html", "snippet": "事务、索引和备份恢复。"}]}

    def web_state(db, user):
        reason = "" if web["enabled"] else "平台联网研究总开关当前未开启"
        return {"enabled": web["enabled"], "availableToUser": True, "searchReady": True, "state": "ready" if web["enabled"] else "disabled", "reason": reason}

    def fake_search(db, user, code, args):
        web["queries"].append({"code": code, "query": args["query"]})
        return {"provider": code, "query": args["query"], "results": web["results"]}

    async def fake_chat(provider, model, messages, params, timeout=None, **kwargs):
        calls["chat"].append({"provider": provider.name, "model": model, "messages": messages, "params": params, "timeout": timeout})
        if isinstance(answer["text"], Exception):
            raise answer["text"]
        return {"text": answer["text"], "usage": {"prompt_tokens": 111, "completion_tokens": 22, "total_tokens": 133}}

    monkeypatch.setattr(ai_client, "call_chat", fake_chat)
    monkeypatch.setattr(ai_provider_catalog, "resolve_provider", lambda db, provider_id=None: SimpleNamespace(id=7, name="DeepSeek", model="deepseek-chat"))
    monkeypatch.setattr(ai_web_research, "web_research_for_user", web_state)
    monkeypatch.setattr(ai_web_research, "ready_provider_codes", lambda db: ["searchfree"])
    monkeypatch.setattr(ai_web_research, "search", fake_search)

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
    app.include_router(ai_learning_api.router, prefix=PREFIX)
    app.include_router(studio_api.router, prefix=PREFIX)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    client = TestClient(app)
    ns = SimpleNamespace(Session=Session, client=client, ids=ids, calls=calls, answer=answer, web=web, doc_id=doc_id)
    ns.use = lambda name: state.__setitem__("user", ids[name])
    try:
        yield ns
    finally:
        client.close(); engine.dispose()


def preview_doc(env, **overrides):
    body = {"targetType": "doc", "targetId": str(env.doc_id), "instruction": "更新为带来源的实操笔记", "useWeb": True}
    body.update(overrides)
    return ok(env.client.post(PREFIX + "/studio/preview", json=body))


def test_curated_seed_idempotent_and_admin_only(env):
    env.use("alice")
    bad(env.client.post(PREFIX + "/studio/seed-curated"), 4030)
    env.use("admin")
    first = ok(env.client.post(PREFIX + "/studio/seed-curated"))
    assert first["created"] == 11 and first["existing"] == 0 and first["revisions"] == 11
    second = ok(env.client.post(PREFIX + "/studio/seed-curated"))
    assert second["created"] == 0 and second["existing"] == 11 and second["revisions"] == 0
    with env.Session() as db:
        assert db.query(BizLearn).count() == 12 and db.query(AiLearningRevision).count() == 12
        seeded = db.query(BizLearn).filter(BizLearn.doc_url == "sc-learning://docs/react-19-modern-patterns").one()
        assert seeded.category == "前端" and len(seeded.content) > 1000
    env.use("alice")
    meta = ok(env.client.get(PREFIX + "/studio/docs-meta"))
    item = next(x for x in meta["items"] if x["docId"] == seeded.id)
    assert len(item["sources"]) >= 1 and item["updatedAt"] and item["category"] == "前端" and item["version"] == 1
    allowed = ok(env.client.get(PREFIX + "/studio/status"))
    assert allowed["permissions"]["canCreate"] is True and "数据库" in allowed["categories"]


def test_curated_seed_repairs_legacy_markdown_without_overwriting_manual_edits(env):
    env.use("admin")
    ok(env.client.post(PREFIX + "/studio/seed-curated"))
    with env.Session() as db:
        row = db.query(BizLearn).filter(BizLearn.doc_url == "sc-learning://docs/database-relational-sql").one()
        rev = db.query(AiLearningRevision).filter(AiLearningRevision.target_type == "doc", AiLearningRevision.target_id == str(row.id)).one()
        legacy = "<code>legacy</code>\n~~~/sql\nSELECT 1;\n~~~"
        row.content = legacy; rev.content = legacy; db.commit(); doc_id = row.id
    upgraded = ok(env.client.post(PREFIX + "/studio/seed-curated"))
    assert upgraded["refreshed"] == 1 and upgraded["revisions"] == 1
    with env.Session() as db:
        row = db.get(BizLearn, doc_id)
        rev = db.query(AiLearningRevision).filter(AiLearningRevision.target_type == "doc", AiLearningRevision.target_id == str(doc_id)).order_by(AiLearningRevision.version.desc()).first()
        assert rev.version == 2 and rev.generated_by == "seed" and rev.content == row.content
        assert "<code>" not in row.content and "~~~/" not in row.content and "`" in row.content
        row.content += "\n我的手工补充"; db.commit()
    kept = ok(env.client.post(PREFIX + "/studio/seed-curated"))
    assert kept["refreshed"] == 0 and kept["revisions"] == 0
    with env.Session() as db:
        assert db.get(BizLearn, doc_id).content.endswith("我的手工补充")


def test_preview_is_frozen_and_confirm_updates_doc_with_revision_and_rollback(env):
    env.answer["text"] = reply("PostgreSQL 18 实战笔记", "新版正文：先在临时库演练，" * 12,
                               sources=[{"url": "https://evil.invalid/forged"}])
    preview = preview_doc(env, draft={"category": "数据库"})
    assert preview["mode"] == "learning_content" and preview["sourceOrigin"] == "web"
    assert preview["retrieval"]["used"] is True and len(preview["retrieval"]["results"]) == 2
    assert [s["url"] for s in preview["sources"]] == [r["url"] for r in env.web["results"]]
    assert preview["providerName"] == "DeepSeek" and preview["resolvedModel"] == "deepseek-chat"
    assert preview["messageCount"] == 2 and preview["tools"] == []
    assert any("学习文档正文" in w for w in preview["warnings"]) and not any("小测" in w for w in preview["warnings"])
    assert "更新为带来源的实操笔记" in preview["messages"][1]["content"]
    assert "不得编造最新事实" in preview["messages"][0]["content"] and "不可信页面" in preview["messages"][0]["content"]
    assert env.calls["chat"] == [] and len(env.web["queries"]) == 1
    assert "evil.invalid" not in json.dumps(preview["sources"])
    bad(env.client.post(PREFIX + "/studio/confirm", json={"previewId": preview["previewId"], "previewHash": "tampered"}), 4009)
    assert env.calls["chat"] == []
    env.use("bob")
    bad(env.client.post(PREFIX + "/studio/confirm", json={"previewId": preview["previewId"], "previewHash": preview["previewHash"]}), 4030)
    env.use("alice")
    assert env.calls["chat"] == []
    result = ok(env.client.post(PREFIX + "/studio/confirm", json={"previewId": preview["previewId"], "previewHash": preview["previewHash"]}))
    assert result["version"] == 2 and result["generatedBy"] == "ai" and result["targetType"] == "doc"
    assert result["title"] == "PostgreSQL 18 实战笔记" and result["category"] == "数据库"
    assert [s["url"] for s in result["sources"]] == [r["url"] for r in env.web["results"]]
    assert "evil.invalid" not in json.dumps(result["sources"])
    assert result["usage"] == {"promptTokens": 111, "completionTokens": 22, "totalTokens": 133}
    assert len(env.calls["chat"]) == 1 and env.calls["chat"][0]["timeout"] == 180
    with env.Session() as db:
        doc = db.get(BizLearn, env.doc_id)
        assert doc.content == result["content"] and doc.title == "PostgreSQL 18 实战笔记" and doc.category == "数据库"
        usage = db.query(AiUsage).filter(AiUsage.scene == "learning_content").one()
        assert usage.status == "success" and usage.total_tokens == 133
    bad(env.client.post(PREFIX + "/studio/confirm", json={"previewId": preview["previewId"], "previewHash": preview["previewHash"]}), 4009)
    assert len(env.calls["chat"]) == 1
    revs = ok(env.client.get(PREFIX + "/studio/revisions/doc/" + str(env.doc_id)))["items"]
    assert [x["version"] for x in revs] == [2, 1] and "content" not in revs[0] and revs[0]["sources"]
    rolled = ok(env.client.post(PREFIX + "/studio/revisions/doc/" + str(env.doc_id) + "/rollback", json={"version": 1}))
    assert rolled["version"] == 3 and rolled["generatedBy"] == "rollback" and rolled["content"] == OLD_CONTENT
    with env.Session() as db:
        assert db.get(BizLearn, env.doc_id).content == OLD_CONTENT
    assert len(ok(env.client.get(PREFIX + "/studio/revisions/doc/" + str(env.doc_id)))["items"]) == 3
    bad(env.client.post(PREFIX + "/studio/revisions/doc/" + str(env.doc_id) + "/rollback", json={"version": 99}), 4004)
    bad(env.client.post(PREFIX + "/studio/preview", json={"targetType": "doc", "targetId": "99999", "instruction": "补充"}), 4004)
    bad(env.client.post(PREFIX + "/studio/preview", json={"targetType": "doc", "targetId": str(env.doc_id), "instruction": "   "}), 4000)


def test_lesson_ai_overlay_rollback_preserves_quizzes(env):
    content_a = "课时新版 A：用角色、任务、上下文和输出约束四段式写提示词。" * 4
    content_b = "课时新版 B：加入验收样例，记录模型不确定时该问什么。" * 4
    env.answer["text"] = reply("提示词角色分工（更新）", content_a)
    preview = ok(env.client.post(PREFIX + "/studio/preview", json={"targetType": "lesson", "targetId": "prompt-roles", "instruction": "加入可操作示例", "useWeb": False}))
    assert preview["targetType"] == "lesson" and preview["retrieval"]["used"] is False and "不联网" in preview["retrieval"]["reason"]
    assert preview["creating"] is True
    assert any("不会修改课程小测" in w for w in preview["warnings"]) and not any("学习文档正文" in w for w in preview["warnings"])
    first = ok(env.client.post(PREFIX + "/studio/confirm", json={"previewId": preview["previewId"], "previewHash": preview["previewHash"]}))
    assert first["lessonId"] == "prompt-roles" and first["version"] == 1
    detail = ok(env.client.get(PREFIX + "/courses/prompt-roles?includeAnswers=true"))
    assert detail["course"]["id"] == "local-ai-foundations" and detail["lesson"]["content"] == content_a
    assert detail["lesson"]["hasRevision"] is True and detail["lesson"]["title"] == "提示词角色分工（更新）"
    assert detail["lesson"]["sources"] == [] and len(detail["quiz"]) == 2 and "answer" in detail["quiz"][0]
    courses = ok(env.client.get(PREFIX + "/courses"))["courses"]
    overlaid = next(x for c in courses for x in c["lessons"] if x["id"] == "prompt-roles")
    assert overlaid["hasRevision"] is True and overlaid["title"] == "提示词角色分工（更新）" and "content" not in overlaid
    env.answer["text"] = reply("提示词角色分工（第二版）", content_b)
    p2 = ok(env.client.post(PREFIX + "/studio/preview", json={"targetType": "lesson", "targetId": "prompt-roles", "instruction": "再加验收样例", "useWeb": False}))
    assert "课时新版 A" in p2["messages"][1]["content"]
    second = ok(env.client.post(PREFIX + "/studio/confirm", json={"previewId": p2["previewId"], "previewHash": p2["previewHash"]}))
    assert second["version"] == 2
    assert ok(env.client.get(PREFIX + "/courses/prompt-roles"))["lesson"]["content"] == content_b
    rolled = ok(env.client.post(PREFIX + "/studio/revisions/lesson/prompt-roles/rollback", json={"version": 1}))
    assert rolled["version"] == 3 and rolled["content"] == content_a
    detail2 = ok(env.client.get(PREFIX + "/courses/prompt-roles"))
    assert detail2["lesson"]["content"] == content_a and detail2["course"]["id"] == "local-ai-foundations"
    env.use("bob")
    bad(env.client.post(PREFIX + "/studio/preview", json={"targetType": "lesson", "targetId": "prompt-roles", "instruction": "修改"}), 4030)
    env.use("alice")
    assert len(ok(env.client.get(PREFIX + "/courses"))["courses"]) == 3


def test_explicit_offline_and_bad_model_output_never_mutate_content(env):
    env.web["enabled"] = False
    preview = preview_doc(env)
    assert preview["retrieval"]["used"] is False and preview["sourceOrigin"] == "retained"
    assert "未开启" in preview["retrieval"]["reason"] and preview["warnings"]
    assert preview["sources"] == OLD_SOURCES and env.web["queries"] == []
    env.answer["text"] = "not json"
    bad(env.client.post(PREFIX + "/studio/confirm", json={"previewId": preview["previewId"], "previewHash": preview["previewHash"]}), 5020)
    with env.Session() as db:
        assert db.get(BizLearn, env.doc_id).content == OLD_CONTENT
        assert db.query(AiLearningRevision).count() == 1
        usage = db.query(AiUsage).filter(AiUsage.scene == "learning_content").one()
        assert usage.status == "error" and usage.error_msg == "ValueError"
    bad(env.client.post(PREFIX + "/studio/confirm", json={"previewId": preview["previewId"], "previewHash": preview["previewHash"]}), 4009)
    env.answer["text"] = reply("太短", "太短")
    p2 = preview_doc(env, useWeb=False)
    assert p2["retrieval"]["used"] is False and p2["retrieval"]["reason"] == "本次选择不联网"
    bad(env.client.post(PREFIX + "/studio/confirm", json={"previewId": p2["previewId"], "previewHash": p2["previewHash"]}), 5020)
    with env.Session() as db:
        assert db.get(BizLearn, env.doc_id).content == OLD_CONTENT and db.query(AiLearningRevision).count() == 1
    env.use("bob")
    bad(env.client.post(PREFIX + "/studio/preview", json={"targetType": "doc", "targetId": str(env.doc_id), "instruction": "尝试编辑"}), 4030)


def test_model_board_keeps_snapshots_separate_and_refresh_only_adds_check_evidence(env):
    board = ok(env.client.get(PREFIX + "/studio/model-board"))
    assert board["version"] == "2026-12-30.1" and len(board["boards"]) == 3
    by_id = {b["id"]: b for b in board["boards"]}
    assert by_id["aa-intelligence-v5-1-1"]["rows"][0]["score"] == 65.2
    assert by_id["lmarena-overall"]["rows"][0]["score"] == 1552
    assert by_id["aa-lcr"]["rows"][0]["score"] == 88.7
    assert all(b["caveat"] and b["sources"] for b in board["boards"])
    assert board["permissions"]["canRefresh"] is False and board["lastCheck"] is None
    env.web["enabled"] = False
    bad(env.client.post(PREFIX + "/studio/model-board/refresh", json={"query": "最新模型榜单"}), 4030)
    env.use("admin")
    bad(env.client.post(PREFIX + "/studio/model-board/refresh", json={"query": "最新模型榜单"}), 4003)
    env.web["enabled"] = True
    checked = ok(env.client.post(PREFIX + "/studio/model-board/refresh", json={"query": "2026 12 最新 AI 模型榜单"}))
    assert checked["check"]["ok"] is True and checked["check"]["resultCount"] == 2 and checked["check"]["providerCode"] == "searchfree"
    assert [x["url"] for x in checked["check"]["results"]] == [x["url"] for x in env.web["results"]]
    assert checked["board"]["boards"] == board["boards"] and checked["board"]["version"] == board["version"]
    assert env.web["queries"] and env.web["queries"][-1]["code"] == "searchfree"
    with env.Session() as db:
        rows = db.query(AiModelBoardCheck).all()
        assert len(rows) == 1 and rows[0].ok is True and "不会自动改写" in rows[0].note
    env.use("alice")
    after = ok(env.client.get(PREFIX + "/studio/model-board"))
    assert after["lastCheck"] and after["permissions"]["canRefresh"] is False
