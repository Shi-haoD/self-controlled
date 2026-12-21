"""Security regressions for AI PPT documents: owner scoping, permission gates, HTML escaping."""
import json
import re
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.v1 import ai_task, octop_ppt as octop
from app.api.v1 import ppt as ppt_api
from app.core import perms
from app.core.deps import get_current_user, get_db
from app.models.base import Base
from app.models.biz import BizPptDoc


OWNER = SimpleNamespace(id=101, username="alice", role_id=None, status=1)
OTHER = SimpleNamespace(id=202, username="bob", role_id=None, status=1)


@pytest.fixture
def env(tmp_path, monkeypatch):
    engine = create_engine(
        "sqlite:///" + (tmp_path / "ppt-doc-security.sqlite3").as_posix(),
        connect_args={"check_same_thread": False},
        future=True,
    )
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(engine, tables=[BizPptDoc.__table__])
    out_dir = tmp_path / "ppt-out"
    out_dir.mkdir()
    (out_dir / "doc.pptx").write_bytes(b"unit-pptx-bytes")
    with Session() as db:
        row = BizPptDoc(
            name="owner deck",
            slides="[]",
            slide_count=1,
            file_url="/uploads/ppt-out/doc.pptx",
            username="alice",
        )
        db.add(row)
        db.commit()
        doc_id = row.id

    state = {"user": OWNER, "perms": ["report.ai.view"]}

    def override_get_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(ppt_api.router, prefix="/api/v1/ppt")
    app.include_router(octop.router, prefix="/api/v1/report")
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = lambda: state["user"]
    monkeypatch.setattr(perms, "get_user_permissions", lambda db, user: list(state["perms"]))
    monkeypatch.setattr(ppt_api, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(ppt_api, "_slides_of", lambda key, path, expect=None: ["page-1.png"])
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, state=state, doc_id=doc_id, Session=Session)
    engine.dispose()


def _urls(doc_id):
    return [
        "/api/v1/ppt/doc/%s/slides" % doc_id,
        "/api/v1/ppt/doc/%s/file" % doc_id,
        "/api/v1/report/ppt/doc/%s/slides" % doc_id,
        "/api/v1/report/ppt/doc/%s/file" % doc_id,
    ]


def test_ppt_doc_permissions_owner_scope_and_admin_bypass(env, monkeypatch):
    urls = _urls(env.doc_id)
    env.state["perms"] = []
    for url in urls:
        assert env.client.get(url).status_code == 403, url

    env.state["perms"] = ["report.ai.view"]
    for url in urls:
        res = env.client.get(url)
        assert res.status_code == 200, url
        if url.endswith("/slides"):
            assert res.json()["code"] == 0
        else:
            assert res.content == b"unit-pptx-bytes"

    env.state["user"] = OTHER
    for url in urls:
        res = env.client.get(url)
        assert res.status_code == 200
        assert res.json()["code"] == 4003, url

    monkeypatch.setattr(ppt_api, "is_superuser", lambda user, db: True)
    for url in urls:
        res = env.client.get(url)
        assert res.status_code == 200, url
        if url.endswith("/slides"):
            assert res.json()["code"] == 0
        else:
            assert res.content == b"unit-pptx-bytes"


def test_markdown_to_slides_escapes_model_html_but_keeps_text():
    md = "# <script>alert(1)</script>\n- <img src=x onerror=alert(2)>\n- plain & safe"
    slides = ai_task.markdown_to_slides(md, "<b>cover</b>")
    raw = json.dumps(slides, ensure_ascii=False)
    assert "<script" not in raw
    assert "<img" not in raw
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in raw
    assert "&lt;img src=x onerror=alert(2)&gt;" in raw
    assert "plain &amp; safe" in raw
    for slide in slides:
        for element in slide["elements"]:
            if element["type"] == "text":
                stripped = re.sub(r"</?p(?:\s[^>]*)?>", "", element["content"])
                assert "<" not in stripped
    fallback = ai_task.markdown_to_slides("plain body only", "<em>Title</em>")
    text = json.dumps(fallback, ensure_ascii=False)
    assert "&lt;em&gt;Title&lt;/em&gt;" in text
    assert "<em>" not in text
