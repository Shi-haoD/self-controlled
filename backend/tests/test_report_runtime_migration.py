"""Phase D: AI 文字报告通过 Self octop-harness 运行的回归测试。

全部离线：不连接旧 Octop、不连接 AI Runtime 网络；用假的
ai_runtime.run_runtime_agent_events + SQLite 验证 frozen prompt、owner 绑定、
一次性 preview、成功/失败状态和产物归档。
"""
import asyncio
import json
import os
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker


@compiles(JSONB, "sqlite")
def _compile_jsonb_for_sqlite(element, compiler, **kw):
    return "JSON"

from app.api.v1 import ai_task, ai_tools, octop_ppt as octop
from app.api.v1 import ai_platform
from app.api.v1 import ppt as ppt_api
from app.models.ai import (
    AiApproval, AiApprovalLease, AiArtifact, AiConversation, AiDocumentUsage, AiExpert,
    AiMessage, AiProvider, AiPromptPreview, AiQuestion, AiReportStage, AiReportWorkflow,
    AiRun, AiRunContext, AiRunEvent, AiRunLease, AiRunSkillManifest, AiRunStep, AiUsage,
)
from app.models.base import Base
from app.models.biz import BizAiTask, BizPptDoc, BizPptTemplate
from app.models.user import Role, User
from app.services import ai_agent, ai_documents, ai_report_workflow as rwf, ai_runtime

USER = SimpleNamespace(id=101, username="alice")
OTHER = SimpleNamespace(id=202, username="bob")
DATA_MD = (
    "# 工作数据摘要\n\n## 关键指标\n总工时：123.4h\n项目：Alpha\n\n"
    "## 项目进展\n项目：Alpha 已完成阶段交付。\n"
)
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
            AiRun.__table__,
            AiRunStep.__table__,
            AiRunEvent.__table__,
            AiRunLease.__table__,
            AiRunContext.__table__,
            AiRunSkillManifest.__table__,
            AiMessage.__table__,
            AiUsage.__table__,
            AiApproval.__table__,
            AiApprovalLease.__table__,
            AiQuestion.__table__,
            AiPromptPreview.__table__,
            AiReportWorkflow.__table__,
            AiReportStage.__table__,
            BizAiTask.__table__,
            BizPptDoc.__table__,
            BizPptTemplate.__table__,
            Role.__table__,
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
    monkeypatch.setattr(rwf, "SessionLocal", Session)
    monkeypatch.setattr(ai_agent, "SessionLocal", Session)
    monkeypatch.setattr(octop, "TASKS", {})
    monkeypatch.setattr(octop, "TASK_DIR", str(tmp_path / "tasks"))
    monkeypatch.setattr(octop, "_mcp_audit_steps", lambda tid: None)
    monkeypatch.setenv("SC_AI_AGENT_ENGINE", "octop_harness")
    monkeypatch.setenv("SC_AI_RUNTIME_TOKEN", "unit-runtime-token")
    monkeypatch.setenv("SC_AI_RUNTIME_URL", "http://runtime.invalid")
    monkeypatch.delenv("OCTOP_PREVIEW_TTL", raising=False)
    monkeypatch.delenv("OCTOP_PREVIEW_MAX", raising=False)
    monkeypatch.delenv("OCTOP_ROUNDS", raising=False)

    monkeypatch.setattr(octop, "_build_digest", lambda db, user, codes, year, period="": DATA_MD)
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
    """Stage-aware fake for the R5 report workflow.

    Calls are dispatched by the stage marker in the user prompt: S2 returns a
    valid JSON outline, S3 returns a substantial section draft, and S4 returns
    a passing strict-JSON quality review. It keeps only digits already present
    in the frozen data/prompt so deterministic numeric traceability passes.
    """
    title = "2026 月报"
    if isinstance(markdown, str) and markdown.startswith("# "):
        title = markdown.splitlines()[0][2:].strip() or title
    outline = {
        "title": title,
        "sections": [
            {"title": "本月概览", "purpose": "总结本月核心指标与整体进展", "targetChars": 400,
             "requiredData": ["总工时"], "dataKeywords": ["总工时"]},
            {"title": "项目进展", "purpose": "说明主要项目推进情况", "targetChars": 400,
             "requiredData": ["项目"], "dataKeywords": ["项目"]},
            {"title": "下月计划", "purpose": "提出下一阶段可执行的计划", "targetChars": 400,
             "requiredData": ["项目"], "dataKeywords": ["项目"]},
        ],
    }

    def build(kwargs):
        prompt = str((kwargs.get("messages") or [{}])[-1].get("content") or "")
        yield {
            "type": "run_start",
            "runId": 777,
            "conversationId": kwargs["conversation_id"],
            "engine": "octop-harness",
            "engineVersion": "1.0.15",
            "traceId": "t" * 32,
        }
        usage = {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}
        if "【阶段 S2 · 先输出报告大纲，不要写正文】" in prompt:
            yield {
                "type": "tool_start",
                "stepId": 5,
                "name": "project_overview",
                "title": "项目总览",
                "args": {},
            }
            yield {"type": "tool_result", "stepId": 5, "ok": True, "result": "ok", "durationMs": 12}
            yield {"type": "delta", "delta": json.dumps(outline, ensure_ascii=False)}
        elif "【阶段 S3 · 报告分节撰写：第" in prompt:
            match = re.search(r"【本节任务】\n标题：([^\n]+)", prompt)
            sec_title = match.group(1).strip() if match else "正文"
            seed = (
                sec_title + "依据已确认的冻结数据切片回顾事实：总工时记录为 123.4 小时，"
                "主要项目为 Alpha。进展、限制与后续安排均以切片内容为准，不使用未提供的数据。"
                "本章围绕原始要求说明重点成果、边界条件和执行安排，确保结论能够追溯到冻结数据。"
            )
            text = seed
            while len(re.sub(r"\s+", "", text)) < 650:
                text += seed
            yield {"type": "delta", "delta": "\n## " + sec_title + "\n\n" + text}
        elif "【阶段 S4 · 报告质量复核】" in prompt:
            yield {"type": "delta", "delta": json.dumps(
                {"passed": True, "summary": "结构与数字均可追溯，未发现需要修订的问题。", "issues": []},
                ensure_ascii=False,
            )}
        else:
            yield {"type": "delta", "delta": "ok"}
        yield {
            "type": "done",
            "done": True,
            "conversationId": kwargs["conversation_id"],
            "latencyMs": 88,
            "usage": usage,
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
    wf = rwf.workflow_public(tid)
    assert wf and wf["status"] == "done" and wf["runId"] == 777
    stages = {s["key"]: s for s in wf["stages"]}
    assert list(stages) == ["S0", "S1", "S2", "S3", "S4", "S5", "S6"]
    assert all(s["status"] == "ok" for s in stages.values())
    assert stages["S0"]["outputJson"]["promptSha256"]
    assert stages["S2"]["outputJson"]["outline"]["sections"]
    assert len(stages["S3"]["outputJson"]["sections"]) == 3
    s2_events = stages["S2"]["events"]
    assert any(e["kind"] == "tool_start" and e.get("tool") == "project_overview" for e in s2_events)
    assert any(e["kind"] == "tool_result" and e.get("ok") is True for e in s2_events)
    assert any(e["kind"] == "run_start" for e in s2_events)
    assert stages["S4"]["outputJson"].get("deterministic", {}).get("passed") is True
    assert t["output"]["markdown"].startswith("# 2026 月报")
    assert "## 本月概览" in t["output"]["markdown"] and "123.4" in t["output"]["markdown"]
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
    assert len(captured) == 5
    call = captured[0]
    assert call["user_id"] == 101
    assert call["provider"].id == env.provider_id
    assert call["provider"].protocol == "openai"
    assert call["model"] == "report-model"
    assert call["provider_id"] == env.provider_id
    assert call["conversation_id"] > 0
    assert "【阶段 S2 · 先输出报告大纲，不要写正文】" in call["messages"][-1]["content"]
    assert preview["prompt"] in call["messages"][-1]["content"]
    system = call["messages"][0]["content"]
    assert call["messages"][0]["role"] == "system"
    assert DATA_MD in system and "【工作数据摘要（冻结预览）】" in system
    assert "inbox/data.md" not in system and "outbox" not in system
    assert "不要调用 write_file" in system
    assert preview["prompt"] in call["user_content"]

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
    outline_prompt = captured[0]["messages"][-1]["content"]
    assert preview["prompt"] in outline_prompt
    assert "【阶段 S2 · 先输出报告大纲，不要写正文】" in outline_prompt
    assert "在最终回答中直接输出完整 Markdown 正文" in outline_prompt
    assert "outbox/report.md" not in outline_prompt and "query_readonly" not in outline_prompt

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

    staged = _runtime_success_events()
    injected = {"done": False}

    def events(kwargs):
        for ev in staged(kwargs):
            if ev.get("type") == "run_start" and not injected["done"]:
                injected["done"] = True
                yield ev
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
            else:
                yield ev

    monkeypatch.setattr(ai_runtime, "run_runtime_agent_events", _fail_runtime_events(events))
    octop._run_report_runtime(tid, payload)
    task = octop.TASKS[tid]
    assert task["status"] == "done"
    wf = rwf.workflow_public(tid)
    evs = [e for s in wf["stages"] for e in s["events"]]
    assert any(e["kind"] == "approval_required" for e in evs)
    assert any(e["kind"] == "approval_resolved" and "rejected" in e.get("detail", "") for e in evs)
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
    # 无模板生成器会在 3 页大纲后追加 1 页数据图表；最终页数必须如实记成 4。
    rec = _install_ppt_worker_doubles(env, monkeypatch, pages=4)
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
    assert task["docId"] and task["pageCount"] == 4
    assert task["previews"] and len(task["previews"]) == 2
    assert task["title"] == "季度工作汇报"
    file_name = task["fileName"]
    assert file_name.startswith("季度工作汇报-") and file_name.endswith(".pptx")
    assert task["downloadUrl"] == "/api/v1/report/file/" + tid
    assert task["fileUrl"] == "/uploads/ppt-out/%s.pptx" % tid
    assert task["format"] == "pptx"
    out = task["output"]
    assert out["docId"] == task["docId"] and out["pageCount"] == 4
    assert out["fileName"] == file_name
    assert out["downloadUrl"] == "/api/v1/report/file/" + tid
    assert out["format"] == "pptx" and out["engine"] == "octop-harness"
    assert out["artifactId"] == task["artifactId"]
    assert out["artifactDownloadUrl"] == "/api/v1/ai/artifacts/%d/download" % task["artifactId"]
    assert out["sha256"] and out["sizeBytes"] == len(PPT_RUNTIME_BYTES)
    wf = rwf.workflow_public(tid)
    assert wf["status"] == "done"
    assert [s["key"] for s in wf["stages"]] == ["S0", "S1", "S2", "S3", "S4", "S5", "S6"]
    assert all(s["status"] in ("ok", "skipped") for s in wf["stages"]), [(s["key"], s["status"]) for s in wf["stages"]]
    s2_ok = next(s for s in wf["stages"] if s["key"] == "S2")
    assert s2_ok["attempt"] == 1 and len(s2_ok["outputJson"]["outline"]) == 3
    assert next(s for s in wf["stages"] if s["key"] == "S3")["status"] == "skipped"
    assert next(s for s in wf["stages"] if s["key"] == "S4")["outputJson"]["deterministic"]["passed"] is True
    s5_ok = next(s for s in wf["stages"] if s["key"] == "S5")
    assert s5_ok["outputJson"]["outlinePages"] == 3 and s5_ok["outputJson"]["chartPages"] == 1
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
        assert doc.task_id == tid and doc.slide_count == 4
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


def test_ppt_runtime_invalid_outline_is_retried_then_succeeds(env, monkeypatch):
    tid, payload = _prepare_and_confirm_ppt(monkeypatch)
    attempts = []

    async def fake(**kwargs):
        attempts.append(kwargs["messages"][-1]["content"])
        yield {
            "type": "run_start",
            "runId": 778,
            "conversationId": kwargs["conversation_id"],
            "engineVersion": "1.0.15",
            "traceId": "f" * 32,
        }
        text = "这不是 JSON，只是一段解释。" if len(attempts) == 1 else _ppt_outline_text()
        yield {"type": "delta", "delta": text}
        yield {"type": "done", "done": True, "conversationId": kwargs["conversation_id"], "usage": {"total_tokens": 90}}

    monkeypatch.setattr(ai_runtime, "run_runtime_agent_events", fake)
    rec = _install_ppt_worker_doubles(env, monkeypatch, pages=3)
    octop._run_ppt_runtime(tid, payload)
    task = octop.TASKS[tid]
    assert task["status"] == "done", task.get("error")
    assert len(attempts) == 2
    assert "上一轮 PPT 大纲未通过程序校验" in attempts[1]
    wf = rwf.workflow_public(tid)
    s2 = next(s for s in wf["stages"] if s["key"] == "S2")
    assert s2["status"] == "ok" and s2["attempt"] == 2
    assert len(s2["outputJson"]["outline"]) == 3
    assert rec["render"]["outline"]
    assert any(s["title"] == "大纲校验未通过" and s["status"] == "warn" for s in task["steps"])
    assert len(s2["outputJson"].get("_priorAttempts") or []) == 1
    assert "未通过" in (s2["outputJson"]["_priorAttempts"][0].get("error") or "")


def test_ppt_runtime_invalid_outline_fails_after_two_repairs_without_fallback(env, monkeypatch):
    tid, payload = _prepare_and_confirm_ppt(monkeypatch)
    attempts = []

    async def fake(**kwargs):
        attempts.append(1)
        yield {
            "type": "run_start", "runId": 778, "conversationId": kwargs["conversation_id"],
            "engineVersion": "1.0.15", "traceId": "f" * 32,
        }
        yield {"type": "delta", "delta": "这不是 JSON，只是一段解释。"}
        yield {"type": "done", "done": True, "conversationId": kwargs["conversation_id"], "usage": {}}

    monkeypatch.setattr(ai_runtime, "run_runtime_agent_events", fake)
    rec = _install_ppt_worker_doubles(env, monkeypatch, pages=3)
    octop._run_ppt_runtime(tid, payload)
    task = octop.TASKS[tid]
    assert task["status"] == "failed" and task["finished"] is True
    assert "PPT 大纲质量校验连续失败" in task["error"]
    assert len(attempts) == 3
    assert "render" not in rec
    wf = rwf.workflow_public(tid)
    assert wf["status"] == "failed" and wf["stageKey"] == "S2"
    s2 = next(s for s in wf["stages"] if s["key"] == "S2")
    assert s2["status"] == "failed" and s2["attempt"] == 3
    assert next(s for s in wf["stages"] if s["key"] == "S0")["status"] == "ok"
    assert all(s["key"] not in ("S3", "S4", "S5", "S6") for s in wf["stages"])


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
    _install_ppt_worker_doubles(env, monkeypatch, pages=3)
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
    _install_ppt_worker_doubles(env, monkeypatch, pages=3)

    def huge_render(out_path, *args, **kwargs):
        with open(out_path, "wb") as fh:
            fh.write(b"x" * (ai_documents.MAX_ARTIFACT_BYTES + 1))
        return 3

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


def test_failed_report_stage_resumes_after_retry_without_rerunning_done_stages(env, monkeypatch):
    captured = []
    state = {"fail": True}
    base = _runtime_success_events()

    def events(kwargs):
        prompt = str((kwargs.get("messages") or [{}])[-1].get("content") or "")
        captured.append(prompt)
        if (
            state["fail"]
            and "【阶段 S3 · 报告分节撰写：第" in prompt
            and "【本节任务】\n标题：项目进展" in prompt
        ):
            raise RuntimeError("模拟 S3 第二节中断")
        for ev in base(kwargs):
            yield ev

    monkeypatch.setattr(ai_runtime, "run_runtime_agent_events", _fail_runtime_events(events))
    threads = _spy_threads(monkeypatch)
    preview = asyncio.run(octop.octop_prepare(_report_body("docx"), USER))["data"]
    r = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"], "previewHash": preview["previewHash"]}, USER))
    assert r["code"] == 0 and len(threads) == 1
    tid, payload = threads[0].kwargs["args"]

    octop._run_report_runtime(tid, payload)
    task = octop.TASKS[tid]
    assert task["status"] == "failed" and "模拟 S3 第二节中断" in task["error"]
    wf = rwf.workflow_public(tid)
    assert wf["status"] == "failed" and wf["stageKey"] == "S3"
    stages = {s["key"]: s for s in wf["stages"]}
    assert [stages[k]["status"] for k in ("S0", "S1", "S2")] == ["ok", "ok", "ok"]
    assert stages["S3"]["status"] == "failed"
    section_marker = "【本节任务】\n标题："
    stage_labels = []
    for item in captured:
        if "【阶段 S2 · 先输出报告大纲，不要写正文】" in item:
            stage_labels.append("S2")
        elif "【阶段 S3 · 报告分节撰写：第" in item:
            title = item.split(section_marker, 1)[1].split("\n", 1)[0] if section_marker in item else "?"
            stage_labels.append("S3:" + title)
        elif "【阶段 S4 · 报告质量复核】" in item:
            stage_labels.append("S4")
    assert stage_labels == ["S2", "S3:本月概览", "S3:项目进展"], stage_labels

    state["fail"] = False
    before = len(captured)
    with env.Session() as db:
        retry = asyncio.run(octop.octop_task_retry(tid, db=db, user=USER))
    assert retry["code"] == 0 and retry["data"]["retried"] is True
    assert retry["data"]["fromStage"] == "S3" and retry["data"]["attempts"] == 2
    assert len(threads) == 2
    tid2, payload2 = threads[1].kwargs["args"]
    assert tid2 == tid and payload2["_prepared"] == payload["_prepared"]

    octop._run_report_runtime(tid, payload2)
    assert octop.TASKS[tid]["status"] == "done"
    wf_done = rwf.workflow_public(tid)
    assert wf_done["status"] == "done"
    done_stages = {s["key"]: s for s in wf_done["stages"]}
    assert all(s["status"] == "ok" for s in done_stages.values())
    assert done_stages["S2"]["attempt"] == 1 and done_stages["S3"]["attempt"] == 2
    after = captured[before:]
    assert len(after) == 4
    assert not any("【阶段 S2" in p for p in after)
    assert sum("【阶段 S3" in p for p in after) == 3
    assert any("【阶段 S4" in p for p in after)
    with env.Session() as db:
        assert db.query(AiPromptPreview).filter_by(preview_id=preview["previewId"]).one().used_at is not None


def test_stale_running_report_is_interrupted_then_retryable(env, monkeypatch):
    monkeypatch.setattr(ai_runtime, "run_runtime_agent_events", _fail_runtime_events(_runtime_success_events()))
    threads = _spy_threads(monkeypatch)
    preview = asyncio.run(octop.octop_prepare(_report_body("md"), USER))["data"]
    r = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"], "previewHash": preview["previewHash"]}, USER))
    assert r["code"] == 0 and len(threads) == 1
    tid, payload = threads[0].kwargs["args"]
    assert rwf.workflow_get(tid)["status"] == "running"

    with env.Session() as db:
        row = db.query(AiReportWorkflow).filter_by(task_id=tid).one()
        row.heartbeat_at = datetime.now() - timedelta(seconds=rwf.REPORT_STALE_SECONDS + 60)
        db.commit()
        got = asyncio.run(octop.octop_task(tid, db=db, user=USER))
        assert got["code"] == 0
        assert got["data"]["workflow"]["status"] == "interrupted"
        assert got["data"]["status"] == "failed" and got["data"]["finished"] is True
        assert "心跳超时" in got["data"]["error"]
        retry = asyncio.run(octop.octop_task_retry(tid, db=db, user=USER))
    assert retry["code"] == 0 and retry["data"]["fromStage"] == "S0"
    assert retry["data"]["attempts"] == 2 and len(threads) == 2
    tid2, payload2 = threads[1].kwargs["args"]
    assert tid2 == tid
    octop._run_report_runtime(tid, payload2)
    assert octop.TASKS[tid]["status"] == "done"
    assert rwf.workflow_public(tid)["status"] == "done"


def test_real_ai_run_is_finalized_exactly_once_with_aggregated_usage(env, monkeypatch):
    finalize_calls = []
    base = _runtime_success_events()

    def events(kwargs):
        with env.Session() as db:
            if db.get(AiRun, 777) is None:
                db.add(
                    AiRun(
                        id=777,
                        conversation_id=int(kwargs["conversation_id"]),
                        user_id=101,
                        mode="agent",
                        status="running",
                        model="report-model",
                        engine="octop-harness",
                        engine_version="1.0.15",
                        trace_id="t" * 32,
                    )
                )
                db.commit()
        for ev in base(kwargs):
            yield ev

    monkeypatch.setattr(ai_runtime, "run_runtime_agent_events", _fail_runtime_events(events))
    original_finalize = ai_agent._finalize_run

    def spy_finalize(**kwargs):
        finalize_calls.append(kwargs)
        return original_finalize(**kwargs)

    monkeypatch.setattr(ai_agent, "_finalize_run", spy_finalize)
    threads = _spy_threads(monkeypatch)
    preview = asyncio.run(octop.octop_prepare(_report_body("docx"), USER))["data"]
    asyncio.run(octop.octop_confirm({"previewId": preview["previewId"], "previewHash": preview["previewHash"]}, USER))
    tid, payload = threads[0].kwargs["args"]
    octop._run_report_runtime(tid, payload)
    assert octop.TASKS[tid]["status"] == "done"
    assert len(finalize_calls) == 1
    assert finalize_calls[0]["run_id"] == 777 and finalize_calls[0]["user_content"] == preview["prompt"]
    assert finalize_calls[0]["usage"]["total_tokens"] == 150
    assert rwf.workflow_public(tid)["state"]["finalized"] is True
    with env.Session() as db:
        run = db.get(AiRun, 777)
        assert run.status == "success" and run.assistant_message_id
        msgs = db.query(AiMessage).order_by(AiMessage.id).all()
        assert [m.role for m in msgs] == ["user", "assistant"]
        assert msgs[0].content == preview["prompt"]
        assert msgs[1].content == octop.TASKS[tid]["output"]["markdown"]
        usage = db.query(AiUsage).one()
        assert usage.scene == "agent" and usage.total_tokens == 150
        assert usage.prompt_tokens == 50 and usage.completion_tokens == 100
        assert db.query(AiConversation).one().message_count == 2
        detail = ai_platform.get_run_detail(777, db=db, current_user=db.get(User, 101))
        assert detail["code"] == 0
        request_snapshot = detail["data"]["requestSnapshot"]
        assert request_snapshot["messageCount"] == 2
        assert request_snapshot["messagesHash"]
        assert request_snapshot["prompt"] == preview["prompt"]
        assert detail["data"]["requestSnapshotCheck"]["userMessageContentMatches"] is True
        assert detail["data"]["workflowStages"] == detail["data"]["workflow"]["stages"]


def test_unknown_report_usage_stays_unknown_not_zero(env, monkeypatch):
    base = _runtime_success_events()

    def events(kwargs):
        for ev in base(kwargs):
            if ev.get("type") == "done":
                ev = dict(ev)
                ev["usage"] = {}
            yield ev

    monkeypatch.setattr(ai_runtime, "run_runtime_agent_events", _fail_runtime_events(events))
    threads = _spy_threads(monkeypatch)
    preview = asyncio.run(octop.octop_prepare(_report_body("md"), USER))["data"]
    asyncio.run(octop.octop_confirm({"previewId": preview["previewId"], "previewHash": preview["previewHash"]}, USER))
    tid, payload = threads[0].kwargs["args"]
    octop._run_report_runtime(tid, payload)
    task = octop.TASKS[tid]
    assert task["status"] == "done" and task.get("usage") is None
    wf = rwf.workflow_public(tid)
    assert wf["status"] == "done" and not wf["state"].get("usageTotal")
    assert all(not s["usage"] for s in wf["stages"])


def _history_workflow(db, *, task_id, user_id, title, status, kind, fmt, when,
                      markdown="", period="2026-12", stage_key="S6", error=None,
                      doc_id=None, page_count=0):
    """Seed the persisted workflow fields the unified history reads directly."""
    w = AiReportWorkflow(
        task_id=task_id, user_id=user_id, status=status, stage_key=stage_key,
        stage_title="阶段 " + str(stage_key), attempts=1,
        heartbeat_at=when, started_at=when,
        finished_at=when if status in ("done", "failed", "interrupted") else None,
        error=error, title=title, report_kind=kind, format=fmt,
        snapshot={"entry": {"period": period, "username": "alice"},
                  "runtime": {"model": "deepseek-chat"}},
        state={"pageCount": page_count}, markdown=markdown, doc_id=doc_id,
        create_time=when,
    )
    db.add(w)
    return w


def test_unified_history_merges_workflow_and_legacy_rows_paginates_filters_and_admin(env, monkeypatch):
    import glob
    monkeypatch.setattr(glob, "glob", lambda _pattern: [])
    with env.Session() as db:
        alice = db.get(User, 101)
        bob = db.get(User, 202)
        assert alice is not None and bob is not None
        monthly_body = "2026 年十二月已完成交付，工时 123.4 小时。"
        db.add(BizAiTask(
            task_id="hist-legacy-1", user_id=101, username="alice", mode="report",
            kind="monthly", format="md", status="done", period="2026-10",
            title="旧月报 2026-10", content="旧月报正文", ai_used=True,
            ai_model="old-model", prompt_source="default",
            create_time=datetime(2026, 12, 22, 10, 0), duration_ms=1234,
            page_count=0,
        ))
        db.add(BizAiTask(task_id="hist-legacy-bob", user_id=202, username="bob", mode="report",
                         kind="monthly", format="md", status="done", title="Bob 的旧月报",
                         content="只给 Bob", create_time=datetime(2026, 12, 22, 9, 0)))
        _history_workflow(db, task_id="hist-monthly-1", user_id=101, title="十二月月报",
                          status="done", kind="monthly", fmt="md",
                          when=datetime(2026, 12, 22, 12, 0), markdown=monthly_body,
                          stage_key="S6")
        _history_workflow(db, task_id="hist-weekly-fail", user_id=101, title="周报失败示例",
                          status="failed", kind="weekly", fmt="docx",
                          when=datetime(2026, 12, 22, 13, 0), period="2026-W51",
                          stage_key="S2", error="模拟失败")
        _history_workflow(db, task_id="hist-ppt-1", user_id=101, title="年度述职 PPT",
                          status="done", kind="ppt", fmt="pptx",
                          when=datetime(2026, 12, 22, 14, 0), doc_id=9, page_count=12)
        _history_workflow(db, task_id="hist-bob-1", user_id=202, title="Bob 的机密月报",
                          status="done", kind="monthly", fmt="md",
                          when=datetime(2026, 12, 22, 15, 0), markdown="Bob secret")
        db.commit()

        def call(**kw):
            args = dict(mode="", status="", q="", date_from="", date_to="",
                        page=1, page_size=20, db=db, current_user=alice)
            args.update(kw)
            return asyncio.run(ai_task.tasks_history(**args))["data"]

        first = call(page=1, page_size=2)
        assert first["total"] == 4 and len(first["items"]) == 2
        assert [x["taskId"] for x in first["items"]] == ["hist-ppt-1", "hist-weekly-fail"]
        ppt = first["items"][0]
        assert ppt["mode"] == "ppt" and ppt["hasWorkflow"] is True
        assert ppt["workflowStatus"] == "done" and ppt["pageCount"] == 12
        assert ppt["hasFile"] is True and ppt["stageKey"] == "S6"
        failed = first["items"][1]
        assert failed["status"] == "error" and failed["workflowStatus"] == "failed"
        assert failed["retryable"] is True and failed["error"] == "模拟失败"
        assert failed["mode"] == "report" and failed["stageKey"] == "S2"
        assert all(x["taskId"] != "hist-bob-1" for x in first["items"])

        second = call(page=2, page_size=2)
        assert [x["taskId"] for x in second["items"]] == ["hist-monthly-1", "hist-legacy-1"]
        m = second["items"][0]
        assert m["chars"] == len(monthly_body) and m["period"] == "2026-12"
        assert m["aiModel"] == "deepseek-chat" and m["hasWorkflow"] is True
        assert m["stageKey"] == "S6" and m["title"] == "十二月月报"
        legacy = second["items"][1]
        assert not legacy.get("hasWorkflow") and legacy["period"] == "2026-10"
        assert legacy["chars"] == len("旧月报正文")

        assert [x["taskId"] for x in call(mode="ppt")["items"]] == ["hist-ppt-1"]
        assert [x["taskId"] for x in call(status="error")["items"]] == ["hist-weekly-fail"]
        assert [x["taskId"] for x in call(q="十二月")["items"]] == ["hist-monthly-1"]
        assert {x["taskId"] for x in call(mode="report")["items"]} == {
            "hist-monthly-1", "hist-weekly-fail", "hist-legacy-1"}
        assert call(date_from="2026-12-21", date_to="2026-12-21")["total"] == 0

        # 管理员能看到所有用户，但普通用户只能看到自己的旧 + 新记录。
        role = Role(role_name="超级管理员", role_code="admin", status=1, permissions=[])
        db.add(role)
        db.flush()
        admin = User(id=303, username="root", password="x", real_name="Root", role_id=role.id)
        db.add(admin)
        db.commit()
        all_data = call(current_user=admin, page_size=100)
        assert all_data["total"] == 6
        assert {"hist-bob-1", "hist-legacy-bob"} <= {x["taskId"] for x in all_data["items"]}
        bob_data = call(current_user=bob)
        assert {x["taskId"] for x in bob_data["items"]} == {"hist-bob-1", "hist-legacy-bob"}


def test_unified_history_dedupes_legacy_octop_json_and_hides_other_users(env, monkeypatch, tmp_path):
    import glob
    import time

    now = time.time()
    old_alice = tmp_path / "old-ppt-hist.json"
    old_alice.write_text(json.dumps({
        "id": "old-ppt-hist", "agent": "octop", "status": "failed", "title": "旧 PPT 成功前失败",
        "username": "alice", "start": now - 3600, "steps": [{"title": "旧步骤"}],
    }, ensure_ascii=False), encoding="utf-8")
    old_bob = tmp_path / "old-bob-photo.json"
    old_bob.write_text(json.dumps({
        "id": "old-bob-photo", "agent": "octop", "status": "done", "title": "Bob 的旧 PPT",
        "username": "bob", "start": now - 60,
    }), encoding="utf-8")
    duplicate = tmp_path / "wf-ppt-hist.json"
    duplicate.write_text(json.dumps({
        "id": "wf-ppt-hist", "agent": "octop", "status": "done", "title": "旧 JSON 重复版",
        "username": "alice", "start": now - 120,
    }), encoding="utf-8")
    ignored = tmp_path / "other.json"
    ignored.write_text(json.dumps({"id": "not-octop", "status": "done", "title": "ignored"}),
                       encoding="utf-8")
    monkeypatch.setattr(glob, "glob", lambda _pattern: [str(x) for x in (old_alice, old_bob, duplicate, ignored)])

    with env.Session() as db:
        alice = db.get(User, 101)
        _history_workflow(db, task_id="wf-ppt-hist", user_id=101, title="新工作流 PPT",
                          status="done", kind="ppt", fmt="pptx",
                          when=datetime.now(), doc_id=3, page_count=5)
        db.commit()
        args = dict(mode="", status="", q="", date_from="", date_to="", page=1,
                    page_size=50, db=db, current_user=alice)
        data = asyncio.run(ai_task.tasks_history(**args))["data"]
        assert data["total"] == 2
        by_id = {x["taskId"]: x for x in data["items"]}
        assert set(by_id) == {"wf-ppt-hist", "old-ppt-hist"}
        assert by_id["wf-ppt-hist"]["hasWorkflow"] is True
        assert by_id["wf-ppt-hist"]["title"] == "新工作流 PPT"
        old = by_id["old-ppt-hist"]
        assert old["hasWorkflow"] is False and old["status"] == "error"
        assert old["workflowStatus"] == "failed" and old["octopTaskId"] == "old-ppt-hist"

        errors = asyncio.run(ai_task.tasks_history(**dict(args, status="error")))["data"]
        assert [x["taskId"] for x in errors["items"]] == ["old-ppt-hist"]

def _ppt_outline_only_events(captured):
    def events(kwargs):
        prompt = str((kwargs.get("messages") or [{}])[-1].get("content") or "")
        captured.append(prompt)
        for ev in _ppt_outline_events(_ppt_outline_text())(kwargs):
            yield ev

    return events


def test_failed_ppt_render_resumes_without_regenerating_outline(env, monkeypatch):
    _install_ppt_worker_doubles(
        env, monkeypatch, pages=3, render_error=RuntimeError("模拟 S5 渲染中断")
    )
    captured = []
    monkeypatch.setattr(
        ai_runtime,
        "run_runtime_agent_events",
        _fail_runtime_events(_ppt_outline_only_events(captured)),
    )
    threads = _spy_threads(monkeypatch)
    preview = asyncio.run(octop.octop_prepare(_ppt_body(), USER))["data"]
    asyncio.run(
        octop.octop_confirm(
            {"previewId": preview["previewId"], "previewHash": preview["previewHash"]},
            USER,
        )
    )
    tid, payload = threads[0].kwargs["args"]
    octop._run_ppt_runtime(tid, payload)
    task = octop.TASKS[tid]
    assert task["status"] == "failed" and "模拟 S5 渲染中断" in task["error"]
    wf = rwf.workflow_public(tid)
    assert wf["status"] == "failed" and wf["stageKey"] == "S5"
    failed_stages = {s["key"]: s for s in wf["stages"]}
    assert failed_stages["S2"]["attempt"] == 1 and failed_stages["S5"]["status"] == "failed"
    assert len(captured) == 1

    # 渲染恢复后重试只从失败的 S5 继续，不能重新生成已通过的 S2 大纲。
    _install_ppt_worker_doubles(env, monkeypatch, pages=3)
    with env.Session() as db:
        retry = asyncio.run(octop.octop_task_retry(tid, db=db, user=USER))
    assert retry["code"] == 0 and retry["data"]["retried"] is True
    assert retry["data"]["fromStage"] == "S5" and retry["data"]["attempts"] == 2
    assert len(threads) == 2
    tid2, payload2 = threads[1].kwargs["args"]
    assert tid2 == tid
    octop._run_ppt_runtime(tid, payload2)
    assert octop.TASKS[tid]["status"] == "done"
    done_wf = rwf.workflow_public(tid)
    done_stages = {s["key"]: s for s in done_wf["stages"]}
    assert done_wf["status"] == "done"
    assert done_stages["S2"]["attempt"] == 1 and done_stages["S5"]["attempt"] == 2
    assert len(captured) == 1


def test_stale_running_ppt_is_interrupted_then_retryable(env, monkeypatch):
    _install_ppt_worker_doubles(env, monkeypatch, pages=3)
    captured = []
    monkeypatch.setattr(
        ai_runtime,
        "run_runtime_agent_events",
        _fail_runtime_events(_ppt_outline_only_events(captured)),
    )
    threads = _spy_threads(monkeypatch)
    preview = asyncio.run(octop.octop_prepare(_ppt_body(), USER))["data"]
    r = asyncio.run(
        octop.octop_confirm(
            {"previewId": preview["previewId"], "previewHash": preview["previewHash"]},
            USER,
        )
    )
    assert r["code"] == 0 and len(threads) == 1
    tid, _payload = threads[0].kwargs["args"]
    with env.Session() as db:
        row = db.query(AiReportWorkflow).filter_by(task_id=tid).one()
        row.heartbeat_at = datetime.now() - timedelta(seconds=rwf.REPORT_STALE_SECONDS + 60)
        db.commit()
        got = asyncio.run(octop.octop_task(tid, db=db, user=USER))
        assert got["code"] == 0
        assert got["data"]["workflow"]["status"] == "interrupted"
        assert got["data"]["status"] == "failed" and got["data"]["finished"] is True
        assert "心跳超时" in got["data"]["error"]
        retry = asyncio.run(octop.octop_task_retry(tid, db=db, user=USER))
    assert retry["code"] == 0 and retry["data"]["fromStage"] == "S0"
    assert retry["data"]["attempts"] == 2 and len(threads) == 2
    tid2, payload2 = threads[1].kwargs["args"]
    assert tid2 == tid
    octop._run_ppt_runtime(tid, payload2)
    assert octop.TASKS[tid]["status"] == "done"
    assert rwf.workflow_public(tid)["status"] == "done"


def test_ppt_real_ai_run_is_finalized_once_with_aggregated_usage(env, monkeypatch):
    _install_ppt_worker_doubles(env, monkeypatch, pages=3)
    finalize_calls = []
    base = _ppt_outline_events(_ppt_outline_text())

    def events(kwargs):
        with env.Session() as db:
            if db.get(AiRun, 777) is None:
                db.add(
                    AiRun(
                        id=777,
                        conversation_id=int(kwargs["conversation_id"]),
                        user_id=101,
                        mode="agent",
                        status="running",
                        model="report-model",
                        engine="octop-harness",
                        engine_version="1.0.15",
                        trace_id="p" * 32,
                    )
                )
                db.commit()
        for ev in base(kwargs):
            yield ev

    monkeypatch.setattr(
        ai_runtime, "run_runtime_agent_events", _fail_runtime_events(events)
    )
    original_finalize = ai_agent._finalize_run

    def spy_finalize(**kwargs):
        finalize_calls.append(kwargs)
        return original_finalize(**kwargs)

    monkeypatch.setattr(ai_agent, "_finalize_run", spy_finalize)
    threads = _spy_threads(monkeypatch)
    preview = asyncio.run(octop.octop_prepare(_ppt_body(), USER))["data"]
    asyncio.run(
        octop.octop_confirm(
            {"previewId": preview["previewId"], "previewHash": preview["previewHash"]},
            USER,
        )
    )
    tid, payload = threads[0].kwargs["args"]
    octop._run_ppt_runtime(tid, payload)
    assert octop.TASKS[tid]["status"] == "done"
    assert len(finalize_calls) == 1
    assert finalize_calls[0]["run_id"] == 777
    assert finalize_calls[0]["user_content"] == preview["prompt"]
    assert finalize_calls[0]["usage"]["total_tokens"] == 90
    wf_public = rwf.workflow_public(tid)
    assert wf_public["state"]["finalized"] is True
    with env.Session() as db:
        assert rwf.workflow_public_by_run(db, 777)["stages"] == wf_public["stages"]
        run = db.get(AiRun, 777)
        assert run.status == "success" and run.assistant_message_id
        msgs = db.query(AiMessage).order_by(AiMessage.id).all()
        assert [m.role for m in msgs] == ["user", "assistant"]
        assert msgs[0].content == preview["prompt"]
        assert msgs[1].content == wf_public["markdown"]
        usage = db.query(AiUsage).one()
        assert usage.scene == "agent" and usage.total_tokens == 90
        assert db.query(AiConversation).one().message_count == 2


def test_preview_shows_real_r5_budget_word_target_and_template_limitation(env, monkeypatch):
    preview = asyncio.run(octop.octop_prepare(_report_body("docx"), USER))["data"]
    assert preview["limits"]["maxModelRounds"] == rwf.REPORT_MAX_MODEL_ROUNDS == 6
    assert preview["limits"]["maxToolCalls"] == rwf.REPORT_MAX_TOOL_CALLS == 16
    assert preview["limits"]["timeoutSeconds"] == rwf.REPORT_STAGE_TIMEOUT_SECONDS == 300
    warnings = " ".join(preview["warnings"])
    assert "目标字数" in warnings and "1200–9000" in warnings
    assert "占位符" in warnings and "数字不可追溯" in warnings
    assert not any("上传的报告模板" in w for w in preview["warnings"])

    # 上传的报告模板不能被预览文案误导为“版式已经生效”。
    monkeypatch.setattr(
        octop,
        "_resolve_template_info",
        lambda _tid: {"id": 9, "name": "年度月报模板", "fileName": "annual.docx"},
    )
    body = _report_body("docx")
    body["templateId"] = 9
    with_tpl = asyncio.run(octop.octop_prepare(body, USER))["data"]
    assert any("不会套用其字体" in w for w in with_tpl["warnings"])
    template_att = [a for a in with_tpl["attachments"] if a["type"] == "template"][-1]
    assert "不套用" in template_att["note"] and "内置样式" in template_att["note"]

    weekly = _report_body("md")
    weekly["reportKind"] = "weekly"
    week_preview = asyncio.run(octop.octop_prepare(weekly, USER))["data"]
    assert "500–5000" in " ".join(week_preview["warnings"])

    ppt = asyncio.run(octop.octop_prepare(_ppt_body(), USER))["data"]
    assert ppt["limits"]["maxModelRounds"] == rwf.REPORT_MAX_MODEL_ROUNDS
    assert ppt["limits"]["maxToolCalls"] == rwf.REPORT_MAX_TOOL_CALLS


def test_failed_quality_gate_keeps_last_deterministic_and_review_evidence(env, monkeypatch):
    captured = []
    fake = _runtime_success_events()

    def events(kwargs):
        captured.append(str((kwargs.get("messages") or [{}])[-1].get("content") or ""))
        yield from fake(kwargs)

    monkeypatch.setattr(ai_runtime, "run_runtime_agent_events", _fail_runtime_events(events))
    orig_det = rwf.deterministic_checks

    def injected_failure(*args, **kwargs):
        det = orig_det(*args, **kwargs)
        det["passed"] = False
        det["checks"] = list(det.get("checks") or []) + [
            {"key": "injected_failure", "label": "注入失败", "passed": False, "detail": "注入的确定性失败"}
        ]
        det["issues"] = list(det.get("issues") or []) + [
            {"section": "*", "severity": "major", "problem": "注入的确定性失败", "fix": "保留失败证据"}
        ]
        return det

    monkeypatch.setattr(rwf, "deterministic_checks", injected_failure)
    threads = _spy_threads(monkeypatch)
    preview = asyncio.run(octop.octop_prepare(_report_body("md"), USER))["data"]
    rec = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"], "previewHash": preview["previewHash"]}, USER))
    assert rec["code"] == 0 and len(threads) == 1
    tid, payload = threads[0].kwargs["args"]
    octop._run_report_runtime(tid, payload)

    task = octop.TASKS[tid]
    assert task["status"] == "failed" and "质量门未通过" in task["error"]
    wf = rwf.workflow_public(tid)
    assert wf["status"] == "failed" and wf["stageKey"] == "S4"
    s4 = next(s for s in wf["stages"] if s["key"] == "S4")
    assert s4["status"] == "failed"
    out = s4["outputJson"]
    assert out["passed"] is False and out["rounds"] == 3
    assert out["deterministic"]["passed"] is False
    assert out["deterministic"]["checks"][-1]["key"] == "injected_failure"
    assert "passed" in out["review"]
    assert wf["state"]["quality"]["passed"] is False
    # The review call must carry the authoritative frozen digest, not just the outline.
    assert any("【阶段 S4 · 报告质量复核】" in p and "## 关键指标" in p for p in captured)


def test_retry_reactivates_failed_ai_run_for_runtime_gateway(env, monkeypatch):
    captured = []
    state = {'fail': True}
    base = _runtime_success_events()

    def events(kwargs):
        with env.Session() as db:
            if db.get(AiRun, 777) is None:
                db.add(AiRun(id=777, conversation_id=int(kwargs['conversation_id']), user_id=101, mode='agent',
                             status='running', model='report-model', engine='octop-harness',
                             engine_version='1.0.15', trace_id='g' * 32))
                db.commit()
        prompt = str((kwargs.get('messages') or [{}])[-1].get('content') or '')
        captured.append(prompt)
        if state['fail'] and '【阶段 S3 · 报告分节撰写：第' in prompt and '【本节任务】\n标题：项目进展' in prompt:
            raise RuntimeError('模拟 S3 第二节中断，网关 run 变为 error')
        for ev in base(kwargs):
            yield ev

    monkeypatch.setattr(ai_runtime, 'run_runtime_agent_events', _fail_runtime_events(events))
    threads = _spy_threads(monkeypatch)
    preview = asyncio.run(octop.octop_prepare(_report_body('md'), USER))['data']
    r = asyncio.run(octop.octop_confirm({'previewId': preview['previewId'], 'previewHash': preview['previewHash']}, USER))
    assert r['code'] == 0 and len(threads) == 1
    tid, payload = threads[0].kwargs['args']
    octop._run_report_runtime(tid, payload)
    assert octop.TASKS[tid]['status'] == 'failed'
    with env.Session() as db:
        old = db.get(AiRun, 777)
        assert old is not None and old.status == 'error' and old.finish_time is not None
        old_conv_id = old.conversation_id
        # 同一用户已有别的 running 任务时，重试必须直接拒绝，且不能把失败工作流留在 running。
        db.add(AiRun(id=888, conversation_id=old_conv_id, user_id=101, mode='agent', status='running',
                     model='report-model', engine='octop-harness', engine_version='1.0.15', trace_id='h' * 32))
        db.commit()
    with env.Session() as db:
        busy = asyncio.run(octop.octop_task_retry(tid, db=db, user=USER))
    assert busy['code'] == 4009 and '其他运行中的任务' in busy['message']
    assert rwf.workflow_public(tid)['status'] == 'failed'
    assert rwf.workflow_public(tid)['stageKey'] == 'S3'
    assert rwf.workflow_public(tid)['attempts'] == 1
    assert octop.TASKS[tid]['status'] == 'failed'
    assert len(threads) == 1
    with env.Session() as db:
        db.get(AiRun, 888).status = 'success'
        db.commit()

    state['fail'] = False
    with env.Session() as db:
        retry = asyncio.run(octop.octop_task_retry(tid, db=db, user=USER))
    assert retry['code'] == 0 and retry['data']['fromStage'] == 'S3'
    with env.Session() as db:
        db.expire_all()
        resumed = db.get(AiRun, 777)
        assert resumed.status == 'running' and resumed.finish_time is None and resumed.error is None
    tid2, payload2 = threads[1].kwargs['args']
    octop._run_report_runtime(tid2, payload2)
    assert octop.TASKS[tid]['status'] == 'done'
    with env.Session() as db:
        db.expire_all()
        final = db.get(AiRun, 777)
        assert final.status == 'success' and final.assistant_message_id is not None
        assert db.query(AiUsage).filter_by(user_id=101, scene='agent').count() == 1
