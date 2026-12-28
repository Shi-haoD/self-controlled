"""Offline account-status, first-login password-gate and role-status security tests."""

import asyncio
import json
from datetime import date
from types import SimpleNamespace

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker


@compiles(JSONB, "sqlite")
def _compile_jsonb_for_sqlite(element, compiler, **kw):
    return "JSON"


from app.api.v1 import auth as auth_api  # noqa: E402
from app.api.v1 import ai_task as ai_task_api  # noqa: E402
from app.api.v1 import apikey as apikey_api  # noqa: E402
from app.api.v1 import biz as biz_api  # noqa: E402
from app.api.v1 import dataset as dataset_api  # noqa: E402
from app.api.v1 import user as user_api  # noqa: E402
from app.core import deps, security  # noqa: E402
from app.core.database import get_db  # noqa: E402
from app.core.perms import get_user_permissions, is_superuser  # noqa: E402
from app.models.base import Base  # noqa: E402
from app.models.biz import BizDaily  # noqa: E402
from app.models.department import Department  # noqa: E402
from app.models.user import Role, User  # noqa: E402


class _FakePasswordContext:
    """Deterministic in-memory replacement for passlib CryptContext."""

    def hash(self, secret):
        return "test-hash$" + secret

    def verify(self, secret, hashed):
        return hashed == "test-hash$" + secret


def _install_fake_jwt(monkeypatch):
    # python-jose is absent from the test venv; conftest only installs a failing stub.
    def encode(payload, *args, **kwargs):
        return json.dumps({"sub": payload["sub"]})

    def decode(token, *args, **kwargs):
        try:
            payload = json.loads(token)
        except (TypeError, ValueError) as exc:
            raise deps.JWTError("invalid token") from exc
        if not isinstance(payload, dict) or "sub" not in payload:
            raise deps.JWTError("missing sub")
        return payload

    fake_jwt = SimpleNamespace(encode=encode, decode=decode, JWTError=deps.JWTError)
    monkeypatch.setattr(security, "jwt", fake_jwt)
    monkeypatch.setattr(deps, "jwt", fake_jwt)


@pytest.fixture
def account_env(tmp_path, monkeypatch):
    monkeypatch.setattr(security, "pwd_context", _FakePasswordContext())
    _install_fake_jwt(monkeypatch)
    db_file = (tmp_path / "account-security.sqlite3").as_posix()
    engine = create_engine("sqlite:///" + db_file, connect_args={"check_same_thread": False})
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(
        engine,
        tables=[User.__table__, Role.__table__, Department.__table__, BizDaily.__table__],
    )
    with Session() as db:
        admin_role = Role(role_name="管理员", role_code="admin", permissions=[], status=1)
        restricted = Role(
            role_name="受限账号",
            role_code="restricted_test",
            permissions=["ai.chat.view", "study.doc.view", "report.tools.use"],
            status=1,
        )
        viewer = Role(
            role_name="只读账号",
            role_code="viewer_test",
            permissions=["ai.chat.view"],
            status=1,
        )
        db.add_all([admin_role, restricted, viewer])
        db.flush()
        admin_user = User(
            username="ops_admin",
            password=security.get_password_hash("Admin#12345"),
            real_name="运维管理员",
            role_id=admin_role.id,
            status=1,
            must_change_password=False,
        )
        intern = User(
            username="intern",
            password=security.get_password_hash("Intern#12345"),
            real_name="已登录实习同学",
            role_id=restricted.id,
            status=1,
            must_change_password=False,
        )
        newbie = User(
            username="newbie",
            password=security.get_password_hash("Newbie#12345"),
            real_name="首次登录同学",
            role_id=restricted.id,
            status=1,
            must_change_password=True,
        )
        db.add_all([admin_user, intern, newbie])
        db.commit()
        ids = {
            "admin_id": admin_user.id,
            "admin_role_id": admin_role.id,
            "intern_id": intern.id,
            "newbie_id": newbie.id,
            "restricted_role_id": restricted.id,
            "viewer_role_id": viewer.id,
        }

    app = FastAPI()
    app.include_router(auth_api.router, prefix="/api/v1/auth")
    app.include_router(user_api.router, prefix="/api/v1/user")
    app.include_router(biz_api.router, prefix="/api/v1")

    def override_get_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    @app.get("/api/v1/security-probe")
    def security_probe(current_user: User = Depends(deps.get_current_user)):
        return {"id": current_user.id, "username": current_user.username}

    yield SimpleNamespace(client=TestClient(app), app=app, Session=Session, engine=engine, **ids)
    app.dependency_overrides.clear()
    engine.dispose()


def _login(client, username, password):
    response = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _token(client, username, password):
    body = _login(client, username, password)
    assert body["code"] == 0, body
    return body["data"]["accessToken"], body["data"]


def test_disabled_account_login_rejected_and_existing_token_invalidated(account_env):
    env = account_env
    payload = _login(env.client, "intern", "Intern#12345")
    assert payload["code"] == 0
    assert payload["data"]["mustChangePassword"] is False
    headers = _auth(payload["data"]["accessToken"])
    assert env.client.get("/api/v1/user/info", headers=headers).status_code == 200

    with env.Session() as db:
        user = db.get(User, env.intern_id)
        user.status = 0
        db.commit()
        assert get_user_permissions(db, user) == []

    for path in ("/api/v1/user/info", "/api/v1/auth/codes", "/api/v1/security-probe"):
        blocked = env.client.get(path, headers=headers)
        assert blocked.status_code == 401, path
    assert "认证凭证" in blocked.json()["detail"]

    disabled = _login(env.client, "intern", "Intern#12345")
    assert disabled["code"] == 1004
    assert "禁用" in disabled["message"]

    # Any non-1 status must be rejected, not just zero.
    with env.Session() as db:
        user = db.get(User, env.intern_id)
        user.status = 2
        db.commit()
    assert _login(env.client, "intern", "Intern#12345")["code"] == 1004


def test_first_login_gate_whitelist_then_password_change_unlocks_business_api(account_env):
    env = account_env
    token, data = _token(env.client, "newbie", "Newbie#12345")
    assert data["mustChangePassword"] is True
    headers = _auth(token)

    info = env.client.get("/api/v1/user/info", headers=headers)
    assert info.status_code == 200
    assert info.json()["data"]["roles"] == ["restricted_test"]

    codes = env.client.get("/api/v1/auth/codes", headers=headers)
    assert codes.status_code == 200
    assert codes.json()["data"] == ["ai.chat.view", "study.doc.view", "report.tools.use"]

    refreshed = env.client.post("/api/v1/auth/refresh", headers=headers)
    assert refreshed.status_code == 200 and refreshed.json()["code"] == 0
    refreshed_token = refreshed.json()["data"]["accessToken"]

    # A real protected business route and an admin route must be blocked first.
    biz = env.client.get("/api/v1/biz/daily", headers=headers)
    assert biz.status_code == 403
    assert "修改密码" in biz.json()["detail"]
    admin = env.client.get("/api/v1/admin/users", headers=headers)
    assert admin.status_code == 403 and "修改密码" in admin.json()["detail"]

    logout = env.client.post("/api/v1/auth/logout", headers=headers)
    assert logout.status_code == 200 and logout.json()["code"] == 0

    bad_old = env.client.post(
        "/api/v1/auth/change-password",
        headers=headers,
        json={"old_password": "wrong-password", "new_password": "Newbie#NewPass123"},
    )
    assert bad_old.status_code == 200 and bad_old.json()["code"] == 4010

    too_short = env.client.post(
        "/api/v1/auth/change-password",
        headers=headers,
        json={"old_password": "Newbie#12345", "new_password": "short"},
    )
    assert too_short.json()["code"] == 4001

    same_password = env.client.post(
        "/api/v1/auth/change-password",
        headers=headers,
        json={"old_password": "Newbie#12345", "new_password": "Newbie#12345"},
    )
    assert same_password.json()["code"] == 4001

    changed = env.client.post(
        "/api/v1/auth/change-password",
        headers=headers,
        json={"old_password": "Newbie#12345", "new_password": "Newbie#NewPass123"},
    )
    assert changed.status_code == 200 and changed.json()["code"] == 0

    with env.Session() as db:
        user = db.get(User, env.newbie_id)
        assert user.must_change_password is False
        assert user.password == "test-hash$Newbie#NewPass123"

    assert _login(env.client, "newbie", "Newbie#12345")["code"] == 1001
    new_token, new_data = _token(env.client, "newbie", "Newbie#NewPass123")
    assert new_data["mustChangePassword"] is False
    probe = env.client.get("/api/v1/security-probe", headers=_auth(new_token))
    assert probe.status_code == 200 and probe.json()["id"] == env.newbie_id
    assert env.client.get("/api/v1/security-probe", headers=headers).status_code == 200
    assert env.client.get("/api/v1/security-probe", headers=_auth(refreshed_token)).status_code == 200


def test_disabled_role_loses_permissions_and_admin_routes_immediately(account_env):
    env = account_env
    admin_token, _ = _token(env.client, "ops_admin", "Admin#12345")
    admin_headers = _auth(admin_token)
    assert env.client.get("/api/v1/admin/users", headers=admin_headers).json()["code"] == 0

    with env.Session() as db:
        db.get(Role, env.admin_role_id).status = 0
        # The legacy username override must not bypass a disabled assigned role.
        db.get(User, env.admin_id).username = "admin"
        db.commit()
        admin_user = db.get(User, env.admin_id)
        assert is_superuser(admin_user, db) is False
        assert get_user_permissions(db, admin_user) == []

    denied = env.client.get("/api/v1/admin/users", headers=admin_headers)
    assert denied.status_code == 403
    assert denied.json()["detail"] == "无权限：system.user.view"
    assert env.client.get("/api/v1/auth/codes", headers=admin_headers).json()["data"] == []
    assert env.client.get("/api/v1/user/info", headers=admin_headers).json()["data"]["roles"] == ["user"]

    # Re-enabling the same role takes effect on the next request, without re-login.
    with env.Session() as db:
        db.get(Role, env.admin_role_id).status = 1
        db.commit()
    restored = env.client.get("/api/v1/auth/codes", headers=admin_headers).json()["data"]
    assert "system.user.view" in restored
    assert env.client.get("/api/v1/admin/users", headers=admin_headers).json()["code"] == 0

    intern_token, _ = _token(env.client, "intern", "Intern#12345")
    intern_headers = _auth(intern_token)
    assert env.client.get("/api/v1/auth/codes", headers=intern_headers).json()["data"] == [
        "ai.chat.view",
        "study.doc.view",
        "report.tools.use",
    ]
    with env.Session() as db:
        db.get(Role, env.restricted_role_id).status = 0
        db.commit()
    assert env.client.get("/api/v1/auth/codes", headers=intern_headers).json()["data"] == []
    assert env.client.get("/api/v1/user/info", headers=intern_headers).json()["data"]["roles"] == ["user"]


def test_admin_create_disable_and_role_change_apply_without_relogin(account_env):
    env = account_env
    admin_token, _ = _token(env.client, "ops_admin", "Admin#12345")
    admin_headers = _auth(admin_token)

    created_response = env.client.post(
        "/api/v1/admin/users",
        headers=admin_headers,
        json={
            "username": "new_intern",
            "password": "Temp#12345",
            "real_name": "新受限账号",
            "role_id": env.restricted_role_id,
            "status": 1,
        },
    )
    assert created_response.status_code == 200, created_response.text
    created_body = created_response.json()
    assert created_body["code"] == 0, created_body
    created = created_body["data"]
    new_id = created["id"]
    assert created["must_change_password"] is True
    assert created["role_id"] == env.restricted_role_id
    assert "password" not in created

    with env.Session() as db:
        created_user = db.get(User, new_id)
        assert created_user.password == "test-hash$Temp#12345"
        assert created_user.must_change_password is True

    token, login_data = _token(env.client, "new_intern", "Temp#12345")
    assert login_data["mustChangePassword"] is True
    headers = _auth(token)
    assert env.client.get("/api/v1/auth/codes", headers=headers).json()["data"] == [
        "ai.chat.view",
        "study.doc.view",
        "report.tools.use",
    ]

    disabled = env.client.put(
        f"/api/v1/admin/users/{new_id}", headers=admin_headers, json={"status": 0}
    )
    assert disabled.status_code == 200 and disabled.json()["code"] == 0
    assert env.client.get("/api/v1/auth/codes", headers=headers).status_code == 401
    assert _login(env.client, "new_intern", "Temp#12345")["code"] == 1004

    reenabled = env.client.put(
        f"/api/v1/admin/users/{new_id}", headers=admin_headers, json={"status": 1}
    )
    assert reenabled.status_code == 200 and reenabled.json()["code"] == 0
    token_after_enable, enabled_data = _token(env.client, "new_intern", "Temp#12345")
    assert enabled_data["mustChangePassword"] is True
    headers_after_enable = _auth(token_after_enable)

    switched = env.client.put(
        f"/api/v1/admin/users/{new_id}",
        headers=admin_headers,
        json={"role_id": env.viewer_role_id},
    )
    assert switched.status_code == 200 and switched.json()["code"] == 0
    assert switched.json()["data"]["role_id"] == env.viewer_role_id
    assert env.client.get("/api/v1/auth/codes", headers=headers_after_enable).json()["data"] == [
        "ai.chat.view",
    ]


def test_admin_password_updates_force_first_login_gate_again(account_env):
    env = account_env
    admin_token, _ = _token(env.client, "ops_admin", "Admin#12345")
    admin_headers = _auth(admin_token)

    reset = env.client.post(
        f"/api/v1/admin/users/{env.intern_id}/password",
        headers=admin_headers,
        json={"password": "InternReset#123"},
    )
    assert reset.status_code == 200 and reset.json()["code"] == 0
    with env.Session() as db:
        intern = db.get(User, env.intern_id)
        assert intern.must_change_password is True
        assert intern.password == "test-hash$InternReset#123"

    assert _login(env.client, "intern", "Intern#12345")["code"] == 1001
    token, login_data = _token(env.client, "intern", "InternReset#123")
    assert login_data["mustChangePassword"] is True
    headers = _auth(token)
    assert env.client.get("/api/v1/auth/codes", headers=headers).json()["data"] == [
        "ai.chat.view",
        "study.doc.view",
        "report.tools.use",
    ]
    assert env.client.get("/api/v1/biz/daily", headers=headers).status_code == 403

    random_reset = env.client.post(
        f"/api/v1/admin/users/{env.intern_id}/reset-password", headers=admin_headers
    )
    assert random_reset.status_code == 200, random_reset.text
    random_body = random_reset.json()
    assert random_body["code"] == 0, random_body
    temporary_password = random_body["data"]["password"]
    assert isinstance(temporary_password, str) and len(temporary_password) >= 8
    with env.Session() as db:
        intern = db.get(User, env.intern_id)
        assert intern.must_change_password is True
        assert intern.password == "test-hash$" + temporary_password

    assert _login(env.client, "intern", "InternReset#123")["code"] == 1001
    _, random_login_data = _token(env.client, "intern", temporary_password)
    assert random_login_data["mustChangePassword"] is True


def test_public_register_cannot_choose_admin_role(account_env):
    env = account_env
    rejected = env.client.post(
        "/api/v1/auth/register",
        json={
            "username": "public_admin_try",
            "password": "Public#12345",
            "real_name": "注册者",
            "role": "admin",
        },
    )
    assert rejected.status_code == 200
    assert rejected.json()["code"] == 1003
    with env.Session() as db:
        assert db.query(User).filter(User.username == "public_admin_try").first() is None

    registered = env.client.post(
        "/api/v1/auth/register",
        json={
            "username": "public_user",
            "password": "Public#12345",
            "real_name": "普通注册者",
            "role": "user",
        },
    )
    assert registered.status_code == 200
    assert registered.json()["code"] == 0, registered.json()
    assert registered.json()["data"]["role"] == "user"
    with env.Session() as db:
        created = db.query(User).filter(User.username == "public_user").first()
        assert created is not None
        assert created.role_id != env.admin_role_id
        assert is_superuser(created, db) is False
        assert "system.user.view" not in get_user_permissions(db, created)


def test_daily_attachments_reject_display_text_and_accept_object_arrays(account_env):
    """The grid count label must never overwrite the daily attachment JSON array."""
    env = account_env
    admin = _token(env.client, "ops_admin", "Admin#12345")[0]
    headers = _auth(admin)
    created = env.client.post(
        "/api/v1/biz/daily",
        headers=headers,
        json={"work_date": "2026-12-28", "content": "附件格式回归测试", "actual_hours": 1},
    ).json()
    assert created["code"] == 0, created
    record_id = created["data"]["id"]
    attachment = {"name": "report.md", "url": "/uploads/daily/report.md", "size": 10, "type": "file", "ext": "md"}

    saved = env.client.put(
        f"/api/v1/biz/daily/{record_id}", headers=headers, json={"attachments": [attachment]}
    ).json()
    assert saved["code"] == 0, saved
    assert saved["data"]["attachments"] == [attachment]

    for bad in ("📎1 文件1", "[object Object]", "not-json", {"url": attachment["url"]}):
        blocked = env.client.put(
            f"/api/v1/biz/daily/{record_id}", headers=headers, json={"attachments": bad}
        ).json()
        assert blocked["code"] == 4000, (bad, blocked)
        assert "附件格式无效" in blocked["message"]

    bad_create = env.client.post(
        "/api/v1/biz/daily",
        headers=headers,
        json={"work_date": "2026-12-28", "content": "不可写入", "attachments": "📎1 文件1"},
    ).json()
    assert bad_create["code"] == 4000 and "附件格式无效" in bad_create["message"]

    with env.Session() as db:
        row = db.query(BizDaily).filter(BizDaily.id == record_id).one()
        assert json.loads(row.attachments) == [attachment]
        assert db.query(BizDaily).filter(BizDaily.content == "不可写入").count() == 0

    as_text = env.client.put(
        f"/api/v1/biz/daily/{record_id}", headers=headers, json={"attachments": json.dumps([attachment])}
    ).json()
    assert as_text["code"] == 0 and as_text["data"]["attachments"] == [attachment]
    cleared = env.client.put(
        f"/api/v1/biz/daily/{record_id}", headers=headers, json={"attachments": None}
    ).json()
    assert cleared["code"] == 0 and cleared["data"]["attachments"] is None


def test_disabled_admin_role_cannot_use_legacy_username_admin_scope(account_env):
    env = account_env

    class _ProbeQuery:
        def __init__(self):
            self.filter_calls = 0

        def filter(self, *args, **kwargs):
            self.filter_calls += 1
            return self

    with env.Session() as db:
        admin_user = db.get(User, env.admin_id)
        # Reproduce the legacy username-only administrator override. It used to be
        # enough even after the role was disabled; now the enabled role is required.
        admin_user.username = "admin"
        db.commit()
        assert is_superuser(admin_user, db) is True
        assert apikey_api._is_admin(admin_user, db) is True

        dataset_query = _ProbeQuery()
        assert dataset_api._scope(dataset_query, db, admin_user, BizDaily.user_id) is dataset_query
        assert dataset_query.filter_calls == 0
        biz_query = _ProbeQuery()
        biz_api._apply_filters(biz_query, BizDaily, {}, [], db, admin_user, True)
        assert biz_query.filter_calls == 0

        db.get(Role, env.admin_role_id).status = 0
        db.commit()
        assert is_superuser(admin_user, db) is False
        assert apikey_api._is_admin(admin_user, db) is False

        dataset_query = _ProbeQuery()
        dataset_api._scope(dataset_query, db, admin_user, BizDaily.user_id)
        assert dataset_query.filter_calls == 1
        biz_query = _ProbeQuery()
        biz_api._apply_filters(biz_query, BizDaily, {}, [], db, admin_user, True)
        assert biz_query.filter_calls == 1

        # The live in-memory AI task endpoint must not grant an admin-wide view
        # merely because the legacy login name is admin.
        saved_tasks = dict(ai_task_api.AI_TASKS)
        ai_task_api.AI_TASKS["legacy-admin-probe"] = {"user_id": env.intern_id}
        try:
            result = asyncio.run(ai_task_api.task_get("legacy-admin-probe", db, admin_user))
        finally:
            ai_task_api.AI_TASKS.clear()
            ai_task_api.AI_TASKS.update(saved_tasks)
        assert result["code"] == 4003

        # Re-enabling the role restores the admin-wide scope immediately.
        db.get(Role, env.admin_role_id).status = 1
        db.commit()
        assert is_superuser(admin_user, db) is True
        assert apikey_api._is_admin(admin_user, db) is True
        dataset_query = _ProbeQuery()
        dataset_api._scope(dataset_query, db, admin_user, BizDaily.user_id)
        assert dataset_query.filter_calls == 0


def test_missing_admin_role_does_not_keep_superuser_access(account_env):
    env = account_env
    token, _ = _token(env.client, "ops_admin", "Admin#12345")
    headers = _auth(token)
    assert env.client.get("/api/v1/admin/users", headers=headers).json()["code"] == 0

    with env.Session() as db:
        admin_user = db.get(User, env.admin_id)
        admin_user.username = "admin"
        admin_user.role_id = None
        db.commit()
        db.refresh(admin_user)
        assert admin_user.role_id is None
        assert is_superuser(admin_user, db) is False
        assert get_user_permissions(db, admin_user) == []

    # The old JWT is still valid for authentication, but it grants no admin ability.
    denied = env.client.get("/api/v1/admin/users", headers=headers)
    assert denied.status_code == 403
    assert denied.json()["detail"] == "无权限：system.user.view"
    assert env.client.get("/api/v1/auth/codes", headers=headers).json()["data"] == []
    assert env.client.get("/api/v1/user/info", headers=headers).json()["data"]["roles"] == [
        "user"
    ]

    # A missing/dangling role must also fail closed, even with the legacy username.
    with env.Session() as db:
        admin_user = db.get(User, env.admin_id)
        admin_user.role_id = env.admin_role_id + 999999
        db.commit()
        assert is_superuser(admin_user, db) is False
        assert get_user_permissions(db, admin_user) == []
    assert env.client.get("/api/v1/admin/users", headers=headers).status_code == 403


def test_generic_user_payload_cannot_change_forced_password_flag(account_env):
    env = account_env
    admin_token, _ = _token(env.client, "ops_admin", "Admin#12345")
    headers = _auth(admin_token)
    assert "must_change_password" not in {c.name for c in biz_api._writable_columns(User)}

    created_response = env.client.post(
        "/api/v1/admin/users",
        headers=headers,
        json={
            "username": "payload_reader",
            "password": "Temp#12345",
            "real_name": "不可绕过首次改密的账号",
            "role_id": env.restricted_role_id,
            "status": 1,
            "must_change_password": False,
        },
    )
    assert created_response.status_code == 200, created_response.text
    created = created_response.json()
    assert created["code"] == 0, created
    new_id = created["data"]["id"]
    assert created["data"]["must_change_password"] is True
    with env.Session() as db:
        assert db.get(User, new_id).must_change_password is True

    _, login_data = _token(env.client, "payload_reader", "Temp#12345")
    assert login_data["mustChangePassword"] is True

    cleared = env.client.put(
        f"/api/v1/admin/users/{new_id}",
        headers=headers,
        json={"must_change_password": False},
    )
    assert cleared.status_code == 200 and cleared.json()["code"] == 0
    assert cleared.json()["data"]["must_change_password"] is True
    with env.Session() as db:
        assert db.get(User, new_id).must_change_password is True

    # Both directions are server-managed: a generic put cannot flip the flag either way.
    with env.Session() as db:
        user = db.get(User, new_id)
        user.must_change_password = False
        db.commit()
    forced = env.client.put(
        f"/api/v1/admin/users/{new_id}",
        headers=headers,
        json={"must_change_password": True},
    )
    assert forced.status_code == 200 and forced.json()["code"] == 0
    with env.Session() as db:
        assert db.get(User, new_id).must_change_password is False

    # An admin password change still explicitly turns the first-login gate back on.
    reset = env.client.put(
        f"/api/v1/admin/users/{new_id}",
        headers=headers,
        json={"password": "Reset#12345", "must_change_password": False},
    )
    assert reset.status_code == 200 and reset.json()["code"] == 0
    with env.Session() as db:
        user = db.get(User, new_id)
        assert user.must_change_password is True
        assert user.password == "test-hash$Reset#12345"


def test_dataset_scope_uses_user_id_column_for_daily_type_and_study_queries(account_env):
    env = account_env
    with env.Session() as db:
        db.add_all(
            [
                BizDaily(
                    user_id=env.intern_id,
                    work_date=date(2026, 12, 1),
                    content="开发受限功能",
                    work_type="开发",
                    actual_hours=2.0,
                    rest_hours=None,
                ),
                BizDaily(
                    user_id=env.intern_id,
                    work_date=date(2026, 12, 2),
                    content="学习权限材料",
                    work_type="学习",
                    actual_hours=1.5,
                    rest_hours=None,
                ),
                BizDaily(
                    user_id=env.admin_id,
                    work_date=date(2026, 12, 1),
                    content="管理事项",
                    work_type="管理",
                    actual_hours=4.0,
                    rest_hours=None,
                ),
                BizDaily(
                    user_id=env.admin_id,
                    work_date=date(2026, 12, 3),
                    content="管理员学习",
                    work_type="学习",
                    actual_hours=8.0,
                    rest_hours=None,
                ),
            ]
        )
        db.commit()
        # BizDaily.rest_hours has a client-side default of 0; its dataset excludes rest
        # rows via `rest_hours IS NULL`, so clear the legacy default on these work rows.
        for record in db.query(BizDaily).all():
            record.rest_hours = None
        db.commit()

        intern = db.get(User, env.intern_id)
        daily_by_type = dataset_api.ds_daily_by_type(db, intern, {})
        assert daily_by_type["rows"] == [{"类型": "开发", "记录数": 1, "工时": 2.0}]

        study = dataset_api.ds_study(db, intern, {})
        assert study["total_hours"] == 1.5
        assert study["days"] == 1
        assert study["rows"] == [{"月份": "2026-12", "学习工时": 1.5}]
        assert study["samples"] == [{"日期": "2026-12-02", "内容": "学习权限材料"}]

        # The enabled admin role still sees both users' data after the column fix.
        admin = db.get(User, env.admin_id)
        admin_daily_by_type = dataset_api.ds_daily_by_type(db, admin, {})
        assert admin_daily_by_type["rows"] == [
            {"类型": "管理", "记录数": 1, "工时": 4.0},
            {"类型": "开发", "记录数": 1, "工时": 2.0},
        ]
        admin_study = dataset_api.ds_study(db, admin, {})
        assert admin_study["total_hours"] == 9.5
        assert admin_study["days"] == 2
