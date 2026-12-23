"""R9 knowledge-source ingestion, chunk retrieval/citations, cascade and quota tests."""
import base64
import io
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

from app.api.v1 import ai_knowledge as ai_knowledge_api
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.ai import AiKnowledgeDoc
from app.models.ai_knowledge import AiKnowledgeChunk, AiKnowledgeRetrievalLog, AiKnowledgeSource
from app.models.base import Base
from app.models.user import Role, User
from app.api.v1 import ai_tools
from app.services import ai_agent, ai_knowledge


TABLES = [Role.__table__, User.__table__, AiKnowledgeDoc.__table__, AiKnowledgeSource.__table__, AiKnowledgeChunk.__table__, AiKnowledgeRetrievalLog.__table__]
MARKER = "ALPHA-R9-UNIQUE"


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
def env(tmp_path):
    engine = create_engine("sqlite:///" + (tmp_path / "ai-knowledge.sqlite3").as_posix(), connect_args={"check_same_thread": False}, future=True)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(engine, tables=TABLES)
    with Session() as db:
        admin_role = Role(role_name="超级管理员", role_code="admin", permissions=[])
        user_role = Role(role_name="普通用户", role_code="user", permissions=[])
        db.add_all([admin_role, user_role]); db.flush()
        users = [
            User(username="r9-admin", password="x", real_name="Admin", role_id=admin_role.id),
            User(username="r9-alice", password="x", real_name="Alice", role_id=user_role.id),
            User(username="r9-bob", password="x", real_name="Bob", role_id=user_role.id),
        ]
        db.add_all(users); db.commit()
        ids = SimpleNamespace(admin=users[0].id, alice=users[1].id, bob=users[2].id)
    state = {"user_id": ids.alice}

    def override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    def override_user():
        with Session() as db:
            return db.get(User, state["user_id"])

    app = FastAPI()
    app.include_router(ai_knowledge_api.router, prefix="/api/v1/ai-knowledge")
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    client = TestClient(app)
    ns = SimpleNamespace(Session=Session, client=client, ids=ids)
    ns.use = lambda name: state.__setitem__("user_id", ids.__dict__[name])
    try:
        yield ns
    finally:
        client.close(); engine.dispose()


def preview_text(env, title="R9 验收文本", content=None, visibility="private"):
    payload = {"kind": "text", "title": title, "content": content or (MARKER + " 这是 R9 验收文本的唯一标记。上下文、知识库与引用要以真实片段为准。"), "visibility": visibility}
    return ok(env.client.post("/api/v1/ai-knowledge/sources/preview", json=payload))


def test_preview_enable_chunk_citations_disable_and_owner_isolation(env):
    env.use("alice")
    p = preview_text(env)
    doc, src = p["doc"], p["source"]
    assert p["preview"] is True and doc["enabled"] is False and src["enabled"] is False
    assert src["parseStatus"] == "indexed" and src["chunkCount"] == len(src["chunks"]) and src["chunks"]
    assert any(MARKER in c["preview"] for c in src["chunks"])

    before = ok(env.client.post("/api/v1/ai-knowledge/retrieval-test", json={"query": MARKER}))
    assert before["count"] == 0 and "没有检索到" in before["notice"]
    env.use("bob")
    assert bad(env.client.get(f"/api/v1/ai-knowledge/sources/{src['id']}"), 4004)
    assert ok(env.client.post("/api/v1/ai-knowledge/retrieval-test", json={"query": MARKER}))["count"] == 0

    env.use("alice")
    en = ok(env.client.post(f"/api/v1/ai-knowledge/sources/{src['id']}/enable"))
    assert en["source"]["enabled"] is True and en["doc"]["enabled"] is True
    found = ok(env.client.post("/api/v1/ai-knowledge/retrieval-test", json={"query": MARKER}))
    assert found["count"] >= 1 and found["mode"] == "chunk_keyword"
    cite = found["citations"][0]
    assert isinstance(cite["chunkId"], int) and "chunkIndex" in cite and "snippet" in cite and MARKER in cite["snippet"]
    detail = ok(env.client.get(f"/api/v1/ai-knowledge/chunks/{cite['chunkId']}"))
    assert MARKER in detail["chunk"]["text"] and detail["source"]["id"] == src["id"]

    with env.Session() as db:
        alice = db.get(User, env.ids.alice)
        tool_out = ai_tools._search_knowledge(db, alice, {"query": MARKER, "limit": 3})
        assert tool_out["count"] >= 1
        extracted = ai_agent.extract_citations(tool_out)
        assert extracted and extracted[0]["chunkId"] == cite["chunkId"] and "snippet" in extracted[0]
        assert set(extracted[0]) >= {"docId", "title", "source", "chunkId", "chunkIndex", "snippet"}

    env.use("bob")
    assert ok(env.client.post("/api/v1/ai-knowledge/retrieval-test", json={"query": MARKER}))["count"] == 0
    assert bad(env.client.get(f"/api/v1/ai-knowledge/chunks/{cite['chunkId']}"), 4004)

    env.use("alice")
    disabled = ok(env.client.post(f"/api/v1/ai-knowledge/sources/{src['id']}/disable"))
    assert disabled["source"]["enabled"] is False and disabled["doc"]["enabled"] is False
    gone = ok(env.client.post("/api/v1/ai-knowledge/retrieval-test", json={"query": MARKER}))
    assert gone["count"] == 0  # has source rows: must NOT fall back to raw doc content
    forced = ok(env.client.post("/api/v1/ai-knowledge/retrieval-test", json={"query": MARKER, "sourceId": src["id"]}))
    assert forced["count"] >= 1 and forced["mode"] == "chunk_keyword_preview"
    rebuilt = ok(env.client.post(f"/api/v1/ai-knowledge/sources/{src['id']}/rebuild"))
    assert rebuilt["chunkCount"] >= 1 and rebuilt["parseStatus"] == "indexed"

    # delete via the legacy CRUD handler must also clear all R9 rows (no PG FK/constraint failures).
    from app.api.v1.ai_platform import delete_knowledge
    with env.Session() as db:
        alice = db.get(User, env.ids.alice)
        resp = delete_knowledge(doc_id=doc["id"], db=db, current_user=alice)
        assert resp.get("code") == 0
        assert db.query(AiKnowledgeDoc).filter(AiKnowledgeDoc.id == doc["id"]).count() == 0
        assert db.query(AiKnowledgeSource).filter(AiKnowledgeSource.doc_id == doc["id"]).count() == 0
        assert db.query(AiKnowledgeChunk).filter(AiKnowledgeChunk.doc_id == doc["id"]).count() == 0
        assert db.query(AiKnowledgeRetrievalLog).filter(AiKnowledgeRetrievalLog.doc_id == doc["id"]).count() == 0


def test_docx_upload_web_preview_errors_legacy_citations(env, monkeypatch):
    from docx import Document
    import app.services.ai_web_research as web
    env.use("alice")
    d = Document(); d.add_paragraph("DOCX-R9-MARKER 扫描件以外的正文。"); d.add_paragraph("第二条用于测试 DOCX 提取。")
    buf = io.BytesIO(); d.save(buf)
    payload = {"kind": "upload", "fileName": "r9-验收.docx", "title": "R9 DOCX", "contentBase64": base64.b64encode(buf.getvalue()).decode("ascii"), "visibility": "private"}
    p = ok(env.client.post("/api/v1/ai-knowledge/sources/preview", json=payload))
    assert p["source"]["format"] == "docx" and p["source"]["enabled"] is False
    assert any("DOCX-R9-MARKER" in c["preview"] for c in p["source"]["chunks"])

    def reject(url):
        raise ValueError("SSRF 校验拒绝回环/私网地址")
    monkeypatch.setattr(web, "_fetch_page", reject)
    blocked = bad(env.client.post("/api/v1/ai-knowledge/sources/preview", json={"kind": "url", "url": "http://127.0.0.1/admin"}), 4000)
    assert "网页抓取失败" in blocked.get("message", "")

    def fake_page(url):
        return {"url": url, "title": "模拟网页", "contentType": "text/html", "content": "WEB-R9-MARKER 网页正文视为不可信数据。", "title2": "", "truncated": False, "notice": "已抓取", "fetchedAt": "x"}
    monkeypatch.setattr(web, "_fetch_page", fake_page)
    p2 = ok(env.client.post("/api/v1/ai-knowledge/sources/preview", json={"kind": "url", "url": "https://example.com/r9", "visibility": "private"}))
    assert p2["source"]["sourceUrl"] == "https://example.com/r9" and p2["source"]["enabled"] is False
    assert "不可信" in p2["source"]["notice"] and any("WEB-R9-MARKER" in c["preview"] for c in p2["source"]["chunks"])

    # legacy docs with no source rows keep the historical exact 3-key citations and still work
    with env.Session() as db:
        db.add(AiKnowledgeDoc(title="Legacy R9", content="LEGACY-R9-MARKER 旧文档兼容路径", enabled=True, owner_id=env.ids.alice, visibility="private", tags=[]))
        db.commit()
    old = ok(env.client.post("/api/v1/ai-knowledge/retrieval-test", json={"query": "LEGACY-R9-MARKER"}))
    assert old["count"] == 1
    assert set(old["citations"][0]) == {"docId", "title", "source"}
    with env.Session() as db:
        alice = db.get(User, env.ids.alice)
        extracted = ai_agent.extract_citations(ai_tools._search_knowledge(db, alice, {"query": "LEGACY-R9-MARKER"}))
        assert extracted and set(extracted[0]) == {"docId", "title", "source"}


def test_retrieval_test_usage_cap_and_logs(env, monkeypatch):
    env.use("alice")
    p = preview_text(env, title="R9 配额", content=MARKER + " 配额测试内容")
    ok(env.client.post(f"/api/v1/ai-knowledge/sources/{p['source']['id']}/enable"))
    monkeypatch.setattr(ai_knowledge, "DAILY_RETRIEVAL_CAP", 1)
    first = ok(env.client.post("/api/v1/ai-knowledge/retrieval-test", json={"query": MARKER}))
    assert first["count"] >= 1 and first["usage"]["usedToday"] == 1 and first["usage"]["limit"] == 1
    blocked = bad(env.client.post("/api/v1/ai-knowledge/retrieval-test", json={"query": MARKER}), 4003)
    assert "上限" in blocked.get("message", "")
    logs = ok(env.client.get("/api/v1/ai-knowledge/retrieval-logs?limit=10"))
    assert len(logs["items"]) == 1 and logs["items"][0]["hitCount"] >= 1 and logs["usedToday"] == 1