"""自定义页面安全 / 版本 / AI 草稿闭环测试（SQLite 隔离 + mock 模型）。"""

import copy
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


from app.api.v1 import screen as screen_api
from app.api.v1.custom import BizConn
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.ai import AiPromptPreview, AiProvider, AiUsage
from app.models.base import Base
from app.models.biz import AiScreenDraft, BizScreen, BizScreenRevision
from app.models.system import Menu
from app.models.user import Role, User
from app.services.screen_spec import AiResultError, parse_ai_result, spec_hash


SCREEN_TABLES = [
    Role.__table__,
    User.__table__,
    BizConn.__table__,
    BizScreen.__table__,
    BizScreenRevision.__table__,
    AiScreenDraft.__table__,
    AiPromptPreview.__table__,
    AiProvider.__table__,
    AiUsage.__table__,
    Menu.__table__,
]

SCREEN_PERMS = [
    "custom.screen.view",
    "custom.screen.create",
    "custom.screen.update",
    "custom.screen.delete",
    "custom.report.view",
    "custom.report.create",
    "custom.report.update",
    "custom.report.delete",
    "custom.conn.view",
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


def widget(title="旧文案", wid="t1", sql=None):
    w = {
        "id": wid,
        "type": "kpi" if sql else "text",
        "title": title,
        "x": 0,
        "y": 0,
        "w": 8,
        "h": 3,
    }
    if sql:
        w["sql"] = sql
    return w


def preview(env, sid, instruction="把标题改成新的", model="screen-model"):
    return ok(
        env.client.post(
            f"/api/v1/custom/screens/{sid}/ai/preview",
            json={
                "instruction": instruction,
                "providerId": env.ids.provider,
                "model": model,
            },
        )
    )


def draft(env, sid, p):
    return env.client.post(
        f"/api/v1/custom/screens/{sid}/ai/draft",
        json={"previewId": p["previewId"], "previewHash": p["previewHash"]},
    )


def fake_chat(monkeypatch, text, calls=None):
    """模拟 call_chat；text 可为字符串或可 JSON 序列化对象。"""

    async def fake(provider, model, messages, params, timeout=None, **kwargs):
        if calls is not None:
            calls.append(
                {
                    "provider": provider.name,
                    "model": model,
                    "messages": messages,
                    "params": params,
                    "timeout": timeout,
                }
            )
        return {
            "text": text if isinstance(text, str) else json.dumps(text, ensure_ascii=False),
            "usage": {"prompt_tokens": 11, "completion_tokens": 22, "total_tokens": 33},
        }

    monkeypatch.setattr(screen_api.ai_client, "call_chat", fake)


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_file = (tmp_path / "screen-ai.sqlite3").as_posix()
    engine = create_engine(
        "sqlite:///" + db_file,
        connect_args={"check_same_thread": False},
        future=True,
    )
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(engine, tables=SCREEN_TABLES)
    with Session() as db:
        admin_role = Role(role_name="管理员", role_code="admin", permissions=[])
        editor_role = Role(role_name="页面编辑", role_code="screen_editor", permissions=SCREEN_PERMS)
        report_role = Role(role_name="仅报表查看", role_code="report_viewer", permissions=["custom.report.view"])
        conn_role = Role(role_name="仅连接查看", role_code="conn_viewer", permissions=["custom.conn.view"])
        nobody_role = Role(role_name="无权限", role_code="screen_nobody", permissions=[])
        db.add_all([admin_role, editor_role, report_role, conn_role, nobody_role])
        db.flush()

        def add_user(username, role_id, real_name):
            u = User(username=username, password="x", real_name=real_name, role_id=role_id)
            db.add(u)
            return u

        admin = add_user("screen-admin", admin_role.id, "管理员")
        owner = add_user("screen-owner", editor_role.id, "页面作者")
        other = add_user("screen-other", editor_role.id, "另一位编辑")
        report_only = add_user("screen-report-viewer", report_role.id, "仅报表")
        conn_only = add_user("screen-conn-viewer", conn_role.id, "仅连接")
        nobody = add_user("screen-nobody", nobody_role.id, "无权限用户")
        db.flush()

        provider = AiProvider(
            name="Screen Test Provider",
            base_url="https://screen.example.test/v1",
            api_key="test",
            protocol="openai",
            model="screen-model",
            enabled=1,
            is_default=1,
            models_json=json.dumps(["screen-model", "alt-model"]),
        )
        db.add(provider)
        conn = BizConn(
            name="测试数据连接",
            db_type="postgres",
            host="127.0.0.1",
            port=5432,
            db_name="demo",
            username="demo",
            password="x",
            status=1,
        )
        db.add(conn)
        db.commit()
        ids = SimpleNamespace(
            admin=admin.id,
            owner=owner.id,
            other=other.id,
            report_only=report_only.id,
            conn_only=conn_only.id,
            nobody=nobody.id,
            provider=provider.id,
            conn=conn.id,
        )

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
    app.include_router(screen_api.router, prefix="/api/v1")
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_user
    client = TestClient(app)

    # 不实际连接测试数据库：元数据摘要给空结果（需要的测试可以自行覆盖 _run）。
    monkeypatch.setattr(screen_api, "collect_connection_schema", lambda db, ids: ([], []))

    ns = SimpleNamespace(Session=Session, engine=engine, client=client, ids=ids, state=state)
    ns.use = lambda who: state.__setitem__("user_id", ids.__dict__[who])
    ns.screen_count = lambda: _query_count(Session, BizScreen)
    try:
        yield ns
    finally:
        client.close()
        engine.dispose()


def _query_count(Session, model):
    with Session() as db:
        return db.query(model).count()


def make_screen(env, spec=None, kind="screen", name="经营驾驶舱", conn_id=None):
    env.use("owner")
    payload = {
        "name": name,
        "kind": kind,
        "spec": spec if spec is not None else {"widgets": [widget()]},
        "width": 1920 if kind == "screen" else 1200,
        "height": 1080 if kind == "screen" else 900,
        "conn_id": conn_id,
    }
    data = ok(env.client.post("/api/v1/custom/screens", json=payload))
    return data["id"]


# ---------------------------------------------------------------------------
# 权限与归属
# ---------------------------------------------------------------------------

def test_owner_scope_and_kind_action_permissions(env):
    sid = make_screen(env)
    env.use("owner")
    detail = ok(env.client.get(f"/api/v1/custom/screens/{sid}"))
    assert detail["version"] == 1 and detail["owner_id"] == env.ids.owner
    assert detail["canEdit"] is True

    # 同类权限、但不是归属人：读与写都不行；列表也不返回别人的页面
    env.use("other")
    bad(env.client.get(f"/api/v1/custom/screens/{sid}"), 4030)
    bad(env.client.put(f"/api/v1/custom/screens/{sid}", json={"name": "越权改名"}), 4030)
    assert ok(env.client.get("/api/v1/custom/screens", params={"kind": "screen"})) == []
    assert ok(env.client.get("/api/v1/custom/screens")) == []

    # 仅报表 view 权限不能看屏幕；仅连接 view 也不能列自定义页面（旧版串线已修）
    env.use("report_only")
    bad(env.client.get(f"/api/v1/custom/screens/{sid}"), 4030)
    bad(env.client.post("/api/v1/custom/screens", json={"name": "越权创建", "kind": "screen"}), 4030)
    env.use("conn_only")
    bad(env.client.get("/api/v1/custom/screens"), 4030)
    bad(env.client.post("/api/v1/custom/screens", json={"name": "越权创建", "kind": "screen"}), 4030)
    env.use("nobody")
    bad(env.client.get(f"/api/v1/custom/screens/{sid}"), 4030)

    # admin 保留全量能力
    env.use("admin")
    admin_detail = ok(env.client.get(f"/api/v1/custom/screens/{sid}"))
    assert admin_detail["id"] == sid and admin_detail["canEdit"] is True
    assert len(ok(env.client.get("/api/v1/custom/screens"))) == 1
    assert ok(env.client.get(f"/api/v1/custom/screens/{sid}/revisions"))["total"] == 1


def test_manual_save_expected_version_and_legacy_baseline(env):
    sid = make_screen(env)
    env.use("owner")
    bad(
        env.client.put(
            f"/api/v1/custom/screens/{sid}",
            json={"name": "冲突保存", "expectedVersion": 0},
        ),
        4009,
    )
    d2 = ok(
        env.client.put(
            f"/api/v1/custom/screens/{sid}",
            json={"name": "手动改名", "expectedVersion": 1},
        )
    )
    assert d2["version"] == 2 and d2["name"] == "手动改名"
    bad(
        env.client.put(
            f"/api/v1/custom/screens/{sid}",
            json={"name": "旧版请求", "expectedVersion": 1},
        ),
        4009,
    )
    # 兼容未提供 expectedVersion 的旧客户端
    d3 = ok(env.client.put(f"/api/v1/custom/screens/{sid}", json={"name": "旧客户端保存"}))
    assert d3["version"] == 3

    # 模拟升级前留下的历史行（无任何版本）。
    with env.Session() as db:
        legacy = BizScreen(
            name="旧大屏",
            kind="screen",
            spec={"widgets": []},
            width=1920,
            height=1080,
            status=1,
            sort_order=0,
        )
        db.add(legacy)
        db.commit()
        legacy_id = legacy.id
    l1 = ok(env.client.get(f"/api/v1/custom/screens/{legacy_id}"))
    assert l1["version"] == 0 and l1["owner_id"] is None
    after = ok(
        env.client.put(
            f"/api/v1/custom/screens/{legacy_id}",
            json={"name": "首次保存", "expectedVersion": 0},
        )
    )
    assert after["version"] == 2
    assert after["owner_id"] == env.ids.owner
    with env.Session() as db:
        revs = (
            db.query(BizScreenRevision)
            .filter(BizScreenRevision.screen_id == legacy_id)
            .order_by(BizScreenRevision.version)
            .all()
        )
        assert [x.version for x in revs] == [1, 2]
        assert revs[0].created_by is None and revs[1].created_by == env.ids.owner
        assert revs[0].name == "旧大屏" and revs[1].name == "首次保存"
    # 首次保存归属后，其他编辑不能再改
    env.use("other")
    bad(
        env.client.put(
            f"/api/v1/custom/screens/{legacy_id}",
            json={"name": "再改", "expectedVersion": 2},
        ),
        4030,
    )


def test_query_permission_and_sql_sandbox(env, monkeypatch):
    sid = make_screen(env)
    env.use("nobody")
    bad(env.client.post(f"/api/v1/custom/screens/{sid}/preview", json={}), 4030)
    env.use("conn_only")
    bad(env.client.post(f"/api/v1/custom/screens/{sid}/preview", json={}), 4030)
    env.use("report_only")
    bad(env.client.post(f"/api/v1/custom/screens/{sid}/preview", json={}), 4030)
    env.use("other")
    bad(env.client.post(f"/api/v1/custom/screens/{sid}/preview", json={}), 4030)
    env.use("nobody")
    bad(
        env.client.post(
            "/api/v1/custom/screens/run", json={"conn_id": env.ids.conn, "sql": "select 1"}
        ),
        4030,
    )
    # 只读权限和仅连接权限都不能借编辑器试跑去查任意连接
    for who in ("conn_only", "report_only"):
        env.use(who)
        bad(
            env.client.post(
                "/api/v1/custom/screens/run",
                json={"conn_id": env.ids.conn, "sql": "select 1"},
            ),
            4030,
        )
    env.use("owner")
    plain_preview = ok(env.client.post(f"/api/v1/custom/screens/{sid}/preview", json={}))
    assert plain_preview["widgets"]["t1"]["skip"] is True

    # 写 SQL 在调用任何数据库连接前就被拒绝
    denied_sql = bad(
        env.client.post(
            "/api/v1/custom/screens/run",
            json={"conn_id": env.ids.conn, "sql": "delete from biz_screen"},
        ),
        4001,
    )
    assert "只" in denied_sql["message"] or "单" in denied_sql["message"]
    assert screen_api._run(None, "update x set a=1")["errorCode"] == "policy"
    assert screen_api._run(None, "select 1; delete from x")["errorCode"] == "policy"

    # 用假连接验证 PostgreSQL：只读连接 + statement_timeout + 回滚关闭
    executed = []

    class FakeCursor:
        description = [("v",)]

        def execute(self, sql):
            executed.append(sql)
            assert sql == "SET LOCAL statement_timeout = 5000" or sql.lower().startswith("select")

        def fetchmany(self, n):
            assert n == 11
            return [(1,), (2,)]

        def close(self):
            pass

    class FakeReal:
        read_only = False
        rolled = 0
        closed = 0

        def cursor(self):
            return FakeCursor()

        def rollback(self):
            self.rolled += 1

        def close(self):
            self.closed += 1

    fake_real = FakeReal()
    monkeypatch.setattr(screen_api, "_open", lambda conn: ("postgres", fake_real))
    res = screen_api._run(object(), "select 1 as v", limit=10)
    assert res["rowCount"] == 2 and res["rows"] == [[1], [2]]
    assert fake_real.read_only is True
    assert "SET LOCAL statement_timeout = 5000" in executed
    assert fake_real.rolled >= 1 and fake_real.closed == 1

    # 数据库异常原文不回传（可能包含主机、凭据、SQL）
    class BoomCursor(FakeCursor):
        def execute(self, sql):
            raise RuntimeError("host=secret-host password=very-secret")

    class BoomReal(FakeReal):
        def cursor(self):
            return BoomCursor()

    monkeypatch.setattr(screen_api, "_open", lambda conn: ("postgres", BoomReal()))
    res = screen_api._run(object(), "select 1", limit=10)
    assert res.get("errorCode") == "failed"
    assert "secret" not in json.dumps(res, ensure_ascii=False)


# ---------------------------------------------------------------------------
# AI：冻结预览 / 草稿不落库 / 一次性消费 / 安全补丁 / 试跑预算
# ---------------------------------------------------------------------------

def test_ai_preview_is_frozen_hash_and_single_use(env, monkeypatch):
    sid = make_screen(env)
    env.use("owner")
    p = preview(env, sid)
    assert p["mode"] == "screen_ai" and p["screenId"] == sid and p["baseVersion"] == 1
    assert p["messageCount"] == 2 and len(p["messages"]) == 2
    assert p["messages"][0]["role"] == "system"
    assert "把标题改成新的" in p["messages"][0]["content"]
    assert "PAGE_SPEC_JSON_START" in p["messages"][1]["content"]
    assert p["tools"] == [] and p["allowedToolNames"] == [] and p["toolCount"] == 0
    assert p["params"]["temperature"] == 0.2 and p["params"]["max_tokens"] == 4096
    assert p["limits"]["timeoutSeconds"] == 90
    assert p["warnings"] and any("确认" in w for w in p["warnings"])
    assert p["specHash"] == spec_hash(ok(env.client.get(f"/api/v1/custom/screens/{sid}"))["spec"])

    with env.Session() as db:
        frozen = db.query(AiPromptPreview).filter(AiPromptPreview.preview_id == p["previewId"]).one()
        assert frozen.used_at is None and frozen.user_id == env.ids.owner
        assert frozen.snapshot["baseVersion"] == 1
        assert frozen.snapshot["specHash"] == p["specHash"]
        assert frozen.snapshot["model"] == "screen-model"
        assert db.query(AiScreenDraft).count() == 0

    # 错误 hash 只拒绝，不消耗预览
    bad(
        env.client.post(
            f"/api/v1/custom/screens/{sid}/ai/draft",
            json={"previewId": p["previewId"], "previewHash": "bad-hash"},
        ),
        4009,
    )
    calls = []
    fake_chat(
        monkeypatch,
        {
            "summary": "统一标题文案",
            "patch": [{"op": "update", "widgetId": "t1", "widget": {"title": "新文案"}}],
        },
        calls,
    )
    d = ok(draft(env, sid, p))
    assert d["status"] == "draft" and d["baseVersion"] == 1
    assert d["summary"] == "统一标题文案"
    assert d["candidateSpec"]["widgets"][0]["title"] == "新文案"
    assert d["diff"][0]["widgetId"] == "t1" and d["diff"][0]["action"] == "update"
    assert any(c["field"] == "title" for c in d["diff"][0]["changes"])
    assert d["previewData"]["widgets"]["t1"]["skip"] is True
    assert len(calls) == 1 and calls[0]["timeout"] == 90
    assert calls[0]["messages"][0]["role"] == "system"

    with env.Session() as db:
        frozen = db.query(AiPromptPreview).filter(AiPromptPreview.preview_id == p["previewId"]).one()
        assert frozen.used_at is not None
        screen = db.get(BizScreen, sid)
        assert screen.spec["widgets"][0]["title"] == "旧文案"
        assert db.query(BizScreenRevision).filter_by(screen_id=sid).count() == 1
        assert db.query(AiScreenDraft).filter_by(screen_id=sid).count() == 1
        assert db.query(AiUsage).filter_by(scene="screen_ai").count() == 1

    # 同一预览第二次被拒，不会再次调用模型
    bad(draft(env, sid, p), 4009)
    assert len(calls) == 1

    # 草稿候选只读试跑最多每组件 20 行样例；以上无 SQL 组件，故有 skip
    assert d["validation"]["ok"] is True


def test_ai_invalid_json_and_unsafe_patch_do_not_persist(env, monkeypatch):
    sid = make_screen(env)
    env.use("owner")
    p = preview(env, sid)
    fake_chat(monkeypatch, "这不是 JSON")
    bad(draft(env, sid, p), 4001)
    with env.Session() as db:
        assert db.query(AiScreenDraft).count() == 0
        assert db.query(BizScreenRevision).filter_by(screen_id=sid).count() == 1
        assert db.get(BizScreen, sid).spec["widgets"][0]["title"] == "旧文案"

    # 新的预览后才能再试：脚本注入标题必须被安全校验拒绝
    p2 = preview(env, sid)
    fake_chat(
        monkeypatch,
        {
            "summary": "危险补丁",
            "patch": [
                {
                    "op": "update",
                    "widgetId": "t1",
                    "widget": {"title": "<script>alert(1)</script>"},
                }
            ],
        },
    )
    r = bad(draft(env, sid, p2), 4001)
    assert "安全校验" in r["message"] or "HTML" in r["message"] or "危险" in r["message"]
    with env.Session() as db:
        assert db.query(AiScreenDraft).count() == 0
        assert db.get(BizScreen, sid).spec["widgets"][0]["title"] == "旧文案"

    # 模型输出 schema：未知顶层键 / 未知 op / 非法 JSON 都拒
    with pytest.raises(AiResultError):
        parse_ai_result(json.dumps({"summary": "x", "patch": [], "extra": 1}))
    with pytest.raises(AiResultError):
        parse_ai_result(json.dumps({"summary": "x", "patch": [{"op": "eval"}]}))
    with pytest.raises(AiResultError):
        parse_ai_result("not json")


def test_ai_candidate_sql_preview_is_capped(env, monkeypatch):
    ws = [widget("组件0", "t0", "select 1 as v")] + [
        widget(f"组件{i}", f"t{i}", "select 1 as v") for i in range(1, 33)
    ]
    sid = make_screen(env, spec={"widgets": ws}, conn_id=env.ids.conn)
    env.use("owner")
    p = preview(env, sid)
    fake_chat(
        monkeypatch,
        {"summary": "改首个标题", "patch": [{"op": "update", "widgetId": "t0", "widget": {"title": "新标题0"}}]},
    )
    run_calls = []

    def fake_run(conn, sql, limit=500, timeout_ms=5000):
        run_calls.append((limit, timeout_ms, sql))
        return {"columns": ["v"], "rows": [[1]], "rowCount": 1, "elapsedMs": 1, "truncated": False}

    monkeypatch.setattr(screen_api, "_run", fake_run)
    d = ok(draft(env, sid, p))
    assert len(run_calls) == 30
    assert all(call[0] == 20 for call in run_calls)
    assert all(0 < call[1] <= 5000 for call in run_calls)
    assert d["previewData"]["widgets"]["t0"]["rows"] == [[1]]
    assert any("预算" in w or "试跑" in w for w in d["validation"]["warnings"])
    assert d["previewData"]["widgets"]["t30"].get("errorCode") == "budget"


# ---------------------------------------------------------------------------
# 应用： CAS / 重复应用 / 回滚
# ---------------------------------------------------------------------------

def _make_draft_with_title(env, monkeypatch, sid, title="AI 新标题"):
    env.use("owner")
    p = preview(env, sid)
    fake_chat(
        monkeypatch,
        {"summary": "AI 修改标题", "patch": [{"op": "update", "widgetId": "t1", "widget": {"title": title}}]},
    )
    d = ok(draft(env, sid, p))
    assert d["status"] == "draft"
    return d


def test_apply_cas_double_apply_and_rollback(env, monkeypatch):
    sid = make_screen(env)
    d = _make_draft_with_title(env, monkeypatch, sid)
    env.use("owner")

    bad(
        env.client.post(
            f"/api/v1/custom/screens/{sid}/ai/apply",
            json={"draftId": d["draftId"], "expectedVersion": 0},
        ),
        4009,
    )
    assert ok(env.client.get(f"/api/v1/custom/screens/{sid}"))["version"] == 1


    applied = ok(
        env.client.post(
            f"/api/v1/custom/screens/{sid}/ai/apply",
            json={"draftId": d["draftId"], "expectedVersion": 1},
        )
    )
    assert applied["version"] == 2 and applied["spec"]["widgets"][0]["title"] == "AI 新标题"
    assert applied["name"] == "经营驾驶舱"

    # 重复应用不得二次写库/再次递增版本
    bad(
        env.client.post(
            f"/api/v1/custom/screens/{sid}/ai/apply",
            json={"draftId": d["draftId"], "expectedVersion": 2},
        ),
        4009,
    )
    assert ok(env.client.get(f"/api/v1/custom/screens/{sid}"))["version"] == 2
    with env.Session() as db:
        assert db.query(BizScreenRevision).filter_by(screen_id=sid).count() == 2
        assert db.query(AiScreenDraft).filter_by(draft_id=d["draftId"]).one().status == "applied"

    hist = ok(env.client.get(f"/api/v1/custom/screens/{sid}/revisions"))
    assert hist["currentVersion"] == 2 and hist["total"] == 2
    assert [it["version"] for it in hist["items"]] == [2, 1]
    assert hist["items"][0]["source"] == "ai" and hist["items"][0]["summary"] == d["summary"]
    assert hist["items"][1]["source"] == "manual"

    # 回滚：生成新版本，不删除历史
    bad(
        env.client.post(
            f"/api/v1/custom/screens/{sid}/revisions/1/restore",
            json={"expectedVersion": 1},
        ),
        4009,
    )
    restored = ok(
        env.client.post(
            f"/api/v1/custom/screens/{sid}/revisions/1/restore",
            json={"expectedVersion": 2},
        )
    )
    assert restored["version"] == 3
    assert restored["spec"]["widgets"][0]["title"] == "旧文案"
    hist2 = ok(env.client.get(f"/api/v1/custom/screens/{sid}/revisions"))
    assert hist2["currentVersion"] == 3 and hist2["total"] == 3
    assert hist2["items"][0]["source"] == "rollback"
    assert hist2["items"][0]["version"] == 3

    # 回滚之后旧草稿仍不能再次应用
    bad(
        env.client.post(
            f"/api/v1/custom/screens/{sid}/ai/apply",
            json={"draftId": d["draftId"], "expectedVersion": 3},
        ),
        4009,
    )


def test_ai_draft_stale_after_manual_update(env, monkeypatch):
    sid = make_screen(env)
    d = _make_draft_with_title(env, monkeypatch, sid, title="过期草稿标题")
    env.use("owner")
    manual = ok(
        env.client.put(
            f"/api/v1/custom/screens/{sid}",
            json={"name": "人工改名", "expectedVersion": 1},
        )
    )
    assert manual["version"] == 2

    bad(
        env.client.post(
            f"/api/v1/custom/screens/{sid}/ai/apply",
            json={"draftId": d["draftId"], "expectedVersion": 1},
        ),
        4009,
    )
    bad(
        env.client.post(
            f"/api/v1/custom/screens/{sid}/ai/apply",
            json={"draftId": d["draftId"], "expectedVersion": 2},
        ),
        4009,
    )
    current = ok(env.client.get(f"/api/v1/custom/screens/{sid}"))
    assert current["version"] == 2 and current["name"] == "人工改名"
    assert current["spec"]["widgets"][0]["title"] == "旧文案"
    with env.Session() as db:
        assert db.query(BizScreenRevision).filter_by(screen_id=sid).count() == 2
        assert db.query(AiScreenDraft).filter_by(draft_id=d["draftId"]).one().status == "draft"


def test_ai_draft_owner_and_discard(env, monkeypatch):
    sid = make_screen(env)
    d = _make_draft_with_title(env, monkeypatch, sid)
    env.use("other")
    # 同权限但不是归属人：apply/discard 都不能动
    bad(
        env.client.post(
            f"/api/v1/custom/screens/{sid}/ai/apply",
            json={"draftId": d["draftId"], "expectedVersion": 1},
        ),
        4030,
    )
    bad(
        env.client.post(
            f"/api/v1/custom/screens/{sid}/ai/draft/{d['draftId']}/discard", json={}
        ),
        4030,
    )
    env.use("owner")
    ok(
        env.client.post(
            f"/api/v1/custom/screens/{sid}/ai/draft/{d['draftId']}/discard", json={}
        )
    )
    bad(
        env.client.post(
            f"/api/v1/custom/screens/{sid}/ai/apply",
            json={"draftId": d["draftId"], "expectedVersion": 1},
        ),
        4009,
    )
    assert ok(env.client.get(f"/api/v1/custom/screens/{sid}"))["version"] == 1


def test_render_param_sql_contextual_injection_guard():
    render = screen_api._render_param_sql
    assert render("select {{n}} as total", {"n": " 42.5 "}) == "select 42.5 as total"
    assert render("select {{n}} as total", {"n": "1 union select 2"}) == "select {{n}} as total"
    assert render("select {{q}} as q", {"q": "abc"}) == "select {{q}} as q"
    injected = render("select '{{q}}' as q", {"q": "abc' OR 1=1 --"})
    assert injected == "select 'abc OR 11 --' as q" and injected.count("'") == 2
    semicolon = render("select '{{q}}' as q", {"q": "x'; DROP TABLE users; --"})
    assert semicolon.count("'") == 2 and "'" not in semicolon.split("'")[1]
    # 标识符 / dollar-quoted 字面量 / 注释中一律不替换。
    assert render('select "{{n}}" from t', {"n": "5"}) == 'select "{{n}}" from t'
    assert render("select $$ {{n}} $$", {"n": "5"}) == "select $$ {{n}} $$"
    assert render("select {{n}} -- {{n}}\n", {"n": "7"}) == "select 7 -- {{n}}\n"
    assert render("select {{n}} /* {{n}} */", {"n": "5"}) == "select 5 /* {{n}} */"


def test_preview_filter_options_work_for_view_only_owner(env, monkeypatch):
    from app.models.user import Role, User

    spec = {
        "widgets": [
            widget("数字", "kpi", "select {{n}} as n from base_numbers"),
            {
                "id": "f1", "type": "filter", "title": "地区", "x": 0, "y": 0, "w": 4, "h": 2,
                "conn_id": env.ids.conn, "filterControl": "select",
                "filterOptionsSql": "select name from region_options where region = '{{region}}'",
            },
            {
                "id": "f2", "type": "filter", "title": "自由输入", "x": 0, "y": 0, "w": 4, "h": 2,
                "conn_id": env.ids.conn, "filterControl": "input",
                "filterOptionsSql": "select secret from should_not_run_input",
            },
            {
                "id": "f3", "type": "filter", "title": "隐藏", "x": 0, "y": 0, "w": 4, "h": 2,
                "hidden": True, "conn_id": env.ids.conn, "filterControl": "select",
                "filterOptionsSql": "select secret from should_not_run_hidden",
            },
            {
                "id": "f4", "type": "filter", "title": "失效候选", "x": 0, "y": 0, "w": 4, "h": 2,
                "conn_id": env.ids.conn, "filterControl": "select",
                "filterOptionsSql": "select name from bad_options",
            },
        ]
    }
    sid = make_screen(env, spec=spec, conn_id=env.ids.conn)
    # 只有查看权限的归属人：不能调用编辑器 /run，但仍应能拿已保存筛选器的候选值。
    with env.Session() as db:
        owner = db.get(User, env.ids.owner)
        role = db.get(Role, owner.role_id)
        role.permissions = ["custom.screen.view"]
        db.commit()
    calls = []
    def fake_run(conn, sql, limit=500, **kwargs):
        calls.append(sql)
        if "region_options" in sql:
            return {"columns": ["name"], "rows": [["华东"], ["华北"], ["华东"], [None], [""]], "rowCount": 5, "error": ""}
        if "bad_options" in sql:
            return {"columns": [], "rows": [], "rowCount": 0, "error": "查询失败", "errorCode": "failed"}
        if "base_numbers" in sql:
            return {"columns": ["n"], "rows": [[7]], "rowCount": 1, "error": ""}
        return {"columns": [], "rows": [], "rowCount": 0, "error": ""}
    monkeypatch.setattr(screen_api, "_run", fake_run)
    env.use("owner")
    data = ok(env.client.post(f"/api/v1/custom/screens/{sid}/preview", json={"params": {"region": "华东", "n": "7"}}))
    assert data["filterOptions"]["f1"] == ["华东", "华北"]
    assert data["filterOptions"]["f4"] == []
    assert any("筛选候选值" in w for w in data["warnings"])
    joined = "\n".join(calls)
    assert "select name from region_options where region = '华东'" in joined
    assert "bad_options" in joined and "base_numbers" in joined
    assert "should_not_run" not in joined
