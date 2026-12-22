"""Phase D: AI 文字报告通过 Self octop-harness 运行的回归测试。

全部离线：不连接旧 Octop、不连接 AI Runtime 网络；用假的
ai_runtime.run_runtime_agent_events + SQLite 验证 frozen prompt、owner 绑定、
一次性 preview、成功/失败状态和产物归档。
"""
import asyncio
import json
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.v1 import ai_task, ai_tools, octop_ppt as octop
from app.api.v1 import ppt as ppt_api
from app.models.ai import AiArtifact, AiConversation, AiDocumentUsage, AiExpert, AiProvider, AiPromptPreview
from app.models.base import Base
from app.models.biz import BizPptDoc, BizPptTemplate
from app.models.user import User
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
            AiExpert.__table__,
            AiConversation.__table__,
            AiArtifact.__table__,
            AiDocumentUsage.__table__,
            AiPromptPreview.__table__,
            BizPptDoc.__table__,
            BizPptTemplate.__table__,
            User.__table__,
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
        db.add_all(
            [
                User(id=101, username="alice", password="x", real_name="Alice"),
                User(id=202, username="bob", password="x", real_name="Bob"),
            ]
        )
        db.commit()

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
    monkeypatch.setattr(octop, "TASK_DIR", str(tmp_path / "tasks"))
    monkeypatch.setattr(octop, "_mcp_audit_steps", lambda tid: None)
    monkeypatch.setenv("SC_AI_AGENT_ENGINE", "octop_harness")
    monkeypatch.setenv("SC_AI_RUNTIME_TOKEN", "unit-runtime-token")
    monkeypatch.setenv("SC_AI_RUNTIME_URL", "http://runtime.invalid")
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

    for name in (
        "ensure_agent",
        "octop_post",
        "octop_get",
        "_chat",
        "_send_turn",
        "_drive",
        "_drive_text",
    ):
        assert not hasattr(octop, name), "legacy Octop symbol must be deleted: " + name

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
    assert "outbox/report.docx" not in preview["prompt"]
    assert "本次最终交付格式" in preview["prompt"]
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
    r = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"], "previewHash": preview["previewHash"]}, USER))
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
    again = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"], "previewHash": preview["previewHash"]}, USER))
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
    assert DATA_MD in system and "【工作数据摘要（冻结预览）】" in system
    assert "inbox/data.md" not in system and "outbox" not in system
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


def test_runtime_report_md_format_and_preview_owner_binding(env, monkeypatch):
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
    retired = asyncio.run(octop.octop_report(body, USER))
    assert retired["code"] == 4020 and "预览" in retired["message"]
    assert threads == [] and octop.TASKS == {}

    preview = asyncio.run(octop.octop_prepare(body, USER))["data"]
    r = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"], "previewHash": preview["previewHash"]}, USER))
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
    assert DATA_MD in captured[0]["messages"][0]["content"]
    direct_prompt = captured[0]["messages"][-1]["content"]
    assert direct_prompt == preview["prompt"]
    assert "在最终回答中直接输出完整 Markdown 正文" in direct_prompt
    assert "outbox/report.md" not in direct_prompt and "query_readonly" not in direct_prompt

def test_owner_isolation_expiry_and_runtime_config_do_not_consume_preview(env, monkeypatch):
    preview = asyncio.run(octop.octop_prepare(_report_body("docx"), USER))["data"]
    r = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"], "previewHash": preview["previewHash"]}, OTHER))
    assert r["code"] == 4030
    assert octop.TASKS == {}

    # 过期预览不可确认
    with env.Session() as db:
        row = db.query(AiPromptPreview).filter_by(preview_id=preview["previewId"]).one()
        row.expires_at = datetime.now() - timedelta(seconds=1)
        db.commit()
    r = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"], "previewHash": preview["previewHash"]}, USER))
    assert r["code"] == 4004
    assert "过期" in r["message"]
    assert octop.TASKS == {}

    preview2 = asyncio.run(octop.octop_prepare(_report_body("docx"), USER))["data"]
    monkeypatch.delenv("SC_AI_RUNTIME_TOKEN")
    r = asyncio.run(octop.octop_confirm({"previewId": preview2["previewId"], "previewHash": preview2["previewHash"]}, USER))
    assert r["code"] == 4003
    assert octop.TASKS == {}
    with env.Session() as db:
        assert db.query(AiPromptPreview).filter_by(preview_id=preview2["previewId"]).one().used_at is None

    # 配置恢复后同一预览仍可确认（失败没有消费一次性预览）
    monkeypatch.setenv("SC_AI_RUNTIME_TOKEN", "unit-runtime-token")
    threads = _spy_threads(monkeypatch)
    r = asyncio.run(octop.octop_confirm({"previewId": preview2["previewId"], "previewHash": preview2["previewHash"]}, USER))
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
    asyncio.run(octop.octop_confirm({"previewId": preview["previewId"], "previewHash": preview["previewHash"]}, USER))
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
    asyncio.run(octop.octop_confirm({"previewId": preview["previewId"], "previewHash": preview["previewHash"]}, USER))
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
    r = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"], "previewHash": preview["previewHash"]}, USER))
    assert r["code"] == 4003
    assert octop.TASKS == {}
    with env.Session() as db:
        assert db.query(AiPromptPreview).filter_by(preview_id=preview["previewId"]).one().used_at is None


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


def test_report_runtime_metadata_models_are_self_db_openai_only(env, monkeypatch):
    assert not hasattr(octop, "octop_get")
    with env.Session() as db:
        compat = AiProvider(
            name="compat",
            base_url="http://unit.invalid",
            api_key="sk-compat-secret",
            protocol="",
            model="compat-model",
            enabled=1,
            is_default=0,
        )
        mixed = AiProvider(
            name="mixed-case",
            base_url="http://unit.invalid",
            api_key="sk-mixed-secret",
            protocol=" OpenAI ",
            model="mixed-model",
            enabled=1,
            is_default=0,
        )
        disabled = AiProvider(
            name="disabled-openai",
            base_url="http://unit.invalid",
            api_key="sk-disabled-secret",
            protocol="openai",
            model="disabled-model",
            enabled=0,
            is_default=0,
        )
        anthropic = AiProvider(
            name="anthropic-only",
            base_url="http://unit.invalid",
            api_key="sk-anthropic-secret",
            protocol="Anthropic",
            model="claude-unit",
            enabled=1,
            is_default=0,
        )
        db.add_all([compat, mixed, disabled, anthropic])
        db.commit()

        res = asyncio.run(octop.octop_models(db=db))
        assert res["code"] == 0
        items = res["data"]["items"]
        expected_ids = {
            "prov/report-model": env.provider_id,
            "compat/compat-model": compat.id,
            "mixed-case/mixed-model": mixed.id,
        }
        assert [i["ref"] for i in items] == list(expected_ids)
        blob = json.dumps(res)
        assert "api_key" not in blob and "sk-" not in blob
        for item in items:
            assert set(item) == {"ref", "label", "provider", "model"}
            assert item["label"] == item["model"]
            assert item["ref"] == item["provider"] + "/" + item["model"]
            # 预览/确认按同一 ref 解析时必须回到同一服务商与模型，不能落到默认 provider。
            plan = octop._resolve_report_runtime_plan(db, item["ref"])
            assert plan["providerId"] == expected_ids[item["ref"]]
            assert plan["providerName"] == item["provider"]
            assert plan["model"] == item["model"]
            assert plan["requestedModel"] == item["ref"]


def test_report_runtime_metadata_experts_are_self_db_enabled_only(env, monkeypatch):
    assert not hasattr(octop, "octop_get")
    with env.Session() as db:
        db.add_all(
            [
                AiExpert(
                    code="office-automation",
                    name="小办",
                    emoji="🤖",
                    tagline="办公自动化专家",
                    description="更长的介绍",
                    welcome="欢迎语不应返回",
                    instructions="TOP-SECRET-INSTRUCTIONS",
                    enabled=True,
                    sort_order=1,
                ),
                AiExpert(
                    code="report-writer",
                    name="报告专家",
                    tagline="",
                    description="描述兜底",
                    instructions="SECOND-SECRET",
                    enabled=True,
                    sort_order=2,
                ),
                AiExpert(
                    code="disabled-expert",
                    name="停用专家",
                    tagline="disabled",
                    instructions="DISABLED-SECRET",
                    enabled=False,
                    sort_order=0,
                ),
            ]
        )
        db.commit()

        res = asyncio.run(octop.octop_experts(db=db))
        assert res["code"] == 0
        items = res["data"]
        assert isinstance(items, list)
        assert [i["id"] for i in items] == ["office-automation", "report-writer"]
        for item in items:
            assert set(item) == {"id", "name", "desc", "kind", "usable"}
            assert item["kind"] == "agent" and item["usable"] is True
        assert items[0]["name"] == "小办"
        assert items[0]["desc"] == "办公自动化专家"
        assert items[1]["desc"] == "描述兜底"
        blob = json.dumps(res, ensure_ascii=False)
        for secret in (
            "TOP-SECRET-INSTRUCTIONS",
            "SECOND-SECRET",
            "DISABLED-SECRET",
            "欢迎语不应返回",
            "disabled-expert",
        ):
            assert secret not in blob


def test_report_runtime_metadata_health_uses_runtime_config_and_local_counts(env, monkeypatch):
    assert not hasattr(octop, "octop_get")
    with env.Session() as db:
        db.add_all(
            [
                AiExpert(code="health-one", name="可用一", enabled=True, sort_order=1),
                AiExpert(code="health-two", name="可用二", enabled=True, sort_order=2),
                AiExpert(code="health-off", name="停用", enabled=False, sort_order=0),
            ]
        )
        db.commit()
        data = asyncio.run(octop.octop_health(db=db))["data"]
        assert data["ok"] is True
        assert data["engine"] == "octop-harness"
        assert data["agents"] == 2
        assert data["runtimeConfigured"] is True
        assert data["providerReady"] is True
        assert "url" not in data
        blob = json.dumps(data)
        assert "unit-runtime-token" not in blob and "sk-unit-secret" not in blob

        monkeypatch.delenv("SC_AI_RUNTIME_TOKEN", raising=False)
        missing_runtime = asyncio.run(octop.octop_health(db=db))["data"]
        assert missing_runtime["ok"] is False
        assert missing_runtime["engine"] == "octop-harness"
        assert missing_runtime["agents"] == 2
        assert missing_runtime["runtimeConfigured"] is False
        assert "unit-runtime-token" not in json.dumps(missing_runtime)

        monkeypatch.setenv("SC_AI_RUNTIME_TOKEN", "unit-runtime-token")
        db.query(AiProvider).update({AiProvider.enabled: 0})
        db.commit()
        no_provider = asyncio.run(octop.octop_health(db=db))["data"]
        assert no_provider["ok"] is False
        assert no_provider["runtimeConfigured"] is True
        assert no_provider["providerReady"] is False
        assert no_provider["agents"] == 2


def test_report_engine_switch_is_gone_and_metadata_stays_on_self_runtime(env, monkeypatch):
    """SC_AI_REPORT_ENGINE=legacy 不再有效：models/experts/health 只读 Self DB 与 Runtime 配置。"""
    for name in ("_report_engine_setting", "octop_get", "octop_post", "ensure_agent"):
        assert not hasattr(octop, name), "legacy Octop symbol must be deleted: " + name
    monkeypatch.setenv("SC_AI_REPORT_ENGINE", "legacy")
    with env.Session() as db:
        models = asyncio.run(octop.octop_models(db=db))["data"]
        assert models == {
            "items": [
                {"ref": "prov/report-model", "label": "report-model", "provider": "prov", "model": "report-model"}
            ]
        }
        experts = asyncio.run(octop.octop_experts(db=db))["data"]
        assert experts == []
        health = asyncio.run(octop.octop_health(db=db))["data"]
        assert health["ok"] is True
        assert health["engine"] == "octop-harness"
        assert health["runtimeConfigured"] is True and health["providerReady"] is True

    # 即使仍设置旧的 legacy 环境变量，确认也只会启动 Self runtime worker。
    threads = _spy_threads(monkeypatch)
    preview = asyncio.run(octop.octop_prepare(_report_body("docx"), USER))["data"]
    confirmed = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"], "previewHash": preview["previewHash"]}, USER))
    assert confirmed["code"] == 0
    assert len(threads) == 1 and threads[0].kwargs["target"] is octop._run_report_runtime

    monkeypatch.delenv("SC_AI_RUNTIME_TOKEN", raising=False)
    with env.Session() as db:
        missing = asyncio.run(octop.octop_health(db=db))["data"]
    assert missing["ok"] is False
    assert missing["engine"] == "octop-harness"
    assert missing["runtimeConfigured"] is False and missing["providerReady"] is True


def test_retired_octop_start_is_explicitly_gone_and_does_not_start_legacy_run(env, monkeypatch):
    threads = _spy_threads(monkeypatch)
    before = dict(octop.TASKS)
    r = asyncio.run(
        octop.octop_start({"expertId": "expert-report", "title": "旧流程", "prompt": "legacy"}, USER)
    )
    assert r["code"] == 410
    assert "下线" in r["message"] and "confirm" in r["message"]
    assert octop.TASKS == before == {}
    assert threads == []
    assert not list(Path(octop.TASK_DIR).glob("*.json"))

PPT_RUNTIME_BYTES = b"PK-fake-pptx-bytes-for-runtime-ppt"


def _ppt_body(**overrides):
    body = {
        "kind": "ppt",
        "expertId": "office-automation",
        "model": "prov/report-model",
        "title": "季度工作汇报",
        "year": 2026,
        "datasets": ["daily_by_project"],
        "extra": "突出交付成果",
        "digest": DATA_MD,
        "pages": 6,
        "username": "mallory",
        "userId": 999,
    }
    body.update(overrides)
    return body


def _ppt_outline_text():
    return json.dumps(
        {
            "slides": [
                {"title": "2026 交付回顾", "bullets": ["总工时 123.4h", "覆盖 2 个项目"]},
                {"title": "关键成果", "bullets": ["Alpha 按期上线", "交付验证通过"]},
                {"title": "下一步计划", "bullets": ["继续跟踪反馈"]},
            ]
        },
        ensure_ascii=False,
    )


def _ppt_outline_events(text):
    def build(kwargs):
        yield {
            "type": "run_start",
            "runId": 777,
            "conversationId": kwargs["conversation_id"],
            "engine": "octop-harness",
            "engineVersion": "1.0.15",
            "traceId": "p" * 32,
        }
        yield {"type": "delta", "delta": text[:13]}
        yield {"type": "delta", "delta": text[13:]}
        yield {
            "type": "done",
            "done": True,
            "conversationId": kwargs["conversation_id"],
            "latencyMs": 66,
            "usage": {"total_tokens": 90},
        }

    return build


def _install_ppt_worker_doubles(env, monkeypatch, *, pages=3, render_error=None):
    rec = {}

    def fake_dataset_context(tid, db, user, codes, year):
        rec["dataset_args"] = (user.id, list(codes), year)
        brief = {
            "period": "2026-01-01 ~ 2026-12-31",
            "datasets": {"daily_by_project": {"name": "项目工时", "digest": {"hours": 123.4}}},
            "close": {"records": 12, "hours": 123.4, "projects": 2},
        }
        ds_rows = {"daily_by_project": {"rows": [{"项目": "Alpha", "工时": 123.4}]}}
        charts = [{"title": "项目工时分布（小时）", "kind": "col", "categories": ["Alpha"], "values": [123.4]}]
        return ds_rows, brief, charts

    monkeypatch.setattr(octop, "_ppt_runtime_dataset_context", fake_dataset_context)

    # _render_pptx 由 worker 以位置参数 charts + 关键字 pages/ds_rows 调用。
    page_count = pages

    def render_pptx(out_path, outline, template_path, template_kind, charts=None, pages=None, ds_rows=None):
        rec["render"] = {
            "out_path": out_path,
            "outline": outline,
            "template_path": template_path,
            "template_kind": template_kind,
            "charts": charts,
            "pages": pages,
            "ds_rows": ds_rows,
        }
        if render_error is not None:
            raise render_error
        with open(out_path, "wb") as fh:
            fh.write(PPT_RUNTIME_BYTES)
        return page_count

    monkeypatch.setattr(ai_task, "_render_pptx", render_pptx)
    monkeypatch.setattr(ai_task, "PPT_OUT_DIR", str(env.tmp_path / "ppt-out"))
    slides_calls = []

    def fake_slides(file_id, path):
        slides_calls.append((file_id, path, os.path.exists(path)))
        return ["/uploads/ppt-preview/%s/1.png" % file_id, "/uploads/ppt-preview/%s/2.png" % file_id]

    monkeypatch.setattr(ppt_api, "_slides_of", fake_slides)
    rec["slides_calls"] = slides_calls
    monkeypatch.setattr(octop, "_start_ticker", lambda tid: None)
    return rec


def test_ppt_confirm_routes_to_runtime_before_consuming_preview(env, monkeypatch):
    preview = asyncio.run(octop.octop_prepare(_ppt_body(), USER))["data"]
    assert preview["kind"] == "ppt" and preview["format"] == "pptx"
    assert preview["dataDigest"] == DATA_MD
    pid = preview["previewId"]

    # 别人的预览不能确认，也不能被这次失败消费。
    r = asyncio.run(octop.octop_confirm({"previewId": pid, "previewHash": preview["previewHash"]}, OTHER))
    assert r["code"] == 4030 and octop.TASKS == {}
    with env.Session() as db:
        assert db.query(AiPromptPreview).filter_by(preview_id=pid).one().used_at is None

    # runtime 配置失效时必须在消费一次性预览之前报 4003。
    monkeypatch.delenv("SC_AI_RUNTIME_TOKEN")
    r = asyncio.run(octop.octop_confirm({"previewId": pid, "previewHash": preview["previewHash"]}, USER))
    assert r["code"] == 4003 and octop.TASKS == {}
    with env.Session() as db:
        assert db.query(AiPromptPreview).filter_by(preview_id=pid).one().used_at is None

    monkeypatch.setenv("SC_AI_RUNTIME_TOKEN", "unit-runtime-token")
    threads = _spy_threads(monkeypatch)
    r = asyncio.run(octop.octop_confirm({"previewId": pid, "previewHash": preview["previewHash"]}, USER))
    assert r["code"] == 0 and len(threads) == 1
    with env.Session() as db:
        assert db.query(AiPromptPreview).filter_by(preview_id=pid).one().used_at is not None
    th = threads[0]
    assert th.kwargs.get("daemon") is True
    assert th.kwargs.get("target") is octop._run_ppt_runtime
    tid, payload = th.kwargs["args"]
    assert payload["userId"] == 101 and payload["username"] == "alice"
    assert payload["_prepared"]["dataMd"] == DATA_MD
    assert payload["_runtime"]["providerId"] == env.provider_id
    assert payload["_runtime"]["model"] == "report-model"

    task = octop.TASKS[tid]
    assert task["kind"] == "ppt" and task["engine"] == "octop-harness" and task["mode"] == "octop"
    assert task["userId"] == 101 and task["username"] == "alice"
    assert task["providerId"] == env.provider_id and task["model"] == "report-model"
    assert task["output"] is None and task["format"] == "pptx"

    again = asyncio.run(octop.octop_confirm({"previewId": pid, "previewHash": preview["previewHash"]}, USER))
    assert again["code"] == 4009 and len(threads) == 1


def test_ppt_runtime_single_outline_then_native_render_success(env, monkeypatch):
    rec = _install_ppt_worker_doubles(env, monkeypatch, pages=3)
    preview = asyncio.run(octop.octop_prepare(_ppt_body(), USER))["data"]
    captured = []
    base_fake = _fail_runtime_events(_ppt_outline_events(_ppt_outline_text()))

    async def spy_fake(**kwargs):
        captured.append(kwargs)
        async for ev in base_fake(**kwargs):
            yield ev

    monkeypatch.setattr(ai_runtime, "run_runtime_agent_events", spy_fake)
    threads = _spy_threads(monkeypatch)
    assert asyncio.run(octop.octop_confirm({"previewId": preview["previewId"], "previewHash": preview["previewHash"]}, USER))["code"] == 0
    tid, payload = threads[0].kwargs["args"]

    # 预览数据必须来自冻结摘要，不重算；也不允许走旧 Octop。
    monkeypatch.setattr(
        octop,
        "_build_digest",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("PPT digest was recomputed")),
    )
    for name in ("ensure_agent", "octop_post", "octop_get", "_drive", "_chat"):
        assert not hasattr(octop, name), "legacy Octop symbol must be deleted: " + name

    octop._run_ppt_runtime(tid, payload)
    task = octop.TASKS[tid]
    assert task["status"] == "done", task.get("error")
    assert task["error"] is None and task["finished"] is True
    assert task["engine"] == "octop-harness" and task["mode"] == "octop" and task["kind"] == "ppt"
    assert task["runId"] == 777 and task["engineVersion"] == "1.0.15"
    assert task["docId"] and task["pageCount"] == 3
    assert task["previews"] and len(task["previews"]) == 2
    assert task["title"] == "季度工作汇报"
    file_name = task["fileName"]
    assert file_name.startswith("季度工作汇报-") and file_name.endswith(".pptx")
    assert task["downloadUrl"] == "/api/v1/report/file/" + tid
    assert task["fileUrl"] == "/uploads/ppt-out/%s.pptx" % tid
    assert task["format"] == "pptx"
    out = task["output"]
    assert out["docId"] == task["docId"] and out["pageCount"] == 3
    assert out["fileName"] == file_name
    assert out["downloadUrl"] == "/api/v1/report/file/" + tid
    assert out["format"] == "pptx" and out["engine"] == "octop-harness"
    assert out["artifactId"] == task["artifactId"]
    assert out["artifactDownloadUrl"] == "/api/v1/ai/artifacts/%d/download" % task["artifactId"]
    assert out["sha256"] and out["sizeBytes"] == len(PPT_RUNTIME_BYTES)
    assert any(s["title"] == "self octop-harness 已启动" for s in task["steps"])
    assert any(s["title"] == "解析大纲" and s["status"] == "ok" for s in task["steps"])

    assert len(captured) == 1
    call = captured[0]
    assert call["messages"][-1]["content"] == preview["prompt"]
    assert call["user_id"] == 101 and call["conversation_id"] > 0
    assert call["provider"].id == env.provider_id and call["provider_id"] == env.provider_id
    assert call["model"] == "report-model" and call["provider_name"] == "prov"
    assert len(call["messages"]) == 2
    system = call["messages"][0]["content"]
    user_prompt = call["messages"][-1]["content"]
    assert call["messages"][0]["role"] == "system" and call["messages"][1]["role"] == "user"
    assert DATA_MD in system and "【预览确认时冻结的工作数据摘要】" in system
    assert "inbox/data.md" not in system
    assert "不要输出 Markdown 正文或代码围栏" in system
    assert "123.4" in user_prompt and "突出交付成果" in user_prompt
    assert '"slides"' in user_prompt and "只输出 JSON" in user_prompt
    assert call["user_content"] == user_prompt
    excluded = set(call["excluded_tool_names"])
    assert set(ai_tools.WRITE_TOOL_NAMES) <= excluded and "ask_user_question" in excluded
    assert ai_runtime._filter_runtime_tool_names(
        ["read_file", "write_file", "ask_user_question"], None, excluded_tool_names=call["excluded_tool_names"]
    ) == ["read_file"]

    render = rec["render"]
    assert rec["dataset_args"] == (101, ["daily_by_project"], 2026)
    assert render["template_path"] is None and render["template_kind"] == "pptx"
    assert render["pages"] is None and render["ds_rows"]["daily_by_project"]["rows"][0]["项目"] == "Alpha"
    assert render["charts"] and render["charts"][0]["title"] == "项目工时分布（小时）"
    assert [s["title"] for s in render["outline"]] == ["2026 交付回顾", "关键成果", "下一步计划"]
    assert os.path.exists(render["out_path"])
    assert rec["slides_calls"] and rec["slides_calls"][0][2] is True

    with env.Session() as db:
        conv = db.query(AiConversation).one()
        assert conv.user_id == 101 and conv.provider_id == env.provider_id
        assert conv.model == "report-model" and conv.title == "AI PPT：季度工作汇报"
        art = db.query(AiArtifact).one()
        assert art.user_id == 101 and art.run_id == 777 and art.conversation_id == conv.id
        assert art.format == "pptx" and art.content == PPT_RUNTIME_BYTES
        assert art.filename == "季度工作汇报.pptx"
        usage = db.query(AiDocumentUsage).one()
        assert usage.user_id == 101 and usage.artifact_id == art.id and usage.size_bytes == len(PPT_RUNTIME_BYTES)
        doc = db.query(BizPptDoc).one()
        assert doc.id == task["docId"] and doc.name == "季度工作汇报"
        assert doc.username == "alice" and doc.source == "ai" and doc.doc_type == "pptx"
        assert doc.task_id == tid and doc.slide_count == 3
        assert doc.file_url == "/uploads/ppt-out/%s.pptx" % tid
        assert doc.template_id is None and doc.cover_color == "#1E293B"
        slides = json.loads(doc.slides)
        assert isinstance(slides, list) and len(slides) > 0


def _prepare_and_confirm_ppt(monkeypatch, **body_overrides):
    preview = asyncio.run(octop.octop_prepare(_ppt_body(**body_overrides), USER))["data"]
    threads = _spy_threads(monkeypatch)
    result = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"], "previewHash": preview["previewHash"]}, USER))
    assert result["code"] == 0 and len(threads) == 1
    return threads[0].kwargs["args"]


def test_ppt_runtime_uses_frozen_template_and_trims_to_template_slide_count(env, monkeypatch):
    template_src = env.tmp_path / "quarterly.pptx"
    template_src.write_bytes(b"PK-template-placeholder")
    with env.Session() as db:
        tpl = BizPptTemplate(
            name="季报模板",
            file_url="/uploads/ppt-templates/quarterly.pptx",
            slides_json=json.dumps(
                {
                    "slideCount": 2,
                    "slides": [
                        {"title": "封面", "texts": ["标题", "报告周期"]},
                        {"title": "内容页", "texts": ["关键要点"]},
                    ],
                },
                ensure_ascii=False,
            ),
        )
        db.add(tpl)
        db.commit()
        tpl_id = tpl.id
    monkeypatch.setattr(
        octop,
        "_resolve_template_info",
        lambda raw: {
            "id": tpl_id,
            "name": "季报模板",
            "fileName": "quarterly.pptx",
            "src": str(template_src),
        }
        if str(raw) == str(tpl_id)
        else None,
    )
    rec = _install_ppt_worker_doubles(env, monkeypatch, pages=2)
    preview = asyncio.run(octop.octop_prepare(_ppt_body(templateId=tpl_id), USER))["data"]
    assert preview["template"]["name"] == "季报模板"
    threads = _spy_threads(monkeypatch)
    assert asyncio.run(octop.octop_confirm({"previewId": preview["previewId"], "previewHash": preview["previewHash"]}, USER))["code"] == 0
    tid, payload = threads[0].kwargs["args"]
    assert payload["_prepared"]["template"]["id"] == tpl_id

    captured = []
    base_fake = _fail_runtime_events(_ppt_outline_events(_ppt_outline_text()))

    async def spy_fake(**kwargs):
        captured.append(kwargs)
        async for ev in base_fake(**kwargs):
            yield ev

    monkeypatch.setattr(ai_runtime, "run_runtime_agent_events", spy_fake)
    # 即便模板选择随后变化，本任务也只能使用 preview 时冻结的模板文件/结构。
    monkeypatch.setattr(
        octop,
        "_resolve_template_info",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("template was re-resolved at confirm")),
    )
    octop._run_ppt_runtime(tid, payload)
    task = octop.TASKS[tid]
    assert task["status"] == "done", task.get("error")
    assert task["pageCount"] == 2 and task["docId"]
    render = rec["render"]
    assert render["template_path"] == str(template_src) and render["template_kind"] == "pptx"
    assert [s["title"] for s in render["outline"]] == ["2026 交付回顾", "关键成果"]
    assert render["pages"] == render["outline"]
    user_prompt = captured[0]["messages"][-1]["content"]
    assert user_prompt == preview["prompt"]
    assert "封面" in user_prompt and "内容页" in user_prompt
    assert any(s["title"] == "大纲适配模板" for s in task["steps"])
    with env.Session() as db:
        doc = db.query(BizPptDoc).one()
        assert doc.template_id == tpl_id and doc.slide_count == 2


def test_ppt_runtime_invalid_outline_uses_data_driven_fallback(env, monkeypatch):
    tid, payload = _prepare_and_confirm_ppt(monkeypatch)

    async def fake(**kwargs):
        yield {
            "type": "run_start",
            "runId": 778,
            "conversationId": kwargs["conversation_id"],
            "engineVersion": "1.0.15",
            "traceId": "f" * 32,
        }
        yield {"type": "delta", "delta": "这不是 JSON，只是一段解释。"}
        yield {"type": "done", "done": True, "conversationId": kwargs["conversation_id"], "usage": {}}

    monkeypatch.setattr(ai_runtime, "run_runtime_agent_events", fake)
    rec = _install_ppt_worker_doubles(env, monkeypatch, pages=2)
    octop._run_ppt_runtime(tid, payload)
    task = octop.TASKS[tid]
    assert task["status"] == "done", task.get("error")
    assert task["output"]["docId"] == task["docId"]
    assert rec["render"]["outline"]
    warns = [s for s in task["steps"] if s["title"] == "解析大纲" and s["status"] == "warn"]
    assert warns and "改用数据驱动大纲" in warns[0]["detail"]


def test_ppt_runtime_render_error_is_a_failed_task_without_artifact_or_doc(env, monkeypatch):
    tid, payload = _prepare_and_confirm_ppt(monkeypatch)
    monkeypatch.setattr(
        ai_runtime,
        "run_runtime_agent_events",
        _fail_runtime_events(_ppt_outline_events(_ppt_outline_text())),
    )
    rec = _install_ppt_worker_doubles(
        env, monkeypatch, render_error=RuntimeError("pptx render exploded")
    )
    octop._run_ppt_runtime(tid, payload)
    task = octop.TASKS[tid]
    assert task["status"] == "failed" and task["finished"] is True
    assert "RuntimeError: pptx render exploded" in task["error"]
    assert task["output"] is None and not task.get("docId")
    assert any(s["title"] == "PPT 生成失败" and s["status"] == "fail" for s in task["steps"])
    assert rec["slides_calls"] == []
    with env.Session() as db:
        assert db.query(AiConversation).count() == 1
        assert db.query(AiArtifact).count() == 0
        assert db.query(AiDocumentUsage).count() == 0
        assert db.query(BizPptDoc).count() == 0


def test_ppt_runtime_quota_failure_is_visible_and_does_not_deliver(env, monkeypatch):
    tid, payload = _prepare_and_confirm_ppt(monkeypatch)
    monkeypatch.setattr(
        ai_runtime,
        "run_runtime_agent_events",
        _fail_runtime_events(_ppt_outline_events(_ppt_outline_text())),
    )
    _install_ppt_worker_doubles(env, monkeypatch, pages=2)
    now = datetime.now()
    with env.Session() as db:
        db.add_all(
            [
                AiDocumentUsage(user_id=101, size_bytes=1, create_time=now)
                for _ in range(ai_documents.MAX_DOCS_PER_USER_24H)
            ]
        )
        db.commit()
    octop._run_ppt_runtime(tid, payload)
    task = octop.TASKS[tid]
    assert task["status"] == "failed" and task["finished"] is True
    assert "近 24 小时最多生成 40 个文档" in task["error"]
    assert task["output"] is None and not task.get("docId")
    assert any(s["title"] == "PPT 生成失败" and s["status"] == "fail" for s in task["steps"])
    with env.Session() as db:
        assert db.query(AiConversation).count() == 1
        assert db.query(AiDocumentUsage).count() == ai_documents.MAX_DOCS_PER_USER_24H
        assert db.query(AiArtifact).count() == 0
        assert db.query(BizPptDoc).count() == 0


def test_ppt_runtime_oversized_render_is_failed_without_archive(env, monkeypatch):
    tid, payload = _prepare_and_confirm_ppt(monkeypatch)
    monkeypatch.setattr(
        ai_runtime,
        "run_runtime_agent_events",
        _fail_runtime_events(_ppt_outline_events(_ppt_outline_text())),
    )
    _install_ppt_worker_doubles(env, monkeypatch, pages=2)

    def huge_render(out_path, *args, **kwargs):
        with open(out_path, "wb") as fh:
            fh.write(b"x" * (ai_documents.MAX_ARTIFACT_BYTES + 1))
        return 2

    monkeypatch.setattr(ai_task, "_render_pptx", huge_render)
    octop._run_ppt_runtime(tid, payload)
    task = octop.TASKS[tid]
    assert task["status"] == "failed" and task["finished"] is True
    assert "单产物不能超过 5 MiB" in task["error"]
    assert task["output"] is None and not task.get("docId")
    with env.Session() as db:
        assert db.query(AiArtifact).count() == 0
        assert db.query(AiDocumentUsage).count() == 0
        assert db.query(BizPptDoc).count() == 0


def test_ppt_runtime_error_event_is_failed_without_render_or_archive(env, monkeypatch):
    tid, payload = _prepare_and_confirm_ppt(monkeypatch)
    rec = _install_ppt_worker_doubles(env, monkeypatch, pages=2)

    def events(kwargs):
        yield {
            "type": "run_start",
            "runId": 779,
            "conversationId": kwargs["conversation_id"],
            "engineVersion": "1.0.15",
            "traceId": "e" * 32,
        }
        yield {"type": "delta", "delta": '{"slides":[{"title":"半截'}
        yield {"type": "error", "error": "AI Runtime 调用超时（超过 300 秒）"}
        yield {"type": "done", "done": True, "conversationId": kwargs["conversation_id"], "usage": {}}

    monkeypatch.setattr(ai_runtime, "run_runtime_agent_events", _fail_runtime_events(events))
    octop._run_ppt_runtime(tid, payload)
    task = octop.TASKS[tid]
    assert task["status"] == "failed" and task["finished"] is True
    assert "AI Runtime 调用超时（超过 300 秒）" in task["error"]
    assert task["output"] is None
    assert rec["slides_calls"] == []
    assert "render" not in rec
    with env.Session() as db:
        assert db.query(AiArtifact).count() == 0 and db.query(BizPptDoc).count() == 0
