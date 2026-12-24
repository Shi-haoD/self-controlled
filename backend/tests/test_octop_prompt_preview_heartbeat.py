"""Regression tests for two-phase octop-harness preview and heartbeat persistence.

All tests are local: prepare builds the runtime prompt without starting a worker or
making any network call; confirmed workers are replaced by spies or stopped at the
mocked Self AI Runtime boundary.
"""
import asyncio
import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.v1 import octop_ppt as octop
from app.models.ai import AiProvider, AiPromptPreview, AiReportStage, AiReportWorkflow
from app.models.user import User
from app.services import ai_report_workflow as rwf
from app.services import ai_runtime

USER = SimpleNamespace(id=101, username="alice")
OTHER = SimpleNamespace(id=202, username="bob")
DATA_MD = "# 工作数据摘要\n总工时：123.4h\n项目：Alpha\n"
TEMPLATE_BYTES = b"fake-pptx-template-bytes"


class _EmptyQuery:
    def filter(self, *args, **kwargs):
        return self

    def first(self):
        return None


class _DummySession:
    def query(self, *args, **kwargs):
        return _EmptyQuery()

    def get(self, model, pk):
        if model is User and pk == USER.id:
            return USER
        return None

    def close(self):
        pass


class _WorkerSession(_DummySession):
    """只支撑 worker 启动阶段的会话桩：provider 查询 + conversation 占位入库。"""

    def get(self, model, pk):
        if model is AiProvider and int(pk or 0) == 1:
            return SimpleNamespace(
                id=1,
                name="prov",
                model="report-model",
                enabled=1,
                protocol="openai",
                base_url="http://unit.invalid",
                api_key="sk-unit",
            )
        return super().get(model, pk)

    def add(self, obj):
        pass

    def commit(self):
        pass

    def refresh(self, obj):
        if getattr(obj, "id", None) is None:
            obj.id = 1


@pytest.fixture(autouse=True)
def _isolate_state(monkeypatch, tmp_path):
    monkeypatch.setattr(octop, "TASKS", {})
    monkeypatch.setattr(octop, "TASK_DIR", str(tmp_path / "tasks"))
    engine = create_engine(
        "sqlite:///" + (tmp_path / "prompt-previews.sqlite3").as_posix(),
        connect_args={"check_same_thread": False},
        future=True,
    )
    AiPromptPreview.__table__.create(engine)
    AiReportWorkflow.__table__.create(engine)
    AiReportStage.__table__.create(engine)
    User.__table__.create(engine)
    PreviewSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    # The PPT preview prompt is built from the login user's owner row in the
    # same session; keep these identities aligned with USER / OTHER below.
    with PreviewSession() as db:
        db.add_all(
            [
                User(id=USER.id, username=USER.username, password="x", real_name="Alice"),
                User(id=OTHER.id, username=OTHER.username, password="x", real_name="Bob"),
            ]
        )
        db.commit()
    monkeypatch.setattr(octop, "SessionLocal", PreviewSession)
    monkeypatch.setattr(rwf, "SessionLocal", PreviewSession)
    monkeypatch.setattr(octop, "_mcp_audit_steps", lambda tid: None)
    monkeypatch.delenv("OCTOP_PREVIEW_TTL", raising=False)
    monkeypatch.delenv("OCTOP_PREVIEW_MAX", raising=False)
    monkeypatch.delenv("OCTOP_ROUNDS", raising=False)
    yield


class _StopAfterPrompt(BaseException):
    """BaseException so the worker broad except Exception does not swallow it."""


def _install_thread_spy(monkeypatch):
    calls = []

    class _ThreadSpy:
        def __init__(self, *args, **kwargs):
            self.args = kwargs.get("args")
            self.target = kwargs.get("target")
            self.kwargs = kwargs
            self.started = False

        def start(self):
            self.started = True
            calls.append(self)

    monkeypatch.setattr(octop.threading, "Thread", _ThreadSpy)
    return calls


def _patch_sources(monkeypatch, tmp_path):
    src = tmp_path / "template-src.pptx"
    src.write_bytes(TEMPLATE_BYTES)
    tpl_info = {"id": 7, "name": "年度模板", "fileName": "template.pptx", "src": str(src)}
    template_info = {
        "id": 7,
        "name": "年度模板",
        "fileName": "template.pptx",
        "slides": [{"title": "封面", "texts": ["年度工作汇报", "汇报人"]}],
    }
    ds_brief = {
        "period": "2026-01-01 ~ 2026-12-31",
        "datasets": {
            "daily_by_project": {
                "name": "项目工时",
                "digest": {"hours": 123.4},
                "rows": [{"项目": "Alpha", "工时": 123.4}],
            }
        },
        "close": {"records": 12, "hours": 123.4, "projects": 2},
    }

    def fake_digest(db, user, codes, year, period=""):
        assert codes and year
        return DATA_MD

    def fake_prompt(key):
        assert key != "ppt_octop", "PPT 提示词已由 octop-harness 大纲提示词生成"
        return "报告基础提示词 period={period} template={template}"

    def fake_dataset_context(tid, db, user, codes, year):
        assert user.id == 101 and list(codes) == ["daily_by_project", "ledger"] and year == 2026
        return {}, ds_brief, []

    def fake_template_context(db, prepared):
        return dict(template_info), str(src), "pptx", 7

    monkeypatch.setattr(octop, "_build_digest", fake_digest)
    monkeypatch.setattr(octop, "_prompt_lib", fake_prompt)
    monkeypatch.setattr(octop, "_resolve_template_info", lambda raw: dict(tpl_info))
    monkeypatch.setattr(octop, "_ppt_runtime_dataset_context", fake_dataset_context)
    monkeypatch.setattr(octop, "_ppt_runtime_template_context", fake_template_context)
    return tpl_info


def _patch_runtime_plans(monkeypatch):
    calls = []

    def fake_report_plan(ref):
        calls.append(("report", ref))
        return {"providerId": 1, "providerName": "prov", "model": "report-model", "requestedModel": ref}

    def fake_ppt_plan(ref):
        calls.append(("ppt", ref))
        return {"providerId": 1, "providerName": "prov", "model": "ppt-model", "requestedModel": ref}

    monkeypatch.setattr(octop, "_report_runtime_plan_from_env", fake_report_plan)
    monkeypatch.setattr(octop, "_ppt_runtime_plan_from_env", fake_ppt_plan)
    return calls


LEGACY_SYMBOLS = (
    "_report_engine_setting",
    "_run",
    "_run_report",
    "_heartbeat",
    "_frame_step",
    "_drive",
    "_drive_text",
    "_wait_text",
    "_wait_text_sync",
    "_compose_ppt_prompt",
    "_PPT_WORK_LABEL",
    "ensure_agent",
    "octop_get",
    "octop_post",
    "_chat",
    "_send_turn",
    "_asyncio_run",
    "_rebind",
    "_agents",
    "_agent_mode",
    "_inbox",
    "_outbox",
    "_wait_outbox",
    "_collect_artifact",
    "_reuse_agent",
    "_new_agent",
    "_cleanup_slides",
    "_deck_check",
    "_ppt_dims_text",
    "BUILD_FALLBACK_PROMPT",
    "OCTOP_DB",
    "AGENTS_DIR",
)

# scripts/sync_octop_kb.py 仍复用旧 Octop 知识库同步的签名助手；它们保留，但报告/PPT 路径不得调用。
SHARED_KB_SYNC_SYMBOLS = (
    "OCTOP_URL",
    "OCTOP_SECRET_B64",
    "OCTOP_UID",
    "_b64u",
    "_raw_token",
    "_PV_CACHE",
    "_probe_pv",
    "mint_token",
    "_headers",
)


def _forbid_octop_network(monkeypatch):
    """旧 Octop HTTP / worker 符号已删除；prepare 阶段也不得签发旧令牌或产生任务/线程。"""
    for name in LEGACY_SYMBOLS:
        assert not hasattr(octop, name), "旧 Octop 符号仍存在：" + name
    for name in SHARED_KB_SYNC_SYMBOLS:
        assert hasattr(octop, name), "知识库同步脚本依赖的助手被删：" + name

    def _raise(*args, **kwargs):
        raise AssertionError("report/PPT prepare must not call legacy Octop HTTP helpers")

    for name in ("mint_token", "_headers", "_probe_pv", "_raw_token"):
        monkeypatch.setattr(octop, name, _raise)
    assert not hasattr(octop, "httpx"), "报告路径不应再依赖顶层 httpx"


def _report_body():
    return {
        "kind": "report",
        "expertId": "expert-report",
        "model": "prov/report-model",
        "title": "2026-11 月报",
        "reportKind": "monthly",
        "year": 2026,
        "period": "2026-11",
        "format": "docx",
        "datasets": ["daily_by_project", "ledger"],
        "templateId": 7,
        "extra": "突出交付成果",
        "username": "mallory",
        "userId": 999,
    }


def _ppt_body():
    return {
        "kind": "ppt",
        "expertId": "expert-ppt",
        "model": "prov/ppt-model",
        "title": "2026 年度工作汇报",
        "year": 2026,
        "templateId": 7,
        "datasets": ["daily_by_project", "ledger"],
        "extra": "保持简洁",
        "author": "刘世豪",
        "pages": 18,
        "username": "mallory",
        "userId": 999,
    }


def test_prepare_report_preview_is_local_and_contains_full_prompt(monkeypatch, tmp_path):
    monkeypatch.setenv("OCTOP_PREVIEW_TTL", "37")
    _patch_sources(monkeypatch, tmp_path)
    _forbid_octop_network(monkeypatch)
    threads = _install_thread_spy(monkeypatch)

    res = asyncio.run(octop.octop_prepare(_report_body(), USER))

    assert res["code"] == 0
    p = res["data"]
    assert p["kind"] == "report"
    assert p["previewId"] and len(p["previewId"]) == 24
    assert p["promptChars"] == len(p["prompt"])
    assert "报告基础提示词" in p["prompt"]
    assert "period=2026-11" in p["prompt"]
    assert "template=template.pptx" in p["prompt"]
    assert "补充要求：突出交付成果" in p["prompt"]
    assert "参考模板：template.pptx" in p["prompt"]
    assert "outbox/report.docx" not in p["prompt"]
    assert "query_readonly" not in p["prompt"] and "self-controlled MCP" not in p["prompt"]
    assert "系统会把你的 Markdown 正文转换为真实的 Word 文档" in p["prompt"]
    assert p["dataDigest"] == DATA_MD
    assert p["dataDigestChars"] == len(DATA_MD)
    assert p["prompt"] != p["dataDigest"]
    assert p["template"] == {"id": 7, "name": "年度模板", "fileName": "template.pptx"}
    assert "src" not in p["template"]
    att = {a["type"]: a for a in p["attachments"]}
    assert att["data"]["name"] == "工作数据摘要"
    assert att["data"]["chars"] == len(DATA_MD)
    assert att["template"]["name"] == "template.pptx"
    assert "参考模板" in att["template"]["label"]
    assert p["ttlSeconds"] == 37
    assert p["expiresAt"] - p["createdAt"] == 37
    assert p["expiresAt"] > time.time()
    assert p["expertId"] == "expert-report"
    assert p["format"] == "docx"
    assert p["reportKind"] == "monthly"
    assert p["period"] == "2026-11"
    assert p["year"] == 2026
    assert "workHint" not in p

    # Preview is not a run: no task, no worker thread, no network call, no persisted task.
    assert octop.TASKS == {}
    assert threads == []
    assert not (Path(octop.TASK_DIR) / "*.json").parent.exists()
    preview_id = p["previewId"]
    with octop.SessionLocal() as db:
        row = db.query(AiPromptPreview).filter_by(preview_id=preview_id).one()
        assert row.user_id == 101 and row.used_at is None
        entry = row.snapshot["entry"]
        assert entry["ownerId"] == 101 and entry["ownerName"] == "alice"
        assert entry["used"] is False
        # Client-supplied identity is ignored; the server binds the current user.
        assert entry["payload"]["userId"] == 101 and entry["payload"]["username"] == "alice"
        assert entry["payload"]["format"] == "docx"
        assert entry["artifact"]["prompt"] == p["prompt"]
        assert entry["artifact"]["dataMd"] == p["dataDigest"]


def test_report_preview_passes_authenticated_user_and_exact_period_to_digest(monkeypatch, tmp_path):
    _patch_sources(monkeypatch, tmp_path)
    seen = []

    def probe(db, user, codes, year, period=""):
        seen.append((user, year, period, list(codes)))
        return DATA_MD

    monkeypatch.setattr(octop, "_build_digest", probe)
    body = _report_body()
    body.update({"reportKind": "weekly", "period": "2026-12-21 ~ 2026-12-27"})
    res = asyncio.run(octop.octop_prepare(body, USER))
    assert res["code"] == 0
    assert seen == [(USER, 2026, "2026-12-21 ~ 2026-12-27", ["daily_by_project", "ledger"])]
    assert res["data"]["dataDigest"] == DATA_MD
    assert res["code"] == 0 and octop.TASKS == {}


def test_prepare_ppt_preview_builds_runtime_outline_prompt_without_running(monkeypatch, tmp_path):
    _patch_sources(monkeypatch, tmp_path)
    _forbid_octop_network(monkeypatch)
    threads = _install_thread_spy(monkeypatch)

    res = asyncio.run(octop.octop_prepare(_ppt_body(), USER))

    assert res["code"] == 0
    p = res["data"]
    assert p["kind"] == "ppt" and p["format"] == "pptx"
    assert p["promptChars"] == len(p["prompt"])
    prompt = p["prompt"]
    # 预览展示的是确认后发给 Self octop-harness 的大纲提示词，而不是旧 Octop 工作目录提示词。
    assert "资深研发汇报专家" in prompt
    assert "只输出 JSON" in prompt
    assert "【模板结构】" in prompt and "1. 封面" in prompt and "年度工作汇报" in prompt
    assert "【数据摘要】" in prompt and "123.4" in prompt and "Alpha" in prompt
    assert "【额外要求】保持简洁" in prompt
    assert "template=inbox/template.pptx" not in prompt
    assert "outbox/result.pptx" not in prompt
    assert "self-controlled MCP" not in prompt
    assert "workHint" not in p
    assert p["dataDigest"] == DATA_MD
    assert p["template"] == {"id": 7, "name": "年度模板", "fileName": "template.pptx"}
    assert p["expertId"] == "expert-ppt" and p["model"] == "prov/ppt-model"
    assert octop.TASKS == {} and threads == []
    with octop.SessionLocal() as db:
        row = db.query(AiPromptPreview).filter_by(preview_id=p["previewId"]).one()
        entry = row.snapshot["entry"]
        assert row.used_at is None
        assert entry["artifact"]["prompt"] == prompt
        assert entry["artifact"]["dataMd"] == DATA_MD
        assert entry["ownerId"] == 101 and entry["ownerName"] == "alice"
        assert entry["payload"]["userId"] == 101 and entry["payload"]["username"] == "alice"
        assert entry["payload"]["pages"] == 18 and entry["payload"]["author"] == "刘世豪"


def test_confirm_rejects_missing_expired_and_foreign_previews(monkeypatch, tmp_path):
    _patch_sources(monkeypatch, tmp_path)
    threads = _install_thread_spy(monkeypatch)

    r = asyncio.run(octop.octop_confirm({}, USER))
    assert r["code"] == 4000 and "previewId" in r["message"]
    r = asyncio.run(octop.octop_confirm({"previewId": "does-not-exist", "previewHash": "x"}, USER))
    assert r["code"] == 4004

    p1 = asyncio.run(octop.octop_prepare(_report_body(), USER))["data"]
    with octop.SessionLocal() as db:
        row1 = db.query(AiPromptPreview).filter_by(preview_id=p1["previewId"]).one()
        row1.expires_at = datetime.now() - timedelta(seconds=1)
        db.commit()
    r = asyncio.run(octop.octop_confirm({"previewId": p1["previewId"], "previewHash": p1["previewHash"]}, USER))
    assert r["code"] == 4004 and "过期" in r["message"]

    p2 = asyncio.run(octop.octop_prepare(_report_body(), USER))["data"]
    r = asyncio.run(octop.octop_confirm({"previewId": p2["previewId"], "previewHash": p2["previewHash"]}, OTHER))
    assert r["code"] == 4030
    with octop.SessionLocal() as db:
        assert db.query(AiPromptPreview).filter_by(preview_id=p2["previewId"]).one().used_at is None
    assert octop.TASKS == {} and threads == []


@pytest.mark.parametrize(("kind", "body_factory", "worker_name", "expected_model"), [
    ("report", _report_body, "_run_report_runtime", "report-model"),
    ("ppt", _ppt_body, "_run_ppt_runtime", "ppt-model"),
])
def test_confirm_once_starts_worker_with_same_frozen_prompt_and_data(
    monkeypatch, tmp_path, kind, body_factory, worker_name, expected_model
):
    _patch_sources(monkeypatch, tmp_path)
    plan_calls = _patch_runtime_plans(monkeypatch)
    threads = _install_thread_spy(monkeypatch)
    preview = asyncio.run(octop.octop_prepare(body_factory(), USER))["data"]

    res = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"], "previewHash": preview["previewHash"]}, USER))

    assert res["code"] == 0
    tid = res["data"]["taskId"]
    assert res["data"]["id"] == tid and tid
    assert len(threads) == 1 and threads[0].started is True
    # 预览只解析一次服务商/模型供确认；确认时再解析一次。顶层 model 仍保留请求的模型引用。
    assert plan_calls == [(kind, preview["model"]), (kind, preview["model"])]
    assert preview["providerName"] == "prov"
    assert preview["resolvedModel"] == expected_model
    th = threads[0]
    assert th.target is getattr(octop, worker_name)
    assert th.kwargs.get("daemon") is True
    worker_tid, payload = th.kwargs["args"]
    assert worker_tid == tid
    prep = payload["_prepared"]
    assert prep["prompt"] == preview["prompt"]
    assert prep["dataMd"] == preview["dataDigest"]
    assert prep["template"]["fileName"] == "template.pptx"
    assert payload["userId"] == 101 and payload["username"] == "alice"
    assert payload["expertId"] == preview["expertId"]
    assert payload["_runtime"] == {
        "providerId": 1,
        "providerName": "prov",
        "model": expected_model,
        "requestedModel": preview["model"],
    }
    task = octop.TASKS[tid]
    assert task["status"] == "running" and task["finished"] is False
    assert task["engine"] == "octop-harness"
    assert task["providerId"] == 1 and task["providerName"] == "prov"
    assert task["model"] == expected_model and task["requestedModel"] == preview["model"]
    assert task["prompt"] == preview["prompt"]
    assert task["userId"] == 101
    if kind == "ppt":
        assert task["format"] == "pptx" and task["mode"] == "octop"
    else:
        assert task["format"] == "docx"
    with octop.SessionLocal() as db:
        row = db.query(AiPromptPreview).filter_by(preview_id=preview["previewId"]).one()
        assert row.used_at is not None

    # A preview is one-shot: confirm again is a friendly error, with no second task/thread.
    again = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"], "previewHash": preview["previewHash"]}, USER))
    assert again["code"] == 4009 and ("重复" in again["message"] or "已发送过" in again["message"])
    assert len(octop.TASKS) == 1 and len(threads) == 1


@pytest.mark.parametrize(("kind", "body_factory", "worker_name"), [
    ("report", _report_body, "_run_report_runtime"),
    ("ppt", _ppt_body, "_run_ppt_runtime"),
])
def test_confirmed_worker_consumes_frozen_prompt_and_digest(
    monkeypatch, tmp_path, kind, body_factory, worker_name
):
    _patch_sources(monkeypatch, tmp_path)
    _patch_runtime_plans(monkeypatch)
    threads = _install_thread_spy(monkeypatch)
    preview = asyncio.run(octop.octop_prepare(body_factory(), USER))["data"]
    res = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"], "previewHash": preview["previewHash"]}, USER))
    assert res["code"] == 0
    tid, payload = threads[0].kwargs["args"]

    # 只运行到 Self runtime 边界：不启动真实 ticker，也不发任何网络请求。
    monkeypatch.setattr(octop, "_start_ticker", lambda task_id: None)
    monkeypatch.setattr(octop, "SessionLocal", _WorkerSession)
    captured = []

    async def stop_runtime(**kwargs):
        captured.append(kwargs)
        raise _StopAfterPrompt()
        yield  # pragma: no cover

    monkeypatch.setattr(ai_runtime, "run_runtime_agent_events", stop_runtime)
    # 确认之后任何提示词/摘要重算都是回归：worker 只能用 _prepared 里冻结的内容。
    def boom(*args, **kwargs):
        raise AssertionError("frozen preview prompt/digest was recomputed")

    monkeypatch.setattr(octop, "_build_digest", boom)
    monkeypatch.setattr(octop, "_compose_report_prompt", boom)
    monkeypatch.setattr(octop, "_ppt_runtime_preview_outline_prompt", boom)

    with pytest.raises(_StopAfterPrompt):
        getattr(octop, worker_name)(tid, payload)

    assert len(captured) == 1
    call = captured[0]
    if kind == "report":
        # R5 的第一步是 S2 大纲生成：冻结的确认提示词必须原样嵌入提示，
        # 不得重新拼装/改写，但最外层 user 消息已追加结构化的提纲指令。
        outline_prompt = call["messages"][-1]["content"]
        assert preview["prompt"] in outline_prompt
        assert "结构化大纲" in outline_prompt or "targetChars" in outline_prompt
        assert call["user_content"] == outline_prompt
    else:
        assert call["messages"][-1] == {"role": "user", "content": preview["prompt"]}
        assert call["user_content"] == preview["prompt"]
    assert preview["dataDigest"] in call["messages"][0]["content"]
    assert call["user_id"] == 101 and call["conversation_id"] == 1
    assert call["model"] == ("report-model" if kind == "report" else "ppt-model")
    assert octop.TASKS[tid]["prompt"] == preview["prompt"]
    assert octop.TASKS[tid]["engine"] == "octop-harness"


def test_progress_and_heartbeat_refresh_persisted_heartbeat_avoid_false_stale(monkeypatch):
    tid = "hb-live-0001"
    old = time.time() - 500
    t = {
        "id": tid,
        "userId": USER.id,
        "username": USER.username,
        "status": "running",
        "engine": "octop-harness",
        "kind": "report",
        "steps": [],
        "output": None,
        "error": None,
        "start": old,
        "updated": old,
        "heartbeatAt": old,
        "partialChars": 0,
        "finished": False,
    }
    octop.TASKS[tid] = t
    task_file = Path(octop.TASK_DIR) / (tid + ".json")

    octop._progress(tid, "正在处理")
    assert t["updated"] > old + 400
    assert t["heartbeatAt"] == t["updated"]
    assert any(s["title"].startswith("进度") for s in t["steps"])
    assert any("已收到 0 字" in s["detail"] for s in t["steps"])
    disk = json.loads(task_file.read_text(encoding="utf-8"))
    assert disk["heartbeatAt"] == t["heartbeatAt"] and disk["updated"] == t["updated"]
    data = asyncio.run(octop.octop_task(tid, db=_DummySession(), user=USER))["data"]
    assert data["status"] == "running" and data["finished"] is False

    # Simulated backend restart: memory is empty, the persisted heartbeat is fresh enough.
    octop.TASKS.pop(tid)
    data = asyncio.run(octop.octop_task(tid, db=_DummySession(), user=USER))["data"]
    assert data["status"] == "running" and data["finished"] is False
    t = octop.TASKS[tid]

    old = time.time() - 500
    t["updated"] = old
    t["heartbeatAt"] = old
    t["partialChars"] = 4321
    octop._progress(tid, "模型流式输出中")
    assert t["updated"] > old + 400
    assert t["heartbeatAt"] == t["updated"]
    disk = json.loads(task_file.read_text(encoding="utf-8"))
    assert disk["partialChars"] == 4321 and disk["heartbeatAt"] > old + 400
    progress_steps = [s for s in t["steps"] if s["title"].startswith("进度")]
    assert progress_steps and "4321 字" in progress_steps[-1]["detail"]
    assert "模型流式输出中" in progress_steps[-1]["detail"]
    data = asyncio.run(octop.octop_task(tid, db=_DummySession(), user=USER))["data"]
    assert data["status"] == "running" and data["partialChars"] == 4321


def test_stale_detection_still_fails_old_tasks_and_terminal_state_is_sticky(monkeypatch):
    tid = "hb-stale-0002"
    old = time.time() - 500
    Path(octop.TASK_DIR).mkdir(parents=True, exist_ok=True)
    task_file = Path(octop.TASK_DIR) / (tid + ".json")
    task_file.write_text(
        json.dumps({
            "id": tid,
            "userId": USER.id,
            "username": USER.username,
            "status": "running",
            "engine": "octop-harness",
            "steps": [],
            "output": None,
            "error": None,
            "start": old,
            "updated": old,
            "heartbeatAt": old,
            "partialChars": 123,
            "finished": False,
        }),
        encoding="utf-8",
    )

    # No live TASKS entry: this is the restart/stale-on-disk path.
    data = asyncio.run(octop.octop_task(tid, db=_DummySession(), user=USER))["data"]
    assert data["status"] == "failed" and data["finished"] is True
    assert "任务已中断" in data["error"]
    assert data["steps"][-1]["title"] == "任务中断"
    disk = json.loads(task_file.read_text(encoding="utf-8"))
    assert disk["status"] == "failed" and disk["finished"] is True

    t = octop.TASKS[tid]
    before = (t["status"], t["error"], t["finished"], t["updated"], len(t["steps"]))
    octop._progress(tid)
    after = (t["status"], t["error"], t["finished"], t["updated"], len(t["steps"]))
    assert after == before
    assert t["partialChars"] == 123
    data = asyncio.run(octop.octop_task(tid, db=_DummySession(), user=USER))["data"]
    assert data["status"] == "failed" and data["finished"] is True


def test_finished_task_not_overwritten_by_late_ticker(monkeypatch):
    tid = "hb-done-0003"
    now = time.time()
    t = {
        "id": tid,
        "userId": USER.id,
        "username": USER.username,
        "status": "running",
        "engine": "octop-harness",
        "steps": [],
        "output": None,
        "error": None,
        "start": now,
        "updated": now,
        "heartbeatAt": now,
        "partialChars": 0,
        "finished": False,
    }
    octop.TASKS[tid] = t

    octop._finish(tid, ok=True, error=None)
    assert t["status"] == "done" and t["finished"] is True
    snapshot = (t["status"], t["finished"], t["updated"], len(t["steps"]))

    # A ticker/progress callback that was already in flight must become a no-op.
    octop._progress(tid)
    assert (t["status"], t["finished"], t["updated"], len(t["steps"])) == snapshot
    assert t["partialChars"] == 0
    disk = json.loads((Path(octop.TASK_DIR) / (tid + ".json")).read_text(encoding="utf-8"))
    assert disk["status"] == "done" and disk["finished"] is True
    data = asyncio.run(octop.octop_task(tid, db=_DummySession(), user=USER))["data"]
    assert data["status"] == "done" and data["finished"] is True
