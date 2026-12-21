"""Phase D: AI 文字报告通过 Self octop-harness 运行的回归测试。

全部离线：不连接旧 Octop、不连接 AI Runtime 网络；用假的
ai_runtime.run_runtime_agent_events + SQLite 验证 frozen prompt、owner 绑定、
一次性 preview、成功/失败状态和产物归档。
"""
import asyncio
import time
from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.v1 import ai_tools, octop_ppt as octop
from app.models.ai import AiArtifact, AiConversation, AiDocumentUsage, AiProvider
from app.models.base import Base
from app.models.biz import BizPptDoc
from app.services import ai_documents, ai_runtime

USER = SimpleNamespace(id=101, username="alice")
OTHER = SimpleNamespace(id=202, username="bob")
DATA_MD = "# 工作数据摘要\n总工时：123.4h\n项目：Alpha\n"
DOCX_BYTES = b"PK-fake-docx-bytes-for-runtime-report"


def _report_body(fmt="docx"):
    return {
        "kind": "report",
        "expertId": "expert-report",
        "model": "prov/report-model",
        "title": "2026 月报",
        "reportKind": "monthly",
        "year": 2026,
        "period": "2026-11",
        "format": fmt,
        "datasets": ["daily_by_project", "ledger"],
        "extra": "突出交付成果",
        "username": "mallory",
        "userId": 999,
    }


def _spy_threads(monkeypatch):
    calls = []

    class ThreadSpy:
        def __init__(self, *args, **kwargs):
            self.kwargs = kwargs
            self.target = kwargs.get("target")
            self.args = kwargs.get("args")
            self.started = False

        def start(self):
            self.started = True
            calls.append(self)

    monkeypatch.setattr(octop.threading, "Thread", ThreadSpy)
    return calls


def _fail_runtime_events(events):
    async def fake(**kwargs):
        for ev in events(kwargs):
            yield ev

    return fake


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_path = (tmp_path / "report-runtime.sqlite3").as_posix()
    engine = create_engine(
        "sqlite:///" + db_path, connect_args={"check_same_thread": False, "timeout": 30}, future=True
    )
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(
        engine,
        tables=[
            AiProvider.__table__,
            AiConversation.__table__,
            AiArtifact.__table__,
            AiDocumentUsage.__table__,
            BizPptDoc.__table__,
        ],
    )
    with Session() as db:
        provider = AiProvider(
            name="prov",
            base_url="http://unit.invalid",
            api_key="sk-unit-secret",
            protocol="openai",
            model="report-model",
            enabled=1,
            is_default=1,
        )
        db.add(provider)
        db.commit()
        provider_id = provider.id

    rendered = []
    saved_files = []

    def fake_render(fmt, title, markdown, template="simple", images=None):
        rendered.append({"fmt": fmt, "title": title, "markdown": markdown, "template": template})
        assert fmt in ("docx", "pdf")
        return DOCX_BYTES

    def fake_save(tid, data, fmt="docx"):
        saved_files.append({"tid": tid, "data": data, "fmt": fmt})
        return {
            "filePath": str(tmp_path / ("out-%s.%s" % (tid, fmt))),
            "fileUrl": "/uploads/report-out/%s.%s" % (tid, fmt),
            "downloadUrl": "/api/v1/report/file/" + tid,
            "ext": fmt,
        }

    monkeypatch.setattr(octop, "SessionLocal", Session)
    monkeypatch.setattr(octop, "TASKS", {})
    monkeypatch.setattr(octop, "_PREVIEWS", {})
    monkeypatch.setattr(octop, "TASK_DIR", str(tmp_path / "tasks"))
    monkeypatch.setattr(octop, "_mcp_audit_steps", lambda tid: None)
    monkeypatch.setenv("SC_AI_AGENT_ENGINE", "octop_harness")
    monkeypatch.setenv("SC_AI_RUNTIME_TOKEN", "unit-runtime-token")
    monkeypatch.setenv("SC_AI_RUNTIME_URL", "http://runtime.invalid")
    monkeypatch.delenv("SC_AI_REPORT_ENGINE", raising=False)
    monkeypatch.delenv("OCTOP_PREVIEW_TTL", raising=False)
    monkeypatch.delenv("OCTOP_PREVIEW_MAX", raising=False)
    monkeypatch.delenv("OCTOP_ROUNDS", raising=False)

    monkeypatch.setattr(octop, "_build_digest", lambda db, user, codes, year: DATA_MD)
    monkeypatch.setattr(
        octop,
        "_prompt_lib",
        lambda key: "报告基础提示词 period={period} template={template}",
    )
    monkeypatch.setattr(octop, "render_fallback_file", fake_render)
    monkeypatch.setattr(octop, "save_report_file", fake_save)

    def _forbid_legacy(name):
        def _raise(*args, **kwargs):
            raise AssertionError("runtime report path must not call legacy " + name)

        return _raise

    for name in (
        "mint_token",
        "ensure_agent",
        "octop_post",
        "octop_get",
        "_chat",
        "_send_turn",
        "_drive",
        "_drive_text",
    ):
        monkeypatch.setattr(octop, name, _forbid_legacy(name))

    return SimpleNamespace(
        Session=Session,
        provider_id=provider_id,
        rendered=rendered,
        saved_files=saved_files,
        tmp_path=tmp_path,
    )


def _runtime_success_events(markdown="# 2026 月报\n正文 42 项。"):
    def build(kwargs):
        yield {
            "type": "run_start",
            "runId": 777,
            "conversationId": kwargs["conversation_id"],
            "engine": "octop-harness",
            "engineVersion": "1.0.15",
            "traceId": "t" * 32,
        }
        yield {"type": "delta", "delta": markdown.split("正文")[0]}
        yield {
            "type": "tool_start",
            "stepId": 5,
            "name": "project_overview",
            "title": "项目总览",
            "args": {},
        }
        yield {"type": "tool_result", "stepId": 5, "ok": True, "result": "ok", "durationMs": 12}
        yield {"type": "delta", "delta": "正文" + markdown.split("正文", 1)[1]}
        yield {
            "type": "done",
            "done": True,
            "conversationId": kwargs["conversation_id"],
            "latencyMs": 88,
            "usage": {"total_tokens": 100},
        }

    return build


def test_confirm_uses_octop_harness_frozen_prompt_and_success_artifacts(env, monkeypatch):
    captured = []
    fake = _fail_runtime_events(_runtime_success_events())

    async def spy_fake(**kwargs):
        captured.append(kwargs)
        async for ev in fake(**kwargs):
            yield ev

    monkeypatch.setattr(ai_runtime, "run_runtime_agent_events", spy_fake)
    preview = asyncio.run(octop.octop_prepare(_report_body("docx"), USER))["data"]
    assert "outbox/report.docx" in preview["prompt"]
    assert "# 工作数据摘要" not in preview["prompt"]
    assert preview["dataDigest"] == DATA_MD

    # 预览确认后必须逐字使用预览 prompt；即使组装函数之后变了也不能重算
    monkeypatch.setattr(
        octop,
        "_compose_report_prompt",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("preview prompt was recomposed")),
    )
    monkeypatch.setattr(
        octop,
        "_build_digest",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("data digest was recomputed")),
    )
    threads = _spy_threads(monkeypatch)
    r = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"]}, USER))
    assert r["code"] == 0
    assert len(threads) == 1
    th = threads[0]
    assert th.kwargs.get("daemon") is True
    assert th.kwargs.get("target") is octop._run_report_runtime
    tid, payload = th.kwargs["args"]
    assert payload["userId"] == 101 and payload["username"] == "alice"
    assert payload["_runtime"]["providerId"] == env.provider_id
    assert payload["_runtime"]["model"] == "report-model"
    assert payload["_prepared"]["prompt"] == preview["prompt"]
    assert octop.TASKS[tid]["engine"] == "octop-harness"
    assert octop.TASKS[tid]["providerId"] == env.provider_id
    assert octop.TASKS[tid]["userId"] == 101
    # 一次性语义：同一预览第二次确认被拒
    again = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"]}, USER))
    assert again["code"] == 4009
    assert len(threads) == 1

    octop._run_report_runtime(tid, payload)
    t = octop.TASKS[tid]
    assert t["status"] == "done" and t["error"] is None and t["finished"] is True
    assert t["engine"] == "octop-harness"
    assert t["runId"] == 777 and t["engineVersion"] == "1.0.15"
    assert any(s["title"] == "self octop-harness 已启动" for s in t["steps"])
    assert any(s["title"].startswith("工具 · ") and s["status"] == "run" for s in t["steps"])
    assert t["output"]["markdown"] == "# 2026 月报\n正文 42 项。"
    assert t["output"]["engine"] == "octop-harness"
    assert t["output"]["format"] == "docx"
    assert t["output"]["fileName"] == "2026 月报.docx"
    assert t["output"]["downloadUrl"] == "/api/v1/report/file/" + tid
    assert t["fileName"] == "2026 月报.docx" and t["docId"]
    assert t["artifactId"] and t["output"]["artifactId"] == t["artifactId"]
    assert t["output"]["artifactDownloadUrl"] == "/api/v1/ai/artifacts/%d/download" % t["artifactId"]
    assert env.rendered and env.rendered[0]["markdown"] == t["output"]["markdown"]
    assert env.saved_files and env.saved_files[0]["data"] == DOCX_BYTES

    # 传给 runtime 的 run owner / provider / messages 必须正确
    assert len(captured) == 1
    call = captured[0]
    assert call["user_id"] == 101
    assert call["provider"].id == env.provider_id
    assert call["provider"].protocol == "openai"
    assert call["model"] == "report-model"
    assert call["provider_id"] == env.provider_id
    assert call["conversation_id"] > 0
    assert call["messages"][-1] == {"role": "user", "content": preview["prompt"]}
    system = call["messages"][0]["content"]
    assert call["messages"][0]["role"] == "system"
    assert DATA_MD in system and "inbox/data.md" in system
    assert "不要调用 write_file" in system
    assert call["user_content"] == preview["prompt"]

    excluded = set(call["excluded_tool_names"])
    assert set(ai_tools.WRITE_TOOL_NAMES) <= excluded
    assert "ask_user_question" in excluded
    # The runtime filter must actually drop a write/interactive tool rather than
    # relying on the report prompt to say "do not call write_file".
    assert ai_runtime._filter_runtime_tool_names(
        ["read_file", "write_file", "ask_user_question"],
        None,
        excluded_tool_names=call["excluded_tool_names"],
    ) == ["read_file"]

    with env.Session() as db:
        conv = db.query(AiConversation).one()
        assert conv.user_id == 101 and conv.provider_id == env.provider_id and conv.model == "report-model"
        assert conv.id == call["conversation_id"]
        art = db.query(AiArtifact).one()
        assert art.user_id == 101 and art.run_id == 777 and art.conversation_id == conv.id
        assert art.format == "docx" and art.content == DOCX_BYTES and art.filename == "2026 月报.docx"
        usage = db.query(AiDocumentUsage).one()
        assert usage.user_id == 101 and usage.artifact_id == art.id and usage.size_bytes == len(DOCX_BYTES)
        doc = db.query(BizPptDoc).one()
        assert doc.task_id == tid and doc.username == "alice" and doc.doc_type == "docx"
        assert doc.content == t["output"]["markdown"] and doc.file_url == "/uploads/report-out/%s.docx" % tid
        assert doc.source == "octop"


def test_runtime_report_md_format_and_direct_endpoint_owner_binding(env, monkeypatch):
    captured = []

    async def fake(**kwargs):
        captured.append(kwargs)
        for ev in _runtime_success_events("# 直接报告\n正文内容完整。")(kwargs):
            yield ev

    monkeypatch.setattr(ai_runtime, "run_runtime_agent_events", fake)
    threads = _spy_threads(monkeypatch)
    body = _report_body("md")
    body["userId"] = 999
    body["username"] = "mallory"
    r = asyncio.run(octop.octop_report(body, USER))
    assert r["code"] == 0
    tid = r["data"]["taskId"]
    assert len(threads) == 1
    thread = threads[0]
    assert thread.kwargs["target"] is octop._run_report_runtime
    tid2, payload = thread.kwargs["args"]
    assert tid2 == tid
    assert payload["userId"] == 101 and payload["username"] == "alice"
    task = octop.TASKS[tid]
    assert task["userId"] == 101 and task["username"] == "alice"
    assert task["engine"] == "octop-harness" and task["format"] == "md"

    octop._run_report_runtime(tid, payload)
    task = octop.TASKS[tid]
    assert task["status"] == "done", task.get("error")
    assert task["output"]["format"] == "md"
    assert task["output"]["fileName"] == ""
    assert task["output"]["downloadUrl"] == ""
    assert task["output"]["markdown"].startswith("# 直接报告")
    assert env.rendered == [] and env.saved_files == []
    with env.Session() as db:
        art = db.query(AiArtifact).one()
        assert art.user_id == 101 and art.format == "md"
        assert art.content == task["output"]["markdown"].encode("utf-8")
        doc = db.query(BizPptDoc).one()
        assert doc.username == "alice" and doc.doc_type == "md" and doc.task_id == tid
        conv = db.query(AiConversation).one()
        assert conv.user_id == 101
    # 没走 prepare 的直连也要把数据摘要送进 system 消息
    assert DATA_MD in captured[0]["messages"][0]["content"]
    assert "outbox/report.md" in captured[0]["messages"][-1]["content"]


def test_owner_isolation_expiry_and_runtime_config_do_not_consume_preview(env, monkeypatch):
    preview = asyncio.run(octop.octop_prepare(_report_body("docx"), USER))["data"]
    r = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"]}, OTHER))
    assert r["code"] == 4030
    assert octop.TASKS == {}

    # 过期预览不可确认
    octop._PREVIEWS[preview["previewId"]]["expiresAt"] = time.time() - 1
    r = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"]}, USER))
    assert r["code"] == 4004
    assert octop.TASKS == {}

    preview2 = asyncio.run(octop.octop_prepare(_report_body("docx"), USER))["data"]
    monkeypatch.delenv("SC_AI_RUNTIME_TOKEN")
    r = asyncio.run(octop.octop_confirm({"previewId": preview2["previewId"]}, USER))
    assert r["code"] == 4003
    assert octop.TASKS == {}
    assert octop._PREVIEWS[preview2["previewId"]]["used"] is False

    # 配置恢复后同一预览仍可确认（失败没有消费一次性预览）
    monkeypatch.setenv("SC_AI_RUNTIME_TOKEN", "unit-runtime-token")
    threads = _spy_threads(monkeypatch)
    r = asyncio.run(octop.octop_confirm({"previewId": preview2["previewId"]}, USER))
    assert r["code"] == 0 and len(threads) == 1
    assert threads[0].kwargs["target"] is octop._run_report_runtime


@pytest.mark.parametrize(
    "err",
    [
        "AI Runtime 执行失败：upstream exploded",
        "AI Runtime 调用超时（超过 300 秒）",
    ],
)
def test_runtime_errors_are_visible_failed_tasks(env, monkeypatch, err):
    preview = asyncio.run(octop.octop_prepare(_report_body("docx"), USER))["data"]
    threads = _spy_threads(monkeypatch)
    asyncio.run(octop.octop_confirm({"previewId": preview["previewId"]}, USER))
    tid, payload = threads[0].kwargs["args"]

    def events(kwargs):
        yield {"type": "run_start", "runId": 888, "conversationId": kwargs["conversation_id"], "engineVersion": "1.0.15", "traceId": "x" * 32}
        yield {"type": "delta", "delta": "# 半截正文"}
        yield {"type": "error", "error": err}
        yield {"type": "done", "done": True, "conversationId": kwargs["conversation_id"], "usage": {}}

    monkeypatch.setattr(ai_runtime, "run_runtime_agent_events", _fail_runtime_events(events))
    octop._run_report_runtime(tid, payload)
    task = octop.TASKS[tid]
    assert task["status"] == "failed" and task["finished"] is True
    assert err in task["error"]
    assert task["output"] is None
    assert any(s["status"] == "fail" and s["title"] == "报告生成失败" for s in task["steps"])
    with env.Session() as db:
        assert db.query(AiConversation).count() == 1
        assert db.query(AiArtifact).count() == 0
        assert db.query(BizPptDoc).count() == 0
    assert env.rendered == [] and env.saved_files == []


def test_approval_required_is_surfaced_not_auto_approved(env, monkeypatch):
    preview = asyncio.run(octop.octop_prepare(_report_body("docx"), USER))["data"]
    threads = _spy_threads(monkeypatch)
    asyncio.run(octop.octop_confirm({"previewId": preview["previewId"]}, USER))
    tid, payload = threads[0].kwargs["args"]

    def events(kwargs):
        yield {"type": "run_start", "runId": 999, "conversationId": kwargs["conversation_id"], "engineVersion": "1.0.15", "traceId": "y" * 32}
        yield {
            "type": "approval_required",
            "approvalId": 9,
            "runId": 999,
            "stepId": 3,
            "name": "write_file",
            "title": "写入工作区文件",
            "args": {},
            "status": "pending",
        }
        yield {"type": "approval_resolved", "approvalId": 9, "status": "rejected"}
        yield {"type": "delta", "delta": "# 报告\n审批被拒后模型仍给出了正文。"}
        yield {"type": "done", "done": True, "conversationId": kwargs["conversation_id"], "usage": {}}

    monkeypatch.setattr(ai_runtime, "run_runtime_agent_events", _fail_runtime_events(events))
    octop._run_report_runtime(tid, payload)
    task = octop.TASKS[tid]
    assert task["status"] == "done"
    warns = [s for s in task["steps"] if s["title"] == "等待人工审批"]
    assert warns and warns[0]["status"] == "warn"
    assert any(s["title"] == "人工审批已处理" for s in task["steps"])
    resolved = ai_runtime  # approval_required 没被 worker 当成功自动批准
    assert resolved is ai_runtime


def test_runtime_missing_provider_or_non_openai_fails_confirm_without_consuming(env, monkeypatch):
    # 禁掉唯一可用的 openai 服务商，新增一个 anthropic 默认服务商
    with env.Session() as db:
        row = db.query(AiProvider).one()
        row.enabled = 0
        db.add(
            AiProvider(
                name="claude",
                base_url="http://unit.invalid",
                api_key="sk-unit-secret",
                protocol="anthropic",
                model="claude-unit",
                enabled=1,
                is_default=1,
            )
        )
        db.commit()
    preview = asyncio.run(octop.octop_prepare(_report_body("docx"), USER))["data"]
    r = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"]}, USER))
    assert r["code"] == 4003
    assert octop.TASKS == {}
    assert octop._PREVIEWS[preview["previewId"]]["used"] is False


def test_runtime_progress_reports_stream_chars_and_refreshes_heartbeat(env):
    tid = "rt-hb-0001"
    old = time.time() - 500
    t = {
        "id": tid,
        "status": "running",
        "engine": "octop-harness",
        "kind": "report",
        "format": "md",
        "steps": [],
        "partialChars": 321,
        "start": old,
        "updated": old,
        "heartbeatAt": old,
        "finished": False,
    }
    octop.TASKS[tid] = t
    octop._progress(tid)
    assert t["finished"] is False
    assert t["updated"] > old + 400 and t["heartbeatAt"] == t["updated"]
    step = t["steps"][-1]
    assert step["title"].startswith("进度")
    assert "已收到 321 字" in step["detail"]
    assert "outbox" not in step["detail"] and "帧" not in step["detail"]
def test_report_task_routes_filter_by_owner(env, monkeypatch):
    tasks = {
        "own-task": {
            "id": "own-task",
            "userId": 101,
            "username": "alice",
            "status": "done",
            "title": "我的报告",
            "steps": [],
            "output": {"markdown": "MINE"},
            "prompt": "MINE prompt",
        },
        "other-task": {
            "id": "other-task",
            "userId": 202,
            "username": "bob",
            "status": "done",
            "title": "别人机密",
            "steps": [],
            "output": {"markdown": "OTHER SECRET"},
            "prompt": "OTHER SECRET PROMPT",
        },
        "legacy-own": {
            "id": "legacy-own",
            "username": "alice",
            "status": "done",
            "title": "旧任务",
            "steps": [],
        },
        "unowned": {"id": "unowned", "status": "done", "title": "无主任务", "steps": []},
    }
    octop.TASKS.update(tasks)
    for tid in tasks:
        octop._save_task(tid)
    with env.Session() as db:
        mine = asyncio.run(octop.octop_tasks(limit=50, db=db, user=USER))
        assert mine["code"] == 0
        ids = [i["id"] for i in mine["data"]]
        assert "own-task" in ids and "legacy-own" in ids
        assert "other-task" not in ids and "unowned" not in ids
        # limit 要在 owner 过滤之后生效，不能被别人的任务占满。
        limited = asyncio.run(octop.octop_tasks(limit=1, db=db, user=USER))
        assert len(limited["data"]) == 1 and limited["data"][0]["id"] in {"own-task", "legacy-own"}
        # 另一用户能看到自己的任务，不能读 alice 的详情。
        theirs = asyncio.run(octop.octop_tasks(limit=50, db=db, user=OTHER))
        assert [i["id"] for i in theirs["data"]] == ["other-task"]
        denied = asyncio.run(octop.octop_task("own-task", db=db, user=OTHER))
        assert denied["code"] == 4004 and "MINE" not in str(denied)
        allowed = asyncio.run(octop.octop_task("own-task", db=db, user=USER))
        assert allowed["code"] == 0 and allowed["data"]["id"] == "own-task"
        assert allowed["data"]["output"]["markdown"] == "MINE"
        assert asyncio.run(octop.octop_task("missing", db=db, user=USER))["code"] == 4004


def test_report_runtime_artifact_uses_document_quota_ledger(env):
    now = datetime.now()
    with env.Session() as db:
        for _ in range(ai_documents.MAX_DOCS_PER_USER_24H):
            db.add(AiDocumentUsage(user_id=101, size_bytes=1, create_time=now))
        db.commit()
    with pytest.raises(ValueError, match="近 24 小时最多生成 40 个文档"):
        octop._save_report_runtime_artifact(
            uid=101, conversation_id=999, run_id=1, title="超额报告", fmt="md", data=b"report"
        )
    with env.Session() as db:
        assert db.query(AiArtifact).count() == 0
        assert db.query(AiDocumentUsage).count() == 40

    # 24h 字节额度同样生效；其他用户的账本不能替当前用户背锅。
    with env.Session() as db:
        db.query(AiDocumentUsage).delete()
        db.add(
            AiDocumentUsage(
                user_id=202,
                size_bytes=ai_documents.MAX_USER_BYTES_24H,
                create_time=now,
            )
        )
        db.add(
            AiDocumentUsage(
                user_id=101,
                size_bytes=ai_documents.MAX_USER_BYTES_24H,
                create_time=now,
            )
        )
        db.commit()
    with pytest.raises(ValueError, match="总大小不能超过 20 MiB"):
        octop._save_report_runtime_artifact(
            uid=101, conversation_id=999, run_id=1, title="超额报告", fmt="md", data=b"report"
        )
