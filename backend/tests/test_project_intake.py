"""Offline project-intake tests: scoped MCP delivery, inbox review, versions and rollback."""

import base64
import hashlib
import json
import os
from pathlib import Path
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


from app.api.v1 import project_intake as project_intake_api  # noqa: E402
from app.core.database import get_db  # noqa: E402
from app.core.deps import get_current_user  # noqa: E402
from app.models.base import Base  # noqa: E402
from app.models.biz import BizProject, BizProjectInfo  # noqa: E402
from app.models.department import Department  # noqa: E402
from app.models.project_intake import (  # noqa: E402
    ProjectDeliveryLink,
    ProjectDocSetting,
    ProjectDocument,
    ProjectDocumentVersion,
    ProjectInfoRevision,
    ProjectIntake,
)
from app.models.user import Role, User  # noqa: E402


PREFIX = "/api/v1/project-intake"


@pytest.fixture
def env(tmp_path, monkeypatch):
    intake_dir = tmp_path / "intake-data"
    monkeypatch.setenv("PROJECT_INTAKE_DATA_DIR", str(intake_dir))
    engine = create_engine(
        "sqlite:///" + (tmp_path / "intake.sqlite3").as_posix(),
        connect_args={"check_same_thread": False},
    )
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    tables = [
        Department.__table__, Role.__table__, User.__table__,
        BizProject.__table__, BizProjectInfo.__table__,
        ProjectDocSetting.__table__, ProjectDeliveryLink.__table__, ProjectIntake.__table__,
        ProjectDocument.__table__, ProjectDocumentVersion.__table__, ProjectInfoRevision.__table__,
    ]
    Base.metadata.create_all(engine, tables=tables)
    with Session() as db:
        admin_role = Role(role_name="管理员", role_code="admin", permissions=[], status=1)
        viewer_role = Role(
            role_name="项目只读", role_code="project_viewer_test",
            permissions=["project.detail.view"], status=1,
        )
        db.add_all([admin_role, viewer_role])
        db.flush()
        admin = User(username="intake_admin", password="x", real_name="管理员", role_id=admin_role.id, status=1, must_change_password=False)
        viewer = User(username="intake_viewer", password="x", real_name="只读", role_id=viewer_role.id, status=1, must_change_password=False)
        db.add_all([admin, viewer])
        p1 = BizProject(name="测试项目A", code="A", online_url="https://fallback.example", status="进行中")
        p2 = BizProject(name="测试项目B", code="B", status="进行中")
        db.add_all([p1, p2])
        db.commit()
        ids = SimpleNamespace(admin=admin, viewer=viewer, p1=p1.id, p2=p2.id)

    app = FastAPI()
    app.include_router(project_intake_api.router, prefix=PREFIX)
    state = {"user": ids.admin}

    def override_get_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = lambda: state["user"]
    yield SimpleNamespace(
        client=TestClient(app), app=app, Session=Session, state=state,
        p1=ids.p1, p2=ids.p2, admin=ids.admin, viewer=ids.viewer,
        intake_dir=intake_dir, engine=engine,
    )
    app.dependency_overrides.clear()
    engine.dispose()


def _post_link(env, project_id=None, name="当前 DSH 工作区"):
    r = env.client.post(f"{PREFIX}/projects/{project_id or env.p1}/links", json={"name": name})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["code"] == 0, body
    return body["data"]["token"], body["data"]["link"]


def _rpc(env, token, method, params=None, rpc_id=1):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    payload = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if rpc_id is not None:
        payload["id"] = rpc_id
    return env.client.post(f"{PREFIX}/mcp", json=payload, headers=headers)


def _tool(env, token, name, args=None, rpc_id=1):
    r = _rpc(env, token, "tools/call", {"name": name, "arguments": args or {}}, rpc_id)
    assert r.status_code == 200, r.text
    body = r.json()
    assert "result" in body, body
    result = body["result"]
    assert result["content"][0]["type"] == "text"
    return result["isError"], json.loads(result["content"][0]["text"])


def _ok_tool(env, token, name, args=None, rpc_id=1):
    is_error, data = _tool(env, token, name, args, rpc_id)
    assert is_error is False, data
    return data


def _accept(env, intake_id):
    return env.client.post(f"{PREFIX}/inbox/{intake_id}/accept").json()


def _submit(env, token, *, title="系统架构说明", doc_type="架构说明", filename="架构说明.md", text="# 架构\n" + "内容" * 500, **extra):
    args = {"title": title, "docType": doc_type, "filename": filename, "contentText": text, **extra}
    return _ok_tool(env, token, "submit_project_document", args)


def test_settings_workspace_and_write_permission(env):
    listing = env.client.get(f"{PREFIX}/projects").json()
    assert listing["code"] == 0
    projects = {p["id"]: p for p in listing["data"]["projects"]}
    assert set(projects) == {env.p1, env.p2}
    # p1 already has online_url inherited from the project row; p2 has no fallback.
    assert projects[env.p1]["gapCount"] == 6
    assert projects[env.p2]["gapCount"] == 7

    env.state["user"] = env.viewer
    assert env.client.get(f"{PREFIX}/projects").status_code == 200
    assert env.client.get(f"{PREFIX}/projects/{env.p1}").json()["code"] == 0
    denied = env.client.post(f"{PREFIX}/projects/{env.p1}/links", json={"name": "x"})
    assert denied.status_code == 403
    assert env.client.put(f"{PREFIX}/projects/{env.p1}/settings", json={"requiredDocTypes": ["设计说明"]}).status_code == 403
    env.state["user"] = env.admin

    r = env.client.put(f"{PREFIX}/projects/{env.p1}/settings", json={
        "allowedExtensions": ["md", "txt"],
        "requiredDocTypes": ["设计说明", "测试报告"],
        "requiredInfoFields": ["project.description", "info.online_url"],
        "maxFileBytes": 1024,
    })
    assert r.json()["code"] == 0, r.text
    data = env.client.get(f"{PREFIX}/projects/{env.p1}").json()["data"]
    assert data["settings"]["allowedExtensions"] == ["md", "txt"]
    assert data["settings"]["maxFileBytes"] == 1024
    assert data["gaps"]["missingDocTypes"] == ["设计说明", "测试报告"]
    assert [x["key"] for x in data["gaps"]["missingInfoFields"]] == ["project.description"]
    assert data["currentInfo"]["info.online_url"] == "https://fallback.example"
    assert data["links"] == [] and data["documents"] == [] and data["revisions"] == []

    bad = env.client.put(f"{PREFIX}/projects/{env.p1}/settings", json={"allowedExtensions": ["exe"]}).json()
    assert bad["code"] == 4000 and "不支持" in bad["message"]
    bad = env.client.put(f"{PREFIX}/projects/{env.p1}/settings", json={"allowedExtensions": ["md"], "maxFileBytes": 10}).json()
    assert bad["code"] == 4000
    unchanged = env.client.get(f"{PREFIX}/projects/{env.p1}").json()["data"]["settings"]
    assert unchanged["allowedExtensions"] == ["md", "txt"] and unchanged["maxFileBytes"] == 1024
    bad = env.client.put(f"{PREFIX}/projects/{env.p1}/settings", json={"requiredInfoFields": ["admin.password"]}).json()
    assert bad["code"] == 4000
    assert env.client.get(f"{PREFIX}/projects/999999").json()["code"] == 4004


def test_project_scoped_token_lifecycle_and_mcp_protocol(env):
    token, link = _post_link(env)
    assert token.startswith("scprj_") and len(token) > 35
    assert token not in json.dumps(link)
    workspace_text = env.client.get(f"{PREFIX}/projects/{env.p1}").text
    assert token not in workspace_text and "tokenHash" not in workspace_text and "token_hash" not in workspace_text
    with env.Session() as db:
        row = db.query(ProjectDeliveryLink).filter(ProjectDeliveryLink.id == link["id"]).one()
        assert row.token_hash == hashlib.sha256(token.encode()).hexdigest()
        assert row.token_hash != token

    assert _rpc(env, None, "initialize").status_code == 401
    assert _rpc(env, "admin.jwt.value", "initialize").status_code == 401
    init = _rpc(env, token, "initialize", {"protocolVersion": "2025-06-18"}).json()
    assert init["result"]["protocolVersion"] == "2025-06-18"
    assert init["result"]["serverInfo"]["name"] == "self-controlled-project-intake"
    assert "confirm" in init["result"]["instructions"]
    assert _rpc(env, token, "ping", rpc_id=2).json()["result"] == {}
    tools = _rpc(env, token, "tools/list").json()["result"]["tools"]
    names = {t["name"] for t in tools}
    assert names == {"get_project_gaps", "submit_project_document", "propose_project_info_update", "get_submission_status"}
    assert all(t["inputSchema"]["type"] == "object" for t in tools)
    notif = _rpc(env, token, "notifications/initialized", rpc_id=None)
    assert notif.status_code == 202
    assert _rpc(env, token, "nope/method").json()["error"]["code"] == -32601

    gaps = _ok_tool(env, token, "get_project_gaps")
    assert gaps["project"]["id"] == env.p1
    assert gaps["gaps"]["projectId"] == env.p1
    assert gaps["gaps"]["expectedDocTypes"] == ["项目说明", "架构说明", "部署说明", "测试报告"]
    bad, payload = _tool(env, token, "get_project_gaps", {"unexpected": 1})
    assert bad is True and payload["code"] == 4000
    bad, payload = _tool(env, token, "missing_tool")
    assert bad is True and payload["code"] == 4004

    # A second project has a distinct token and cannot observe the first project's records.
    token2, _ = _post_link(env, env.p2, "B 的工作区")
    assert _ok_tool(env, token2, "get_project_gaps")["project"]["id"] == env.p2

    rotated = env.client.post(f"{PREFIX}/links/{link['id']}/rotate").json()
    assert rotated["code"] == 0 and rotated["data"]["token"] != token and rotated["data"]["tokenShownOnce"] is True
    fresh = rotated["data"]["token"]
    assert _rpc(env, token, "ping").status_code == 401
    assert _rpc(env, fresh, "ping").status_code == 200
    assert env.client.patch(f"{PREFIX}/links/{link['id']}", json={"enabled": False}).json()["data"]["enabled"] is False
    assert _rpc(env, fresh, "ping").status_code == 401
    assert env.client.patch(f"{PREFIX}/links/{link['id']}", json={"enabled": True}).json()["data"]["enabled"] is True
    assert _rpc(env, fresh, "ping").status_code == 200
    dup = env.client.post(f"{PREFIX}/projects/{env.p1}/links", json={"name": "当前 DSH 工作区"}).json()
    assert dup["code"] == 4000


def test_document_inbox_versions_reject_and_project_isolation(env):
    token, _link = _post_link(env)
    text = "# 系统架构说明\n\n" + "本系统通过项目连接提交文档，由负责人确认后生效。" * 30
    submitted = _submit(env, token, text=text, summary="当前 DSH 架构梳理", changeNote="首次提交", clientRequestId="doc-req-1")
    assert submitted["status"] == "pending" and submitted["kind"] == "document"
    intake_id = submitted["id"]
    assert submitted["detail"]["filename"] == "架构说明.md"
    assert submitted["detail"]["sha256"] == hashlib.sha256(text.encode()).hexdigest()
    assert submitted["detail"]["previewText"].startswith("# 系统架构说明")
    again = _submit(env, token, text="不同内容不产生新记录", clientRequestId="doc-req-1")
    assert again["id"] == intake_id

    ws = env.client.get(f"{PREFIX}/projects/{env.p1}").json()["data"]
    assert ws["pendingCount"] == 1 and ws["documents"] == []
    assert "架构说明" in ws["gaps"]["missingDocTypes"]
    inbox = env.client.get(f"{PREFIX}/inbox", params={"projectId": env.p1, "status": "pending"}).json()["data"]
    assert inbox["total"] == 1 and inbox["items"][0]["id"] == intake_id
    with env.Session() as db:
        row = db.query(ProjectIntake).filter(ProjectIntake.id == intake_id).one()
        staged = env.intake_dir / "staging" / row.payload["stagedName"]
        assert staged.is_file() and staged.read_bytes() == text.encode()
    assert env.client.get(f"{PREFIX}/inbox/{intake_id}/file").content == text.encode()

    accepted = _accept(env, intake_id)
    assert accepted["code"] == 0, accepted
    doc = accepted["data"]["document"]
    v1 = accepted["data"]["version"]
    assert doc["currentVersion"] == 1 and v1["versionNo"] == 1 and v1["intakeId"] == intake_id
    assert accepted["data"]["intake"]["status"] == "accepted"
    assert not staged.exists()
    assert env.client.get(v1["downloadUrl"]).content == text.encode()
    accepted_again = _accept(env, intake_id)
    assert accepted_again["code"] == 4009

    ws = env.client.get(f"{PREFIX}/projects/{env.p1}").json()["data"]
    assert len(ws["documents"]) == 1 and "架构说明" not in ws["gaps"]["missingDocTypes"]
    assert ws["gaps"]["docTypeProgress"]["done"] == 1

    text2 = text + "\n\n补充：新增版本。"
    second = _submit(env, token, text=text2, filename="架构说明-v2.md", changeNote="补充一节", clientRequestId="doc-req-2")
    accepted2 = _accept(env, second["id"])
    assert accepted2["code"] == 0
    assert accepted2["data"]["document"]["id"] == doc["id"]
    assert accepted2["data"]["document"]["currentVersion"] == 2
    assert accepted2["data"]["version"]["versionNo"] == 2
    assert env.client.get(v1["downloadUrl"]).content == text.encode()
    assert env.client.get(accepted2["data"]["version"]["downloadUrl"]).content == text2.encode()
    latest = env.client.get(f"{PREFIX}/projects/{env.p1}").json()["data"]["documents"][0]
    assert [v["versionNo"] for v in latest["versions"]] == [2, 1]

    # Same title, different docType is a separate project document.
    other = _submit(env, token, title="系统架构说明", doc_type="项目说明", text="项目说明正文" * 100)
    accepted_other = _accept(env, other["id"])
    assert accepted_other["code"] == 0 and accepted_other["data"]["document"]["id"] != doc["id"]
    assert accepted_other["data"]["document"]["currentVersion"] == 1

    rejected = _submit(env, token, title="待拒绝文档", doc_type="部署说明", text="部署说明正文" * 100)
    with env.Session() as db:
        row = db.query(ProjectIntake).filter(ProjectIntake.id == rejected["id"]).one()
        rejected_stage = env.intake_dir / "staging" / row.payload["stagedName"]
    assert rejected_stage.is_file()
    r = env.client.post(f"{PREFIX}/inbox/{rejected['id']}/reject", json={"note": "与当前项目无关"}).json()
    assert r["code"] == 0 and r["data"]["status"] == "rejected" and r["data"]["decisionNote"] == "与当前项目无关"
    assert not rejected_stage.exists()
    assert _accept(env, rejected["id"])["code"] == 4009

    token2, _ = _post_link(env, env.p2, "B 工作区")
    is_error, payload = _tool(env, token2, "get_submission_status", {"intakeId": intake_id})
    assert is_error is True and payload["code"] == 4004
    is_error, payload = _tool(env, token2, "get_submission_status", {"clientRequestId": "doc-req-1"})
    assert is_error is True and payload["code"] == 4004
    status = _ok_tool(env, token, "get_submission_status", {"clientRequestId": "doc-req-2"})
    assert status["status"] == "accepted" and status["id"] == second["id"]
    inbox2 = env.client.get(f"{PREFIX}/inbox", params={"projectId": env.p2}).json()["data"]
    assert inbox2["total"] == 0


def test_information_proposal_apply_rollback_and_conflicts(env):
    token, _ = _post_link(env)
    proposal = _ok_tool(env, token, "propose_project_info_update", {
        "summary": "根据仓库与部署记录补齐项目信息",
        "changes": [
            {"field": "project.description", "value": "Self Controlled 的项目文档投递能力", "reason": "README"},
            {"field": "info.architecture", "value": [{"label": "前端", "value": "Vue 3"}, {"label": "后端", "value": "FastAPI"}], "reason": "目录结构"},
            {"field": "info.online_url", "value": "https://new.example", "reason": "部署说明"},
        ],
        "clientRequestId": "info-req-1",
    })
    assert proposal["status"] == "pending" and proposal["kind"] == "info"
    changes = {c["field"]: c for c in proposal["detail"]["changes"]}
    assert changes["info.online_url"]["oldValue"] == "https://fallback.example"
    assert changes["info.online_url"]["newValue"] == "https://new.example"
    assert changes["project.description"]["reason"] == "README"
    assert env.client.get(f"{PREFIX}/projects/{env.p1}").json()["data"]["gaps"]["missingInfoFields"]
    # Submitting does not change project data before acceptance.
    with env.Session() as db:
        p = db.query(BizProject).filter(BizProject.id == env.p1).one()
        assert p.description is None and db.query(BizProjectInfo).count() == 0

    accepted = _accept(env, proposal["id"])
    assert accepted["code"] == 0, accepted
    rev = accepted["data"]["revision"]
    rid = rev["id"]
    assert rev["status"] == "applied" and rev["intakeId"] == proposal["id"]
    ws = env.client.get(f"{PREFIX}/projects/{env.p1}").json()["data"]
    assert ws["gaps"]["missingInfoFields"] == []
    assert ws["currentInfo"]["project.description"] == "Self Controlled 的项目文档投递能力"
    assert ws["currentInfo"]["info.architecture"] == [{"label": "前端", "value": "Vue 3"}, {"label": "后端", "value": "FastAPI"}]
    assert ws["currentInfo"]["info.online_url"] == "https://new.example"
    assert ws["revisions"][0]["status"] == "applied"
    repeated = _ok_tool(env, token, "propose_project_info_update", {
        "summary": "根据仓库与部署记录补齐项目信息",
        "changes": [{"field": "project.description", "value": "Self Controlled 的项目文档投递能力"}],
        "clientRequestId": "info-req-1",
    })
    assert repeated["id"] == proposal["id"] and repeated["status"] == "accepted"

    rolled = env.client.post(f"{PREFIX}/info-revisions/{rid}/rollback").json()
    assert rolled["code"] == 0 and rolled["data"]["status"] == "rolled_back"
    ws = env.client.get(f"{PREFIX}/projects/{env.p1}").json()["data"]
    assert ws["currentInfo"]["project.description"] == ""
    assert ws["currentInfo"]["info.online_url"] == "https://fallback.example"
    assert ws["currentInfo"]["info.architecture"] == []
    assert ws["gaps"]["missingInfoFields"]
    assert env.client.post(f"{PREFIX}/info-revisions/{rid}/rollback").json()["code"] == 4009

    # Rollback refuses to overwrite a later edit.
    proposal2 = _ok_tool(env, token, "propose_project_info_update", {
        "changes": [{"field": "project.description", "value": "建议的新简介"}]
    })
    accepted2 = _accept(env, proposal2["id"])
    rid2 = accepted2["data"]["revision"]["id"]
    with env.Session() as db:
        p = db.query(BizProject).filter(BizProject.id == env.p1).one()
        p.description = "管理员手工更新"
        db.commit()
    conflict = env.client.post(f"{PREFIX}/info-revisions/{rid2}/rollback").json()
    assert conflict["code"] == 4009 and "后续修改" in conflict["message"]
    with env.Session() as db:
        assert db.get(BizProject, env.p1).description == "管理员手工更新"
        assert db.get(ProjectInfoRevision, rid2).status == "applied"

    # Acceptance also refuses when data changed since the proposal was created.
    proposal3 = _ok_tool(env, token, "propose_project_info_update", {
        "changes": [{"field": "project.description", "value": "另一个建议"}]
    })
    with env.Session() as db:
        p = db.query(BizProject).filter(BizProject.id == env.p1).one()
        p.description = "并发修改"
        db.commit()
    conflict2 = _accept(env, proposal3["id"])
    assert conflict2["code"] == 4009 and "已被其他人修改" in conflict2["message"]
    with env.Session() as db:
        assert db.get(BizProject, env.p1).description == "并发修改"
        assert db.get(ProjectIntake, proposal3["id"]).status == "pending"

    # Invalid or no-op changes are rejected without creating an inbox entry.
    invalid_arch, invalid = _tool(env, token, "propose_project_info_update", {"changes": [
        {"field": "info.architecture", "value": [{"label": "只有名", "value": ""}]}
    ]})
    assert invalid_arch is True and "label" in invalid["error"]
    noop_is_error, noop = _tool(env, token, "propose_project_info_update", {"changes": [{"field": "project.description", "value": "并发修改"}]})
    assert noop_is_error is True and "没有实际" in noop["error"]
    denied_is_error, denied = _tool(env, token, "propose_project_info_update", {"changes": [{"field": "admin.password", "value": "x"}]})
    assert denied_is_error is True and "不允许修改" in denied["error"]
    with env.Session() as db:
        assert db.query(ProjectIntake).count() == 3  # proposal, proposal2, proposal3


def test_binary_upload_validation_and_tamper_guards(env):
    token, _ = _post_link(env)
    png = b"\x89PNG\r\n\x1a\n" + bytes(range(64))
    submitted = _ok_tool(env, token, "submit_project_document", {
        "title": "界面截图", "docType": "测试报告", "filename": "screen.png",
        "contentBase64": base64.b64encode(png).decode(),
    })
    accepted = _accept(env, submitted["id"])
    assert accepted["code"] == 0
    v = accepted["data"]["version"]
    assert v["sizeBytes"] == len(png) and v["sha256"] == hashlib.sha256(png).hexdigest()
    assert env.client.get(v["downloadUrl"]).content == png

    for args, needle in [
        ({"filename": "x.exe", "contentText": "x"}, "未在此项目允许"),
        ({"filename": "x.png", "contentBase64": "@@@bad@@@"}, "base64"),
        ({"filename": "x.md"}, "contentText"),
        ({"filename": "x.md", "contentText": "x", "contentBase64": "eA=="}, "只能提供一个"),
        ({"filename": "x.md", "contentText": "x", "unexpected": True}, "未知参数"),
    ]:
        payload = {"title": "校验测试", "docType": "测试报告", **args}
        bad, error = _tool(env, token, "submit_project_document", payload)
        assert bad is True and needle in error["error"], (args, error)

    settings = env.client.put(f"{PREFIX}/projects/{env.p1}/settings", json={
        "allowedExtensions": ["md"], "maxFileBytes": 1024
    }).json()
    assert settings["code"] == 0
    bad, error = _tool(env, token, "submit_project_document", {
        "title": "过大", "docType": "测试报告", "filename": "x.md", "contentText": "x" * 2000
    })
    assert bad is True and "超过项目上限" in error["error"]
    # Metadata validation happens before staging any bytes.
    bad, error = _tool(env, token, "submit_project_document", {
        "title": "摘要过长", "docType": "测试报告", "filename": "x.md", "contentText": "a" * 100,
        "summary": "长" * 2001,
    })
    assert bad is True and "摘要" in error["error"]
    assert not list((env.intake_dir / "staging").glob("*"))
    # A tampered staging file is refused at acceptance and remains pending.
    good = _ok_tool(env, token, "submit_project_document", {
        "title": "小文档", "docType": "测试报告", "filename": "note.md", "contentText": "a" * 100
    })
    with env.Session() as db:
        row = db.query(ProjectIntake).filter(ProjectIntake.id == good["id"]).one()
        stage = env.intake_dir / "staging" / row.payload["stagedName"]
    stage.write_text("tampered")
    tampered = _accept(env, good["id"])
    assert tampered["code"] == 4009 and "校验失败" in tampered["message"]
    with env.Session() as db:
        assert db.get(ProjectIntake, good["id"]).status == "pending"


def test_noop_field_is_not_snapshotted_or_restored_by_rollback(env):
    token, _ = _post_link(env)
    proposal = _ok_tool(env, token, "propose_project_info_update", {"changes": [
        {"field": "project.description", "value": "第一版简介"},
        # Same as the project's visible fallback URL, so this is a no-op.
        {"field": "info.online_url", "value": "https://fallback.example"},
    ]})
    assert [c["field"] for c in proposal["detail"]["changes"]] == ["project.description"]
    with env.Session() as db:
        row = db.get(ProjectIntake, proposal["id"])
        assert row.payload["before"] == {"project.description": None}
        assert list(row.payload["beforeEffective"]) == ["project.description"]
        assert row.payload["after"] == {"project.description": "第一版简介"}
    accepted = _accept(env, proposal["id"])
    assert accepted["code"] == 0, accepted
    rid = accepted["data"]["revision"]["id"]

    later = _ok_tool(env, token, "propose_project_info_update", {"changes": [
        {"field": "info.online_url", "value": "https://later.example"},
    ]})
    assert _accept(env, later["id"])["code"] == 0
    rolled = env.client.post(f"{PREFIX}/info-revisions/{rid}/rollback").json()
    assert rolled["code"] == 0, rolled
    ws = env.client.get(f"{PREFIX}/projects/{env.p1}").json()["data"]
    assert ws["currentInfo"]["project.description"] == ""
    assert ws["currentInfo"]["info.online_url"] == "https://later.example"


def test_info_fallback_edit_conflicts_with_stale_proposal(env):
    token, _ = _post_link(env)
    proposal = _ok_tool(env, token, "propose_project_info_update", {"changes": [
        {"field": "info.online_url", "value": "https://proposed.example"},
    ]})
    with env.Session() as db:
        project = db.get(BizProject, env.p1)
        project.online_url = "https://edited-project.example"
        db.commit()
    conflict = _accept(env, proposal["id"])
    assert conflict["code"] == 4009 and "已被其他人修改" in conflict["message"]
    with env.Session() as db:
        project = db.get(BizProject, env.p1)
        assert project.online_url == "https://edited-project.example"
        assert db.query(BizProjectInfo).filter(BizProjectInfo.project_id == env.p1).count() == 0
        assert db.get(ProjectIntake, proposal["id"]).status == "pending"


def test_version_number_and_intake_constraints_exist():
    names = {c.name for c in ProjectDocumentVersion.__table__.constraints}
    assert "uq_project_document_version_no" in names
    assert "uq_project_document_version_intake" in names


def test_main_registers_project_intake_routes():
    from app.main import app as actual_app
    # This FastAPI version stores included routers lazily, so inspect the
    # generated OpenAPI schema instead of the private route wrapper objects.
    paths = set(actual_app.openapi().get("paths", {}))
    assert "/api/v1/project-intake/mcp" in paths
    assert "/api/v1/project-intake/inbox/{intake_id}/accept" in paths
