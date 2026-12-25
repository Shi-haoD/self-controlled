"""Octop sync: scoped MCP credential, package mirror, agent binding and admin API."""

import json
from types import SimpleNamespace

import pytest
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker


@compiles(JSONB, "sqlite")
def _jsonb_to_sqlite(element, compiler, **kw):
    return "JSON"


from app.api.v1 import ai_octop, ai_tools
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.ai import (
    AiExpert, AiExpertSkill, AiExpertSkillConfig, AiExpertSkillConfigRevision,
    AiExpertSkillPackage, AiSkill, AiSkillPackage, AiSkillPackageItem,
)
from app.models.ai_octop import AiMcpIntegrationToken, AiOctopLink, AiOctopSyncState
from app.models.base import Base
from app.models.user import Role, User
from app.services import ai_octop_sync as sync


class FakeOctop:
    """In-memory stand-in for the Octop HTTP API, including redacted header semantics."""

    def __init__(self):
        self.calls = []
        self._n = 0
        self.closed = False
        self.connector = {
            "enabled": True, "transport": "streamable_http",
            "url": "http://self-controlled.internal:8000/api/v1/report/ai-tools/mcp",
            "headers": {"X-MCP-Key": "legacy-only"},
        }
        self.packages = {"OLD_MANAGED": {"name": "旧受管包", "description": "", "skills": {}}}
        self.agents = [
            {"agent_id": "A1", "name": "小办", "template_name": "office-automation",
             "config": {"expert_source": {"slug": "office-automation"}},
             "skill_package_ids": ["Q52QVQ", "OLD_MANAGED"], "mcp_servers": ["existing-mcp"]},
            {"agent_id": "A2", "name": "无关智能体", "template_name": "research",
             "config": {"expert_source": {"slug": "unrelated"}},
             "skill_package_ids": ["Q52QVQ"], "mcp_servers": []},
        ]

    def close(self):
        self.closed = True

    def request(self, method, path, json_body=None):
        self.calls.append((method, path, json_body))
        if method == "GET" and path == "/api/connectors/custom-mcp":
            return {"servers": {"self_controlled": self.connector}}
        if method == "PATCH" and path == "/api/connectors/custom-mcp/servers/self_controlled":
            for k, v in (json_body or {}).get("headers", {}).items():
                if v is None:
                    self.connector["headers"].pop(k, None)
                else:
                    self.connector["headers"][k] = v
            self.connector["enabled"] = bool(json_body.get("enabled"))
            return {"servers": {"self_controlled": self.connector}}
        if method == "POST" and path == "/api/connectors/custom-mcp/test":
            ok = str(self.connector["headers"].get("Authorization", "")).startswith("Bearer scmcp_")
            return {"ok": ok, "status_code": 200 if ok else 401, "tool_count": 2,
                    "error": "" if ok else "认证失败"}
        if path == "/api/agents" and method == "GET":
            return self.agents
        if path.startswith("/api/agents/") and method == "PATCH":
            aid = path.rsplit("/", 1)[1]
            for agent in self.agents:
                if agent["agent_id"] == aid:
                    agent.update(json_body)
                    return agent
            raise AssertionError("unknown agent " + aid)
        if path == "/api/skill-packages" and method == "POST":
            self._n += 1
            rid = "REMOTE%d" % self._n
            if self._n == 1:  # the first remote library contains foreign + stale managed slugs
                skills = {"third-party": "keep me", "sc-stale-00000000": "remove me"}
            else:
                skills = {}
            self.packages[rid] = {"name": (json_body or {}).get("name", ""),
                                  "description": (json_body or {}).get("description", ""), "skills": skills}
            return {"skill_package_id": rid}
        if path.startswith("/api/skill-packages/"):
            parts = path.split("/")
            rid = parts[3]
            if method == "DELETE" and len(parts) == 4:
                self.packages.pop(rid, None)
                return None
            if rid not in self.packages:
                raise AssertionError("unknown package " + rid)
            pkg = self.packages[rid]
            if len(parts) == 4 and method == "GET":
                return {"skill_package_id": rid, "name": pkg["name"],
                        "description": pkg["description"],
                        "skills": [{"slug": slug} for slug in pkg["skills"]]}
            if len(parts) == 4 and method == "PATCH":
                for key in ("name", "description"):
                    if key in json_body:
                        pkg[key] = json_body[key]
                return {"skill_package_id": rid}
            if len(parts) == 5 and method == "POST":
                slug = json_body["name"]
                assert slug.startswith("sc-")
                pkg["skills"][slug] = json_body["content"]
                return {"slug": slug}
            if len(parts) == 6:
                slug = parts[5]
                if method == "PUT":
                    pkg["skills"][slug] = json_body["content"]
                    return {"slug": slug}
                if method == "DELETE":
                    pkg["skills"].pop(slug, None)
                    return None
        raise AssertionError("unexpected fake Octop call %s %s" % (method, path))


@pytest.fixture
def env(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///" + (tmp_path / "octop-sync.sqlite3").as_posix(),
                           connect_args={"check_same_thread": False}, future=True)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    tables = [Role.__table__, User.__table__, AiSkill.__table__, AiSkillPackage.__table__,
              AiSkillPackageItem.__table__, AiExpert.__table__, AiExpertSkill.__table__,
              AiExpertSkillPackage.__table__, AiExpertSkillConfig.__table__,
              AiExpertSkillConfigRevision.__table__, AiMcpIntegrationToken.__table__,
              AiOctopLink.__table__, AiOctopSyncState.__table__]
    Base.metadata.create_all(engine, tables=tables)
    with Session() as db:
        admin_role = Role(role_name="管理员", role_code="admin", permissions=[])
        member_role = Role(role_name="普通用户", role_code="member", permissions=[])
        db.add_all([admin_role, member_role])
        db.flush()
        admin = User(username="octop-admin", password="x", real_name="管理员", role_id=admin_role.id)
        member = User(username="octop-member", password="x", real_name="成员", role_id=member_role.id)
        db.add_all([admin, member])
        db.flush()
        s1 = AiSkill(code="office-docs", title="办公文档", description="办公文档制作", instructions="先确认目标，再产出文档。", allowed_tools=["list_issues"], version=2, enabled=True, builtin=True)
        s2 = AiSkill(code="private-research", title="个人私有技能", description="不应同步", instructions="only owner", enabled=True, builtin=False, owner_id=member.id)
        s3 = AiSkill(code="knowledge-research", title="知识库研究", description="检索知识库", instructions="引用必须带来源。", enabled=True, builtin=True)
        s4 = AiSkill(code="disabled-skill", title="停用技能", description="停用", instructions="do not sync", enabled=False, builtin=True)
        db.add_all([s1, s2, s3, s4])
        db.flush()
        p1 = AiSkillPackage(code="pkg-ops", name="经营包", description="经营分析成员", enabled=True)
        p2 = AiSkillPackage(code="pkg-off", name="停用包", description="停用包", enabled=False)
        db.add_all([p1, p2])
        db.flush()
        db.add_all([
            AiSkillPackageItem(package_id=p1.id, skill_id=s1.id, sort_order=1),
            AiSkillPackageItem(package_id=p1.id, skill_id=s3.id, sort_order=2),
            AiSkillPackageItem(package_id=p2.id, skill_id=s1.id, sort_order=1),
        ])
        ex = AiExpert(code="office-automation", name="小办·办公自动化", enabled=True, builtin=True, default_skill_code="office-docs")
        db.add(ex)
        db.commit()
        ids = SimpleNamespace(admin=admin.id, member=member.id)
    state = {"uid": ids.admin}

    def override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    def override_user():
        with Session() as db:
            return db.get(User, state["uid"])

    app = FastAPI()
    app.include_router(ai_octop.router, prefix="/api/v1/ai")
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    client = TestClient(app)
    fake = FakeOctop()
    monkeypatch.setenv("OCTOP_JWT_SECRET_B64", "unit-test-only-not-a-real-secret")
    monkeypatch.setenv("SC_OCTOP_SYNC_AUTO", "0")
    monkeypatch.setattr(sync, "OctopTransport", lambda: fake)
    ns = SimpleNamespace(Session=Session, client=client, ids=ids, state=state, fake=fake)
    ns.use = lambda who: state.__setitem__("uid", ids.__dict__[who])
    try:
        yield ns
    finally:
        client.close()
        engine.dispose()


def ok(resp):
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body.get("code") == 0, body
    return body.get("data")


def test_scoped_token_is_only_accepted_by_mcp_and_can_be_rotated(env, monkeypatch):
    with env.Session() as db:
        admin = db.get(User, env.ids.admin)
        raw, row = sync.issue_token(db, admin)
        assert raw.startswith("scmcp_") and row.token_hash != raw and raw not in (row.token_cipher or "")
        assert sync.authenticate_mcp_token(db, raw).id == env.ids.admin
        old = raw
        raw, row = sync.issue_token(db, admin)
        assert sync.authenticate_mcp_token(db, old) is None
        assert db.query(AiMcpIntegrationToken).count() == 1
    def reject(*args, **kwargs):
        raise HTTPException(status_code=401, detail="not a JWT")
    monkeypatch.setattr(ai_tools, "get_current_user", reject)
    app = FastAPI()

    def override_db():
        db = env.Session()
        try:
            yield db
        finally:
            db.close()

    @app.post("/mcp")
    def mcp_probe(request: Request, db=Depends(get_db)):
        user = ai_tools._mcp_auth(db, request)
        return JSONResponse({"uid": user.id if user else None})

    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)
    assert client.post("/mcp", headers={"Authorization": "Bearer " + raw}).json() == {"uid": env.ids.admin}
    assert client.post("/mcp", headers={"X-MCP-Key": raw}).json() == {"uid": None}
    assert client.post("/mcp", headers={"Authorization": "Bearer " + old}).json() == {"uid": None}
    with env.Session() as db:
        row = db.query(AiMcpIntegrationToken).one()
        row.scopes = ["other"]
        db.commit()
    assert client.post("/mcp", headers={"Authorization": "Bearer " + raw}).json() == {"uid": None}
    with env.Session() as db:
        row = db.query(AiMcpIntegrationToken).one()
        row.scopes = ["mcp.read"]
        db.commit()
        u = db.get(User, env.ids.admin)
        u.must_change_password = True
        db.commit()
    assert client.post("/mcp", headers={"Authorization": "Bearer " + raw}).json() == {"uid": None}
    client.close()


def test_admin_status_counts_pending_and_permissions(env):
    env.use("admin")
    data = ok(env.client.get("/api/v1/ai/octop-sync"))
    assert data["configured"] is True and data["autoSync"] is False
    assert data["status"] == "never" and data["pending"] >= 3
    assert data["token"] == {"exists": False}
    assert data["local"]["sharedEnabledSkills"] == 2
    assert data["local"]["enabledPackages"] == 1
    assert data["local"]["enabledExperts"] == 1
    env.use("member")
    body = env.client.get("/api/v1/ai/octop-sync").json()
    assert body["code"] == 4003
    body = env.client.post("/api/v1/ai/octop-sync/run").json()
    assert body["code"] == 4003


def test_run_sync_repairs_connector_mirrors_packages_and_preserves_external_bindings(env):
    env.use("admin")
    with env.Session() as db:
        db.add(AiOctopLink(kind="expert_package", local_key="old-expert", remote_id="OLD_MANAGED", status="synced", local_hash="old"))
        db.commit()
    first = ok(env.client.post("/api/v1/ai/octop-sync/run"))
    assert first["status"] == "success"
    assert first["summary"]["librarySkills"] == 2
    assert first["summary"]["desiredPackages"] == 3
    assert first["summary"]["matchedAgents"] == 1
    assert first["summary"]["retiredPackages"] == 1
    assert first["summary"]["mcpToolCount"] == 2
    assert first["token"]["exists"] is True and first["token"]["scopes"] == ["mcp.read"]
    assert first["connectorVerification"]["ok"] is True
    assert first["connectorVerification"]["connector"]["hasAuthorization"] is True  # saved connector after repair
    assert first["connectorVerification"]["connector"]["headerNames"] == ["Authorization"]
    assert first["connectorVerification"]["connectorBefore"]["hasAuthorization"] is False
    raw_token = env.fake.connector["headers"].get("Authorization", "")
    assert raw_token.startswith("Bearer scmcp_") and "X-MCP-Key" not in env.fake.connector["headers"]
    # The actual secret must not be returned in status/verification payloads
    serialized = json.dumps(first, ensure_ascii=False)
    assert raw_token.split(" ", 1)[1] not in serialized
    assert "legacy-only" not in serialized
    by_kind = {(l["kind"], l["localKey"]): l for l in first["links"]}
    assert by_kind[("expert_package", "old-expert")]["status"] == "retired"
    for key in [("library", "all"), ("package", "pkg-ops"), ("expert_package", "office-automation"), ("agent", "office-automation")]:
        assert by_kind[key]["status"] == "synced" and by_kind[key]["remoteId"]
    lib = next(p for p in env.fake.packages.values() if p["name"] == "Self · 共享技能库")
    assert "third-party" in lib["skills"], "foreign Octop skill must be preserved"
    assert "sc-stale-00000000" not in lib["skills"], "stale managed skill must be pruned"
    ours = [s for s in lib["skills"] if s.startswith("sc-")]
    assert len(ours) == 2
    assert all("# 办公文档" in lib["skills"][s] or "# 知识库研究" in lib["skills"][s] for s in ours)
    names = [p["name"] for p in env.fake.packages.values()]
    assert "Self · 经营包" in names and "Self · 小办·办公自动化 · 专家技能" in names
    pkg_off = next(p["description"] for p in env.fake.packages.values() if p["name"] == "Self · 经营包")
    assert "[self-controlled-sync:package:pkg-ops]" in pkg_off
    a1 = next(a for a in env.fake.agents if a["agent_id"] == "A1")
    assert "Q52QVQ" in a1["skill_package_ids"] and "OLD_MANAGED" not in a1["skill_package_ids"]
    assert "self_controlled" in a1["mcp_servers"] and "existing-mcp" in a1["mcp_servers"]
    assert len(a1["skill_package_ids"]) == 2
    a2 = next(a for a in env.fake.agents if a["agent_id"] == "A2")
    assert a2["skill_package_ids"] == ["Q52QVQ"] and a2["mcp_servers"] == []
    assert env.fake.closed is True
    # Idempotent second pass: no new package or agent patch, and old managed link not retired twice.
    env.fake.calls.clear()
    with env.Session() as db:
        admin = db.get(User, env.ids.admin)
        second = sync.run_sync(db, admin)
    assert second["status"] == "success" and second["summary"]["retiredPackages"] == 0
    assert not [c for c in env.fake.calls if c[0] == "POST" and c[1] == "/api/skill-packages"]
    assert not [c for c in env.fake.calls if c[0] == "PATCH" and c[1].startswith("/api/agents/")]
    assert second["pending"] == 0


def test_failed_creation_marks_error_without_claiming_success(env, monkeypatch):
    class Broken(FakeOctop):
        def request(self, method, path, json_body=None):
            if path == "/api/connectors/custom-mcp/test":
                return {"ok": False, "status_code": 401, "error": "认证失败"}
            return super().request(method, path, json_body)
    broken = Broken()
    monkeypatch.setattr(sync, "OctopTransport", lambda: broken)
    with env.Session() as db:
        admin = db.get(User, env.ids.admin)
        with pytest.raises(sync.OctopSyncError):
            sync.run_sync(db, admin)
        state = db.get(AiOctopSyncState, 1)
        assert state.status == "error" and "连接验证失败" in state.message
        assert db.query(AiOctopLink).count() == 0
    assert broken.closed is True
