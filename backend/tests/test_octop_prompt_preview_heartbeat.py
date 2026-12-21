"""Regression tests for two-phase Octop prompt preview and heartbeat persistence.

No real Octop call is made: network helpers are forbidden during prepare, and
worker threads are replaced by spies or stopped before contacting Octop.
"""
import asyncio
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.api.v1 import octop_ppt as octop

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

    def close(self):
        pass


@pytest.fixture(autouse=True)
def _isolate_state(monkeypatch, tmp_path):
    monkeypatch.setattr(octop, "TASKS", {})
    monkeypatch.setattr(octop, "_PREVIEWS", {})
    monkeypatch.setattr(octop, "TASK_DIR", str(tmp_path / "tasks"))
    monkeypatch.setattr(octop, "AGENTS_DIR", str(tmp_path / "agents"))
    monkeypatch.setattr(octop, "SessionLocal", _DummySession)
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

    def fake_digest(db, user, codes, year):
        assert codes and year
        return DATA_MD

    def fake_prompt(key):
        if key == "ppt_octop":
            return "PPT 基础提示词 work={work} template={template} data={data_hint} pages={pages} extra={extra}"
        return "报告基础提示词 period={period} template={template}"

    monkeypatch.setattr(octop, "_build_digest", fake_digest)
    monkeypatch.setattr(octop, "_prompt_lib", fake_prompt)
    monkeypatch.setattr(octop, "_resolve_template_info", lambda raw: dict(tpl_info))
    return tpl_info


def _forbid_octop_network(monkeypatch):
    def forbid(name):
        def _raise(*args, **kwargs):
            raise AssertionError("prepare must not call " + name)

        return _raise

    for name in ("mint_token", "ensure_agent", "octop_post", "octop_get", "_chat", "_send_turn", "_drive", "_drive_text"):
        monkeypatch.setattr(octop, name, forbid(name))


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
    assert "inbox/template.pptx" in p["prompt"]
    assert "outbox/report.docx" in p["prompt"]
    assert p["dataDigest"] == DATA_MD
    assert p["dataDigestChars"] == len(DATA_MD)
    assert p["prompt"] != p["dataDigest"]
    assert p["template"] == {"id": 7, "name": "年度模板", "fileName": "template.pptx"}
    assert "src" not in p["template"]
    att = {a["type"]: a for a in p["attachments"]}
    assert att["data"]["name"] == "inbox/data.md"
    assert att["data"]["chars"] == len(DATA_MD)
    assert att["template"]["name"] == "inbox/template.pptx"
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
    entry = octop._PREVIEWS[preview_id]
    assert entry["ownerId"] == 101 and entry["ownerName"] == "alice"
    assert entry["used"] is False
    # Client-supplied identity is ignored; the server binds the current user.
    assert entry["payload"]["userId"] == 101 and entry["payload"]["username"] == "alice"
    assert entry["payload"]["format"] == "docx"
    assert entry["artifact"]["prompt"] == p["prompt"]
    assert entry["artifact"]["dataMd"] == p["dataDigest"]


def test_prepare_ppt_preview_uses_relative_workdir_and_reviewable_payload(monkeypatch, tmp_path):
    _patch_sources(monkeypatch, tmp_path)
    _forbid_octop_network(monkeypatch)
    threads = _install_thread_spy(monkeypatch)

    res = asyncio.run(octop.octop_prepare(_ppt_body(), USER))

    assert res["code"] == 0
    p = res["data"]
    assert p["kind"] == "ppt" and p["format"] == "pptx"
    assert p["promptChars"] == len(p["prompt"])
    assert "work=" + octop._PPT_WORK_LABEL in p["prompt"]
    assert "当前专家 agent 的工作目录" in p["prompt"]
    assert "/data/.octop/agents/" not in p["prompt"]
    assert "template=inbox/template.pptx" in p["prompt"]
    assert "extra=保持简洁" in p["prompt"]
    assert "outbox/result.pptx" in p["prompt"]
    assert "self-controlled MCP" in p["prompt"]
    assert p["workHint"] == octop._PPT_WORK_LABEL
    assert p["dataDigest"] == DATA_MD
    assert p["template"] == {"id": 7, "name": "年度模板", "fileName": "template.pptx"}
    assert p["expertId"] == "expert-ppt" and p["model"] == "prov/ppt-model"
    assert octop.TASKS == {} and threads == []
    entry = octop._PREVIEWS[p["previewId"]]
    assert entry["payload"]["userId"] == 101 and entry["payload"]["username"] == "alice"
    assert entry["payload"]["pages"] == 18 and entry["payload"]["author"] == "刘世豪"


def test_confirm_rejects_missing_expired_and_foreign_previews(monkeypatch, tmp_path):
    _patch_sources(monkeypatch, tmp_path)
    threads = _install_thread_spy(monkeypatch)

    r = asyncio.run(octop.octop_confirm({}, USER))
    assert r["code"] == 4000 and "previewId" in r["message"]
    r = asyncio.run(octop.octop_confirm({"previewId": "does-not-exist"}, USER))
    assert r["code"] == 4004

    p1 = asyncio.run(octop.octop_prepare(_report_body(), USER))["data"]
    entry1 = octop._PREVIEWS[p1["previewId"]]
    entry1["expiresAt"] = time.time() - 1
    r = asyncio.run(octop.octop_confirm({"previewId": p1["previewId"]}, USER))
    assert r["code"] == 4004 and "过期" in r["message"]
    assert p1["previewId"] not in octop._PREVIEWS

    p2 = asyncio.run(octop.octop_prepare(_report_body(), USER))["data"]
    r = asyncio.run(octop.octop_confirm({"previewId": p2["previewId"]}, OTHER))
    assert r["code"] == 4030
    assert octop._PREVIEWS[p2["previewId"]]["used"] is False
    assert octop.TASKS == {} and threads == []


@pytest.mark.parametrize(("kind", "body_factory", "worker_name"), [
    ("report", _report_body, "_run_report"),
    ("ppt", _ppt_body, "_run"),
])
def test_confirm_once_starts_worker_with_same_frozen_prompt_and_data(monkeypatch, tmp_path, kind, body_factory, worker_name):
    _patch_sources(monkeypatch, tmp_path)
    threads = _install_thread_spy(monkeypatch)
    preview = asyncio.run(octop.octop_prepare(body_factory(), USER))["data"]

    res = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"]}, USER))

    assert res["code"] == 0
    tid = res["data"]["taskId"]
    assert res["data"]["id"] == tid and tid
    assert len(threads) == 1 and threads[0].started is True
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
    task = octop.TASKS[tid]
    assert task["status"] == "running" and task["finished"] is False
    assert task["prompt"] == preview["prompt"]
    assert task["userId"] == 101
    entry = octop._PREVIEWS[preview["previewId"]]
    assert entry["used"] is True and entry["taskId"] == tid

    # A preview is one-shot: confirm again is a friendly error, with no second task/thread.
    again = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"]}, USER))
    assert again["code"] == 4009 and "重复" in again["message"]
    assert len(octop.TASKS) == 1 and len(threads) == 1


@pytest.mark.parametrize(("kind", "body_factory"), [("report", _report_body), ("ppt", _ppt_body)])
def test_confirmed_worker_consumes_frozen_prompt_and_digest(monkeypatch, tmp_path, kind, body_factory):
    _patch_sources(monkeypatch, tmp_path)
    threads = _install_thread_spy(monkeypatch)
    preview = asyncio.run(octop.octop_prepare(body_factory(), USER))["data"]
    res = asyncio.run(octop.octop_confirm({"previewId": preview["previewId"]}, USER))
    assert res["code"] == 0
    tid, payload = threads[0].kwargs["args"]

    # Do not start a real ticker or contact Octop: only exercise the frozen-input setup.
    monkeypatch.setattr(octop, "_start_ticker", lambda task_id: None)
    agent_id = "aid-" + kind
    monkeypatch.setattr(
        octop,
        "ensure_agent",
        lambda expert: {"agent_id": agent_id, "name": "测试专家", "expert_id": expert, "config": {}},
    )
    monkeypatch.setattr(octop, "mint_token", lambda *a, **k: "test-token")
    monkeypatch.setattr(octop, "octop_post", lambda *a, **k: {"thread_id": "thread-test"})
    seen = {}

    if kind == "report":
        async def stop_drive(agent, prompt, task_id, outbox, model=""):
            seen["prompt"] = prompt
            raise _StopAfterPrompt()

        monkeypatch.setattr(octop, "_drive_text", stop_drive)
        with pytest.raises(_StopAfterPrompt):
            octop._run_report(tid, payload)
    else:
        async def stop_drive(agent, prompt, task_id, on_frame, target, model=""):
            seen["prompt"] = prompt
            raise _StopAfterPrompt()

        monkeypatch.setattr(octop, "_drive", stop_drive)
        with pytest.raises(_StopAfterPrompt):
            octop._run(tid, payload)

    inbox = Path(octop.AGENTS_DIR) / agent_id / "inbox"
    assert seen["prompt"] == preview["prompt"]
    assert (inbox / "data.md").read_text(encoding="utf-8") == preview["dataDigest"]
    assert (inbox / "template.pptx").read_bytes() == TEMPLATE_BYTES
    assert octop.TASKS[tid]["prompt"] == preview["prompt"]
    if kind == "report":
        assert (inbox / "task.md").read_text(encoding="utf-8") == preview["prompt"]


def test_progress_and_heartbeat_refresh_persisted_heartbeat_avoid_false_stale(monkeypatch):
    tid = "hb-live-0001"
    old = time.time() - 500
    t = {
        "id": tid,
        "userId": USER.id,
        "username": USER.username,
        "status": "running",
        "steps": [],
        "output": None,
        "error": None,
        "start": old,
        "updated": old,
        "heartbeatAt": old,
        "frames": 0,
        "finished": False,
    }
    octop.TASKS[tid] = t
    task_file = Path(octop.TASK_DIR) / (tid + ".json")

    octop._progress(tid, "正在处理")
    assert t["updated"] > old + 400
    assert t["heartbeatAt"] == t["updated"]
    assert any(s["title"].startswith("进度") for s in t["steps"])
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
    octop._heartbeat(tid, 321)
    assert t["frames"] == 321
    disk = json.loads(task_file.read_text(encoding="utf-8"))
    assert disk["frames"] == 321 and disk["heartbeatAt"] > old + 400
    assert any("321 帧" in s["title"] for s in t["steps"])
    data = asyncio.run(octop.octop_task(tid, db=_DummySession(), user=USER))["data"]
    assert data["status"] == "running" and data["frames"] == 321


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
            "steps": [],
            "output": None,
            "error": None,
            "start": old,
            "updated": old,
            "heartbeatAt": old,
            "frames": 3,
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
    octop._heartbeat(tid, 999)
    after = (t["status"], t["error"], t["finished"], t["updated"], len(t["steps"]))
    assert after == before
    assert t["frames"] == 3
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
        "steps": [],
        "output": None,
        "error": None,
        "start": now,
        "updated": now,
        "heartbeatAt": now,
        "frames": 0,
        "finished": False,
    }
    octop.TASKS[tid] = t

    octop._finish(tid, ok=True, error=None)
    assert t["status"] == "done" and t["finished"] is True
    snapshot = (t["status"], t["finished"], t["updated"], len(t["steps"]))

    # A ticker/progress callback that was already in flight must become a no-op.
    octop._progress(tid)
    octop._heartbeat(tid, 777)
    assert (t["status"], t["finished"], t["updated"], len(t["steps"])) == snapshot
    assert t["frames"] == 0
    disk = json.loads((Path(octop.TASK_DIR) / (tid + ".json")).read_text(encoding="utf-8"))
    assert disk["status"] == "done" and disk["finished"] is True
    data = asyncio.run(octop.octop_task(tid, db=_DummySession(), user=USER))["data"]
    assert data["status"] == "done" and data["finished"] is True
