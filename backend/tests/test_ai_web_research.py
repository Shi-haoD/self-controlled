"""C3 联网研究：URL/SSRF 防护、抓取、搜索适配、权限与配额、管理接口测试。"""

import io
import json
import socket
import ssl
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import httpx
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


from app.api.v1 import ai_tools, ai_web
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.ai import AiRun, AiRunEvent, AiRunStep, AiWebProvider, AiWebSetting
from app.models.base import Base
from app.models.user import Role, User
from app.services import ai_agent, ai_runtime, ai_web_research

from test_ai_platform import env as platform_env, ok as platform_ok

WEB = ai_agent.WEB_TOOL_NAMES


def _tables():
    return [
        User.__table__, Role.__table__, AiWebSetting.__table__, AiWebProvider.__table__,
        AiRun.__table__, AiRunEvent.__table__, AiRunStep.__table__,
    ]


@pytest.fixture
def env(tmp_path, monkeypatch):
    engine = create_engine(
        "sqlite:///" + (tmp_path / "ai-web.sqlite3").as_posix(),
        connect_args={"check_same_thread": False},
        future=True,
    )
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(engine, tables=_tables())
    with Session() as db:
        role_admin = Role(role_name="超级管理员", role_code="admin", permissions=[])
        role_web = Role(role_name="联网权限", role_code="web", permissions=[
            "ai.chat.view", "report.tools.use", "ai.chat.web",
        ])
        role_noweb = Role(role_name="无联网权限", role_code="noweb", permissions=[
            "ai.chat.view", "report.tools.use",
        ])
        db.add_all([role_admin, role_web, role_noweb])
        db.flush()
        users = {
            "admin": User(username="admin", password="x", real_name="管理员", role_id=role_admin.id),
            "web": User(username="web", password="x", real_name="联网用户", role_id=role_web.id),
            "noweb": User(username="noweb", password="x", real_name="无联网权限", role_id=role_noweb.id),
        }
        db.add_all(list(users.values()))
        db.commit()
        ids = SimpleNamespace(**{key: value.id for key, value in users.items()})

    state = {"user_id": ids.web}

    def override_get_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    def override_get_current_user():
        db = Session()
        try:
            return db.get(User, state["user_id"])
        finally:
            db.close()

    app = FastAPI()
    app.include_router(ai_web.router, prefix="/api/v1/ai")
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_get_current_user
    client = TestClient(app)

    monkeypatch.setattr(ai_agent, "SessionLocal", Session)
    monkeypatch.setattr(ai_tools, "_audit", lambda *a, **k: None)
    ai_web_research.clear_cache()

    entry = SimpleNamespace(Session=Session, ids=ids, state=state, client=client, app=app)
    entry.use = lambda name: state.__setitem__("user_id", getattr(ids, name))
    entry.get = lambda path, **kw: client.get("/api/v1/ai" + path, **kw)
    entry.post = lambda path, **kw: client.post("/api/v1/ai" + path, **kw)
    entry.put = lambda path, **kw: client.put("/api/v1/ai" + path, **kw)
    try:
        yield entry
    finally:
        client.close()
        ai_web_research.clear_cache()
        engine.dispose()


def _master(env, enabled=True):
    with env.Session() as db:
        row = db.get(AiWebSetting, 1)
        if row is None:
            db.add(AiWebSetting(id=1, enabled=bool(enabled)))
        else:
            row.enabled = bool(enabled)
        db.commit()


def _provider(env, code, api_key=None, enabled=True, options=None):
    with env.Session() as db:
        row = db.query(AiWebProvider).filter(AiWebProvider.code == code).first()
        if row is None:
            row = AiWebProvider(code=code)
            db.add(row)
        row.enabled = enabled
        row.api_key = api_key
        row.options = options or {}
        db.commit()


def _names(env, key):
    with env.Session() as db:
        return ai_agent.agent_tool_names(db, db.get(User, getattr(env.ids, key)))


def _addr_infos(*ips, port=443):
    out = []
    for ip in ips:
        if ":" in ip:
            out.append((socket.AF_INET6, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, port, 0, 0)))
        else:
            out.append((socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, port)))
    return out


def _raw_http(status_line="200 OK", headers=None, body=b""):
    lines = ["HTTP/1.1 " + status_line]
    for key, value in (headers or {}).items():
        lines.append(key + ": " + str(value))
    lines.append("")
    lines.append("")
    return "\r\n".join(lines).encode("latin-1") + body


class FakeSock:
    def __init__(self, raw=b""):
        self.raw = raw
        self.sent = b""
        self.closed = False
        self.timeouts = []

    def settimeout(self, value):
        self.timeouts.append(value)

    def sendall(self, data):
        self.sent += data

    def makefile(self, mode):
        return io.BytesIO(self.raw)

    def close(self):
        self.closed = True


# ------------------------------------------------------------------ URL / SSRF / 抓取


@pytest.mark.parametrize("raw", [
    "", "ftp://example.com/a", "file:///etc/passwd", "javascript:alert(1)",
    "data:text/html,x", "http://user:pass@example.com/", "http://user@example.com/",
    "http://example.com:8080/", "https://example.com:22/", "http:///path",
    "http://exa mple.com/", "http://example.com/\n", "http://example.com/a\\b",
    "http://[fe80::1%25eth0]/", "http://example.com:bad/",
    "https://" + "a" * 2050 + ".com/", "http://ex\x00ample.com/",
])
def test_validate_url_rejects_unsafe_shapes(raw):
    with pytest.raises(ValueError):
        ai_web_research._validate_url(raw)


def test_validate_url_normalizes_and_ascii_encodes_target():
    target = ai_web_research._validate_url("HTTPS://Example.COM.:443/路径?a=1&q=中文#frag")
    assert target.scheme == "https" and target.host == "example.com" and target.port == 443
    assert target.url == "https://example.com/%E8%B7%AF%E5%BE%84?a=1&q=%E4%B8%AD%E6%96%87"
    assert target.target == "/%E8%B7%AF%E5%BE%84?a=1&q=%E4%B8%AD%E6%96%87"
    assert "#" not in target.url
    target.target.encode("ascii")


@pytest.mark.parametrize("ip", [
    "127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.10", "169.254.169.254",
    "::1", "::ffff:127.0.0.1", "fe80::1", "224.0.0.1", "0.0.0.0", "ff02::1",
])
def test_resolve_public_rejects_non_public_addresses(monkeypatch, ip):
    monkeypatch.setattr(
        ai_web_research.socket, "getaddrinfo",
        lambda host, port, *args, **kwargs: _addr_infos(ip, port=port),
    )
    with pytest.raises(ValueError, match="不允许访问本机、内网或保留地址"):
        ai_web_research._resolve_public("example.com", 443)


def test_resolve_public_requires_all_addresses_public_and_allows_public(monkeypatch):
    monkeypatch.setattr(
        ai_web_research.socket, "getaddrinfo",
        lambda host, port, *args, **kwargs: _addr_infos("93.184.216.34", "10.0.0.5", port=port),
    )
    with pytest.raises(ValueError, match="不允许访问"):
        ai_web_research._resolve_public("mixed.example", 443)

    monkeypatch.setattr(
        ai_web_research.socket, "getaddrinfo",
        lambda host, port, *args, **kwargs: _addr_infos("8.8.8.8", "2001:4860:4860::8888", port=port),
    )
    assert len(ai_web_research._resolve_public("public.example", 443)) == 2

    monkeypatch.setattr(
        ai_web_research.socket, "getaddrinfo",
        lambda host, port, *args, **kwargs: _addr_infos(host, port=port),
    )
    with pytest.raises(ValueError, match="不允许访问"):
        ai_web_research._resolve_public("127.0.0.1", 80)


def test_open_connection_pins_vetted_sockaddr_and_verifies_tls(monkeypatch):
    created = []

    class Sock:
        def __init__(self):
            self.timeouts = []
            self.connected = []
            self.closed = False

        def settimeout(self, value):
            self.timeouts.append(value)

        def connect(self, addr):
            self.connected.append(addr)

        def close(self):
            self.closed = True

    def fake_socket(family, socktype, proto):
        sock = Sock()
        created.append((family, socktype, proto, sock))
        return sock

    contexts = []

    class Context:
        def __init__(self):
            self.check_hostname = False
            self.verify_mode = None
            self.wrap = []

        def wrap_socket(self, sock, server_hostname=None):
            self.wrap.append(server_hostname)
            self.wrapped_sock = sock
            return sock

    def fake_context():
        context = Context()
        contexts.append(context)
        return context

    monkeypatch.setattr(ai_web_research.socket, "socket", fake_socket)
    monkeypatch.setattr(ai_web_research.ssl, "create_default_context", fake_context)
    monkeypatch.setattr(
        ai_web_research, "_resolve_public",
        lambda host, port: _addr_infos("93.184.216.34", port=port),
    )
    sock = ai_web_research._open_connection("https", "example.com", 443, time.monotonic() + 5)
    assert sock is created[0][3]
    assert created[0][3].connected == [("93.184.216.34", 443)]
    assert contexts and contexts[0].check_hostname is True
    assert contexts[0].verify_mode == ssl.CERT_REQUIRED
    assert contexts[0].wrap == ["example.com"]
    assert sock.timeouts and all(value > 0 for value in sock.timeouts)


def test_http_get_once_keeps_host_header_and_rejects_declared_oversize(monkeypatch):
    target = ai_web_research._validate_url("https://example.com/路径?q=1")
    sock = FakeSock(_raw_http("200 OK", {"Content-Type": "text/plain", "Content-Length": "2"}, b"ok"))
    monkeypatch.setattr(ai_web_research, "_open_connection", lambda scheme, host, port, deadline: sock)
    status, headers, body = ai_web_research._http_get_once(target, time.monotonic() + 5)
    assert status == 200 and body == b"ok" and headers["content-type"] == "text/plain"
    head = sock.sent.split(b"\r\n\r\n", 1)[0]
    assert head.startswith(b"GET /%E8%B7%AF%E5%BE%84?q=1 HTTP/1.1\r\n")
    assert b"\r\nHost: example.com\r\n" in head
    assert b"\r\nConnection: close" in head
    assert sock.closed is True

    big = FakeSock(_raw_http(
        "200 OK", {"Content-Type": "text/html", "Content-Length": str(524288 + 1)}, b"",
    ))
    monkeypatch.setattr(ai_web_research, "_open_connection", lambda scheme, host, port, deadline: big)
    with pytest.raises(ValueError, match="超过大小上限"):
        ai_web_research._http_get_once(target, time.monotonic() + 5)
    assert big.closed is True


def test_fetch_page_extracts_text_strips_active_content_and_truncates(monkeypatch):
    html = (
        "<html><head><title>页面 &amp; 标题</title>"
        "<style>body { color: red; } STYLE_NOISE</style>"
        "<script>alert('SCRIPT_NOISE')</script></head>"
        "<body><h1>主标题</h1><p>第一段 <b>正文</b></p>"
        "<noscript>NOSCRIPT_NOISE</noscript><svg><text>SVG_NOISE</text></svg>"
        "<template><p>TEMPLATE_NOISE</p></template></body></html>"
    )
    monkeypatch.setattr(
        ai_web_research, "_http_get_once",
        lambda target, deadline: (200, {"content-type": "text/html; charset=utf-8"}, html.encode("utf-8")),
    )
    page = ai_web_research._fetch_page("https://example.com/article")
    assert page["url"] == "https://example.com/article"
    assert page["title"] == "页面 & 标题"
    assert "主标题" in page["content"] and "正文" in page["content"]
    for noise in ("SCRIPT_NOISE", "STYLE_NOISE", "NOSCRIPT_NOISE", "SVG_NOISE", "TEMPLATE_NOISE"):
        assert noise not in page["content"]
    assert "<" not in page["content"] and "alert(" not in page["content"]
    assert page["status"] == 200 and page["contentType"] == "text/html"
    assert page["chars"] == len(page["content"]) and page["truncated"] is False
    assert page["citations"] == [{
        "url": "https://example.com/article", "title": "页面 & 标题", "source": "example.com",
    }]
    assert "不可信" in page["notice"] and "untrusted" in page["notice"].lower()
    assert page["fetchedAt"]

    long_text = "A" * 13050
    monkeypatch.setattr(
        ai_web_research, "_http_get_once",
        lambda target, deadline: (200, {"content-type": "text/plain; charset=utf-8"}, long_text.encode()),
    )
    page = ai_web_research._fetch_page("https://example.com/long")
    assert page["title"] == "" and page["truncated"] is True
    assert len(page["content"]) == ai_web_research.MAX_FETCH_CHARS == page["chars"] == 12000

    monkeypatch.setattr(
        ai_web_research, "_http_get_once",
        lambda target, deadline: (200, {"content-type": "application/pdf"}, b"%PDF-1.4"),
    )
    with pytest.raises(ValueError, match="不支持的网页内容类型"):
        ai_web_research._fetch_page("https://example.com/file.pdf")


def test_fetch_page_redirect_limit_success_and_invalid_location(monkeypatch):
    calls = []

    def always_redirect(target, deadline):
        calls.append(target.url)
        return 302, {"location": "https://example.com/next"}, b""

    monkeypatch.setattr(ai_web_research, "_http_get_once", always_redirect)
    with pytest.raises(ValueError, match="重定向次数超过上限"):
        ai_web_research._fetch_page("https://example.com/")
    assert len(calls) == 4

    responses = [
        (302, {"location": "/1"}, b""),
        (302, {"location": "/2"}, b""),
        (302, {"location": "/3"}, b""),
        (200, {"content-type": "text/plain; charset=utf-8"}, b"final text"),
    ]
    calls.clear()

    def follow(target, deadline):
        calls.append(target.url)
        return responses.pop(0)

    monkeypatch.setattr(ai_web_research, "_http_get_once", follow)
    page = ai_web_research._fetch_page("https://example.com/")
    assert page["url"] == "https://example.com/3" and page["content"] == "final text"
    assert len(calls) == 4 and not responses

    seen = []

    def bad_location(target, deadline):
        seen.append(target.url)
        return 302, {"location": "file:///etc/passwd"}, b""

    monkeypatch.setattr(ai_web_research, "_http_get_once", bad_location)
    with pytest.raises(ValueError, match="仅支持 http/https"):
        ai_web_research._fetch_page("https://example.com/")
    assert len(seen) == 1

    monkeypatch.setattr(ai_web_research, "_http_get_once", lambda target, deadline: (302, {}, b""))
    with pytest.raises(ValueError, match="缺少 Location"):
        ai_web_research._fetch_page("https://example.com/")


def test_fetch_page_revalidates_redirect_after_dns_rebinding(monkeypatch):
    hosts = []
    connects = []

    def fake_getaddrinfo(host, port, *args, **kwargs):
        hosts.append(host)
        if len(hosts) == 1:
            return _addr_infos("93.184.216.34", port=port)
        return _addr_infos("10.0.0.5", port=port)

    def fake_connect(info, timeout):
        connects.append(info[4][0])
        return FakeSock(_raw_http("302 Found", {"Location": "http://rebind.example/next", "Content-Length": "0"}))

    monkeypatch.setattr(ai_web_research.socket, "getaddrinfo", fake_getaddrinfo)
    monkeypatch.setattr(ai_web_research, "_connect_vetted", fake_connect)
    with pytest.raises(ValueError, match="不允许访问本机、内网或保留地址"):
        ai_web_research._fetch_page("http://rebind.example/start")
    assert hosts == ["rebind.example", "rebind.example"]
    assert connects == ["93.184.216.34"]


# ------------------------------------------------------------------ 搜索适配器


ADAPTER_CASES = [
    ("tavily", "tvly-secret-key-123456", {}, "https://api.tavily.com/search", "POST",
     {"results": [{"title": "T title", "url": "https://example.com/t", "content": "T snippet"}]}),
    ("brave", "brave-secret-key-123456", {}, "https://api.search.brave.com/res/v1/web/search", "GET",
     {"web": {"results": [{"title": "B title", "url": "https://example.org/b", "description": "B snippet", "page_age": "2026-01-01"}]}}),
    ("deepseek", "ds-secret-key-123456", {}, "https://api.deepseek.com/v1/tools/search", "POST",
     {"results": [{"title": "D title", "url": "https://example.com/d", "summary": "D snippet"}]}),
    ("google", "google-secret-key-123456", {"cseId": "cx-123"}, "https://www.googleapis.com/customsearch/v1", "GET",
     {"items": [{"title": "G title", "link": "https://example.com/g", "snippet": "G snippet"}]}),
    ("kimi", "kimi-secret-key-123456", {"region": "intl"}, "https://api.moonshot.ai/v1/tools/search", "POST",
     {"search_results": [{"title": "K title", "url": "https://example.com/k", "text": "K snippet"}]}),
    ("yuanbao", "yb-secret-key-123456", {}, "https://api.wsa.cloud.tencent.com/SearchPro", "POST",
     {"Response": {"Pages": [
         {"title": "Y title", "url": "https://example.com/y", "passage": "Y snippet", "site": "example.com", "date": "2026-02-02"},
         json.dumps({"title": "Y2", "url": "https://example.com/y2", "passage": "Y2 snippet"}),
         "not-json",
     ]}}),
    ("searchfree", "", {}, "https://searchfree.site/api/search", "POST",
     {"results": [
         {"title": "S title", "url": "https://example.com/s", "content": "S snippet", "raw_content": "RAW", "favicon": "x"},
         {"title": "bad", "url": "javascript:alert(1)"},
     ], "answer": "IGNORE"}),
]


@pytest.mark.parametrize("code,key,options,expected_url,method,payload", ADAPTER_CASES)
def test_provider_adapters_use_expected_protocol_and_normalize(monkeypatch, code, key, options, expected_url, method, payload):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=payload)

    monkeypatch.setattr(ai_web_research, "_HTTP_TRANSPORT", httpx.MockTransport(handler))
    row = AiWebProvider(code=code, api_key=key, options=options, enabled=True)
    raw = ai_web_research.SEARCH_ADAPTERS[code](row, "量子 计算", 3)
    assert seen, "adapter did not make an HTTP request"
    request = seen[0]
    assert request.method == method
    assert str(request.url).split("?")[0] == expected_url
    results = ai_web_research._normalize_results(raw, 3)
    assert results and all(item["title"] and item["url"] for item in results)
    assert all(set(item) <= {"title", "url", "snippet", "site", "publishedAt"} for item in results)
    body = json.loads(request.content) if method == "POST" else None

    if code == "tavily":
        assert request.headers.get("authorization") == "Bearer " + key
        assert body == {"query": "量子 计算", "max_results": 3, "search_depth": "basic", "include_answer": False}
        assert results[0]["snippet"] == "T snippet"
    elif code == "brave":
        assert request.headers.get("x-subscription-token") == key
        assert request.url.params["q"] == "量子 计算" and request.url.params["count"] == "3"
        assert results[0]["snippet"] == "B snippet" and results[0]["publishedAt"] == "2026-01-01"
    elif code == "deepseek":
        assert request.headers.get("authorization") == "Bearer " + key
        assert body == {"query": "量子 计算", "count": 3, "need_content": False}
        assert results[0]["snippet"] == "D snippet"
    elif code == "google":
        assert request.url.params["key"] == key and request.url.params["cx"] == "cx-123"
        assert request.url.params["q"] == "量子 计算" and request.url.params["num"] == "3"
        assert results[0]["snippet"] == "G snippet"
    elif code == "kimi":
        assert request.headers.get("authorization") == "Bearer " + key
        assert body == {"text_query": "量子 计算", "limit": 3, "include_content": False}
        assert results[0]["snippet"] == "K snippet"
    elif code == "yuanbao":
        assert request.headers.get("authorization") == "Bearer " + key
        assert body == {"Query": "量子 计算", "Cnt": 10}
        assert len(results) == 2
        assert results[0]["site"] == "example.com" and results[0]["publishedAt"] == "2026-02-02"
        assert results[1]["snippet"] == "Y2 snippet"
    else:
        assert "authorization" not in request.headers
        assert body == {"query": "量子 计算", "max_results": 3, "search_depth": "basic"}
        assert len(results) == 1 and results[0]["snippet"] == "S snippet"
        assert "raw_content" not in json.dumps(results) and "favicon" not in json.dumps(results)


def test_search_upstream_errors_are_sanitized(monkeypatch):
    def handler(request):
        raise httpx.ConnectError("boom " + request.headers.get("authorization", "NO_KEY"), request=request)

    monkeypatch.setattr(ai_web_research, "_HTTP_TRANSPORT", httpx.MockTransport(handler))
    row = AiWebProvider(code="tavily", api_key="tvly-secret-key-123456", options={}, enabled=True)
    with pytest.raises(ValueError) as failed:
        ai_web_research.SEARCH_ADAPTERS["tavily"](row, "q", 3)
    message = str(failed.value)
    assert "搜索服务网络错误" in message and "ConnectError" in message
    assert "tvly-secret-key-123456" not in message

    monkeypatch.setattr(
        ai_web_research, "_HTTP_TRANSPORT",
        httpx.MockTransport(lambda request: httpx.Response(401, json={"error": "bad key"})),
    )
    with pytest.raises(ValueError, match="搜索服务鉴权失败"):
        ai_web_research.SEARCH_ADAPTERS["tavily"](row, "q", 3)


# ------------------------------------------------------------------ 权限 / 运行工具


def test_web_tool_availability_is_master_permission_and_provider_gated(env):
    assert not (set(_names(env, "web")) & set(WEB))
    assert not (set(_names(env, "admin")) & set(WEB))
    assert not (set(_names(env, "noweb")) & set(WEB))

    _master(env, True)
    assert set(_names(env, "web")) & set(WEB) == {"web_fetch"}
    assert not (set(_names(env, "noweb")) & set(WEB))
    assert set(_names(env, "admin")) & set(WEB) == {"web_fetch"}  # superuser inherits ai.chat.web

    _provider(env, "searchfree", enabled=True)
    assert set(_names(env, "web")) & set(WEB) == {"web_fetch", "searchfree_search"}
    assert set(_names(env, "admin")) & set(WEB) == {"web_fetch", "searchfree_search"}
    assert not (set(_names(env, "noweb")) & set(WEB))

    _provider(env, "tavily", api_key="tvly-secret-key-123456", enabled=True)
    assert set(_names(env, "web")) & set(WEB) == {"web_fetch", "searchfree_search", "tavily_search"}

    _provider(env, "tavily", api_key="tvly-secret-key-123456", enabled=False)
    assert set(_names(env, "web")) & set(WEB) == {"web_fetch", "searchfree_search"}

    _master(env, False)
    assert not (set(_names(env, "web")) & set(WEB))


def test_web_tool_registration_schema_and_argument_bounds():
    expected = {"web_fetch", "tavily_search", "brave_search", "deepseek_search", "google_search",
                "kimi_search", "yuanbao_search", "searchfree_search"}
    assert expected == set(WEB) == set(ai_web_research.WEB_TOOL_NAMES)
    assert expected <= set(ai_tools.TOOL_MAP) and expected <= set(ai_tools.DISPATCH)
    assert expected <= set(ai_agent.READONLY_TOOL_NAMES)
    for name in expected:
        tool = ai_tools.TOOL_MAP[name]
        assert tool["kind"] == "read" and name not in ai_tools.WRITE_TOOL_NAMES
        assert tool["args"]
    assert ai_tools.TOOL_MAP["web_fetch"]["args"][0]["maxLength"] == 2048
    assert ai_tools.TOOL_MAP["tavily_search"]["args"][0]["maxLength"] == 300
    _args, error = ai_agent.validate_tool_args("web_fetch", {"url": "x" * 2049})
    assert error
    _args, error = ai_agent.validate_tool_args("tavily_search", {"query": "ok", "maxResults": 9})
    assert error
    _args, error = ai_agent.validate_tool_args("tavily_search", {"query": "ok"})
    assert not error


def test_runtime_allowlist_retains_only_effective_web_tools():
    allowed = ["list_tables", "web_fetch", "tavily_search", "create_issue", "query_readonly", "tail_logs"]
    assert ai_runtime._filter_runtime_tool_names(allowed, ["list_tables"]) == [
        "list_tables", "web_fetch", "tavily_search",
    ]
    assert ai_runtime._filter_runtime_tool_names(allowed, None) == [
        "list_tables", "web_fetch", "tavily_search", "create_issue",
    ]
    filtered = ai_runtime._filter_runtime_tool_names(allowed, ["list_tables", "web_fetch"])
    assert filtered == ["list_tables", "web_fetch", "tavily_search"]


def test_run_tool_sync_search_and_fetch_citations_and_permission_denial(env, monkeypatch):
    _master(env, True)
    _provider(env, "searchfree", enabled=True)
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"results": [
            {"title": "Result title", "url": "https://example.com/r1", "content": "Result snippet"},
            {"title": "Second", "url": "https://example.com/r2", "content": "Second snippet"},
        ]})

    monkeypatch.setattr(ai_web_research, "_HTTP_TRANSPORT", httpx.MockTransport(handler))
    audits = []
    monkeypatch.setattr(ai_tools, "_audit", lambda *a, **k: audits.append(a))
    outcome = ai_agent._run_tool_sync(
        env.ids.web, "searchfree_search", {"query": "运行时 测试", "maxResults": 2},
        allowed_names=["searchfree_search"],
    )
    assert outcome["ok"] is True and outcome["error"] is None
    data = json.loads(outcome["result"])
    assert data["provider"] == "searchfree" and data["count"] == 2
    assert outcome["citations"] == [
        {"url": "https://example.com/r1", "title": "Result title", "source": "example.com"},
        {"url": "https://example.com/r2", "title": "Second", "source": "example.com"},
    ]
    assert len(requests) == 1 and len(audits) == 1

    denied = ai_agent._run_tool_sync(
        env.ids.noweb, "searchfree_search", {"query": "denied"}, allowed_names=["searchfree_search"],
    )
    assert denied["ok"] is False and "权限" in denied["result"]
    assert "citations" not in denied and len(requests) == 1

    filtered = ai_agent._run_tool_sync(
        env.ids.web, "searchfree_search", {"query": "filtered"}, allowed_names=[],
    )
    assert filtered["ok"] is False and "权限" in filtered["result"]
    assert len(requests) == 1

    page = {
        "url": "https://example.com/fetched", "title": "Fetched", "status": 200,
        "contentType": "text/html", "fetchedAt": "2026-01-01T00:00:00", "content": "Body text",
        "chars": 9, "truncated": False,
        "citations": [{"url": "https://example.com/fetched", "title": "Fetched", "source": "example.com"}],
        "notice": ai_web_research.FETCH_NOTICE,
    }
    page_calls = []
    monkeypatch.setattr(ai_web_research, "_fetch_page", lambda url: page_calls.append(url) or page)
    fetched = ai_agent._run_tool_sync(
        env.ids.web, "web_fetch", {"url": "https://example.com/fetched"},
        allowed_names=["web_fetch"],
    )
    assert fetched["ok"] is True and "Body text" in fetched["result"]
    assert fetched["citations"] == [{"url": "https://example.com/fetched", "title": "Fetched", "source": "example.com"}]
    assert page_calls == ["https://example.com/fetched"]


def test_web_research_states_per_account_and_permission(env):
    def state(db, key):
        return ai_web_research.web_research_for_user(db, db.get(User, getattr(env.ids, key)))

    with env.Session() as db:
        off = state(db, "web")
        assert off == {
            "state": "unavailable", "reason": "未启用联网检索（需管理员配置）",
            "enabled": False, "fetchReady": False, "searchReady": False, "availableToUser": False,
        }

    _master(env, True)
    with env.Session() as db:
        limited = state(db, "web")
        assert limited == {
            "state": "limited", "reason": "仅可抓取指定网页，尚未配置搜索服务",
            "enabled": True, "fetchReady": True, "searchReady": False, "availableToUser": True,
        }
        denied = state(db, "noweb")
        assert denied["state"] == "unavailable" and denied["reason"] == "当前账号未授予联网权限"
        assert denied["enabled"] is True and denied["fetchReady"] is True
        assert denied["availableToUser"] is False
        assert ai_agent.has_ai_permission(db, db.get(User, env.ids.web), "ai.chat.web") is True
        assert ai_agent.has_ai_permission(db, db.get(User, env.ids.noweb), "ai.chat.web") is False
        assert ai_agent.has_ai_permission(db, db.get(User, env.ids.admin), "ai.chat.web") is True

    _provider(env, "searchfree", enabled=True)
    with env.Session() as db:
        ready = state(db, "web")
        assert ready == {
            "state": "ready", "reason": "已启用网页抓取与联网搜索",
            "enabled": True, "fetchReady": True, "searchReady": True, "availableToUser": True,
        }
        assert state(db, "admin")["state"] == "ready" and state(db, "admin")["availableToUser"] is True
        denied = state(db, "noweb")
        assert denied["state"] == "unavailable" and denied["availableToUser"] is False
        assert denied["searchReady"] is True and denied["fetchReady"] is True


# ------------------------------------------------------------------ 配额 / 缓存


def _seed_run_steps(env, user_id, name, count, ok=True, when=None):
    with env.Session() as db:
        run = AiRun(conversation_id=1, user_id=user_id, status="success")
        db.add(run)
        db.flush()
        now = when or datetime.now()
        db.add_all([
            AiRunStep(run_id=run.id, name=name, ok=ok, create_time=now, seq=index)
            for index in range(count)
        ])
        db.commit()


def test_fetch_quota_counts_all_recent_attempts_for_current_user(env):
    _master(env, True)
    now = datetime.now()
    _seed_run_steps(env, env.ids.web, "web_fetch", 38, when=now)
    _seed_run_steps(env, env.ids.web, "web_fetch", 1, ok=False, when=now)
    _seed_run_steps(env, env.ids.web, "web_fetch", 1, when=now - timedelta(hours=25))
    _seed_run_steps(env, env.ids.noweb, "web_fetch", 5, when=now)

    with env.Session() as db:
        user = db.get(User, env.ids.web)
        # Failed attempts also consumed a quota slot, so a retry loop cannot bypass the cap.
        assert ai_web_research._count_recent_steps(db, user.id, ("web_fetch",)) == 39
        _seed_run_steps(env, env.ids.web, "web_fetch", 1, when=now)
        calls = []
        monkeypatch_ok = True
        # Quota must stop the call before any network work.
        with pytest.raises(ValueError, match="网页抓取配额已用完（每 24 小时最多 40 次）"):
            ai_web_research.web_fetch(db, user, {"url": "https://example.com/quota"})
        assert calls == [] and monkeypatch_ok


def test_search_quota_blocks_before_adapter(env, monkeypatch):
    _master(env, True)
    _provider(env, "searchfree", enabled=True)
    _seed_run_steps(env, env.ids.web, "tavily_search", 30)
    _seed_run_steps(env, env.ids.web, "searchfree_search", 30)
    called = []
    monkeypatch.setitem(ai_web_research.SEARCH_ADAPTERS, "searchfree", lambda row, q, n: called.append(q) or [])
    with env.Session() as db:
        user = db.get(User, env.ids.web)
        assert ai_web_research._count_recent_steps(db, user.id, ai_web_research.SEARCH_TOOL_NAMES) == 60
        with pytest.raises(ValueError, match="联网搜索配额已用完（每 24 小时最多 60 次）"):
            ai_web_research.search(db, user, "searchfree", {"query": "quota"})
    assert called == []


def test_search_cache_normalizes_caches_success_and_does_not_cache_errors(env, monkeypatch):
    _master(env, True)
    _provider(env, "searchfree", enabled=True)
    clock = [1000.0]
    monkeypatch.setattr(ai_web_research, "_ttl_now", lambda: clock[0])
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"results": [
            {"title": "Cached title", "url": "https://example.com/cache", "content": "cache snippet", "raw_content": "RAW"},
            {"title": "bad", "url": "javascript:alert(1)"},
        ], "answer": "IGNORE"})

    monkeypatch.setattr(ai_web_research, "_HTTP_TRANSPORT", httpx.MockTransport(handler))
    with env.Session() as db:
        user = db.get(User, env.ids.web)
        first = ai_web_research.search(db, user, "searchfree", {"query": "缓存 测试", "maxResults": 2})
        assert len(seen) == 1 and first["count"] == 1 and first["provider"] == "searchfree"
        assert first["query"] == "缓存 测试" and first["count"] == len(first["results"])
        assert first["results"] == [{"title": "Cached title", "url": "https://example.com/cache", "snippet": "cache snippet"}]
        assert first["citations"] == [{"url": "https://example.com/cache", "title": "Cached title", "source": "example.com"}]
        assert "不可信" in first["notice"] and "raw_content" not in json.dumps(first)
        assert "fetchedAt" in first

        second = ai_web_research.search(db, user, "searchfree", {"query": "缓存 测试", "maxResults": 2})
        assert len(seen) == 1 and second == first
        # Returned objects are copies; mutating a result cannot poison the cache.
        second["results"][0]["title"] = "mutated"
        third = ai_web_research.search(db, user, "searchfree", {"query": "缓存 测试", "maxResults": 2})
        assert len(seen) == 1 and third["results"][0]["title"] == "Cached title"

        assert ai_web_research.search(db, user, "searchfree", {"query": "缓存 测试", "maxResults": 1})["count"] == 1
        assert len(seen) == 2  # maxResults is part of the cache key

        clock[0] += 601
        ai_web_research.search(db, user, "searchfree", {"query": "缓存 测试", "maxResults": 2})
        assert len(seen) == 3

        # Failed calls are never cached.
        attempts = []

        def boom(row, query, n):
            attempts.append(query)
            raise ValueError("upstream boom")

        monkeypatch.setitem(ai_web_research.SEARCH_ADAPTERS, "searchfree", boom)
        for _ in range(2):
            with pytest.raises(ValueError, match="upstream boom"):
                ai_web_research.search(db, user, "searchfree", {"query": "出错 查询"})
        assert len(attempts) == 2


def test_cache_is_bounded_to_100_entries(monkeypatch):
    monkeypatch.setattr(ai_web_research, "_ttl_now", lambda: 500.0)
    ai_web_research.clear_cache()
    for index in range(105):
        ai_web_research._cache_set("k%d" % index, {"value": index})
    assert len(ai_web_research._cache) == 100
    assert ai_web_research._cache_get("k0") is None
    assert ai_web_research._cache_get("k104") == {"value": 104}
    ai_web_research.clear_cache()


# ------------------------------------------------------------------ 引用 / 管理接口


def test_extract_citations_keeps_docid_and_accepts_deduped_url_citations():
    value = {"citations": [
        {"docId": 7, "title": "Doc", "source": "kb", "secret": "drop"},
        {"docId": "7", "title": "Doc duplicate"},
        {"docId": "not-a-number", "url": "https://example.com/fallback", "title": "Fallback"},
        {"url": " https://example.com/a ", "title": "A", "source": "site a", "extra": "drop"},
        {"url": "https://example.com/a", "title": "A duplicate"},
        {"url": "http://example.com/b"},
        {"url": "javascript:alert(1)"},
        {"url": "ftp://example.com/c"},
        {"url": ""},
    ]}
    citations = ai_agent.extract_citations(value)
    assert citations == [
        {"docId": 7, "title": "Doc", "source": "kb"},
        {"url": "https://example.com/fallback", "title": "Fallback", "source": "example.com"},
        {"url": "https://example.com/a", "title": "A", "source": "site a"},
        {"url": "http://example.com/b", "title": "", "source": "example.com"},
    ]
    assert all(set(item) <= {"docId", "url", "title", "source"} for item in citations)
    assert ai_agent.extract_citations(json.dumps(value)) == citations
    assert ai_agent.extract_citations("not json") == []


def test_admin_config_api_masks_keys_and_never_returns_secret(env):
    env.use("web")
    assert env.get("/web/config").status_code == 403
    assert env.put("/web/config", json={"enabled": True}).status_code == 403
    assert env.put("/web/providers/tavily", json={"apiKey": "x"}).status_code == 403
    assert env.post("/web/providers/tavily/test", json={}).status_code == 403

    env.use("admin")
    data = env.get("/web/config").json()
    assert data["code"] == 0
    config = data["data"]
    assert config["enabled"] is False
    assert [p["code"] for p in config["providers"]] == [
        "tavily", "brave", "deepseek", "google", "kimi", "yuanbao", "searchfree",
    ]
    assert {p["code"]: p["label"] for p in config["providers"]} == {
        "tavily": "Tavily", "brave": "Brave Search", "deepseek": "DeepSeek 搜索",
        "google": "Google Search", "kimi": "Kimi 搜索", "yuanbao": "腾讯元宝搜索",
        "searchfree": "Searchfree",
    }
    assert config["quota"] == {"searchPerDay": 60, "fetchPerDay": 40}
    assert config["limits"] == {
        "maxResults": 8,
        "fetchMaxBytes": 524288,
        "timeoutSeconds": 15,
        "fetchTimeoutSeconds": 12,
        "cacheTtlSeconds": 600,
    }
    by_code = {p["code"]: p for p in config["providers"]}
    assert by_code["searchfree"]["enabled"] is False and by_code["searchfree"]["configured"] is False
    assert by_code["google"]["optionFields"][0]["key"] == "cseId"
    assert by_code["kimi"]["optionFields"][0]["key"] == "region"
    assert by_code["kimi"]["options"] == {"region": "cn"}

    result = env.put("/web/config", json={"enabled": True})
    body = result.json()
    assert body["code"] == 0 and body["data"]["enabled"] is True
    with env.Session() as db:
        setting = db.get(AiWebSetting, 1)
        assert setting.enabled is True and setting.updated_by == env.ids.admin

    secret = "tvly-very-secret-key-987654"
    result = env.put("/web/providers/tavily", json={
        "enabled": True, "apiKey": secret, "options": {},
    })
    assert result.status_code == 200
    assert secret not in result.text
    provider = result.json()["data"]
    assert provider["configured"] is True and provider["enabled"] is True
    assert provider["apiKeyMasked"] == "••••••7654"
    assert provider["options"] == {} and provider["optionFields"] == []
    with env.Session() as db:
        row = db.query(AiWebProvider).filter(AiWebProvider.code == "tavily").one()
        assert row.api_key == secret

    # Omitted or empty apiKey must not erase the stored key.
    for payload in ({}, {"apiKey": ""}, {"apiKey": "   "}):
        result = env.put("/web/providers/tavily", json=payload)
        data = result.json()["data"]
        assert data["configured"] is True and data["apiKeyMasked"] == "••••••7654"
        assert secret not in result.text
    with env.Session() as db:
        assert db.query(AiWebProvider).filter(AiWebProvider.code == "tavily").one().api_key == secret

    # The whole config response must stay masked too.
    serialized = env.get("/web/config").text
    assert secret not in serialized and "apiKeyMasked" in serialized and "apiKey\"" not in serialized

    result = env.put("/web/providers/tavily", json={"clearApiKey": True})
    data = result.json()["data"]
    assert data["configured"] is False and data["apiKeyMasked"] == ""
    with env.Session() as db:
        assert db.query(AiWebProvider).filter(AiWebProvider.code == "tavily").one().api_key is None


def test_admin_provider_options_validation(env):
    env.use("admin")
    for payload in ({"options": {"region": "cn"}}, {"options": {"bogus": "x"}}):
        resp = env.put("/web/providers/google", json=payload).json()
        assert resp["code"] == 4000
    for payload in ({"options": {"region": "us"}}, {"options": {"cseId": "x"}}):
        resp = env.put("/web/providers/kimi", json=payload).json()
        assert resp["code"] == 4000
    resp = env.put("/web/providers/kimi", json={"options": {"region": "intl"}, "apiKey": "kimi-secret-key-123456"}).json()
    assert resp["code"] == 0 and resp["data"]["options"] == {"region": "intl"}
    resp = env.put("/web/providers/google", json={
        "apiKey": "google-secret-key-123456", "options": {"cseId": "cx-unit-1"},
    }).json()
    assert resp["code"] == 0 and resp["data"]["configured"] is True
    assert resp["data"]["options"] == {"cseId": "cx-unit-1"}
    assert env.put("/web/providers/unknown", json={"enabled": True}).json()["code"] == 4000
    assert env.put("/web/providers/tavily", json={"enabled": "yes"}).status_code == 422


def test_admin_test_endpoint_reports_success_failure_without_key_leak(env, monkeypatch):
    env.use("admin")
    transport_calls = []
    monkeypatch.setattr(
        ai_web_research, "_HTTP_TRANSPORT",
        httpx.MockTransport(lambda request: transport_calls.append(request) or httpx.Response(200, json={})),
    )
    unconfigured = env.post("/web/providers/tavily/test", json={"query": "q"}).json()
    assert unconfigured["code"] == 0 and unconfigured["data"]["ok"] is False
    assert unconfigured["data"]["resultCount"] == 0 and "尚未配置" in unconfigured["data"]["message"]
    assert transport_calls == []

    secret = "tvly-test-secret-key-abcdef"
    assert env.put("/web/providers/tavily", json={"apiKey": secret}).json()["code"] == 0
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"results": [
            {"title": "Test result", "url": "https://example.com/test", "content": "test snippet"},
        ]})

    monkeypatch.setattr(ai_web_research, "_HTTP_TRANSPORT", httpx.MockTransport(handler))
    result = env.post("/web/providers/tavily/test", json={"query": "测试 query"})
    assert result.status_code == 200 and secret not in result.text
    data = result.json()["data"]
    assert data["ok"] is True and data["resultCount"] == 1
    assert data["results"] == [{"title": "Test result", "url": "https://example.com/test", "snippet": "test snippet"}]
    assert isinstance(data["elapsedMs"], int) and "连接成功" in data["message"]
    assert seen and json.loads(seen[0].content)["query"] == "测试 query"

    monkeypatch.setitem(
        ai_web_research.SEARCH_ADAPTERS, "tavily",
        lambda row, query, n: (_ for _ in ()).throw(ValueError("failed for " + secret)),
    )
    failed = env.post("/web/providers/tavily/test", json={})
    assert failed.status_code == 200 and secret not in failed.text
    payload = failed.json()
    assert payload["code"] == 0 and payload["data"]["ok"] is False
    assert payload["data"]["results"] == [] and payload["data"]["resultCount"] == 0
    assert "测试失败" in payload["data"]["message"] and "[已隐藏]" in payload["data"]["message"]
    assert env.post("/web/providers/nope/test", json={}).json()["code"] == 4000


def test_expert_public_dict_exposes_truthful_web_research_states(platform_env):
    e = platform_env
    experts = {item["code"]: item for item in platform_ok(e.get("/experts"))["items"]}
    assert all("webResearch" in item for item in experts.values())
    assert experts["office-automation"]["webResearch"]["state"] == "unavailable"

    e.use("admin")
    assert platform_ok(e.put("/web/config", json={"enabled": True}))["enabled"] is True

    e.use("full")
    experts = {item["code"]: item for item in platform_ok(e.get("/experts"))["items"]}
    limited_user = experts["office-automation"]["webResearch"]
    assert limited_user == {
        "state": "unavailable", "reason": "当前账号未授予联网权限",
        "enabled": True, "fetchReady": True, "searchReady": False, "availableToUser": False,
    }

    e.use("admin")
    experts = {item["code"]: item for item in platform_ok(e.get("/experts"))["items"]}
    assert experts["office-automation"]["webResearch"]["state"] == "limited"
    assert experts["office-automation"]["webResearch"]["reason"] == "仅可抓取指定网页，尚未配置搜索服务"

    assert platform_ok(e.put("/web/providers/searchfree", json={"enabled": True}))["configured"] is True
    experts = {item["code"]: item for item in platform_ok(e.get("/experts"))["items"]}
    assert experts["office-automation"]["webResearch"] == {
        "state": "ready", "reason": "已启用网页抓取与联网搜索",
        "enabled": True, "fetchReady": True, "searchReady": True, "availableToUser": True,
    }
    # Legacy expert fields remain present.
    assert {"id", "code", "name", "capabilities", "availability"} <= set(experts["office-automation"])
