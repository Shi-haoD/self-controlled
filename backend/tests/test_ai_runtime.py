"""Offline tests for Phase B: ai-runtime gateway, engine selection and runtime loop."""

import asyncio
import base64
import hashlib
import inspect
import json
import time
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text as sql_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker


@compiles(JSONB, "sqlite")
def _compile_jsonb_for_sqlite(element, compiler, **kw):
    return "JSON"


from app.api.v1 import ai as ai_api
from app.api.v1 import ai_control, ai_platform, ai_runtime_gateway as gw, ai_tools
from app.core.config import settings
from app.models.ai import (
    AiApproval,
    AiApprovalLease,
    AiArtifact,
    AiConfig,
    AiConversation,
    AiDocumentUsage,
    AiEvalAttempt,
    AiEvalCase,
    AiExpert,
    AiExpertSkill,
    AiExpertSkillConfig,
    AiExpertSkillConfigRevision,
    AiExpertSkillPackage,
    AiExpertVersion,
    AiKnowledgeDoc,
    AiMessage,
    AiProvider,
    AiPromptPreference,
    AiQuestion,
    AiRun,
    AiRunContext,
    AiRunLease,
    AiRunSkillManifest,
    AiRunEvent,
    AiRunStep,
    AiSchedule,
    AiScheduleRun,
    AiSkill,
    AiSkillPackage,
    AiSkillPackageItem,
    AiSkillVersion,
    AiTeam,
    AiUsage,
    AiWriteAction,
)
from app.models.base import Base
from app.models.biz import BizAiTask, BizIssue
from app.models.user import Role, User
from app.services import ai_agent, ai_runtime, ai_sandbox

PROVIDER_SECRET = "sk-runtime-secret-123"
MCP_PATH = "/api/v1/ai/internal/runtime/mcp"
MODEL_PATH = "/api/v1/ai/internal/runtime/model/v1/chat/completions"

NONADMIN_READONLY = [
    n
    for n in ai_agent.READONLY_TOOL_NAMES
    if n not in ai_agent.HOST_TOOL_NAMES and n not in ai_agent.WEB_TOOL_NAMES
]
ALLOWED_TOKEN_TOOLS = list(ai_agent.READONLY_TOOL_NAMES) + list(ai_agent.C4_TOOL_NAMES) + [
    "create_issue",
    "update_issue_status",
    "query_readonly",
    "tail_logs",
    "write_file",
    "edit_file",
    "list_hosts",
    "host_monitor_status",
    "execute",
]


class RuntimeTestEnv:
    def __init__(self, engine, Session, user_id, conversation_id, provider_id, ctx, audit_calls):
        self.engine = engine
        self.Session = Session
        self.user_id = user_id
        self.conversation_id = conversation_id
        self.provider_id = provider_id
        self.ctx = ctx
        self.audit_calls = audit_calls

    def session(self):
        return self.Session()


@pytest.fixture
def rt(tmp_path, monkeypatch):
    db_file = (tmp_path / "runtime-unit.sqlite3").as_posix()
    engine = create_engine(
        "sqlite:///" + db_file,
        connect_args={"check_same_thread": False, "timeout": 30},
        future=True,
    )
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(
        engine,
        tables=[
            User.__table__,
            Role.__table__,
            AiConfig.__table__,
            AiProvider.__table__,
            AiConversation.__table__,
            AiMessage.__table__,
            AiUsage.__table__,
            AiRun.__table__,
            AiRunStep.__table__,
            AiRunEvent.__table__,
            AiPromptPreference.__table__,
            AiApproval.__table__,
            AiApprovalLease.__table__,
            AiQuestion.__table__,
            AiWriteAction.__table__,
            AiRunLease.__table__,
            AiEvalAttempt.__table__,
            AiEvalCase.__table__,
            AiKnowledgeDoc.__table__,
            AiSchedule.__table__,
            AiScheduleRun.__table__,
            AiSkill.__table__,
            AiSkillVersion.__table__,
            AiTeam.__table__,
            AiExpert.__table__,
            AiExpertVersion.__table__,
            AiSkillPackage.__table__,
            AiSkillPackageItem.__table__,
            AiExpertSkill.__table__,
            AiExpertSkillPackage.__table__,
            AiExpertSkillConfig.__table__,
            AiExpertSkillConfigRevision.__table__,
            AiRunSkillManifest.__table__,
            AiRunContext.__table__,
            AiArtifact.__table__,
            AiDocumentUsage.__table__,
            BizAiTask.__table__,
            BizIssue.__table__,
        ],
    )
    with Session() as db:
        user = User(username="runtime-unit", password="not-a-real-password", real_name="Runtime Unit")
        db.add(user)
        db.flush()
        conv = AiConversation(user_id=user.id, title="runtime-unit-conversation")
        db.add(conv)
        db.flush()
        provider = AiProvider(
            name="Runtime Unit Provider",
            base_url="http://unit.invalid",
            api_key=PROVIDER_SECRET,
            protocol="openai",
            model="unit-model",
            enabled=1,
            is_default=1,
        )
        db.add(provider)
        db.commit()
        user_id = user.id
        conversation_id = conv.id
        provider_id = provider.id

    ctx = SimpleNamespace(permissions=["report.tools.use"], superuser=False)
    audit_calls = []

    def fake_is_superuser(user, db=None):
        return bool(ctx.superuser)

    def fake_get_user_permissions(db, user):
        return list(ctx.permissions)

    def fake_audit(*args, **kwargs):
        audit_calls.append((args, kwargs))

    monkeypatch.setattr(ai_agent, "SessionLocal", Session)
    monkeypatch.setattr(ai_runtime, "SessionLocal", Session)
    monkeypatch.setattr(gw, "SessionLocal", Session)
    monkeypatch.setattr(ai_agent, "is_superuser", fake_is_superuser)
    monkeypatch.setattr(ai_agent, "get_user_permissions", fake_get_user_permissions)
    monkeypatch.setattr(ai_tools, "_audit", fake_audit)
    for name in (
        "SC_ALLOW_QUERY", "SC_AI_AGENT_ENGINE", "SC_AI_RUNTIME_TOKEN", "SC_AI_RUNTIME_URL",
        "SC_AI_SANDBOX_URL", "SC_AI_SANDBOX_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)
    return RuntimeTestEnv(engine, Session, user_id, conversation_id, provider_id, ctx, audit_calls)


@pytest.fixture
def client(rt):
    app = FastAPI()
    app.include_router(gw.router, prefix="/api/v1/ai")
    with TestClient(app) as test_client:
        yield test_client


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def _auth(token):
    return {"Authorization": "Bearer " + token}


def _mcp(client, token, method="ping", params=None, msg_id=1):
    body = {"jsonrpc": "2.0", "id": msg_id, "method": method}
    if params is not None:
        body["params"] = params
    return client.post(MCP_PATH, json=body, headers=_auth(token))


def _new_run(rt, *, status="running"):
    with rt.session() as db:
        run = AiRun(
            conversation_id=rt.conversation_id,
            user_id=rt.user_id,
            mode="agent",
            status=status,
            model="unit-model",
            engine="octop-harness",
            engine_version="1.0.15",
            trace_id="trace-unit",
        )
        db.add(run)
        db.commit()
        return run.id


def _token(rt, run_id, **overrides):
    kwargs = dict(
        run_id=run_id,
        user_id=rt.user_id,
        provider_id=rt.provider_id,
        model="unit-model",
        allowed_tools=list(ALLOWED_TOKEN_TOOLS),
    )
    kwargs.update(overrides)
    return ai_runtime.create_run_token(**kwargs)


def _make_run(rt, **token_overrides):
    run_id = _new_run(rt)
    return run_id, _token(rt, run_id, **token_overrides)


def _forge_token(claims, header=None):
    header = header or {"alg": "HS256", "typ": "JWT"}
    head = ai_runtime._b64url_encode(json.dumps(header, separators=(",", ":")).encode())
    body = ai_runtime._b64url_encode(json.dumps(claims, separators=(",", ":"), ensure_ascii=False).encode())
    sig = ai_runtime._b64url_encode(ai_runtime._sign((head + "." + body).encode("ascii")))
    return head + "." + body + "." + sig


def _enable_runtime(monkeypatch):
    monkeypatch.setenv("SC_AI_RUNTIME_TOKEN", "svc-secret")
    monkeypatch.setenv("SC_AI_RUNTIME_URL", "http://runtime.invalid:8091/")


def _runtime_kwargs(rt, **overrides):
    kwargs = dict(
        user_id=rt.user_id,
        conversation_id=rt.conversation_id,
        provider=SimpleNamespace(
            id=rt.provider_id,
            name="Runtime Provider",
            base_url="http://unit.invalid",
            protocol="openai",
            api_key=PROVIDER_SECRET,
            model="unit-model",
        ),
        model="unit-model",
        messages=[
            {"role": "system", "content": "基础系统提示"},
            {"role": "user", "content": "请回答"},
        ],
        params={"temperature": 0.2},
        user_content="请回答",
        provider_id=rt.provider_id,
        provider_name="Runtime Provider",
        extra_instructions="专家指令",
        allowed_tool_names=["list_tables", "describe_table", "write_file"],
        skill_meta={"id": 1, "title": "技能", "code": "sk", "version": "2"},
        expert_meta={"id": 3, "name": "专家", "emoji": "emoji", "code": "exp1", "version": "1"},
        expert_hash="hash-xyz",
    )
    kwargs.update(overrides)
    return kwargs


def _install_fake_runtime(monkeypatch, events=(), *, status_code=200, body=b"", stream_error=None):
    state = SimpleNamespace(
        events=list(events),
        stream_calls=0,
        method=None,
        url=None,
        payload=None,
        headers=None,
        cancel_requests=[],
        stream_error=stream_error,
        status_code=status_code,
        body=body,
        timeouts=[],
        response_closed=0,
        client_closed=0,
    )

    class FakeResponse:
        def __init__(self):
            self.status_code = state.status_code

        async def aread(self):
            return state.body

        async def aiter_lines(self):
            for item in state.events:
                if callable(item):
                    result = item(state)
                    if inspect.isawaitable(result):
                        await result
                else:
                    yield "data: " + json.dumps(item, ensure_ascii=False)

    class FakeStreamCM:
        async def __aenter__(self):
            if state.stream_error is not None:
                raise state.stream_error
            return FakeResponse()

        async def __aexit__(self, *exc):
            state.response_closed += 1
            return False

    class FakeClient:
        def __init__(self, timeout=None):
            state.timeouts.append(timeout)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            state.client_closed += 1
            return False

        def stream(self, method, url=None, **kwargs):
            state.stream_calls += 1
            state.method = method
            state.url = url
            state.payload = kwargs.get("json")
            state.headers = kwargs.get("headers")
            return FakeStreamCM()

        async def post(self, url, **kwargs):
            state.cancel_requests.append({"url": url, "json": kwargs.get("json"), "headers": kwargs.get("headers")})
            return SimpleNamespace(status_code=200)

    monkeypatch.setattr(ai_runtime, "AsyncClient", FakeClient)
    return state


async def _collect(gen):
    return [event async for event in gen]


async def _drain_chat(rt, body):
    db = rt.Session()
    try:
        user = db.get(User, rt.user_id)
        response = await ai_api.chat_stream(body, db=db, current_user=user)
        chunks = []
        async for chunk in response.body_iterator:
            chunks.append(chunk.decode() if isinstance(chunk, bytes) else chunk)
        wire = "".join(chunks)
    finally:
        db.close()
    return [json.loads(line[6:]) for line in wire.splitlines() if line.startswith("data: ")]


# --------------------------------------------------------------------------
# runToken
# --------------------------------------------------------------------------


def test_run_token_roundtrip_and_is_not_user_jwt(rt):
    token = ai_runtime.create_run_token(
        run_id=7,
        user_id=rt.user_id,
        provider_id=rt.provider_id,
        model="unit-model",
        allowed_tools=["list_tables"],
    )
    claims = ai_runtime.decode_run_token(token)
    assert claims["typ"] == "ai_runtime"
    assert claims["run_id"] == 7
    assert claims["user_id"] == rt.user_id
    assert claims["provider_id"] == rt.provider_id
    assert claims["model"] == "unit-model"
    assert claims["allowed_tools"] == ["list_tables"]
    assert "sub" not in claims
    assert claims["exp"] - claims["iat"] >= 600
    assert ai_runtime.verify_run_token is ai_runtime.decode_run_token


def test_run_token_rejects_invalid_expired_wrong_type_and_tampering(rt, monkeypatch):
    token = _token(rt, 5)

    with pytest.raises(ai_runtime.RuntimeTokenError, match="缺少 runToken"):
        ai_runtime.decode_run_token("   ")

    with pytest.raises(ai_runtime.RuntimeTokenError, match="格式无效"):
        ai_runtime.decode_run_token("not-a-token")

    expired = ai_runtime.create_run_token(
        run_id=5,
        user_id=rt.user_id,
        provider_id=rt.provider_id,
        model="unit-model",
        allowed_tools=[],
        ttl_seconds=-1,
    )
    with pytest.raises(ai_runtime.RuntimeTokenError, match="已过期"):
        ai_runtime.decode_run_token(expired)

    claims = ai_runtime.decode_run_token(token)
    wrong_type = _forge_token({**claims, "typ": "user_access"})
    with pytest.raises(ai_runtime.RuntimeTokenError, match="类型无效"):
        ai_runtime.decode_run_token(wrong_type)

    bad_tools = _forge_token({**claims, "allowed_tools": "list_tables"})
    with pytest.raises(ai_runtime.RuntimeTokenError, match="allowed_tools"):
        ai_runtime.decode_run_token(bad_tools)

    head, payload, sig = token.split(".")
    tampered_claims = dict(claims)
    tampered_claims["user_id"] = rt.user_id + 1
    tampered_payload = ai_runtime._b64url_encode(
        json.dumps(tampered_claims, separators=(",", ":")).encode()
    )
    with pytest.raises(ai_runtime.RuntimeTokenError, match="签名无效"):
        ai_runtime.decode_run_token(head + "." + tampered_payload + "." + sig)

    monkeypatch.setattr(settings, "JWT_SECRET", "rotated-other-secret")
    with pytest.raises(ai_runtime.RuntimeTokenError, match="签名无效"):
        ai_runtime.decode_run_token(token)


# --------------------------------------------------------------------------
# engine selection
# --------------------------------------------------------------------------


def test_choose_agent_engine_and_runtime_helpers(rt, monkeypatch):
    openai_provider = SimpleNamespace(protocol="openai")
    anthropic_provider = SimpleNamespace(protocol="anthropic")

    assert ai_runtime.runtime_url() == "http://ai-runtime:8091"
    assert ai_runtime.get_agent_engine_setting() == "legacy"
    assert ai_runtime.runtime_configured() is False
    assert ai_runtime.runtime_engine_enabled() is False
    assert ai_runtime.choose_agent_engine(openai_provider) == "legacy"

    monkeypatch.setenv("SC_AI_AGENT_ENGINE", "octop_harness")
    assert ai_runtime.choose_agent_engine(openai_provider) == "legacy"
    assert ai_runtime.runtime_engine_enabled() is False

    monkeypatch.setenv("SC_AI_RUNTIME_TOKEN", "svc-secret")
    monkeypatch.setenv("SC_AI_RUNTIME_URL", "http://runtime.invalid:8091///")
    assert ai_runtime.runtime_url() == "http://runtime.invalid:8091"
    assert ai_runtime.runtime_configured() is True
    assert ai_runtime.runtime_engine_enabled() is True
    assert ai_runtime.choose_agent_engine(openai_provider) == "octop_harness"
    assert ai_runtime.choose_agent_engine(SimpleNamespace(protocol="OPENAI")) == "octop_harness"
    assert ai_runtime.choose_agent_engine(anthropic_provider) == "legacy"
    assert ai_runtime.choose_agent_engine(SimpleNamespace()) == "legacy"

    monkeypatch.setenv("SC_AI_AGENT_ENGINE", "octop-harness")
    assert ai_runtime.get_agent_engine_setting() == "octop_harness"
    monkeypatch.setenv("SC_AI_AGENT_ENGINE", "legacy")
    assert ai_runtime.choose_agent_engine(openai_provider) == "legacy"


def test_agent_chat_stream_dispatches_to_runtime_or_legacy_by_setting(rt, monkeypatch):
    calls = []

    async def fake_runtime_events(**kwargs):
        calls.append(("runtime", kwargs))
        yield {
            "type": "run_start",
            "runId": 1,
            "mode": "agent",
            "conversationId": kwargs["conversation_id"],
            "engine": "octop-harness",
            "engineVersion": "1.0.15",
            "traceId": "trace-stub",
        }
        yield {
            "type": "done",
            "done": True,
            "conversationId": kwargs["conversation_id"],
            "latencyMs": 1,
            "usage": {},
        }

    async def fake_legacy_events(**kwargs):
        calls.append(("legacy", kwargs))
        yield {
            "type": "run_start",
            "runId": 1,
            "mode": "agent",
            "conversationId": kwargs["conversation_id"],
            "engine": "legacy",
            "engineVersion": None,
            "traceId": None,
        }
        yield {
            "type": "done",
            "done": True,
            "conversationId": kwargs["conversation_id"],
            "latencyMs": 1,
            "usage": {},
        }

    monkeypatch.setattr(ai_runtime, "run_runtime_agent_events", fake_runtime_events)
    monkeypatch.setattr(ai_agent, "run_agent_events", fake_legacy_events)

    events = asyncio.run(_drain_chat(rt, {"mode": "agent", "content": "第一问"}))
    assert calls[-1][0] == "legacy"
    assert events[0]["engine"] == "legacy"

    monkeypatch.setenv("SC_AI_AGENT_ENGINE", "octop_harness")
    monkeypatch.setenv("SC_AI_RUNTIME_TOKEN", "svc-secret")
    events = asyncio.run(_drain_chat(rt, {"mode": "agent", "content": "第二问"}))
    assert calls[-1][0] == "runtime"
    assert events[0]["engine"] == "octop-harness"
    assert events[0]["engineVersion"] == "1.0.15"

    runtime_kwargs = calls[1][1]
    legacy_kwargs = calls[0][1]
    assert set(runtime_kwargs) == set(legacy_kwargs)
    assert runtime_kwargs["provider"].protocol == "openai"
    assert runtime_kwargs["provider"].id == rt.provider_id
    assert runtime_kwargs["provider_name"] == "Runtime Unit Provider"
    assert runtime_kwargs["model"] == "unit-model"
    assert runtime_kwargs["user_content"] == "第二问"
    assert isinstance(runtime_kwargs["params"], dict)

    monkeypatch.delenv("SC_AI_RUNTIME_TOKEN")
    asyncio.run(_drain_chat(rt, {"mode": "agent", "content": "第三问"}))
    assert calls[-1][0] == "legacy"

    monkeypatch.setenv("SC_AI_RUNTIME_TOKEN", "svc-secret")
    with rt.session() as db:
        provider = db.get(AiProvider, rt.provider_id)
        provider.protocol = "anthropic"
        db.commit()
    asyncio.run(_drain_chat(rt, {"mode": "agent", "content": "第四问"}))
    assert calls[-1][0] == "legacy"

    assert [name for name, _ in calls] == ["legacy", "runtime", "legacy", "legacy"]


# --------------------------------------------------------------------------
# gateway auth
# --------------------------------------------------------------------------


def test_gateway_auth_rejections(rt, client):
    r = client.post(MCP_PATH, json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert r.status_code == 401

    r = client.post(MCP_PATH, json={"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers=_auth("not-a-token"))
    assert r.status_code == 401

    run_id, token = _make_run(rt)
    r = _mcp(client, token, "ping")
    assert r.status_code == 200
    assert r.json()["result"] == {}

    expired = _token(rt, run_id, ttl_seconds=-1)
    assert _mcp(client, expired, "ping").status_code == 401

    wrong_user = _token(rt, run_id, user_id=rt.user_id + 1)
    r = _mcp(client, wrong_user, "ping")
    assert r.status_code == 403
    assert "不匹配" in r.text

    missing_run = _token(rt, 987654)
    r = _mcp(client, missing_run, "ping")
    assert r.status_code == 403

    # a normal user-style JWT typ cannot be used as a runToken
    claims = ai_runtime.decode_run_token(token)
    r = _mcp(client, _forge_token({**claims, "typ": "access"}), "ping")
    assert r.status_code == 401

    with rt.session() as db:
        run = db.get(AiRun, run_id)
        run.status = "success"
        db.commit()
    r = _mcp(client, token, "ping")
    assert r.status_code == 409
    assert "令牌已失效" in r.text
    # model gateway uses the same check
    r = client.post(MODEL_PATH, json={"messages": [{"role": "user", "content": "hi"}]}, headers=_auth(token))
    assert r.status_code == 409


def test_gateway_rejects_disabled_and_must_change_password_users(rt, client):
    run_id, token = _make_run(rt)

    with rt.session() as db:
        user = db.get(User, rt.user_id)
        user.status = 0
        db.commit()
    r = _mcp(client, token, "ping")
    assert r.status_code == 403
    assert "当前用户不可用" in r.text

    with rt.session() as db:
        user = db.get(User, rt.user_id)
        user.status = 1
        user.must_change_password = 1
        db.commit()
    r = _mcp(client, token, "ping")
    assert r.status_code == 403
    assert "当前用户不可用" in r.text
    r = client.post(MODEL_PATH, json={"messages": [{"role": "user", "content": "hi"}]}, headers=_auth(token))
    assert r.status_code == 403

    with rt.session() as db:
        user = db.get(User, rt.user_id)
        user.must_change_password = 0
        db.commit()
    assert _mcp(client, token, "ping").status_code == 200


# --------------------------------------------------------------------------
# MCP protocol basics
# --------------------------------------------------------------------------


def test_mcp_initialize_ping_notifications_and_unknown_method(rt, client):
    run_id, token = _make_run(rt)

    r = _mcp(
        client,
        token,
        "initialize",
        {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "unit-test", "version": "1.0"},
        },
        msg_id=11,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["jsonrpc"] == "2.0"
    assert body["id"] == 11
    result = body["result"]
    assert result["protocolVersion"] == "2025-03-26"
    assert result["capabilities"] == {"tools": {"listChanged": False}}
    assert result["serverInfo"]["name"] == gw.MCP_SERVER_NAME
    assert result["serverInfo"]["version"] == gw.MCP_SERVER_VERSION

    echo = _mcp(client, token, "initialize", {"protocolVersion": "2024-11-05"}, msg_id=12)
    assert echo.json()["result"]["protocolVersion"] == "2024-11-05"

    ping = _mcp(client, token, "ping", msg_id=13)
    assert ping.status_code == 200
    assert ping.json() == {"jsonrpc": "2.0", "id": 13, "result": {}}

    note = client.post(
        MCP_PATH,
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers=_auth(token),
    )
    assert note.status_code == 202
    assert note.content == b""

    unknown = _mcp(client, token, "resources/list", msg_id=14)
    assert unknown.status_code == 200
    assert unknown.json()["error"]["code"] == -32601

    # JSON-RPC batch may mix requests and notifications
    batch = client.post(
        MCP_PATH,
        json=[
            {"jsonrpc": "2.0", "id": 21, "method": "ping"},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 22, "method": "bogus"},
        ],
        headers=_auth(token),
    )
    assert batch.status_code == 200
    items = batch.json()
    assert [item["id"] for item in items] == [21, 22]
    assert items[1]["error"]["code"] == -32601

    only_notes = client.post(
        MCP_PATH,
        json=[{"jsonrpc": "2.0", "method": "notifications/cancelled"}],
        headers=_auth(token),
    )
    assert only_notes.status_code == 202

    bad_json = client.post(MCP_PATH, content=b"{not-json", headers={**_auth(token), "Content-Type": "application/json"})
    assert bad_json.status_code == 400
    assert bad_json.json()["error"]["code"] == -32700

    # unauthenticated initialize must be rejected as well
    assert client.post(MCP_PATH, json={"jsonrpc": "2.0", "id": 1, "method": "initialize"}).status_code == 401


def test_mcp_tools_list_only_effective_readonly_intersection(rt, client, monkeypatch):
    run_id, token = _make_run(rt)

    def names():
        response = _mcp(client, token, "tools/list", msg_id=31)
        assert response.status_code == 200
        return [tool["name"] for tool in response.json()["result"]["tools"]], response.json()["result"]["tools"]

    listed, tools = names()
    # token allows everything (incl. write/host/query/tail) but effective list is readonly only
    assert set(listed) == set(NONADMIN_READONLY)
    assert len(listed) == len(set(listed))
    for tool in tools:
        assert tool["description"]
        schema = tool["inputSchema"]
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert "properties" in schema
    assert not ({"create_issue", "update_issue_status", "query_readonly", "tail_logs"} & set(listed))

    # server-side env flag SC_ALLOW_QUERY cannot re-add query_readonly in phase B
    monkeypatch.setenv("SC_ALLOW_QUERY", "1")
    listed, _ = names()
    assert "query_readonly" not in listed
    monkeypatch.delenv("SC_ALLOW_QUERY")

    # permission withdrawn after the run started: next request sees empty list
    rt.ctx.permissions = []
    listed, _ = names()
    assert listed == []
    rt.ctx.permissions = ["report.tools.use"]

    # superuser: host tools and approval-gated write tools are now advertised;
    # query_readonly and tail_logs remain outside the runtime allowlist.
    rt.ctx.superuser = True
    listed, _ = names()
    assert "execute" not in listed  # sandbox service not configured: do not advertise it
    monkeypatch.setenv("SC_AI_SANDBOX_URL", "http://sandbox.invalid:8092")
    monkeypatch.setenv("SC_AI_SANDBOX_TOKEN", "sandbox-test-token")
    listed, _ = names()
    assert set(listed) == (set(ai_agent.READONLY_TOOL_NAMES) - set(ai_agent.WEB_TOOL_NAMES)) | set(ai_tools.WRITE_TOOL_NAMES) | set(ai_agent.C4_READ_TOOL_NAMES)
    # C4 tools are only listed when both the runToken and live permissions allow them.
    assert set(ai_agent.C4_TOOL_NAMES) <= set(listed)
    assert "execute" in listed
    assert set(ai_agent.HOST_TOOL_NAMES) <= set(listed)
    assert {"write_file", "edit_file"} <= set(listed)
    assert not ({"query_readonly", "tail_logs"} & set(listed))
    rt.ctx.superuser = False


# --------------------------------------------------------------------------
# MCP tools/call
# --------------------------------------------------------------------------


def test_mcp_tools_call_success_writes_steps_and_audits(rt, client, monkeypatch):
    run_id, token = _make_run(rt)
    executed = []

    def fake_list_tables(db, user, args):
        executed.append(("list_tables", user.id, dict(args)))
        return {"tables": ["biz_daily"], "total": 1}

    def fake_describe_table(db, user, args):
        executed.append(("describe_table", user.id, dict(args)))
        return {"table": args["table"], "columns": ["id", "name"]}

    monkeypatch.setitem(ai_tools.DISPATCH, "list_tables", fake_list_tables)
    monkeypatch.setitem(ai_tools.DISPATCH, "describe_table", fake_describe_table)
    rt.audit_calls.clear()

    response = _mcp(client, token, "tools/call", {"name": "self_list_tables", "arguments": {}}, msg_id=41)
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == 41
    result = body["result"]
    assert result["isError"] is False
    assert result["content"][0]["type"] == "text"
    assert json.loads(result["content"][0]["text"]) == {"tables": ["biz_daily"], "total": 1}

    response = _mcp(client, token, "tools/call", {"name": "describe_table", "arguments": {"table": "biz_daily"}}, msg_id=42)
    result = response.json()["result"]
    assert result["isError"] is False
    assert "biz_daily" in result["content"][0]["text"]

    assert executed == [
        ("list_tables", rt.user_id, {}),
        ("describe_table", rt.user_id, {"table": "biz_daily"}),
    ]
    # audit was called (ai_tools._audit patched in fixture)
    assert len(rt.audit_calls) == 2

    with rt.session() as db:
        steps = db.query(AiRunStep).filter(AiRunStep.run_id == run_id).order_by(AiRunStep.seq).all()
        assert len(steps) == 2
        first, second = steps
        assert first.name == "list_tables"
        assert first.title == ai_tools.TOOL_MAP["list_tables"]["title"]
        assert first.args == {}
        assert first.ok is True
        assert first.error is None
        assert first.duration_ms is not None and first.duration_ms >= 0
        assert json.loads(first.result) == {"tables": ["biz_daily"], "total": 1}
        assert first.seq == 1
        assert second.name == "describe_table"
        assert second.args == {"table": "biz_daily"}
        assert second.ok is True
        assert second.seq == 2
        assert second.create_time is not None


def test_mcp_tools_call_rejects_injected_tools_without_execution(rt, client, monkeypatch):
    run_id, token = _make_run(rt)
    called = []

    def sentinel(name):
        def _handler(db, user, args):
            called.append(name)
            return {"ok": True}
        return _handler

    for name in (
        "create_issue",
        "update_issue_status",
        "query_readonly",
        "tail_logs",
        "write_file",
    ):
        monkeypatch.setitem(ai_tools.DISPATCH, name, sentinel(name))

    for name in (
        "create_issue",
        "update_issue_status",
        "query_readonly",
        "tail_logs",
        "write_file",
        "self_write_file",
        "execute",
        "self_execute",
        "list_hosts",
    ):
        r = _mcp(client, token, "tools/call", {"name": name, "arguments": {}})
        payload = r.json()["result"]
        assert payload["isError"] is True, name
        assert payload["content"][0]["text"].startswith("工具调用失败：")

    # superuser still cannot use permanently gated/disabled or unknown tools.
    # Writing tools are covered separately by approval tests (they are no
    # longer rejected outright: they need ai.chat.write plus a pending approval).
    rt.ctx.superuser = True
    for name in ("query_readonly", "tail_logs", "execute", "self_execute"):
        r = _mcp(client, token, "tools/call", {"name": name, "arguments": {}})
        assert r.json()["result"]["isError"] is True
    rt.ctx.superuser = False

    assert called == []
    with rt.session() as db:
        assert db.query(AiRunStep).filter(AiRunStep.run_id == run_id).count() == 0


def test_mcp_tools_call_rechecks_permission_each_request(rt, client, monkeypatch):
    run_id, token = _make_run(rt)
    called = []

    def fake_list_tables(db, user, args):
        called.append(True)
        return {"tables": []}

    monkeypatch.setitem(ai_tools.DISPATCH, "list_tables", fake_list_tables)

    ok = _mcp(client, token, "tools/call", {"name": "list_tables", "arguments": {}})
    assert ok.json()["result"]["isError"] is False

    # role/permission withdrawn between calls: the same token is rejected now
    rt.ctx.permissions = []
    denied = _mcp(client, token, "tools/call", {"name": "self_list_tables", "arguments": {}})
    body = denied.json()["result"]
    assert body["isError"] is True
    assert "report.tools.use" in body["content"][0]["text"]
    assert len(called) == 1
    with rt.session() as db:
        assert db.query(AiRunStep).filter(AiRunStep.run_id == run_id).count() == 1

    rt.ctx.permissions = ["report.tools.use"]
    again = _mcp(client, token, "tools/call", {"name": "list_tables", "arguments": {}})
    assert again.json()["result"]["isError"] is False
    assert len(called) == 2


def test_mcp_tools_call_hard_cap_and_atomic_reservation(rt, client, monkeypatch):
    import concurrent.futures

    run_id, token = _make_run(rt)
    calls = []

    def fake_list_tables(db, user, args):
        calls.append(1)
        return {"tables": []}

    monkeypatch.setitem(ai_tools.DISPATCH, "list_tables", fake_list_tables)

    results = []
    for i in range(9):
        r = _mcp(client, token, "tools/call", {"name": "list_tables", "arguments": {}})
        results.append(r.json()["result"])
    assert [item["isError"] for item in results] == [False] * 8 + [True]
    assert "超过上限" in results[8]["content"][0]["text"]
    assert len(calls) == 8
    with rt.session() as db:
        steps = db.query(AiRunStep).filter(AiRunStep.run_id == run_id).order_by(AiRunStep.seq).all()
        assert len(steps) == 8
        assert [s.seq for s in steps] == list(range(1, 9))

    # concurrent reservation: never more than cap rows for another run
    other_run = _new_run(rt, status="success")

    def reserve(_):
        db = rt.Session()
        try:
            return gw._reserve_step(other_run, "list_tables", "列出数据表", {})
        finally:
            db.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        ids = list(pool.map(reserve, range(14)))
    assert len([i for i in ids if i]) == 8
    with rt.session() as db:
        steps = db.query(AiRunStep).filter(AiRunStep.run_id == other_run).all()
        assert len(steps) == 8
        assert sorted(s.seq for s in steps) == list(range(1, 9))


def test_mcp_tools_call_invalid_arguments_are_recorded_as_failed_step(rt, client, monkeypatch):
    run_id, token = _make_run(rt)
    called = []

    def fake_describe(db, user, args):
        called.append(args)
        return {"columns": []}

    monkeypatch.setitem(ai_tools.DISPATCH, "describe_table", fake_describe)

    r = _mcp(client, token, "tools/call", {"name": "describe_table", "arguments": {"bogus": 1}})
    result = r.json()["result"]
    assert result["isError"] is True
    assert result["content"][0]["text"].startswith("工具调用失败：")
    assert called == []
    with rt.session() as db:
        step = db.query(AiRunStep).filter(AiRunStep.run_id == run_id).one()
        assert step.name == "describe_table"
        assert step.ok is False
        assert step.error
        assert step.result is not None


# --------------------------------------------------------------------------
# model gateway
# --------------------------------------------------------------------------


def _install_fake_upstream(monkeypatch, *, status_code=200, chunks=(), body=b"", headers=None, send_error=None):
    state = SimpleNamespace(
        status_code=status_code,
        chunks=list(chunks),
        body=body,
        headers=headers or {"content-type": "text/event-stream"},
        send_error=send_error,
        request=None,
        send_stream=None,
        response_closed=0,
        client_closed=0,
        timeout=None,
    )

    class FakeUpstreamResponse:
        def __init__(self):
            self.status_code = state.status_code
            self.headers = state.headers

        async def aread(self):
            return state.body

        async def aiter_bytes(self):
            for chunk in state.chunks:
                yield chunk

        async def aclose(self):
            state.response_closed += 1

    class FakeUpstreamClient:
        def __init__(self, timeout=None):
            state.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            state.client_closed += 1
            return False

        def build_request(self, method, url, headers=None, json=None):
            state.request = {"method": method, "url": url, "headers": headers, "json": json}
            return SimpleNamespace(method=method, url=url)

        async def send(self, req, stream=False):
            state.send_stream = stream
            if state.send_error is not None:
                raise state.send_error
            return FakeUpstreamResponse()

        async def aclose(self):
            state.client_closed += 1

    class FakeHttpx:
        AsyncClient = FakeUpstreamClient
        Timeout = httpx.Timeout

    monkeypatch.setattr(gw, "httpx", FakeHttpx)
    return state


def _model_payload():
    return {
        "model": "runtime-cannot-pick-another-model",
        "messages": [
            {"role": "system", "content": "系统"},
            {"role": "user", "content": "查一下表"},
        ],
        "stream": True,
        "stream_options": {"include_usage": True},
        "temperature": 0.2,
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "list_tables",
                    "description": "列出数据表",
                    "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
                },
            }
        ],
        "tool_choice": "auto",
    }


def test_model_gateway_forces_self_provider_and_streams_upstream_sse(rt, client, monkeypatch):
    run_id, token = _make_run(rt)
    chunks = [
        b'data: {"id":"c1","object":"chat.completion.chunk","choices":[{"index":0,"delta":{"role":"assistant","tool_calls":[{"index":0,"id":"call_1","type":"function","function":{"name":"list_tables","arguments":""}}]},"finish_reason":null}]}\n\n',
        b'data: {"id":"c1","object":"chat.completion.chunk","choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":"{}"}}]},"finish_reason":null}]}\n\n',
        b'data: {"id":"c1","object":"chat.completion.chunk","choices":[{"index":0,"delta":{},"finish_reason":"tool_calls"}],"usage":{"prompt_tokens":11,"completion_tokens":3,"total_tokens":14}}\n\n',
        b"data: [DONE]\n\n",
    ]
    state = _install_fake_upstream(monkeypatch, chunks=chunks)
    response = client.post(MODEL_PATH, json=_model_payload(), headers=_auth(token))
    assert response.status_code == 200
    assert response.content == b"".join(chunks)
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers.get("cache-control") == "no-cache"
    assert response.headers.get("x-accel-buffering") == "no"
    assert PROVIDER_SECRET not in response.text

    request = state.request
    assert state.send_stream is True
    assert request["method"] == "POST"
    assert request["url"] == "http://unit.invalid/v1/chat/completions"
    assert request["headers"]["Authorization"] == "Bearer " + PROVIDER_SECRET
    upstream = request["json"]
    # runtime-provided model is ignored; the JWT-bound Self provider/model wins
    assert upstream["model"] == "unit-model"
    assert upstream["stream"] is True
    assert upstream["stream_options"] == {"include_usage": True}
    assert upstream["temperature"] == 0.2
    assert upstream["tools"] == _model_payload()["tools"]
    assert upstream["tool_choice"] == "auto"
    assert [m["role"] for m in upstream["messages"]] == ["system", "user"]
    assert state.response_closed >= 1
    assert state.client_closed >= 1


def test_model_gateway_masks_upstream_errors_and_enforces_provider(rt, client, monkeypatch):
    run_id, token = _make_run(rt)
    state = _install_fake_upstream(
        monkeypatch,
        status_code=429,
        body=('rate limited for api_key=' + PROVIDER_SECRET).encode(),
        headers={"content-type": "application/json"},
    )
    response = client.post(MODEL_PATH, json=_model_payload(), headers=_auth(token))
    assert response.status_code == 502
    assert response.json()["error"]["type"] == "upstream_error"
    message = response.json()["error"]["message"]
    assert "上游模型服务返回错误（HTTP 429）" in message
    assert PROVIDER_SECRET not in response.text
    assert "[已隐藏]" in response.text
    assert state.response_closed == 1 and state.client_closed == 1

    state = _install_fake_upstream(monkeypatch, send_error=RuntimeError("connection refused " + PROVIDER_SECRET))
    response = client.post(MODEL_PATH, json=_model_payload(), headers=_auth(token))
    assert response.status_code == 502
    assert "上游模型服务连接失败" in response.json()["detail"]
    assert PROVIDER_SECRET not in response.text
    assert state.client_closed == 1
    assert state.send_stream is True

    with rt.session() as db:
        provider = db.get(AiProvider, rt.provider_id)
        original_base_url = provider.base_url
        provider.enabled = 0
        db.commit()
    response = client.post(MODEL_PATH, json=_model_payload(), headers=_auth(token))
    assert response.status_code == 403
    assert "模型服务不可用" in response.text

    with rt.session() as db:
        provider = db.get(AiProvider, rt.provider_id)
        provider.enabled = 1
        provider.protocol = "anthropic"
        db.commit()
    response = client.post(MODEL_PATH, json=_model_payload(), headers=_auth(token))
    assert response.status_code == 403

    with rt.session() as db:
        provider = db.get(AiProvider, rt.provider_id)
        provider.protocol = "openai"
        db.commit()
    with rt.session() as db:
        provider = db.get(AiProvider, rt.provider_id)
        provider.base_url = ""
        db.commit()
    response = client.post(MODEL_PATH, json=_model_payload(), headers=_auth(token))
    assert response.status_code == 403
    assert "模型服务不可用" in response.text
    with rt.session() as db:
        provider = db.get(AiProvider, rt.provider_id)
        provider.base_url = original_base_url
        db.commit()
    # no auth / malformed body
    assert client.post(MODEL_PATH, json=_model_payload()).status_code == 401
    bad = client.post(MODEL_PATH, json={"messages": []}, headers=_auth(token))
    assert bad.status_code == 400
    assert "messages" in bad.text


# --------------------------------------------------------------------------
# run_runtime_agent_events
# --------------------------------------------------------------------------


def test_runtime_agent_events_success_streams_polls_steps_and_persists(rt, monkeypatch):
    _enable_runtime(monkeypatch)
    monkeypatch.setattr(ai_runtime, "STEP_POLL_INTERVAL_SECONDS", 0.02)
    holder = {}

    async def add_step(state):
        holder["step_id"] = ai_agent._create_step(
            state.payload["runId"], 1, "list_tables", "列出数据表", {"keyword": "biz"}
        )

    async def pause(state):
        await asyncio.sleep(0.18)

    async def finish_step(state):
        ai_agent._finish_step(
            holder["step_id"],
            ok=True,
            result=json.dumps(
                {"tables": ["biz_daily"], "citations": [{"docId": 5, "title": "Doc", "source": "kb"}]},
                ensure_ascii=False,
            ),
            error=None,
            duration_ms=12,
        )

    state = _install_fake_runtime(
        monkeypatch,
        [
            {"type": "started", "engine": "octop-harness", "engineVersion": "1.0.15", "traceId": "trace-from-runtime"},
            {"type": "delta", "delta": "我先查一下。"},
            add_step,
            pause,
            finish_step,
            pause,
            {"type": "usage", "inputTokens": 11, "outputTokens": 3, "totalTokens": 14, "cachedInputTokens": 0},
            {"type": "delta", "delta": "最终结论。"},
            {"type": "usage", "inputTokens": 7, "outputTokens": 2, "totalTokens": 9, "cachedInputTokens": 0},
            {"type": "done", "status": "success", "finishReason": "complete"},
        ],
    )

    events = asyncio.run(_collect(ai_runtime.run_runtime_agent_events(**_runtime_kwargs(rt))))
    assert [e["type"] for e in events] == [
        "run_start",
        "delta",
        "tool_start",
        "tool_result",
        "delta",
        "done",
    ]
    run_start = events[0]
    assert run_start["engine"] == "octop-harness"
    assert run_start["engineVersion"] == "1.0.15"
    assert run_start["traceId"] == "trace-from-runtime"
    assert run_start["runId"] == state.payload["runId"]
    assert run_start["mode"] == "agent"
    assert run_start["conversationId"] == rt.conversation_id
    assert run_start["skill"] == {"id": 1, "title": "技能", "code": "sk", "version": "2"}
    assert run_start["expert"]["code"] == "exp1"
    assert run_start["expert"]["name"] == "专家"
    assert run_start["expert"]["version"] == "1"

    assert events[1]["delta"] == "我先查一下。"
    tool_start = events[2]
    assert set(tool_start) == {"type", "stepId", "name", "title", "args"}
    assert tool_start["stepId"] == holder["step_id"]
    assert tool_start["name"] == "list_tables"
    assert tool_start["title"] == "列出数据表"
    assert tool_start["args"] == {"keyword": "biz"}
    tool_result = events[3]
    assert tool_result["stepId"] == holder["step_id"]
    assert tool_result["ok"] is True
    assert tool_result["durationMs"] == 12
    assert "biz_daily" in tool_result["result"]
    assert tool_result["citations"] == [{"docId": 5, "title": "Doc", "source": "kb"}]
    assert events[4]["delta"] == "最终结论。"
    done = events[5]
    assert done["done"] is True
    assert done["conversationId"] == rt.conversation_id
    assert isinstance(done["latencyMs"], int)
    # incremental runtime usage is summed: 11+7, 3+2, 14+9
    assert done["usage"] == {"prompt_tokens": 18, "completion_tokens": 5, "total_tokens": 23}

    # ---- request contract ----
    assert state.url == "http://runtime.invalid:8091/v1/runs"
    assert state.method == "POST"
    assert state.headers["Authorization"] == "Bearer svc-secret"
    assert state.headers["Accept"] == "text/event-stream"
    payload = state.payload
    assert isinstance(payload["runToken"], str) and payload["runToken"]
    assert payload["runId"] == run_start["runId"]
    assert payload["userId"] == rt.user_id
    assert isinstance(payload["traceId"], str) and payload["traceId"]
    assert payload["modelAlias"] == "self-runtime"
    assert "基础系统提示" in payload["systemPrompt"]
    assert "【补充指令】\n专家指令" in payload["systemPrompt"]
    assert payload["messages"] == [{"role": "user", "content": "请回答"}]
    workspace_reads = ["ls", "read_file", "glob", "grep", "current_time", "write_todos", "ask_user_question", "send_file_to_user"]
    assert payload["allowedTools"] == ["list_tables", "describe_table"] + workspace_reads
    assert payload["maxModelRounds"] == 4
    assert payload["maxToolCalls"] == 8
    assert payload["timeoutSeconds"] == 300
    claims = ai_runtime.decode_run_token(payload["runToken"])
    assert claims["run_id"] == payload["runId"]
    assert claims["user_id"] == rt.user_id
    assert claims["provider_id"] == rt.provider_id
    assert claims["model"] == "unit-model"
    assert claims["allowed_tools"] == ["list_tables", "describe_table"] + workspace_reads

    # ---- persisted state ----
    with rt.session() as db:
        run = db.get(AiRun, run_start["runId"])
        assert run.status == "success"
        assert run.error is None
        assert run.finish_time is not None
        assert run.engine == "octop-harness"
        assert run.engine_version == "1.0.15"
        assert run.trace_id == "trace-from-runtime"
        assert run.model == "unit-model"
        assert run.assistant_message_id is not None

        messages = db.query(AiMessage).filter(AiMessage.conversation_id == rt.conversation_id).order_by(AiMessage.id).all()
        assert [m.role for m in messages] == ["user", "assistant"]
        assert messages[0].content == "请回答"
        assert messages[1].content == "我先查一下。最终结论。"
        assert messages[1].tokens == 5
        assert run.assistant_message_id == messages[1].id

        usages = db.query(AiUsage).filter(AiUsage.user_id == rt.user_id).all()
        assert len(usages) == 1
        usage = usages[0]
        assert (usage.prompt_tokens, usage.completion_tokens, usage.total_tokens) == (18, 5, 23)
        assert usage.scene == "agent"
        assert usage.status == "success"
        assert usage.model == "unit-model"
        assert usage.provider_id == rt.provider_id
        assert usage.provider_name == "Runtime Provider"

        record = db.query(AiRunContext).filter(AiRunContext.run_id == run.id).one()
        assert record.allowed_tools == ["list_tables", "describe_table"] + workspace_reads
        assert record.expert_code == "exp1"
        assert record.expert_name == "专家"
        assert record.expert_version == "1"
        assert record.expert_hash == "hash-xyz"
        assert record.skill_id == 1
        assert record.skill_code == "sk"
        assert record.skill_name == "技能"
        assert record.skill_version == "2"

        conv = db.get(AiConversation, rt.conversation_id)
        assert conv.message_count == 2
        assert conv.model == "unit-model"
        assert conv.provider_id == rt.provider_id

        listed = ai_platform._run_list_dict(db, run, conv)
        assert listed["engine"] == "octop-harness"
        assert listed["engineVersion"] == "1.0.15"
        assert listed["traceId"] == "trace-from-runtime"

        # R6: the same persisted trace is readable from the run detail and has one model round per usage.
        from app.services import ai_run_trace as _trace
        trace_events = _trace.events_for_run(db, run.id)
        assert [e["seq"] for e in trace_events] == list(range(1, len(trace_events) + 1))
        assert [e["type"] for e in trace_events] == [
            "run_started", "model_round_started", "tool_call", "tool_result",
            "model_round_completed", "model_round_started", "model_round_completed", "run_finished",
        ], [e["type"] for e in trace_events]
        assert [e["round"] for e in trace_events if e["type"] == "model_round_completed"] == [1, 2]
        completed = [e for e in trace_events if e["type"] == "model_round_completed"]
        assert [e["payload"]["output"] for e in completed] == ["我先查一下。", "最终结论。"]
        assert [e["payload"]["usage"]["total_tokens"] for e in completed] == [14, 9]
        tool_call = next(e for e in trace_events if e["type"] == "tool_call")
        tool_result = next(e for e in trace_events if e["type"] == "tool_result")
        assert tool_call["payload"]["name"] == "list_tables"
        assert tool_call["payload"]["args"] == {"keyword": "biz"}
        assert tool_call["round"] == 1 and tool_result["round"] == 1
        assert tool_result["status"] == "ok" and tool_result["durationMs"] == 12
        summary = _trace.trace_summary(trace_events, run)
        assert summary["modelRoundCount"] == 2 and summary["toolCallCount"] == 1
        assert summary["approvalCount"] == 0 and summary["questionCount"] == 0
        assert summary["finished"] is True and summary["legacy"] is False
        assert summary["usage"]["total_tokens"] == 23



def test_runtime_agent_events_runtime_error_event_and_done(rt, monkeypatch):
    _enable_runtime(monkeypatch)
    monkeypatch.setattr(ai_runtime, "STEP_POLL_INTERVAL_SECONDS", 0.02)
    _install_fake_runtime(
        monkeypatch,
        [
            {"type": "started", "engine": "octop-harness", "engineVersion": "1.0.15", "traceId": "trace-error"},
            {"type": "delta", "delta": "部分输出"},
            {"type": "error", "message": "model boom"},
            {"type": "done", "status": "error", "finishReason": "error"},
        ],
    )
    events = asyncio.run(_collect(ai_runtime.run_runtime_agent_events(**_runtime_kwargs(rt))))
    types = [e["type"] for e in events]
    assert types == ["run_start", "delta", "error", "done"]
    assert "model boom" in events[2]["error"]
    assert events[2]["conversationId"] == rt.conversation_id
    assert events[3]["done"] is True
    with rt.session() as db:
        run = db.query(AiRun).one()
        assert run.status == "error"
        assert run.error is not None and "model boom" in run.error
        assert run.finish_time is not None
        assert run.engine == "octop-harness"
        assert run.trace_id == "trace-error"
        messages = db.query(AiMessage).order_by(AiMessage.id).all()
        assert messages[-1].role == "assistant"
        assert messages[-1].content == "部分输出"


def test_runtime_agent_events_unexpected_eof_errors_and_cancels(rt, monkeypatch):
    _enable_runtime(monkeypatch)
    monkeypatch.setattr(ai_runtime, "STEP_POLL_INTERVAL_SECONDS", 0.02)
    state = _install_fake_runtime(
        monkeypatch,
        [
            {"type": "started", "engine": "octop-harness", "engineVersion": "1.0.15", "traceId": "trace-eof"},
            {"type": "delta", "delta": "没说完"},
        ],
    )
    events = asyncio.run(_collect(ai_runtime.run_runtime_agent_events(**_runtime_kwargs(rt))))
    types = [e["type"] for e in events]
    assert types == ["run_start", "delta", "error", "done"]
    assert "AI Runtime 流意外结束，未返回 done 事件" in events[2]["error"]
    assert events[2]["conversationId"] == rt.conversation_id
    assert state.cancel_requests, "unexpected EOF should best-effort cancel the runtime run"
    cancel = state.cancel_requests[-1]
    assert cancel["url"].endswith("/v1/runs/%d/cancel" % state.payload["runId"])
    assert cancel["headers"]["Authorization"] == "Bearer svc-secret"
    with rt.session() as db:
        run = db.query(AiRun).one()
        assert run.status == "error"
        assert "流意外结束" in (run.error or "")
        assert run.finish_time is not None


def test_runtime_agent_events_connection_failure_sets_error(rt, monkeypatch):
    _enable_runtime(monkeypatch)
    monkeypatch.setattr(ai_runtime, "STEP_POLL_INTERVAL_SECONDS", 0.02)
    state = _install_fake_runtime(monkeypatch, [], stream_error=RuntimeError("connection refused " + PROVIDER_SECRET))
    events = asyncio.run(_collect(ai_runtime.run_runtime_agent_events(**_runtime_kwargs(rt))))
    types = [e["type"] for e in events]
    assert types == ["error", "done"]
    assert events[0]["error"].startswith("AI Runtime 连接失败：")
    assert events[0]["conversationId"] == rt.conversation_id
    assert PROVIDER_SECRET not in events[0]["error"]
    assert state.cancel_requests
    with rt.session() as db:
        run = db.query(AiRun).one()
        assert run.status == "error"
        assert run.finish_time is not None
        assert "连接失败" in (run.error or "")


def test_runtime_agent_events_http_error_status(rt, monkeypatch):
    _enable_runtime(monkeypatch)
    monkeypatch.setattr(ai_runtime, "STEP_POLL_INTERVAL_SECONDS", 0.02)
    _install_fake_runtime(monkeypatch, [], status_code=400, body=b'{"detail": "bad request"}')
    events = asyncio.run(_collect(ai_runtime.run_runtime_agent_events(**_runtime_kwargs(rt))))
    assert [e["type"] for e in events] == ["error", "done"]
    assert "AI Runtime 返回错误（HTTP 400）" in events[0]["error"]
    assert "bad request" in events[0]["error"]
    with rt.session() as db:
        run = db.query(AiRun).one()
        assert run.status == "error"
        assert run.finish_time is not None
        assert "HTTP 400" in (run.error or "")


def test_runtime_agent_events_timeout_errors_done_and_cancels(rt, monkeypatch):
    _enable_runtime(monkeypatch)
    monkeypatch.setattr(ai_runtime, "STEP_POLL_INTERVAL_SECONDS", 0.02)
    monkeypatch.setattr(ai_runtime, "RUNTIME_TIMEOUT_SECONDS", 0.2)

    async def slow(state):
        await asyncio.sleep(30)

    state = _install_fake_runtime(monkeypatch, [{"type": "started"}, slow])
    started = time.time()
    events = asyncio.run(_collect(ai_runtime.run_runtime_agent_events(**_runtime_kwargs(rt))))
    elapsed = time.time() - started
    assert elapsed < 5.0
    assert [e["type"] for e in events] == ["run_start", "error", "done"]
    assert "AI Runtime 调用超时" in events[1]["error"]
    assert events[1]["conversationId"] == rt.conversation_id
    assert state.cancel_requests
    with rt.session() as db:
        run = db.query(AiRun).one()
        assert run.status == "error"
        assert run.finish_time is not None
        assert "超时" in (run.error or "")


def test_runtime_agent_events_aclose_marks_cancelled_and_requests_runtime_cancel(rt, monkeypatch):
    _enable_runtime(monkeypatch)
    monkeypatch.setattr(ai_runtime, "STEP_POLL_INTERVAL_SECONDS", 0.02)

    async def slow(state):
        await asyncio.sleep(30)

    state = _install_fake_runtime(monkeypatch, [{"type": "started", "traceId": "trace-cancel"}, slow])

    async def scenario():
        gen = ai_runtime.run_runtime_agent_events(**_runtime_kwargs(rt))
        first = await gen.__anext__()
        assert first["type"] == "run_start"
        await gen.aclose()
        return first

    first = asyncio.run(scenario())
    assert first["engine"] == "octop-harness"
    assert state.cancel_requests, "generator aclose must request runtime cancel"
    cancel = state.cancel_requests[-1]
    assert cancel["url"].endswith("/v1/runs/%d/cancel" % first["runId"])
    assert cancel["json"] == {}
    with rt.session() as db:
        run = db.get(AiRun, first["runId"])
        assert run.status == "cancelled"
        assert run.error == "客户端已断开连接"
        assert run.finish_time is not None
        assert run.engine == "octop-harness"
        assert run.trace_id == "trace-cancel"
        assert db.query(AiRun).filter(AiRun.status == "running").count() == 0


def test_runtime_agent_events_task_cancel_marks_cancelled(rt, monkeypatch):
    _enable_runtime(monkeypatch)
    monkeypatch.setattr(ai_runtime, "STEP_POLL_INTERVAL_SECONDS", 0.02)

    async def slow(state):
        await asyncio.sleep(30)

    state = _install_fake_runtime(monkeypatch, [{"type": "started"}, slow])

    async def scenario():
        gen = ai_runtime.run_runtime_agent_events(**_runtime_kwargs(rt))
        first = await gen.__anext__()
        assert first["type"] == "run_start"
        consumer = asyncio.create_task(_collect(gen))
        await asyncio.sleep(0.05)
        consumer.cancel()
        with pytest.raises(asyncio.CancelledError):
            await consumer
        return first

    first = asyncio.run(scenario())
    assert state.cancel_requests
    with rt.session() as db:
        run = db.get(AiRun, first["runId"])
        assert run.status == "cancelled"
        assert run.error == "客户端已断开连接"
        assert run.finish_time is not None
        assert db.query(AiRun).filter(AiRun.status == "running").count() == 0


def test_runtime_agent_events_busy_user_gets_error_done_without_calling_runtime(rt, monkeypatch):
    _enable_runtime(monkeypatch)
    _new_run(rt, status="running")
    state = _install_fake_runtime(monkeypatch, [{"type": "started"}])
    events = asyncio.run(_collect(ai_runtime.run_runtime_agent_events(**_runtime_kwargs(rt))))
    assert [e["type"] for e in events] == ["error", "done"]
    assert events[0]["error"] == ai_agent.RUN_BUSY_MESSAGE
    assert events[0]["conversationId"] == rt.conversation_id
    assert events[1]["done"] is True
    assert events[1]["usage"] == {}
    assert state.stream_calls == 0
    assert state.cancel_requests == []


def test_runtime_agent_events_missing_token_fails_cleanly_without_creating_run(rt, monkeypatch):
    # runtime configured via env is required before claiming a run
    monkeypatch.setenv("SC_AI_AGENT_ENGINE", "octop_harness")
    monkeypatch.delenv("SC_AI_RUNTIME_TOKEN", raising=False)
    events = asyncio.run(_collect(ai_runtime.run_runtime_agent_events(**_runtime_kwargs(rt))))
    assert [e["type"] for e in events] == ["error", "done"]
    assert "SC_AI_RUNTIME_TOKEN" in events[0]["error"]
    with rt.session() as db:
        assert db.query(AiRun).count() == 0


# --------------------------------------------------------------------------
# serializers / legacy default
# --------------------------------------------------------------------------


def test_run_serializers_expose_engine_fields_and_default_old_rows_to_legacy(rt):
    with rt.session() as db:
        message = AiMessage(
            conversation_id=rt.conversation_id,
            user_id=rt.user_id,
            role="assistant",
            content="已查询",
        )
        db.add(message)
        db.flush()
        run = AiRun(
            conversation_id=rt.conversation_id,
            user_id=rt.user_id,
            assistant_message_id=message.id,
            mode="agent",
            status="success",
            model="unit-model",
            engine="octop-harness",
            engine_version="1.0.15",
            trace_id="trace-abc",
        )
        db.add(run)
        db.commit()
        message_id, run_id = message.id, run.id

    with rt.session() as db:
        run = db.get(AiRun, run_id)
        conv = db.get(AiConversation, rt.conversation_id)
        listed = ai_platform._run_list_dict(db, run, conv)
        assert listed["engine"] == "octop-harness"
        assert listed["engineVersion"] == "1.0.15"
        assert listed["traceId"] == "trace-abc"

        payload = ai_api.get_conversation(rt.conversation_id, db=db, current_user=db.get(User, rt.user_id))
        item = next(m for m in payload["data"]["messages"] if m["id"] == message_id)
        assert item["engine"] == "octop-harness"
        assert item["engineVersion"] == "1.0.15"
        assert item["traceId"] == "trace-abc"

        # simulate a pre-migration legacy row: NULL engine must serialize as "legacy"
        db.execute(sql_text("UPDATE ai_run SET engine = NULL, engine_version = NULL, trace_id = NULL WHERE id = :id"), {"id": run_id})
        db.commit()
        db.expire_all()
        old_run = db.get(AiRun, run_id)
        assert old_run.engine is None
        old_listed = ai_platform._run_list_dict(db, old_run, conv)
        assert old_listed["engine"] == "legacy"
        assert old_listed["engineVersion"] is None
        assert old_listed["traceId"] is None
        old_payload = ai_api.get_conversation(rt.conversation_id, db=db, current_user=db.get(User, rt.user_id))
        old_item = next(m for m in old_payload["data"]["messages"] if m["id"] == message_id)
        assert old_item["engine"] == "legacy"
        assert old_item["engineVersion"] is None
        assert old_item["traceId"] is None


# --------------------------------------------------------------------------
# Phase C1: approval-gated private workspace file tools
# --------------------------------------------------------------------------


def _wait_approval_for_run(rt, run_id, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        with rt.session() as db:
            row = (
                db.query(AiApproval)
                .filter(AiApproval.run_id == run_id)
                .order_by(AiApproval.id.desc())
                .first()
            )
            if row is not None:
                return row.id
        time.sleep(0.02)
    raise AssertionError("no approval was created for run %s" % run_id)


def _decide_approval_in_db(rt, approval_id, decision):
    from datetime import datetime

    with rt.session() as db:
        row = db.get(AiApproval, approval_id)
        assert row is not None and row.status == "pending"
        row.status = decision
        row.decided_by = rt.user_id
        row.decided_at = datetime.now()
        row.update_time = datetime.now()
        db.commit()


def _mcp_with_decision(rt, client, token, run_id, name, arguments, decision):
    import threading

    box = {}

    def worker():
        try:
            box["response"] = _mcp(
                client, token, "tools/call", {"name": name, "arguments": arguments}, msg_id=91
            )
        except Exception as exc:  # pragma: no cover - surfaced by assertion below
            box["error"] = exc

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    approval_id = _wait_approval_for_run(rt, run_id)
    _decide_approval_in_db(rt, approval_id, decision)
    thread.join(10)
    assert not thread.is_alive(), "MCP call did not return after approval decision"
    if "error" in box:
        raise box["error"]
    assert "response" in box
    return approval_id, box["response"]


def test_runtime_write_file_requires_approval_and_can_rollback(rt, client, monkeypatch, tmp_path):
    workspace = tmp_path / "aiws"
    monkeypatch.setenv("SC_AI_WORKSPACE_ROOT", str(workspace))
    rt.ctx.permissions = ["report.tools.use", "ai.chat.write", "ai.chat.approve"]
    run_id, token = _make_run(rt)
    approval_id, response = _mcp_with_decision(
        rt, client, token, run_id, "self_write_file",
        {"path": "reports/plan.md", "content": "第一版内容"}, "approved",
    )
    assert response.status_code == 200
    result = response.json()["result"]
    assert result["isError"] is False
    payload = json.loads(result["content"][0]["text"])
    assert payload["path"] == "reports/plan.md"
    assert payload["action"] == "write_file"
    target = workspace / ("u%d" % rt.user_id) / "reports" / "plan.md"
    assert target.read_text(encoding="utf-8") == "第一版内容"
    with rt.session() as db:
        approval = db.get(AiApproval, approval_id)
        assert approval.status == "executed"
        assert approval.tool_name == "write_file"
        assert approval.result == result["content"][0]["text"]
        action = db.query(AiWriteAction).filter(AiWriteAction.approval_id == approval_id).one()
        assert action.target_type == "workspace_file"
        assert action.undone is False
        step = db.query(AiRunStep).filter(AiRunStep.run_id == run_id).one()
        assert step.name == "write_file" and step.ok is True
    from app.api.v1 import ai_control
    from app.models.user import User as UserModel

    with rt.session() as db:
        user = db.get(UserModel, rt.user_id)
        rolled = ai_control.rollback_approval(approval_id, db=db, current_user=user)
        assert rolled.get("code") == 0
        assert db.get(AiApproval, approval_id).status == "rolled_back"
        assert db.query(AiWriteAction).filter(AiWriteAction.approval_id == approval_id).one().undone is True
    assert not target.exists()


def test_runtime_edit_file_waits_for_approval_and_restores_previous_version(rt, client, monkeypatch, tmp_path):
    workspace = tmp_path / "aiws"
    monkeypatch.setenv("SC_AI_WORKSPACE_ROOT", str(workspace))
    rt.ctx.permissions = ["report.tools.use", "ai.chat.write", "ai.chat.approve"]
    target = workspace / ("u%d" % rt.user_id) / "notes.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("alpha old omega", encoding="utf-8")
    run_id, token = _make_run(rt)
    approval_id, response = _mcp_with_decision(
        rt, client, token, run_id, "edit_file", {"path": "notes.txt", "old_text": "old", "new_text": "NEW"}, "approved",
    )
    assert response.status_code == 200
    result = response.json()["result"]
    assert result["isError"] is False
    assert target.read_text(encoding="utf-8") == "alpha NEW omega"
    payload = json.loads(result["content"][0]["text"])
    with rt.session() as db:
        row = db.get(AiApproval, approval_id)
        assert row.status == "executed" and row.tool_name == "edit_file"
        action = db.query(AiWriteAction).filter(AiWriteAction.approval_id == approval_id).one()
        assert action.target_type == "workspace_file"
        assert action.before_json.get("existed") is True
        assert action.before_json.get("version")
    from app.api.v1 import ai_control
    from app.models.user import User as UserModel

    with rt.session() as db:
        user = db.get(UserModel, rt.user_id)
        rolled = ai_control.rollback_approval(approval_id, db=db, current_user=user)
        assert rolled.get("code") == 0
    assert target.read_text(encoding="utf-8") == "alpha old omega"
    assert payload["version"]


def test_runtime_write_file_rejected_or_expired_never_touches_disk(rt, client, monkeypatch, tmp_path):
    workspace = tmp_path / "aiws"
    monkeypatch.setenv("SC_AI_WORKSPACE_ROOT", str(workspace))
    rt.ctx.permissions = ["report.tools.use", "ai.chat.write", "ai.chat.approve"]
    run_id, token = _make_run(rt)
    approval_id, response = _mcp_with_decision(
        rt, client, token, run_id, "write_file", {"path": "denied.txt", "content": "NO"}, "rejected",
    )
    result = response.json()["result"]
    assert result["isError"] is True
    assert "用户已拒绝" in result["content"][0]["text"]
    assert not (workspace / ("u%d" % rt.user_id) / "denied.txt").exists()
    with rt.session() as db:
        assert db.get(AiApproval, approval_id).status == "rejected"
        assert db.query(AiWriteAction).filter(AiWriteAction.approval_id == approval_id).count() == 0
        step = db.query(AiRunStep).filter(AiRunStep.run_id == run_id).one()
        assert step.ok is False and "用户已拒绝" in (step.error or "")

    rt.ctx.permissions = ["report.tools.use", "ai.chat.write", "ai.chat.approve"]
    monkeypatch.setattr(ai_agent, "APPROVAL_TIMEOUT_SECONDS", 0.05)
    expired = _mcp(
        client, token, "tools/call", {"name": "self_write_file", "arguments": {"path": "expired.txt", "content": "NO"}}, msg_id=92
    )
    exp_result = expired.json()["result"]
    assert exp_result["isError"] is True
    assert "审批已过期" in exp_result["content"][0]["text"]
    assert not (workspace / ("u%d" % rt.user_id) / "expired.txt").exists()
    with rt.session() as db:
        expired_rows = db.query(AiApproval).filter(AiApproval.run_id == run_id, AiApproval.status == "expired").all()
        assert len(expired_rows) == 1
        assert db.query(AiWriteAction).count() == 0


def test_runtime_workspace_read_tools_and_path_escape_denied(rt, client, monkeypatch, tmp_path):
    workspace = tmp_path / "aiws"
    monkeypatch.setenv("SC_AI_WORKSPACE_ROOT", str(workspace))
    other = workspace / "u999999" / "secret.txt"
    other.parent.mkdir(parents=True, exist_ok=True)
    other.write_text("OTHER-USER-SECRET", encoding="utf-8")
    root = workspace / ("u%d" % rt.user_id)
    (root / "docs").mkdir(parents=True, exist_ok=True)
    (root / "docs" / "a.md").write_text("line one\nneedle here\n", encoding="utf-8")
    run_id, token = _make_run(rt)

    def call(name, arguments):
        r = _mcp(client, token, "tools/call", {"name": name, "arguments": arguments})
        result = r.json()["result"]
        return result

    ls = call("ls", {"path": "."})
    assert ls["isError"] is False and "docs" in ls["content"][0]["text"]
    assert ".versions" not in ls["content"][0]["text"]
    read = call("read_file", {"path": "docs/a.md"})
    assert read["isError"] is False and "needle here" in read["content"][0]["text"]
    found = call("glob", {"pattern": "**/*.md"})
    assert found["isError"] is False and "docs/a.md" in found["content"][0]["text"]
    matched = call("grep", {"pattern": "needle", "path": "docs"})
    assert matched["isError"] is False and "docs/a.md" in matched["content"][0]["text"]
    now = call("current_time", {})
    assert now["isError"] is False and "iso" in now["content"][0]["text"]

    for bad in ("../u999999/secret.txt", "..\\u999999\\secret.txt", "C:/Windows/win.ini"):
        denied = call("read_file", {"path": bad})
        assert denied["isError"] is True
        assert "OTHER-USER-SECRET" not in denied["content"][0]["text"]
    denied_ls = call("ls", {"path": "../u999999"})
    assert denied_ls["isError"] is True
    with rt.session() as db:
        names = [s.name for s in db.query(AiRunStep).filter(AiRunStep.run_id == run_id).all()]
        assert len(names) == 8, names  # 5 successful reads + 3 denied reads = run cap
        assert names.count("ls") == 1, names
        # The ninth call is refused by the per-run cap before reserving a step.
        assert "调用总数超过上限" in denied_ls["content"][0]["text"]
        bad_steps = db.query(AiRunStep).filter(AiRunStep.run_id == run_id, AiRunStep.ok.is_(False)).all()
        assert len(bad_steps) == 3, [(s.name, s.ok, s.error) for s in bad_steps]


def test_workspace_file_service_versions_rollback_conflict_and_traversal(monkeypatch, tmp_path):
    import pytest as _pytest
    from app.services import ai_workspace_files as wf

    monkeypatch.setenv("SC_AI_WORKSPACE_ROOT", str(tmp_path / "svcws"))
    user = SimpleNamespace(id=424242)
    root = tmp_path / "svcws" / "u424242"
    first = wf.write_file(None, user, {"path": "doc.txt", "content": "v1"})
    second = wf.write_file(None, user, {"path": "doc.txt", "content": "v2"})
    assert first["before"]["existed"] is False
    assert second["before"]["existed"] is True
    assert (root / "doc.txt").read_text(encoding="utf-8") == "v2"
    assert second["before"]["version"].startswith(".versions/")
    hidden = wf.ls(None, user, {"path": "."})
    assert all(item["name"] != ".versions" for item in hidden["items"])
    with _pytest.raises(ValueError):
        wf.read_file(None, user, {"path": second["before"]["version"]})
    with _pytest.raises(ValueError):
        wf.read_file(None, user, {"path": "../u1/doc.txt"})
    wf.rollback_file(user.id, second["before"], second["after"])
    assert (root / "doc.txt").read_text(encoding="utf-8") == "v1"
    with _pytest.raises(ValueError):
        wf.rollback_file(user.id, second["before"], second["after"])
    wf.rollback_file(user.id, first["before"], first["after"])
    assert not (root / "doc.txt").exists()

def _wait_question_for_run(rt, run_id, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        with rt.session() as db:
            row = (
                db.query(AiQuestion)
                .filter(AiQuestion.run_id == run_id, AiQuestion.status == "pending")
                .order_by(AiQuestion.id.desc())
                .first()
            )
            if row is not None:
                return row.id
        time.sleep(0.02)
    raise AssertionError("no question was created for run %s" % run_id)


def _call_question_in_thread(rt, client, token, run_id, questions):
    import threading

    box = {}

    def worker():
        try:
            box["response"] = _mcp(
                client, token, "tools/call",
                {"name": "self_ask_user_question", "arguments": {"questions": questions}},
                msg_id=93,
            )
        except Exception as exc:  # pragma: no cover
            box["error"] = exc

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    question_id = _wait_question_for_run(rt, run_id)
    return thread, box, question_id


def test_runtime_todos_and_send_file_to_user_artifacts(rt, client, monkeypatch, tmp_path):
    workspace = tmp_path / "aiws"
    monkeypatch.setenv("SC_AI_WORKSPACE_ROOT", str(workspace))
    root = workspace / ("u%d" % rt.user_id)
    (root / "outbox").mkdir(parents=True, exist_ok=True)
    (root / "outbox" / "report.txt").write_text("C1-SEND-FILE", encoding="utf-8")
    run_id, token = _make_run(rt)

    def call(name, arguments):
        response = _mcp(client, token, "tools/call", {"name": name, "arguments": arguments})
        return response.json()["result"]

    todo = call("self_write_todos", {"todos": [
        {"content": "读资料", "status": "in_progress"}, {"content": "写结论"},
    ]})
    assert todo["isError"] is False
    payload = json.loads(todo["content"][0]["text"])
    assert payload["count"] == 2
    assert payload["todos"][1]["status"] == "pending"
    invalid = call("self_write_todos", {"todos": [{"content": "   ", "status": "pending"}]})
    assert invalid["isError"] is True and "不能为空" in invalid["content"][0]["text"]

    sent = call("send_file_to_user", {"path": "outbox/report.txt"})
    assert sent["isError"] is False
    artifact_payload = json.loads(sent["content"][0]["text"])
    assert artifact_payload["filename"] == "report.txt"
    assert artifact_payload["format"] == "txt" and artifact_payload["mimeType"].startswith("text/plain")
    assert artifact_payload["sizeBytes"] == len(b"C1-SEND-FILE")
    assert artifact_payload["downloadUrl"].startswith("/api/v1/ai/artifacts/")
    assert "私有工作区文件已提供给用户下载" in artifact_payload["note"]
    with rt.session() as db:
        artifact = db.get(AiArtifact, artifact_payload["artifactId"])
        assert artifact is not None and artifact.user_id == rt.user_id and artifact.run_id == run_id
        assert bytes(artifact.content) == b"C1-SEND-FILE"
        assert db.query(AiDocumentUsage).count() == 1
        steps = db.query(AiRunStep).filter(AiRunStep.run_id == run_id).order_by(AiRunStep.seq).all()
        assert [s.name for s in steps] == ["write_todos", "write_todos", "send_file_to_user"]
        assert [s.ok for s in steps] == [True, False, True]
    denied = call("send_file_to_user", {"path": "../u999999/secret.txt"})
    assert denied["isError"] is True
    with rt.session() as db:
        assert db.query(AiArtifact).count() == 1


def test_runtime_ask_user_question_waits_for_answer_and_records_history(rt, client, monkeypatch, tmp_path):
    monkeypatch.setenv("SC_AI_WORKSPACE_ROOT", str(tmp_path / "aiws"))
    run_id, token = _make_run(rt)
    questions = [
        {"question": "报告面向哪类读者？", "header": "读者", "options": ["管理层", "研发团队"], "multiSelect": False},
        {"question": "还有哪些补充说明？"},
    ]
    thread, box, question_id = _call_question_in_thread(rt, client, token, run_id, questions)
    with rt.session() as db:
        row = db.get(AiQuestion, question_id)
        assert row.status == "pending" and row.user_id == rt.user_id
        assert row.conversation_id == rt.conversation_id and len(row.questions) == 2
        assert row.expires_at is not None
        step = db.query(AiRunStep).filter(AiRunStep.run_id == run_id).one()
        assert step.name == "ask_user_question" and step.id == row.step_id
        seen = {}
        pending = ai_runtime._question_events(run_id, seen)
        assert len(pending) == 1 and pending[0]["type"] == "question_required"
        assert pending[0]["questionId"] == question_id and len(pending[0]["questions"]) == 2
        assert "ask_user_question" == pending[0]["name"]
        assert ai_runtime._question_events(run_id, seen) == []

        user = db.get(User, rt.user_id)
        rejected = ai_control.answer_question(question_id, {"answers": []}, db=db, current_user=user)
        assert rejected["code"] == 4000
        db.refresh(row)
        assert row.status == "pending"
        answered = ai_control.answer_question(question_id, {"answers": [
            {"questionIndex": 0, "answer": "管理层"},
            {"questionIndex": 1, "answer": "重点看趋势"},
        ]}, db=db, current_user=user)
        assert answered["code"] == 0 and answered["data"]["status"] == "answered"
        resolved = ai_runtime._question_events(run_id, seen)
        assert len(resolved) == 1 and resolved[0]["type"] == "question_resolved"
        assert resolved[0]["status"] == "answered"
        again = ai_control.answer_question(question_id, {"answers": [{"questionIndex": 0, "answer": "x"}]}, db=db, current_user=user)
        assert again["code"] == 4000

    thread.join(10)
    assert not thread.is_alive() and "error" not in box
    result = box["response"].json()["result"]
    assert result["isError"] is False
    payload = json.loads(result["content"][0]["text"])
    assert payload["status"] == "answered"
    assert payload["answers"] == [
        {"questionIndex": 0, "answer": "管理层"}, {"questionIndex": 1, "answer": "重点看趋势"},
    ]
    with rt.session() as db:
        row = db.get(AiQuestion, question_id)
        assert row.status == "answered" and row.answered_by == rt.user_id and row.answered_at is not None
        step = db.query(AiRunStep).filter(AiRunStep.run_id == run_id).one()
        assert step.ok is True and "管理层" in step.result
        user = db.get(User, rt.user_id)
        message = AiMessage(conversation_id=rt.conversation_id, user_id=rt.user_id, role="assistant", content="已询问用户")
        db.add(message)
        db.flush()
        db.get(AiRun, run_id).assistant_message_id = message.id
        db.commit()
        detail = ai_api.get_conversation(rt.conversation_id, db=db, current_user=user)["data"]
        assert detail["questions"][0]["id"] == question_id
        assert detail["questions"][0]["status"] == "answered"
        approx_steps = [m for m in detail["messages"] if m.get("steps")]
        assert approx_steps[-1]["steps"][-1]["questionId"] == question_id


def test_runtime_ask_user_question_skip_expire_and_cancel(rt, client, monkeypatch, tmp_path):
    import threading

    monkeypatch.setenv("SC_AI_WORKSPACE_ROOT", str(tmp_path / "aiws"))
    run_id, token = _make_run(rt)
    thread, box, q1 = _call_question_in_thread(rt, client, token, run_id, [{"question": "可以跳过吗？"}])
    with rt.session() as db:
        user = db.get(User, rt.user_id)
        skip = ai_control.answer_question(q1, {"skipped": True}, db=db, current_user=user)
        assert skip["code"] == 0 and skip["data"]["status"] == "skipped"
    thread.join(10)
    assert not thread.is_alive() and "error" not in box
    skip_result = box["response"].json()["result"]
    assert skip_result["isError"] is False
    assert json.loads(skip_result["content"][0]["text"])["status"] == "skipped"

    monkeypatch.setattr(ai_agent, "QUESTION_TIMEOUT_SECONDS", 0.05)
    expired = _mcp(client, token, "tools/call", {
        "name": "self_ask_user_question", "arguments": {"questions": [{"question": "会过期吗？"}]},
    }, msg_id=94).json()["result"]
    assert expired["isError"] is True and "过期" in expired["content"][0]["text"]
    with rt.session() as db:
        statuses = sorted(q.status for q in db.query(AiQuestion).filter(AiQuestion.run_id == run_id).all())
        assert statuses == ["expired", "skipped"]
        assert db.query(AiQuestion).filter(AiQuestion.status == "expired").one().answer is None

    monkeypatch.setattr(ai_agent, "QUESTION_TIMEOUT_SECONDS", 180)
    thread2, box2, q3 = _call_question_in_thread(rt, client, token, run_id, [{"question": "会取消吗？"}])
    ai_agent._cancel_question(q3)
    thread2.join(10)
    assert not thread2.is_alive() and "error" not in box2
    cancelled = box2["response"].json()["result"]
    assert cancelled["isError"] is True and "取消" in cancelled["content"][0]["text"]
    with rt.session() as db:
        assert db.get(AiQuestion, q3).status == "cancelled"
        assert db.get(AiQuestion, q1).status == "skipped"


# --------------------------------------------------------------------------
# Phase C2: approval-gated Python sandbox and private file artifacts
# --------------------------------------------------------------------------


def _sandbox_fake_payload(contents=("a,b\n1,2\n",), *, ok=True, exit_code=0, stdout="hello sandbox\n"):
    outputs = []
    for index, text in enumerate(contents):
        raw = text.encode("utf-8")
        name = "report-%d.csv" % (index + 1)
        outputs.append({
            "path": "outbox/" + name,
            "name": name,
            "sizeBytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "mimeType": "text/csv",
            "dataBase64": base64.b64encode(raw).decode("ascii"),
        })
    return {
        "ok": ok, "exitCode": exit_code, "timedOut": False, "durationMs": 17,
        "stdout": stdout, "stderr": "", "stdoutTruncated": False, "stderrTruncated": False,
        "inputs": ["uploads/input.csv"], "inputFiles": 1, "inputBytes": 20,
        "outputs": outputs, "outputTotalBytes": sum(o["sizeBytes"] for o in outputs),
        "skippedOutputs": [], "note": "",
    }


def test_execute_is_gated_by_sandbox_config_and_write_permissions(rt, monkeypatch):
    user = SimpleNamespace(id=rt.user_id)
    rt.ctx.superuser = True
    assert "execute" not in ai_agent.agent_tool_names(None, user)
    monkeypatch.setenv("SC_AI_SANDBOX_URL", "http://sandbox.invalid:8092")
    assert "execute" not in ai_agent.agent_tool_names(None, user)  # token still missing
    monkeypatch.setenv("SC_AI_SANDBOX_TOKEN", "sandbox-test-token")
    assert "execute" in ai_agent.agent_tool_names(None, user)
    rt.ctx.superuser = False
    rt.ctx.permissions = ["report.tools.use"]
    assert "execute" not in ai_agent.agent_tool_names(None, user)
    rt.ctx.permissions = ["report.tools.use", "ai.chat.write"]
    assert "execute" in ai_agent.agent_tool_names(None, user)
    assert ai_tools.TOOL_MAP["execute"]["write"] is True
    assert "execute" in ai_tools.WRITE_TOOL_NAMES


def test_runtime_execute_requires_approval_stores_artifact_and_rollback(rt, client, monkeypatch):
    monkeypatch.setenv("SC_AI_SANDBOX_URL", "http://sandbox.invalid:8092")
    monkeypatch.setenv("SC_AI_SANDBOX_TOKEN", "sandbox-test-token")
    rt.ctx.permissions = ["report.tools.use", "ai.chat.write", "ai.chat.approve"]
    calls = []

    def fake_call(code, timeout_seconds, run_id, user_id):
        calls.append((code, timeout_seconds, run_id, user_id))
        return _sandbox_fake_payload(("a,b\n1,2\n", "second,file\n3,4\n"))

    monkeypatch.setattr(ai_sandbox, "_call_sandbox", fake_call)
    run_id, token = _make_run(rt)
    approval_id, response = _mcp_with_decision(
        rt, client, token, run_id, "self_execute",
        {"code": "import pandas as pd\nprint('sandbox')", "timeoutSeconds": 12}, "approved",
    )
    assert response.status_code == 200
    result = response.json()["result"]
    assert result["isError"] is False
    payload = json.loads(result["content"][0]["text"])
    assert payload["exitCode"] == 0
    assert "targetType" not in payload and "after" not in payload
    assert payload["stdout"].startswith("hello sandbox")
    assert calls and calls[0][1] == 12 and calls[0][2] == run_id and calls[0][3] == rt.user_id
    assert len(payload["artifacts"]) == 2
    first = payload["artifacts"][0]
    assert first["filename"] == "report-1.csv" and first["path"] == "outbox/report-1.csv"
    assert first["sizeBytes"] == 8 and first["artifactId"] > 0
    assert first["downloadUrl"].endswith("/ai/artifacts/%d/download" % first["artifactId"])
    expected_ids = [a["artifactId"] for a in payload["artifacts"]]
    with rt.session() as db:
        approval = db.get(AiApproval, approval_id)
        assert approval.status == "executed" and approval.tool_name == "execute"
        assert approval.risk_level == "high" and "隔离沙箱" in approval.summary
        action = db.query(AiWriteAction).filter(AiWriteAction.approval_id == approval_id).one()
        assert action.target_type == "sandbox_execution" and action.undone is False
        assert action.after_json["artifactId"] == expected_ids
        artifacts = db.query(AiArtifact).order_by(AiArtifact.id.asc()).all()
        assert len(artifacts) == 2 and artifacts[0].content.startswith(b"a,b")
        assert db.query(AiDocumentUsage).count() == 2
        step = db.query(AiRunStep).filter(AiRunStep.run_id == run_id).one()
        assert step.name == "execute" and step.ok is True
    from app.api.v1 import ai_control
    from app.models.user import User as UserModel

    with rt.session() as db:
        user = db.get(UserModel, rt.user_id)
        rolled = ai_control.rollback_approval(approval_id, db=db, current_user=user)
        assert rolled.get("code") == 0
        assert db.get(AiApproval, approval_id).status == "rolled_back"
        assert db.query(AiWriteAction).filter(AiWriteAction.approval_id == approval_id).one().undone is True
        assert db.query(AiArtifact).count() == 0
        # quota ledger intentionally remains append-only after rollback
        assert db.query(AiDocumentUsage).count() == 2


def test_runtime_execute_rejected_never_calls_sandbox(rt, client, monkeypatch):
    monkeypatch.setenv("SC_AI_SANDBOX_URL", "http://sandbox.invalid:8092")
    monkeypatch.setenv("SC_AI_SANDBOX_TOKEN", "sandbox-test-token")
    rt.ctx.permissions = ["report.tools.use", "ai.chat.write", "ai.chat.approve"]
    calls = []

    def fake_call(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("sandbox must not be called after rejection")

    monkeypatch.setattr(ai_sandbox, "_call_sandbox", fake_call)
    run_id, token = _make_run(rt)
    approval_id, response = _mcp_with_decision(
        rt, client, token, run_id, "execute", {"code": "print(123)"}, "rejected",
    )
    result = response.json()["result"]
    assert result["isError"] is True and "用户已拒绝" in result["content"][0]["text"]
    assert calls == []
    with rt.session() as db:
        assert db.get(AiApproval, approval_id).status == "rejected"
        assert db.query(AiArtifact).count() == 0
        assert db.query(AiDocumentUsage).count() == 0
        assert db.query(AiWriteAction).count() == 0


def test_sandbox_output_validation_and_artifact_quota(rt, monkeypatch):
    raw = b"x,y\n1,2\n"
    good = {
        "path": "outbox/ok.csv", "name": "ok.csv", "sizeBytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(), "mimeType": "text/csv",
        "dataBase64": base64.b64encode(raw).decode("ascii"),
    }
    decoded = ai_sandbox._decode_outputs([
        good,
        {**good, "path": "../escape.csv"},
        {**good, "path": "/abs.csv"},
        {**good, "sha256": "0" * 64},
        {**good, "sizeBytes": len(raw) + 1},
        {**good, "dataBase64": "not-base64!!!"},
    ])
    assert len(decoded) == 1 and decoded[0]["path"] == "outbox/ok.csv"

    many = [dict(good, path="outbox/%d.csv" % i, name="%d.csv" % i) for i in range(4)]
    decoded_many = ai_sandbox._decode_outputs(many)
    assert len(decoded_many) == 4
    with rt.session() as db:
        artifacts, errors = ai_sandbox._store_outputs(db, rt.user_id, rt.conversation_id, 99991, decoded_many)
        db.commit()
        assert len(artifacts) == 3 and len(errors) == 1 and "3 个" in errors[0]
        assert db.query(AiArtifact).count() == 3
        assert db.query(AiDocumentUsage).count() == 3

    from datetime import datetime as dt

    with rt.session() as db:
        for _ in range(40):
            db.add(AiDocumentUsage(user_id=424242, size_bytes=1, create_time=dt.now()))
        db.commit()
        none_artifacts, quota_errors = ai_sandbox._store_outputs(db, 424242, None, 99992, decoded)
        assert none_artifacts == [] and quota_errors and "24 小时 40 个" in quota_errors[0]
