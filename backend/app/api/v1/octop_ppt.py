"""用 octop 的专家 agent 生成 PPT。

思路：不重新实现一遍排版引擎，而是把「模板 + 数据」放进 octop agent 的工作目录，
用它的对话通道（WebSocket）让专家 agent 用内置 powerpoint 技能产出 pptx，
再把产物导回本系统（我的 PPT / 在线预览 / 下载）。

配置（docker-compose.server.yml）：
  OCTOP_URL              默认 http://octop:8088
  OCTOP_JWT_SECRET_B64   octop 的 HS256 签名密钥（base64），用于签发服务令牌
  OCTOP_USER_ID          以哪个 octop 用户身份调用，默认 1（admin）
  OCTOP_AGENTS_DIR       octop agent 工作目录挂载点，默认 /octop-agents
  OCTOP_EXPERT           默认专家模板 id，默认 drcnet-report
"""
from __future__ import annotations

import asyncio
import base64
import glob
import hashlib
import hmac
import io
import json
import re
import os
import shutil
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Body, Depends, Query

from app.core.database import get_db
from app.core.deps import get_current_user

from app.core.database import SessionLocal
from app.core.perms import is_superuser, require_perm
from app.models.ai import AiArtifact, AiConversation, AiDocumentUsage, AiExpert, AiProvider
from app.models.biz import BizPptDoc, BizPptTemplate
from app.models.user import User
from app.utils.response import fail_response, success_response
from app.core.report_files import (
    collect_outbox_media,
    format_instruction,
    render_fallback_file,
    safe_file_name,
    save_report_file,
    wait_outbox_artifact,
)

router = APIRouter()

OCTOP_URL = os.getenv("OCTOP_URL", "http://octop:8088").rstrip("/")
OCTOP_SECRET_B64 = os.getenv("OCTOP_JWT_SECRET_B64", "")
OCTOP_UID = int(os.getenv("OCTOP_USER_ID", "1"))
AGENTS_DIR = os.getenv("OCTOP_AGENTS_DIR", "/octop-agents")
OCTOP_DB = os.getenv("OCTOP_DB", "/octop-data/octop.db")
DEFAULT_EXPERT = os.getenv("OCTOP_EXPERT", "drcnet-report")
TASKS: Dict[str, Dict[str, Any]] = {}
# 任务字典会被多个线程同时改：worker、进度 ticker、心跳回调、以及查询接口的 stale 检测
_TASKS_LOCK = threading.RLock()


TASK_DIR = os.environ.get("OCTOP_TASK_DIR") or "/app/uploads/ppt-tasks"


def _save_task(tid: str) -> None:
    """任务落盘：后端重启后历史步骤仍然可看；同时刷新真实心跳时间。"""
    with _TASKS_LOCK:
        t = TASKS.get(tid)
        if not t:
            return
        now = time.time()
        t["updated"] = now
        t["heartbeatAt"] = now
        try:
            os.makedirs(TASK_DIR, exist_ok=True)
            path = os.path.join(TASK_DIR, f"{tid}.json")
            # 不同线程同时保存时不能共用同一个 .tmp，否则可能把半成品换上去
            tmp = f"{path}.{threading.get_ident()}.tmp"
            with io.open(tmp, "w", encoding="utf-8") as fp:
                json.dump(t, fp, ensure_ascii=False, default=str)
            os.replace(tmp, path)
        except Exception:  # noqa: BLE001
            pass


def _load_task(tid: str) -> Optional[Dict[str, Any]]:
    path = os.path.join(TASK_DIR, f"{tid}.json")
    if not os.path.exists(path):
        return None
    try:
        with io.open(path, encoding="utf-8") as fp:
            return json.load(fp)
    except Exception:  # noqa: BLE001
        return None


def _mcp_audit_steps(tid: str) -> None:
    """把本轮任务时间窗内 self-controlled MCP 的工具调用（biz_ai_task mode='mcp' 审计行）回填成步骤"""
    t = TASKS.get(tid)
    if not t:
        return
    started = float(t.get("start") or 0)
    if not started:
        return
    from datetime import datetime as _dt

    _db = None
    try:
        from sqlalchemy import text as _text

        _db = SessionLocal()
        rows = _db.execute(
            _text(
                "select kind, status, content, create_time from biz_ai_task "
                "where mode = 'mcp' and create_time >= :st order by id asc limit 80"
            ),
            {"st": _dt.fromtimestamp(started - 1)},
        ).mappings().all()
    except Exception:  # noqa: BLE001
        rows = []
    finally:
        try:
            _db and _db.close()
        except Exception:  # noqa: BLE001
            pass
    if not rows:
        return
    seen = t.get("mcpSeen") or []
    seen_set = set(seen)
    added = 0
    for r in rows:
        name = str(r.get("kind") or "tool")
        ct = str(r.get("create_time") or "")
        key = f"{name}|{ct}"
        if key in seen_set:
            continue
        seen_set.add(key)
        seen.append(key)
        ok = str(r.get("status") or "") == "done"
        detail = str(r.get("content") or "")
        if detail == "ok":
            detail = "调用成功"
        _step(tid, f"MCP · {name}", "ok" if ok else "err", detail[:200])
        added += 1
    t["mcpSeen"] = seen[-300:]
    if added:
        _save_task(tid)


def _finish(tid: str, ok: bool = True, error: Optional[str] = None) -> None:
    """收尾：状态置 done/failed，供前端轮询"""
    try:
        _mcp_audit_steps(tid)
    except Exception:  # noqa: BLE001
        pass
    with _TASKS_LOCK:
        t = TASKS.get(tid)
        if not t:
            return
        now = time.time()
        t["status"] = "done" if ok else "failed"
        t["error"] = error
        t["end"] = now
        t["cost"] = round(now - float(t.get("start") or now), 1)
        # 之前这里漏了 finished → 报告任务 done 后 ticker 仍无限循环，还可能补进度步骤
        t["finished"] = True
        t["finishedAt"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _save_task(tid)


def _b64u(raw: bytes) -> bytes:
    return base64.urlsafe_b64encode(raw).rstrip(b"=")


_PV_CACHE: Dict[str, int] = {}


def _raw_token(pv: int, mfa_v: int = 0, exp_seconds: int = 3600) -> str:
    header = _b64u(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    now = int(time.time())
    payload = _b64u(
        json.dumps(
            {
                "sub": str(OCTOP_UID),
                "purpose": "access",
                "iat": now,
                "exp": now + exp_seconds,
                "mfa_version": mfa_v,
                "password_version": pv,
            },
            separators=(",", ":"),
        ).encode()
    )
    signing = header + b"." + payload
    sig = _b64u(hmac.new(base64.b64decode(OCTOP_SECRET_B64), signing, hashlib.sha256).digest())
    return (signing + b"." + sig).decode()


def _probe_pv() -> int:
    """octop 改过密码后 password_version 会变；试几个值找出能用的（结果缓存）。"""
    cached = _PV_CACHE.get("pv")
    if cached is not None:
        return cached
    import httpx as _httpx

    for pv in range(0, 10):
        try:
            r = _httpx.get(
                OCTOP_URL + "/api/agents",
                headers={"Authorization": "Bearer " + _raw_token(pv)},
                timeout=8,
            )
            if r.status_code == 200:
                _PV_CACHE["pv"] = pv
                return pv
        except Exception:  # noqa: BLE001
            continue
    return 0


def mint_token(exp_seconds: int = 3600) -> str:
    if not OCTOP_SECRET_B64:
        raise RuntimeError("未配置 OCTOP_JWT_SECRET_B64")
    return _raw_token(_probe_pv(), 0, exp_seconds)


def _headers() -> Dict[str, str]:
    return {"Authorization": "Bearer " + mint_token()}


def octop_get(path: str, timeout: float = 30.0) -> Any:
    with httpx.Client(timeout=timeout) as c:
        r = c.get(OCTOP_URL + path, headers=_headers())
        r.raise_for_status()
        return r.json()


def octop_post(path: str, body: Dict[str, Any], timeout: float = 60.0) -> Any:
    with httpx.Client(timeout=timeout) as c:
        r = c.post(OCTOP_URL + path, headers=_headers(), json=body)
        r.raise_for_status()
        return r.json()


def _step(tid: str, title: str, status: str = "ok", detail: str = "") -> None:
    with _TASKS_LOCK:
        t = TASKS.get(tid)
        if not t:
            return
        t["steps"].append(
            {
                "key": f"s{len(t['steps'])}",
                "title": title,
                "status": status,
                "detail": detail,
                "at": time.strftime("%H:%M:%S"),
            }
        )
        # 注意：updated 只能是 epoch 数字，之前先写 "%H:%M:%S" 字符串再被 _save_task 覆盖很脆弱
        _save_task(tid)


def _agent_mode(agent: Dict[str, Any]) -> str:
    cfg = agent.get("config") or {}
    return str(cfg.get("conversation_mode") or "")


def _agents() -> List[Dict[str, Any]]:
    data = octop_get("/api/agents?limit=200")
    return data if isinstance(data, list) else (data.get("items") or [])


def ensure_agent(expert_id: str) -> Dict[str, Any]:
    """expertId 可以是 octop 专家预设 id，也可以是 "agent:<id>"（用户自己新建的专家）。

    默认每个任务新建一个 agent —— octop 的会话是绑在 agent 上的，新建 agent 才等于「新开一个会话」；
    想复用旧会话时设 OCTOP_REUSE_AGENT=1。
    """
    agents = _agents()
    if str(expert_id).startswith("agent:"):
        want = str(expert_id).split(":", 1)[1]
        for a in agents:
            if str(a.get("id")) == want:
                return a
        raise RuntimeError(f"octop 里找不到 agent {want}")
    if _reuse_agent():
        cand = [a for a in agents if a.get("expert_id") == expert_id]
        if cand:
            cand.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
            return cand[0]
    created = octop_post(f"/api/agents/from-expert/{expert_id}", {"display_name": "SC 报告助手 %d" % (int(time.time()) % 100000)})
    if isinstance(created, dict) and (created.get("id") or (created.get("agent") or {}).get("id")):
        created.setdefault("expert_id", expert_id)
        return created
    cand = [a for a in agents if a.get("expert_id") == expert_id]
    if cand:
        cand.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
        return cand[0]
    raise RuntimeError("新建 expert agent 失败：%s" % str(created)[:120])



PROMPT_KIND_CN = {
    "weekly": "周报",
    "monthly": "月报",
    "yearly": "年终总结",
    "述职": "述职报告",
    "ppt_octop": "述职 PPT（octop 专家）",
}


def _prompt_lib(key: str) -> str:
    """读「提示词管理」里用户改过的提示词（没改过则用内置默认，与 /report/prompts 同一份）。"""
    try:
        from app.api.v1.prompt import get_prompt_text
        dbp = SessionLocal()
        try:
            return (get_prompt_text(dbp, key) or "").strip()
        finally:
            dbp.close()
    except Exception:  # noqa: BLE001
        try:
            from app.api.v1.ai_task import DEFAULT_PROMPTS
            return (DEFAULT_PROMPTS.get(key) or "").strip()
        except Exception:  # noqa: BLE001
            return ""


def BUILD_FALLBACK_PROMPT(pages: int, work: str, has_tpl: bool, data_hint: str, output_hint: str, extra: str) -> str:
    from app.api.v1.ai_task import DEFAULT_PROMPTS

    tpl = DEFAULT_PROMPTS.get("ppt_octop") or ""
    text = (
        tpl.replace("{pages}", str(pages))
        .replace("{data_hint}", data_hint)
        .replace("{output_hint}", output_hint)
        .replace("{extra}", extra or "无")
    )
    return (
        text
        + f"\n\n【工作目录】{work}"
        + (
            "\n【模板】inbox/template.pptx —— 打开它，保留配色/版式/装饰图，只替换文字与图表内容"
            if has_tpl
            else "\n【模板】无，自行设计 16:9 版式"
        )
        + f"\n【额外要求】{extra or '无'}"
    )


def _collect_artifact(agent_id: str, since: float, tpl_path: str = "") -> str:
    """专家不一定写 outbox：把 agent 目录、/tmp、/root 下 3KB 以上、生成时间晚于任务开始的 pptx 兜回来"""
    roots = [
        os.path.join(AGENTS_DIR, agent_id),
        "/tmp",
        "/root",
        "/data",
    ]
    cands: List[tuple] = []
    for root in roots:
        try:
            for dirpath, _dirs, files in os.walk(root, topdown=True):
                if dirpath.count(os.sep) - root.count(os.sep) > 3:
                    _dirs[:] = []
                    continue
                for fn in files:
                    if not fn.lower().endswith((".pptx", ".ppt")):
                        continue
                    if fn.lower() in ("template.pptx",) or os.sep + "inbox" + os.sep in dirpath:
                        continue  # 绝不把投进去的模板当产物
                    fp = os.path.join(dirpath, fn)
                    try:
                        stt = os.stat(fp)
                    except OSError:
                        continue
                    if stt.st_size < 3000 or stt.st_mtime < since - 5:
                        continue
                    cands.append((stt.st_mtime, stt.st_size, fp))
        except Exception:  # noqa: BLE001
            continue
    if not cands:
        return ""
    cands.sort(key=lambda x: (x[0], x[1]), reverse=True)
    # 与模板同 md5 的直接排除（模板兜底是上一版最危险的假成功）
    tpl_md5 = ""
    if tpl_path and os.path.exists(tpl_path):
        try:
            import hashlib

            tpl_md5 = hashlib.md5(open(tpl_path, "rb").read()).hexdigest()
        except Exception:  # noqa: BLE001
            tpl_md5 = ""
    if tpl_md5:
        import hashlib as _h

        cands = [c for c in cands if _h.md5(open(c[2], "rb").read()).hexdigest() != tpl_md5]
    if not cands:
        return ""
    best = cands[0][2]
    outbox = _outbox(agent_id)
    try:
        os.makedirs(outbox, exist_ok=True)
        dest = os.path.join(outbox, "result.pptx")
        if os.path.abspath(best) != os.path.abspath(dest):
            shutil.copyfile(best, dest)
        return dest
    except Exception:  # noqa: BLE001
        return best


def _reuse_agent() -> bool:
    return str(os.environ.get("OCTOP_REUSE_AGENT", "0")).strip() in ("1", "true", "True")


def _new_agent(expert_id: str, label: str) -> Dict[str, Any]:
    """每个任务新建一个 agent：octop 的会话绑定在 agent 上，新建 agent 才是「新开一个会话」"""
    tag = "%s·%s" % (label[:14], int(time.time()) % 100000)
    r = _api("POST", "/experts/%s/to-agent" % expert_id, {"name": tag, "title": tag})
    if not isinstance(r, dict):
        raise RuntimeError("新建 expert agent 失败：%s" % str(r)[:120])
    aid = r.get("id") or r.get("agent_id") or (r.get("agent") or {}).get("id")
    if not aid:
        raise RuntimeError("新建 agent 没拿到 id：%s" % str(r)[:120])
    return {"id": str(aid), "name": r.get("name") or tag}


def _inbox(agent_id: str) -> str:
    d = os.path.join(AGENTS_DIR, agent_id, "inbox")
    os.makedirs(d, exist_ok=True)
    return d


def _outbox(agent_id: str) -> str:
    d = os.path.join(AGENTS_DIR, agent_id, "outbox")
    os.makedirs(d, exist_ok=True)
    return d


async def _chat(agent_id: str, text: str, tid: str, on_frame=None, model: str = "") -> List[Dict[str, Any]]:
    import websockets

    url = f"{OCTOP_URL.replace('http://', 'ws://').replace('https://', 'wss://')}/api/agents/{agent_id}/chat/ws?token={mint_token()}"
    frames: List[Dict[str, Any]] = []
    async with websockets.connect(url, max_size=16 * 1024 * 1024, ping_interval=20, ping_timeout=60) as ws:
        await ws.send(json.dumps({"type": "user_turn", "text": text, **({"default_model": model} if model else {})}, ensure_ascii=False))
        _last = time.time()
        while True:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=300)
                _last = time.time()
            except asyncio.TimeoutError:
                # 深度思考时可能很久没有帧：继续等（最多静默 2 小时），不要判成会话结束
                if time.time() - _last > 7200:
                    break
                continue
            try:
                d = json.loads(raw)
            except Exception:  # noqa: BLE001
                continue
            frames.append(d)
            if on_frame:
                try:
                    on_frame(d)
                except Exception:  # noqa: BLE001
                    pass
            if d.get("type") in ("done", "error"):
                break
    return frames


def _progress(tid: str, note: str = "") -> None:
    """每 20 秒刷新一次「进度」步骤：已用时长 + 帧数 + outbox 状态，保证界面一直有正向反馈。

    这个函数同时是长任务的心跳：即使步骤标题没变（原地更新），也必须刷新
    updated / heartbeatAt 并落盘 —— 否则 /ppt/octop/task/{tid} 的 4 分钟 stale 检测
    会把仍在正常工作的任务误判为中断。
    """
    with _TASKS_LOCK:
        t = TASKS.get(tid)
        if not t or t.get("finished"):
            return
        started = float(t.get("start") or time.time())
        el = int(time.time() - started)
        frames = int(t.get("frames") or 0)
        steps = t["steps"]
        title = f"进度 · 已 {el // 60} 分 {el % 60:02d} 秒"
        if t.get("engine") == "octop-harness":
            # 新引擎报告没有 Octop 的 WS 帧/outbox 目录，展示真实的流式字数。
            chars = int(t.get("partialChars") or 0)
            detail = f"octop-harness 运行中 · 已收到 {chars} 字" + (f" · {note}" if note else "")
        else:
            box = t.get("outbox") or ""
            files = 0
            if box and os.path.isdir(box):
                files = len([x for x in os.listdir(box) if x.lower().endswith((".pptx", ".ppt"))])
            detail = f"收到 {frames} 帧 · outbox {files} 个文件" + (f" · {note}" if note else "")
        if steps and steps[-1]["title"].startswith("进度"):
            steps[-1].update(title=title, at=time.strftime("%H:%M:%S"), detail=detail, status="ok")
        else:
            steps.append(
                {
                    "key": f"s{len(steps)}",
                    "title": title,
                    "status": "ok",
                    "detail": detail,
                    "at": time.strftime("%H:%M:%S"),
                }
            )
        _save_task(tid)  # 原地更新也要落盘并刷新心跳
    try:
        _mcp_audit_steps(tid)
    except Exception:  # noqa: BLE001
        pass


def _start_ticker(tid: str) -> None:
    """后台线程：不管 WS 有没有帧，都每 20 秒推进一次进度步骤"""
    import threading

    def _loop() -> None:
        while True:
            t = TASKS.get(tid)
            if not t or t.get("finished"):
                return
            try:
                _progress(tid)
            except Exception:  # noqa: BLE001
                pass
            time.sleep(20)

    threading.Thread(target=_loop, daemon=True).start()


def _heartbeat(tid: str, frames: int) -> None:
    """长任务给个「还在跑」的活口：同一条步骤原地更新，不刷屏；同时刷新真实心跳。"""
    with _TASKS_LOCK:
        t = TASKS.get(tid)
        if not t or t.get("finished"):
            return
        t["frames"] = int(frames)
        started = float(t.get("start") or time.time())
        mins = max(1, int((time.time() - started) / 60))
        title = f"octop 处理中 · 已 {mins} 分钟 · {frames} 帧"
        steps = t["steps"]
        detail = "专家在逐页分析模板并改写内容，页数越多越久（20 页约 10-20 分钟）"
        at = time.strftime("%H:%M:%S")
        if steps and steps[-1]["title"].startswith("octop 处理中"):
            steps[-1].update(title=title, at=at, detail=detail)
        else:
            steps.append({"key": f"s{len(steps)}", "title": title, "status": "ok", "detail": detail, "at": at})
        # 原地更新步骤后必须落盘：updated / heartbeatAt 是 stale 检测的依据
        _save_task(tid)


def _frame_step(d: Dict[str, Any]) -> Optional[str]:
    """WS 帧 → 可展示的步骤名：过滤中间件钩子，只留模型/工具/节点"""
    t = str(d.get("type") or "")
    node = str(d.get("node") or (d.get("data") or {}).get("node") or "" if isinstance(d.get("data"), dict) else "")
    low = node.lower()
    if t in ("user", "turn.started", "state_snapshot", "ping", "pong"):
        return None
    if "middleware" in low:
        return None
    if t == "state_update":
        if not node or node in ("model",):
            return "octop · 调用模型" if node == "model" else None
        return f"octop · {node.split('.')[0][:40]}"
    if t.startswith("tool"):
        data = d.get("data") if isinstance(d.get("data"), dict) else {}
        name = data.get("name") or d.get("name") or t
        return f"octop · 工具 {str(name)[:40]}"
    return None


async def _wait_outbox(path: str, timeout: int = 2700) -> bool:
    """边聊边等产物：文件出现且 3 秒内体积稳定就算完成"""
    deadline = time.time() + timeout
    last_size, stable = -1, 0
    while time.time() < deadline:
        if os.path.exists(path):
            size = os.path.getsize(path)
            if size > 5000 and size == last_size:
                stable += 1
                if stable >= 2:
                    return True
            else:
                stable = 0
            last_size = size
        await asyncio.sleep(1.5)
    return False


async def _drive(agent_id: str, prompt: str, tid: str, on_frame, target: str, model: str = "") -> int:
    """WS 对话与产物轮询并行：拿到 pptx 就停，不必等 agent 自己说 DONE"""
    chat = asyncio.create_task(_chat(agent_id, prompt, tid, on_frame, model))
    poll = asyncio.create_task(_wait_outbox(target))
    frames: List[Dict[str, Any]] = []
    try:
        done, _pending = await asyncio.wait({chat, poll}, return_when=asyncio.FIRST_COMPLETED)
        if poll in done and poll.result():
            _step(tid, "产物已落盘", "ok", os.path.basename(target))
        if chat.done():
            try:
                frames = chat.result()
            except Exception:  # noqa: BLE001
                frames = []
    finally:
        for task in (chat, poll):
            if not task.done():
                task.cancel()
        await asyncio.sleep(0.2)
    return len(frames)


def _build_digest(db, user, codes: List[str], year: int) -> str:
    """按数据集把真实数据摘成 markdown，喂给 octop 专家"""
    from app.api.v1.dataset import DATASETS

    if not codes:
        codes = [
            "daily_by_project",
            "daily_by_type",
            "daily_by_month",
            "ledger",
            "plan",
            "study",
        ]
    start, end = f"{year}-01-01", f"{year}-12-31"
    out: List[str] = [f"# 工作数据（{start} ~ {end}）", ""]

    # ---- 先算几组结论型指标，专家直接可用，不用自己二次汇总 ----
    try:
        from app.models.biz import BizDaily

        from datetime import date as _date

        d0, d1 = _date(year, 1, 1), _date(year, 12, 31)
        rows_all = (
            db.query(BizDaily)
            .filter(BizDaily.work_date >= d0, BizDaily.work_date <= d1)
            .all()
        )
        work = [r for r in rows_all if not r.rest_hours]
        total_h = sum(float(r.actual_hours or 0) for r in work)
        pj: dict[str, float] = {}
        ty: dict[str, float] = {}
        mo: dict[str, float] = {}
        for r in work:
            h = float(r.actual_hours or 0)
            pj[(r.project or "未分类").strip()] = pj.get((r.project or "未分类").strip(), 0.0) + h
            ty[(r.work_type or "未分类").strip()] = ty.get((r.work_type or "未分类").strip(), 0.0) + h
            if r.work_date:
                mo[r.work_date.strftime("%Y-%m")] = mo.get(r.work_date.strftime("%Y-%m"), 0.0) + h
        top = sorted(pj.items(), key=lambda x: -x[1])[:10]
        out += [
            "## 关键指标（已算好，直接用）",
            f"- 记录条数：{len(rows_all)}（其中工作记录 {len(work)}）",
            f"- 累计工时：{total_h:.1f} 小时",
            f"- 覆盖项目数：{len(pj)}",
            f"- 月均工时：{total_h / 12:.1f} 小时",
            f"- 最高月：{max(mo.items(), key=lambda x: x[1])[0]}（{max(mo.values()):.1f} 小时）" if mo else "",
            f"- Top3 占比：{(sum(v for _, v in top[:3]) / total_h * 100 if total_h else 0):.0f}%",
            "",
            "## Top10 项目工时",
            *[f"- {n}：{v:.1f} 小时" for n, v in top],
            "",
            "## 工作类型构成",
            *[f"- {n}：{v:.1f} 小时（{v / total_h * 100 if total_h else 0:.0f}%）" for n, v in sorted(ty.items(), key=lambda x: -x[1])[:8]],
            "",
            "## 月度工时",
            *[f"- {k}：{v:.1f} 小时" for k, v in sorted(mo.items())],
            "",
        ]

        # ---- 更多维度：周内 / 难度 / 紧急度 / 加班休息 / 台账 / 计划 / 问题 ----
        try:
            wk: dict[str, float] = {}
            diff: dict[str, float] = {}
            urg: dict[str, float] = {}
            ot_h = 0.0
            rest_days = 0
            for r in work:
                h = float(r.actual_hours or 0)
                if r.work_date:
                    wk["周一 周二 周三 周四 周五 周六 周日".split()[r.work_date.weekday()]] = (
                        wk.get("周一 周二 周三 周四 周五 周六 周日".split()[r.work_date.weekday()], 0.0) + h
                    )
                diff[(r.difficulty or "未标注").strip()] = diff.get((r.difficulty or "未标注").strip(), 0.0) + h
                urg[(r.urgency or "未标注").strip()] = urg.get((r.urgency or "未标注").strip(), 0.0) + h
                if "加班" in str(r.rest_type or ""):
                    ot_h += float(r.actual_hours or r.rest_hours or 0)
            rest_days = len([r for r in rows_all if r.rest_hours])
            day_max = 0.0
            day_sum: dict[str, float] = {}
            for r in work:
                if not r.work_date:
                    continue
                k = r.work_date.isoformat()
                day_sum[k] = day_sum.get(k, 0.0) + float(r.actual_hours or 0)
                day_max = max(day_max, day_sum[k])
            out += [
                "## 周内分布（按工时）",
                *[f"- {k}：{wk.get(k, 0):.1f} 小时" for k in "周一 周二 周三 周四 周五 周六 周日".split()],
                "",
                "## 难度分布（按工时）",
                *[f"- {n}：{v:.1f} 小时" for n, v in sorted(diff.items(), key=lambda x: -x[1])[:6]],
                "",
                "## 紧急度分布（按工时）",
                *[f"- {n}：{v:.1f} 小时" for n, v in sorted(urg.items(), key=lambda x: -x[1])[:6]],
                "",
                f"- 加班：{ot_h:.1f} 小时；休息/请假登记：{rest_days} 天；日均 {(total_h / max(1, len(day_sum))):.1f} 小时；单日最高 {day_max:.1f} 小时",
                "",
            ]
        except Exception:  # noqa: BLE001
            pass
        try:
            from app.models.biz import BizIssue, BizLedger, BizPlan

            lg = db.query(BizLedger).filter(BizLedger.record_date >= d0, BizLedger.record_date <= d1).all()
            done_set = ("已解决", "已完成", "关闭", "已关闭")
            lg_done = [x for x in lg if (x.status or "") in done_set]
            out += [
                "## 工作台账",
                f"- 共 {len(lg)} 项，已完成 {len(lg_done)} 项（{(len(lg_done) / len(lg) * 100 if lg else 0):.0f}%）",
                *[
                    f"- {k}：{v} 项"
                    for k, v in sorted(
                        {k: len([x for x in lg if (x.category or "未分类") == k]) for k in {(x.category or "未分类") for x in lg}}.items(),
                        key=lambda x: -x[1],
                    )[:6]
                ],
                "",
            ]
            pl = db.query(BizPlan).filter(BizPlan.year == year).all() if hasattr(BizPlan, "year") else []
            if pl:
                out += [
                    "## 年度计划",
                    f"- 共 {len(pl)} 项，完成 {len([x for x in pl if (x.plan_result or '') == '完成'])} 项",
                    "",
                ]
            is_ = db.query(BizIssue).all()
            if is_:
                out += [
                    "## 问题记录",
                    f"- 共 {len(is_)} 条；未解决 {len([x for x in is_ if (x.issue_status or '') not in done_set])} 条",
                    "",
                ]
        except Exception:  # noqa: BLE001
            pass
    except Exception as e:  # noqa: BLE001
        out.append(f"（指标计算失败：{str(e)[:80]}）")
    for code in codes:
        cfg = DATASETS.get(code)
        if not cfg:
            continue
        try:
            data = cfg["fn"](db, user, {"start": start, "end": end})
        except Exception:  # noqa: BLE001
            continue
        rows = data.get("rows") or []
        out.append(f"## {cfg['name']}（{code}）")
        dg = data.get("digest")
        if dg:
            out.append(json.dumps(dg, ensure_ascii=False)[:1200])
        for r in rows[:20]:
            out.append("· " + json.dumps(r, ensure_ascii=False)[:220])
        out.append("")
    return "\n".join(out)


def _asyncio_run(coro) -> None:
    """在同步线程里跑协程"""
    try:
        asyncio.run(coro)
    except Exception:  # noqa: BLE001
        pass


async def _send_turn(agent_id: str, text: str, model: str = "") -> None:
    """在既有 WS 会话里追发一条消息（返工用），拿到第一批帧就返回"""
    import websockets

    url = (
        f"{OCTOP_URL.replace('http://', 'ws://').replace('https://', 'wss://')}"
        f"/api/agents/{agent_id}/chat/ws?token={mint_token()}"
    )
    async with websockets.connect(url, max_size=8 * 1024 * 1024, ping_interval=20, ping_timeout=60) as ws:
        await ws.send(json.dumps({"type": "user_turn", "text": text, **({"default_model": model} if model else {})}, ensure_ascii=False))
        try:
            await asyncio.wait_for(ws.recv(), timeout=15)
        except Exception:  # noqa: BLE001
            pass


def _cleanup_slides(prs, year: int, author: str = "") -> List[str]:
    """渲染后机修：删页脚、修残缺年份。返回做过的动作说明"""
    acts: List[str] = []
    pat_year = re.compile(r"(?<![0-9])(202|2025|2024)(?![0-9])")
    def _flat(shapes):
        for sh in shapes:
            yield sh
            try:
                if sh.shape_type == 6:  # GROUP
                    yield from _flat(sh.shapes)
            except Exception:  # noqa: BLE001
                continue

    for si, slide in enumerate(prs.slides, 1):
        for shp in list(_flat(slide.shapes)):
            if not getattr(shp, "has_text_frame", False):
                continue
            txt = (shp.text_frame.text or "").strip()
            if not txt:
                continue
            if "年度述职 ·" in txt or "年度述职·" in txt:
                shp._element.getparent().remove(shp._element)
                acts.append(f"P{si} 删除页脚")
                continue
            if re.fullmatch(r"20\d{2}", txt) and int(shp.width or 0) > 2000000:
                # 封面右上「大号年份」装饰字：字号过大被裁成「202」，直接删掉
                shp._element.getparent().remove(shp._element)
                acts.append(f"P{si} 删除装饰年份「{txt}」")
                continue
            if si == 1 and re.fullmatch(r"20\d{0,2}", txt):
                for para in shp.text_frame.paragraphs:
                    for run in para.runs:
                        run.text = ""
                acts.append(f"P{si} 清空残缺年份「{txt}」")
                continue
            if author and "汇报人" in txt:
                first = True
                for para in shp.text_frame.paragraphs:
                    for run in para.runs:
                        if first:
                            run.text = f"汇报人：{author}"
                            first = False
                        else:
                            run.text = ""
                acts.append(f"P{si} 汇报人→{author}")
                continue
            if len(txt) <= 12 and pat_year.search(txt):
                new_txt = pat_year.sub(str(year), txt)
                if new_txt != txt:
                    for para in shp.text_frame.paragraphs:
                        for run in para.runs:
                            run.text = pat_year.sub(str(year), run.text or "")
                    acts.append(f"P{si} 修正年份「{txt}」→「{new_txt}」")
    return acts


def _deck_check(path: str, pages: int, want: int, fixes: List[str] | None = None) -> List[str]:
    """交付前机检：页数 / 视觉 / 讲稿 / 旧年份 / 页脚 / 重叠 / 越界 / 拉伸 / 裸表；拉伸图会自动等比修正"""
    bad: List[str] = []
    try:
        from pptx import Presentation
        from pptx.util import Emu

        prs = Presentation(path)
    except Exception as e:  # noqa: BLE001
        return [f"文件打不开：{str(e)[:60]}"]

    if want and abs(pages - want) > 1:
        bad.append(f"页数 {pages}（期望 {want}）")

    W = prs.slide_width or Emu(1)
    H = prs.slide_height or Emu(1)
    old = ("2025", "2024", "去年", "上年")
    gap = 0
    for idx, slide in enumerate(prs.slides, 1):
        texts: List[str] = []
        text_boxes: List[tuple] = []
        has_visual = False
        pic_w_max = 0
        has_table = False
        has_chart = False
        for shp in slide.shapes:
            try:
                _l = int(shp.left or 0); _t = int(shp.top or 0)
                _w = int(shp.width or 0); _h = int(shp.height or 0)
                if _w > 0 and _h > 0:
                    tol_x, tol_y = int(W * 0.02), int(H * 0.02)
                    if _l < -tol_x or _t < -tol_y or _l + _w > W + tol_x or _t + _h > H + tol_y:
                        bad.append(f"P{idx} 元素超出画布")
            except Exception:  # noqa: BLE001
                pass
            if shp.shape_type == 13:  # PICTURE：检查是否被拉伸
                try:
                    _iw, _ih = shp.image.size
                    if _iw and _ih:
                        _ar_shape = int(shp.width) / max(int(shp.height), 1)
                        _ar_img = _iw / _ih
                        if abs(_ar_shape / _ar_img - 1) > 0.08:
                            _nh = int(int(shp.width) / _ar_img)
                            shp.height = _nh
                            if fixes is not None:
                                fixes.append(f"P{idx} 图片等比修正")
                except Exception:  # noqa: BLE001
                    pass
            if getattr(shp, "has_text_frame", False):
                t = (shp.text_frame.text or "").strip()
                if t:
                    texts.append(t)
                    try:
                        text_boxes.append(
                            (
                                int(shp.left or 0),
                                int(shp.top or 0),
                                int(shp.width or 0),
                                int(shp.height or 0),
                                t,
                            )
                        )
                    except Exception:  # noqa: BLE001
                        pass
            if getattr(shp, "has_table", False):
                has_table = True
                has_visual = True
            if getattr(shp, "has_chart", False):
                has_chart = True
                has_visual = True
            if shp.shape_type == 13:  # PICTURE
                has_visual = True
                try:
                    pic_w_max = max(pic_w_max, int(shp.width or 0))
                except Exception:  # noqa: BLE001
                    pass
            if shp.shape_type in (5, 6) and getattr(shp, "has_text_frame", False):  # 图形块也算视觉
                has_visual = True
            # 大号数字（≥24pt）本身就是视觉件（数字卡/章节数字）
            if getattr(shp, "has_text_frame", False):
                try:
                    for _para in shp.text_frame.paragraphs:
                        for _run in _para.runs:
                            if int((_run.font.size or 0) or 0) >= 24 * 12700:
                                has_visual = True
                                break
                        if has_visual:
                            break
                except Exception:  # noqa: BLE001
                    pass
        joined = " ".join(texts)

        # 空白检测：内容包围盒（排除整页背景形状）覆盖不到版面的 3/4 → 某侧大面积留白
        try:
            _xs, _xe, _ys, _ye = [], [], [], []
            for _s in slide.shapes:
                _w2 = int(_s.width or 0); _h2 = int(_s.height or 0)
                if _w2 >= W * 0.95 and _h2 >= H * 0.95:
                    continue
                if _w2 <= 0 or _h2 <= 0:
                    continue
                _l2 = int(_s.left or 0); _t2 = int(_s.top or 0)
                _xs.append(_l2); _xe.append(_l2 + _w2)
                _ys.append(_t2); _ye.append(_t2 + _h2)
            if _xs:
                _span = (max(_xe) - min(_xs)) / max(W, 1)
                # 只有封面/章节页才要求铺满；正文页允许单栏+留白
                if idx <= 3 and _span < 0.62:
                    bad.append(f"P{idx} 版心过窄（内容挤在左/中一侧，右侧空）")
                if _span < 0.35:
                    bad.append(f"P{idx} 内容过少（版心不足 1/3）")
        except Exception:  # noqa: BLE001
            pass

        if any(k in joined for k in old):
            bad.append(f"P{idx} 出现旧年份/旧口径")
        if "年度述职 ·" in joined or "年度述职·" in joined:
            bad.append(f"P{idx} 有页脚（用户要求不要页脚）")
        if re.search(r"(?<![0-9])(202|2025|2024)(?![0-9])", joined):
            bad.append(f"P{idx} 有残缺/旧年份数字")
        if idx > 2:
            if not has_visual:
                bad.append(f"P{idx} 没有图表/图片（只有文字）")
            notes = ""
            try:
                notes = (slide.notes_slide.notes_text_frame.text or "").strip()
            except Exception:  # noqa: BLE001
                notes = ""
            if len(notes) < 10:
                gap += 1
            if has_table and not has_chart and len(joined) < 40:
                bad.append(f"P{idx} 只有表格没有解读")
            if has_chart and pic_w_max and pic_w_max < W * 0.5:
                bad.append(f"P{idx} 图表过窄（两侧留白过多）")
        # 文字重叠：两个文本框相交面积超过较小者 50%，且都写了不少字
        for i in range(len(text_boxes)):
            for j in range(i + 1, len(text_boxes)):
                x1, y1, w1, h1, t1 = text_boxes[i]
                x2, y2, w2, h2, t2 = text_boxes[j]
                if len(t1.strip()) < 2 or len(t2.strip()) < 2:
                    continue
                # 单位/量词（小时、项、分…）贴着数字放，不算重叠
                if min(len(t1), len(t2)) <= 3:
                    continue
                if min(w1 * h1, w2 * h2) < W * H * 0.004:
                    continue
                ix = max(0, min(x1 + w1, x2 + w2) - max(x1, x2))
                iy = max(0, min(y1 + h1, y2 + h2) - max(y1, y2))
                inter = ix * iy
                if inter <= 0:
                    continue
                small = min(max(w1 * h1, 1), max(w2 * h2, 1))
                if inter > small * 0.6:
                    bad.append(f"P{idx} 元素重叠：「{t1[:10]}」与「{t2[:10]}」")
                    break
    if gap:
        bad.append(f"{gap} 页缺讲稿 notes")
    if fixes:
        try:
            prs.save(path)
        except Exception:  # noqa: BLE001
            pass
    return bad[:12]


_PPT_DEFAULT_DATASETS = ["daily_by_project", "daily_by_month", "ledger"]
# prepare 阶段还不能创建 agent（不能知道 aid）。prompt 里的 inbox/outbox 本来就是相对工作目录的，
# 所以 {work} 统一用这段相对描述，避免在给用户确认的提示词里写一个尚不存在的绝对路径。
_PPT_WORK_LABEL = "当前专家 agent 的工作目录（以下路径均相对于它）"


def _norm_codes(raw: Any, default: Optional[List[str]] = None) -> List[str]:
    """把数据集编码统一成去空列表；字符串按单个编码处理（旧写法会逐字符拆分）。"""
    if isinstance(raw, str):
        vals: List[Any] = [raw]
    elif isinstance(raw, (list, tuple, set)):
        vals = list(raw)
    else:
        vals = []
    codes = [str(c).strip() for c in vals if str(c).strip()]
    if not codes and default:
        return list(default)
    return codes


def _ppt_dims_text(codes: List[str]) -> str:
    try:
        from app.api.v1.dataset import DATASETS

        names = []
        for c in codes:
            for d in DATASETS:
                if d.get("code") == c:
                    names.append(f"{d.get('name')}（{d.get('desc')}）")
                    break
        return "；".join(names)
    except Exception:  # noqa: BLE001
        return ""


def _compose_ppt_prompt(extra: str, codes: List[str], template_file: str = "") -> str:
    """PPT 的最终提示词；prepare 与确认后的 worker 必须使用同一份。"""
    _lib = _prompt_lib("ppt_octop")
    _tpl_desc = f"inbox/{template_file}" if template_file else "无模板（自行设计版式）"
    parts: List[str] = []
    if _lib:
        parts.append(
            _lib.replace("{work}", _PPT_WORK_LABEL)
            .replace("{template}", _tpl_desc)
            .replace("{data_hint}", "inbox/data.md（摘要）+ 可调 MCP 工具查真实数据库")
            .replace("{pages}", "按模板页数；没有模板就 15-22 页")
            .replace("{extra}", extra or "无")
        )
    else:
        if extra:
            parts.append(extra)
        parts.append("数据：inbox/data.md —— 真实工作记录，数字必须原样使用，不许编造。")
        dims = _ppt_dims_text(codes)
        if dims:
            parts.append("数据维度：" + dims)
        if template_file:
            parts.append(f"模板：inbox/{template_file} —— 沿用它的版式与配色。")
    if extra and "{extra}" not in (_lib or ""):
        parts.append("补充要求：" + extra)
    if template_file and "{template}" not in (_lib or ""):
        parts.append(f"模板：inbox/{template_file} —— 沿用它的版式与配色。")
    parts.append(
        "你已接入 self-controlled MCP 服务（工具：project_overview / list_tables / describe_table / "
        "list_datasets / preview_dataset / report_history / query_readonly / api_routes）。"
        "需要核对明细数据时请直接调用 MCP 工具查真实数据库，不要只依赖 data.md，也不要编造数字。"
    )
    prompt = "\n\n".join(parts)
    if "outbox/result.pptx" not in prompt:
        prompt += "\n\n产物：outbox/result.pptx（位于当前专家 agent 的工作目录；写完只回一行 DONE）。"
    return prompt


def _report_template_note(template_file: str) -> str:
    if not template_file:
        return ""
    return f"\n模板：inbox/{template_file} —— 参考它的章节结构、标题风格与用词，但不要照抄内容。"


def _compose_report_prompt(
    *, expert: str, pkind: str, year: int, period: str, extra: str, fmt: str, template_file: str = ""
) -> str:
    """文字报告的最终提示词；prepare 与确认后的 worker 必须使用同一份。"""
    _period_txt = period or (str(year) + " 年")
    _tpl_note = _report_template_note(template_file)
    _lib = _prompt_lib(pkind)
    _tpl_name = template_file or "无"
    if _lib:
        prompt = _lib
        if extra:
            prompt += "\n\n补充要求：" + extra
        prompt += (
            "\n\n数据：inbox/data.md —— 真实工作记录，数字必须原样使用，不许编造。"
            "\n你已接入 self-controlled MCP 服务（工具：project_overview / list_tables / describe_table / "
            "list_datasets / preview_dataset / report_history / query_readonly / api_routes），"
            "需要明细数据请直接调用 MCP 工具查询真实数据库。"
            "\n交付：把报告正文写入 outbox/report.md（Markdown，供系统预览）。"
        )
    else:
        prompt = (
            f"请以「{expert}」的专业身份，基于 inbox/data.md 里的真实工作数据，"
            f"写一份 {_period_txt} 的{PROMPT_KIND_CN.get(pkind, '工作总结报告')}。\n"
            "要求：Markdown 输出；所有数字必须来自 data.md 或 MCP 查询，不要编造；"
            "每段先用一句话给结论再给依据。"
            + _tpl_note + "\n"
            f"写完后把全文保存到 outbox/report.md。{('补充要求：' + extra) if extra else ''}"
        )
    if _tpl_note and _tpl_note not in prompt:
        prompt += _tpl_note
    prompt = prompt.replace("{period}", _period_txt).replace("{template}", _tpl_name)
    # 运行时格式约束：覆盖提示词库里的「输出纯 Markdown」等冲突要求
    prompt += format_instruction(fmt, "octop")
    return prompt


def _resolve_template_info(raw_id: Any) -> Optional[Dict[str, Any]]:
    """本地查模板行与文件（不访问 octop）。找不到返回 None，由调用方决定降级或报错。"""
    if raw_id in (None, "", 0, "0"):
        return None
    try:
        tid = int(raw_id)
    except (TypeError, ValueError):
        return None
    db = SessionLocal()
    try:
        row = db.query(BizPptTemplate).filter(BizPptTemplate.id == tid).first()
        if not row or not getattr(row, "file_url", None):
            return None
        name = str(getattr(row, "name", "") or "模板")
        file_url = str(row.file_url)
    finally:
        db.close()
    src = os.path.join("/app", file_url.lstrip("/"))
    if not os.path.exists(src):
        return None
    ext = os.path.splitext(src)[1].lower() or ".pptx"
    return {"id": tid, "name": name, "fileName": "template" + ext, "src": src}


def _rebind(aid: str, tid: str, label: str = "新开会话") -> bool:
    """开一个全新 thread；用于 octop 断线/会话异常后重问"""
    try:
        th = octop_post(f"/api/agents/{aid}/threads?rebind=true", {})
        _step(tid, label, "ok", str((th or {}).get("thread_id"))[:16])
        return True
    except Exception as exc:  # noqa: BLE001
        _step(tid, label, "warn", str(exc)[:120])
        return False


def _run(tid: str, body: Dict[str, Any]) -> None:
    t = TASKS[tid]
    try:
        expert = body.get("expertId") or DEFAULT_EXPERT
        _model = str(body.get("model") or "").strip()
        t["start"] = time.time()
        _start_ticker(tid)
        _step(tid, "连接 octop", "ok", f"{OCTOP_URL} · {mint_token()[:12]}…")
        agent = ensure_agent(expert)
        if _agent_mode(agent) == "craft":
            _step(
                tid,
                "专家是 craft 模式",
                "warn",
                f"{agent.get('name')} 用的是 local_shell，产物可能不落在 outbox；结束后会在 agent 目录与 /tmp 全量搜索 pptx",
            )
        aid = agent.get("agent_id")
        t["agent"] = aid
        _step(tid, "准备专家 agent", "ok", f"{agent.get('name')} · {aid} · expert={agent.get('expert_id')}")

        inbox, outbox = _inbox(aid), _outbox(aid)
        t["outbox"] = outbox
        for old in glob.glob(os.path.join(outbox, "*.pptx")):
            try:
                os.remove(old)
            except OSError:
                pass
        # 没选模板时不能残留在 inbox 里：否则专家会把上一次的 template.* 当默认模板用
        for _old in glob.glob(os.path.join(inbox, "template*")) + [os.path.join(inbox, "data.md")]:
            try:
                os.remove(_old)
            except OSError:
                pass

        prep = body.get("_prepared") if isinstance(body.get("_prepared"), dict) else None
        tpl_id = body.get("templateId") or ((prep or {}).get("template") or {}).get("id")
        tpl_path = ""
        if prep is not None:
            # 确认后的任务完全使用 prepare 时冻结的 prompt / 数据 / 模板，保证与用户看到的一致
            _tpl = prep.get("template") or {}
            if _tpl.get("src"):
                _tname = str(_tpl.get("fileName") or ("template" + (os.path.splitext(str(_tpl["src"]))[1].lower() or ".pptx")))
                tpl_path = os.path.join(inbox, _tname)
                shutil.copyfile(str(_tpl["src"]), tpl_path)
                _step(tid, "投放模板", "ok", os.path.basename(tpl_path))
            else:
                _step(tid, "不传模板", "ok", "未选模板，inbox 里不会放任何模板文件（专家自行设计版式）")
            digest = str(prep.get("dataMd") or "")
            with open(inbox + "/data.md", "w", encoding="utf-8") as _df:
                _df.write(digest)
            _step(tid, "投放数据", "ok" if digest else "warn", f"{len(digest)} 字 → data.md")
            codes = _norm_codes(body.get("datasets") or (prep.get("meta") or {}).get("datasets"), _PPT_DEFAULT_DATASETS)
            extra = str(body.get("extra") or "").strip()
            prompt = str(prep.get("prompt") or "")
        else:
            if tpl_id:
                _tpl = _resolve_template_info(tpl_id)
                if _tpl:
                    tpl_path = os.path.join(inbox, str(_tpl["fileName"]))
                    shutil.copyfile(str(_tpl["src"]), tpl_path)
                _step(tid, "投放模板", "ok" if tpl_path else "warn", os.path.basename(tpl_path) if tpl_path else "无模板，按纯文本生成")
            else:
                _step(tid, "不传模板", "ok", "未选模板，inbox 里不会放任何模板文件（专家自行设计版式）")

            digest = str(body.get("digest") or "")
            if not digest:
                try:
                    db2 = SessionLocal()
                    try:
                        user2 = db2.query(User).filter(User.id == int(body.get("userId") or 1)).first()
                        codes = _norm_codes(body.get("datasets"), _PPT_DEFAULT_DATASETS)
                        year = int(body.get("year") or time.localtime().tm_year)
                        digest = _build_digest(db2, user2, codes, year)
                    finally:
                        db2.close()
                except Exception as exc:  # noqa: BLE001
                    digest = ""
                    _step(tid, "组装数据失败", "warn", str(exc)[:200])
            with open(inbox + "/data.md", "w", encoding="utf-8") as _df:
                _df.write(digest)
            _step(tid, "投放数据", "ok" if digest else "warn", f"{len(digest)} 字 → data.md")

            extra = str(body.get("extra") or "").strip()
            codes = _norm_codes(body.get("datasets"))
            prompt = _compose_ppt_prompt(extra, codes, os.path.basename(tpl_path) if tpl_path else "")
        t["prompt"] = prompt

        year = int(body.get("year") or time.localtime().tm_year)
        author = "本人"
        try:
            _dbx = SessionLocal()
            try:
                _ux = _dbx.query(User).filter(User.id == int(body.get("userId") or 1)).first()
                if _ux:
                    author = getattr(_ux, "real_name", None) or getattr(_ux, "username", "") or "本人"
            finally:
                _dbx.close()
        except Exception:  # noqa: BLE001
            author = "本人"

        # 每次都用全新会话（octop 的会话绑定在 agent 上，reset 后会新建 thread）
        try:
            _th = octop_post(f"/api/agents/{aid}/threads?rebind=true", {})
            _step(tid, "新开会话", "ok", str((_th or {}).get("thread_id"))[:16])
        except Exception as _te:  # noqa: BLE001
            _step(tid, "新开会话", "warn", str(_te)[:100])

        _step(tid, "下发任务", "ok", prompt[:160])

        seen: List[str] = []
        counter = {"n": 0}

        def on_frame(d: Dict[str, Any]) -> None:
            counter["n"] += 1
            name = _frame_step(d)
            if name and name not in seen:
                seen.append(name)
                _step(tid, name, "ok", "")
            if counter["n"] % 20 == 0:
                t["frames"] = counter["n"]
            if counter["n"] % 40 == 0:
                _heartbeat(tid, counter["n"])

        target = os.path.join(outbox, "result.pptx")

        def _drive_once(msg: str, note: str) -> int:
            """第一次失败 → 同一条会话里再问一遍（不换 thread，保留上下文）；还不行返回 0"""
            try:
                return asyncio.run(_drive(aid, msg, tid, on_frame, target, _model))
            except Exception as exc:  # noqa: BLE001
                _step(tid, note, "warn", f"{type(exc).__name__}: {str(exc)[:120]} · 同一会话再问一次")
                time.sleep(2)
                try:
                    return asyncio.run(_drive(aid, msg, tid, on_frame, target, _model))
                except Exception as exc2:  # noqa: BLE001
                    _step(tid, note + "失败", "warn", f"{type(exc2).__name__}: {str(exc2)[:120]}")
                    return 0

        _fs = _drive_once(prompt, "octop 连接中断")
        t["frames"] = _fs
        _step(tid, "octop 会话结束", "ok", f"{_fs} 帧 · {len(seen)} 个节点")

        def _wait_file(seconds: int, since_ts: float) -> str:
            """等文件：outbox/result.pptx 优先，其次全量搜索；返回可用路径或空串"""
            ticks = max(1, int(seconds // 5))
            for _i in range(ticks):
                try:
                    if os.path.exists(target) and os.path.getsize(target) > 3000:
                        return target
                except OSError:
                    pass
                got = _collect_artifact(aid, since_ts, tpl_path)
                if got:
                    return got
                time.sleep(5)
            return ""

        target = os.path.join(outbox, "result.pptx")
        got = _wait_file(180, t.get("start") or 0)

        # 大模型（尤其 craft 专家）常把活拆成多批写：没交文件就继续追问
        _rounds = max(1, int(os.environ.get("OCTOP_ROUNDS", "6")))
        for _round in range(_rounds):
            if got:
                break
            _step(
                tid,
                f"第 {_round + 1} 次追问",
                "run",
                "上一轮没交文件，要求它继续写完并真正生成 .pptx",
            )
            _msg = (
                "你的上一轮没有交出 .pptx，outbox 里没有 result.pptx。继续完成，不要重做：\n"
                "1) 把剩下的页面批次写完（不要只在对话里贴文字）\n"
                "2) 用 python-pptx / node pptxgenjs 真正生成文件，保存到 outbox/result.pptx\n"
                "3) 生成后 ls -l outbox 确认文件存在且 ≥20KB\n"
                "完成后只回一行 DONE；缺依赖或没权限就回 FAILED: 原因。"
            )
            try:
                _asyncio_run(_send_turn(aid, _msg, _model))
            except Exception:  # noqa: BLE001
                pass
            got = _wait_file(900, time.time() - 5)
        if got:
            target = got

        # 追问轮用完还没有：同一条会话里再问一次（保留专家上下文），等更久
        if not (os.path.exists(target) and os.path.getsize(target) > 3000):
            _step(
                tid,
                "同一会话再问一次",
                "run",
                "不换 thread：在当前会话里继续问，等它把剩余页面写完（最多再等 20 分钟）",
            )
            _clean_cmd = "继续完成：把 PPT 生成到 outbox/result.pptx，仅缺失的页面即可，完成后回 DONE。"
            try:
                _asyncio_run(_send_turn(aid, _clean_cmd, _model))
            except Exception:  # noqa: BLE001
                pass
            got = _wait_file(1200, time.time() - 5)

        if not (os.path.exists(target) and os.path.getsize(target) > 3000):
            _step(
                tid,
                "没拿到产物",
                "fail",
                f"已追问 {_rounds} 轮 + 换新会话再问，outbox 仍为空：{outbox} · 已在 agent 目录 /tmp 全量搜索（要求 ≥3KB 的 pptx）",
            )
            with _TASKS_LOCK:
                t.update(status="failed", error=f"octop 未产出 pptx（已追问 {_rounds} 轮并重连重问）", finished=True)
                t["finishedAt"] = time.strftime("%Y-%m-%d %H:%M:%S")
                _save_task(tid)
            return

        # —— 自检 + 自动返工一次（最多 1 轮，任何异常都保留当前产物）——
        try:
            from pptx import Presentation as _P

            _pages0 = len(_P(target).slides)
            _fx0: List[str] = []
            _qc0 = _deck_check(target, _pages0, int(body.get("pages") or 0), _fx0)
            if _fx0:
                _step(tid, "自动等比修正", "ok", "；".join(_fx0[:4]))
            t["qc"] = _qc0
            if _qc0:
                _step(tid, "自检不通过", "warn", "；".join(_qc0[:3]))
                _step(tid, "按自检意见返工", "run", "把具体问题回给专家，让他只改不重做")
                _fix = (
                    "自检发现问题，请在同一文件上修正后另存为 result_v2.pptx（不要重做整套）：\n"
                    + "\n".join(f"- {x}" for x in _qc0[:6])
                    + "\n要求：内容页必须含图表/表格/图片之一；每页写 20-60 字 speaker notes；"
                    "页脚『{year} 年度述职 · {author}』；不得出现 2025。完成后只回 DONE。"
                )
                _asyncio_run(_send_turn(aid, _fix, _model))
                _since2 = time.time() - 5
                _found2 = ""
                for _i in range(60):
                    time.sleep(10)
                    _found2 = _collect_artifact(aid, _since2, tpl_path)
                    if _found2:
                        break
                if _found2:
                    try:
                        if os.path.abspath(_found2) != os.path.abspath(target):
                            shutil.copyfile(_found2, target)
                    except Exception:  # noqa: BLE001
                        pass
                    _pages1 = len(_P(target).slides)
                    _qc1 = _deck_check(target, _pages1, int(body.get("pages") or 0))
                    t["qc"] = _qc1
                    if _qc1:
                        _step(tid, "返工后仍有问题", "warn", "；".join(_qc1[:3]))
                    else:
                        _step(tid, "返工通过自检", "ok", f"{_pages1} 页 · 均含视觉与讲稿")
                else:
                    _step(tid, "返工未取到新文件", "warn", "沿用第一版产物")
        except Exception as _exc:  # noqa: BLE001
            _step(tid, "自检/返工异常", "warn", str(_exc)[:120])

        _step(tid, "取回产物", "ok", f"{os.path.basename(target)} · {os.path.getsize(target)//1024} KB")
        out_dir = "/app/uploads/ppt-out"
        os.makedirs(out_dir, exist_ok=True)
        dest_name = f"{tid}.pptx"
        dest = os.path.join(out_dir, dest_name)
        shutil.copyfile(target, dest)

        from pptx import Presentation

        prs = Presentation(dest)
        _acts = _cleanup_slides(prs, int(body.get("year") or 0) or 2026, str(body.get("author") or ""))
        if _acts:
            prs.save(dest)
            _step(tid, "自动修正", "ok", "；".join(_acts[:4]) + (f" 等 {len(_acts)} 项" if len(_acts) > 4 else ""))
        pages = len(prs.slides)
        t["pageCount"] = pages
        t["username"] = t.get("username") or ""

        db = SessionLocal()
        try:
            doc = BizPptDoc(
                name=str(body.get("title") or "octop 生成")[:80],
                slides=None,
                slide_count=pages,
                cover_color="#1E293B",
                template_id=int(tpl_id) if tpl_id else None,
                source="octop",
                file_url=f"/uploads/ppt-out/{dest_name}",
                task_id=tid,
                username=str(body.get("username") or "admin"),
            )
            db.add(doc)
            db.commit()
            doc_id = doc.id
        finally:
            db.close()
        _step(tid, "入库", "ok", f"我的 PPT #{doc_id} · {pages} 页")

        previews: List[str] = []
        try:
            from app.api.v1.ppt import _slides_of

            previews = _slides_of(f"doc-{doc_id}", dest) or []
        except Exception as exc:  # noqa: BLE001
            _step(tid, "预览图失败", "warn", str(exc)[:120])

        with _TASKS_LOCK:
            t.update(
                status="done",
                docId=doc_id,
                pageCount=pages,
                fileUrl=f"/uploads/ppt-out/{dest_name}",
                previews=previews,
                title=str(body.get("title") or "")[:120],
                finishedAt=time.strftime("%Y-%m-%d %H:%M:%S"),
                finished=True,
                username=t.get("username") or "",
            )
            _save_task(tid)
        qc = _deck_check(dest, pages, int(body.get("pages") or 0))
        with _TASKS_LOCK:
            t["qc"] = qc
        if qc:
            _step(tid, "成品自检", "warn", "；".join(qc[:4]))
        else:
            _step(tid, "成品自检", "ok", f"{pages} 页 · 结构/视觉/页脚均通过")

        _step(tid, "完成", "ok", f"{pages} 页")
    except Exception as exc:  # noqa: BLE001
        with _TASKS_LOCK:
            t.update(status="failed", error=str(exc)[:300], finished=True)
            t["finishedAt"] = time.strftime("%Y-%m-%d %H:%M:%S")
            _save_task(tid)
        _step(tid, "失败", "fail", str(exc)[:200])


async def _wait_text(outbox: str, timeout: int = 2700) -> Optional[str]:
    """等 outbox 里出现 .md/.txt 且体积稳定，返回内容（文字报告用）"""
    deadline = time.time() + timeout
    last, stable = -1, 0
    while time.time() < deadline:
        try:
            files = [f for f in os.listdir(outbox) if f.lower().endswith((".md", ".txt", ".markdown"))]
        except OSError:
            files = []
        if files:
            files.sort(
                key=lambda f: (f.lower() == "report.md", os.path.getmtime(os.path.join(outbox, f))),
                reverse=True,
            )
            path = os.path.join(outbox, files[0])
            size = os.path.getsize(path)
            if size > 200 and size == last:
                stable += 1
                if stable >= 2:
                    return io.open(path, encoding="utf-8", errors="replace").read()
            else:
                stable = 0
            last = size
        await asyncio.sleep(1.5)
    return None


# ---------------------------------------------------------------------------
# Phase D：Self octop-harness 文字报告运行时（仅 report；PPT 仍走旧 _run）
# ---------------------------------------------------------------------------
# 开关：SC_AI_REPORT_ENGINE 优先（legacy | octop_harness）；未设置时跟随
# SC_AI_AGENT_ENGINE（ai_runtime.get_agent_engine_setting 的默认值是 legacy，
# 所以未开启新引擎的部署行为不变）。一旦选择 octop_harness，绝不静默退回旧
# Octop：缺运行时配置 / 服务商 / 归属都会显式失败（fail_response 或任务 error）。


def _report_engine_setting() -> str:
    raw = (os.getenv("SC_AI_REPORT_ENGINE") or "").strip().lower().replace("-", "_")
    if raw:
        return raw
    try:
        from app.services import ai_runtime

        return ai_runtime.get_agent_engine_setting()
    except Exception:  # noqa: BLE001
        return "legacy"


_REPORT_RUNTIME_PROMPT = (
    "【Self octop-harness 报告运行约定（最高优先级）】\n"
    "你运行在 self-controlled 的 octop-harness 工作区，不是旧 Octop 控制面。\n"
    "1. 本轮没有 octop 的 inbox/outbox 目录；下面给出的《工作数据摘要》就是冻结提示词中 "
    "inbox/data.md 的数据源，内容与用户确认的预览一致。\n"
    "2. 请在最终回答里直接输出完整的 Markdown 报告正文：从标题开始，不要只给提纲或摘要，"
    "不要用 Markdown 代码围栏包住整篇报告。系统会把最终回答当作 outbox/report.md "
    "的交付内容保存，并按用户选择的格式渲染交付文件；不需要也不应该自行写文件。\n"
    "3. 不要调用 write_file / edit_file / execute / send_file_to_user 等写入或执行类工具；"
    "这些调用会进入人工审批，而报告任务不会自动批准。只读工具以运行时实际提供的清单为准。\n"
    "4. 数字只能来自工作数据摘要或工具返回，不得编造。冻结提示词中凡要求写入 outbox 的内容，"
    "一律以本条最终回答约定为准。\n"
)


def _resolve_report_runtime_plan(db: Any, model_ref: str, label: str = "报告") -> Dict[str, Any]:
    """从 Self 的 ai_provider 表选出本次 run 的 OpenAI 兼容服务商（不访问旧 Octop）。"""
    providers = (
        db.query(AiProvider)
        .filter(AiProvider.enabled == 1)
        .order_by(AiProvider.id.asc())
        .all()
    )
    if not providers:
        raise ValueError(f"未配置可用的 AI 服务商（ai_provider），无法使用 octop-harness 生成{label}")
    ref = str(model_ref or "").strip()
    prefix, _, suffix = ref.partition("/")
    prefix, suffix = prefix.strip(), suffix.strip()
    chosen = None
    model = ""
    if prefix:
        for row in providers:
            if str(row.name or "").strip().casefold() == prefix.casefold():
                chosen = row
                model = suffix or str(row.model or "").strip()
                break
    if chosen is None and ref:
        for row in providers:
            if str(row.model or "").strip() == ref:
                chosen = row
                model = ref
                break
    if chosen is None:
        # 预览里的旧 Octop 模型引用在 Self 侧没有同名服务商：退到默认的 OpenAI 兼容服务商，
        # 并在任务步骤里写明实际使用的服务商/模型（worker 中产生 warn 步骤）。
        openai_rows = [r for r in providers if (str(r.protocol or "openai").strip().lower() or "openai") == "openai"]
        if not openai_rows:
            raise ValueError(f"没有 OpenAI 兼容协议的可用 AI 服务商，无法使用 octop-harness 生成{label}")
        chosen = next((r for r in openai_rows if int(r.is_default or 0) == 1), openai_rows[0])
        model = str(chosen.model or "").strip()
    protocol = str(chosen.protocol or "openai").strip().lower() or "openai"
    if protocol != "openai":
        raise ValueError(
            f"服务商「{chosen.name}」使用 {protocol} 协议，octop-harness {label}仅支持 OpenAI 兼容协议；请更换服务商/模型"
        )
    if not model:
        raise ValueError(f"服务商「{chosen.name}」没有可用模型")
    return {
        "providerId": int(chosen.id),
        "providerName": str(chosen.name or ""),
        "model": model[:100],
        "requestedModel": ref,
    }


def _report_runtime_plan_from_env(model_ref: str) -> Dict[str, Any]:
    """确认/直连接口用：检查运行时配置并解析 provider；失败抛 ValueError，不消费预览。"""
    from app.services import ai_runtime

    if not ai_runtime.runtime_configured():
        raise ValueError("报告生成引擎为 octop-harness，但未配置 AI Runtime（缺少 SC_AI_RUNTIME_TOKEN）")
    db = SessionLocal()
    try:
        return _resolve_report_runtime_plan(db, model_ref)
    finally:
        db.close()


def _ppt_runtime_plan_from_env(model_ref: str) -> Dict[str, Any]:
    """PPT 确认前检查运行时配置并解析 provider；失败抛 ValueError，不消费预览。"""
    from app.services import ai_runtime

    if not ai_runtime.runtime_configured():
        raise ValueError("PPT 生成引擎为 octop-harness，但未配置 AI Runtime（缺少 SC_AI_RUNTIME_TOKEN）")
    db = SessionLocal()
    try:
        return _resolve_report_runtime_plan(db, model_ref, "PPT")
    finally:
        db.close()


def _report_runtime_messages(prepared: Dict[str, Any]) -> List[Dict[str, str]]:
    """system 里放运行约定 + 冻结数据摘要；user 里逐字保留用户确认过的预览 prompt。"""
    prompt = str(prepared.get("prompt") or "")
    data_md = str(prepared.get("dataMd") or "")
    system = _REPORT_RUNTIME_PROMPT + "\n\n【工作数据摘要（冻结预览中的 inbox/data.md）】\n" + data_md
    return [{"role": "system", "content": system}, {"role": "user", "content": prompt}]


def _clean_report_runtime_markdown(text: str) -> str:
    """模型偶尔把整篇回答包在 Markdown 围栏里；只剥掉包住全文的那一层。"""
    fence = chr(96) * 3
    value = (text or "").strip()
    lines = value.splitlines()
    if (
        len(lines) >= 2
        and lines[-1].strip() == fence
        and lines[0].strip().lower() in (fence, fence + "markdown", fence + "md")
    ):
        value = "\n".join(lines[1:-1]).strip()
    return value


def _report_runtime_artifact_from_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """直连 /ppt/octop/report（没走 prepare）时构造等价 artifact；有预览则逐字使用预览。"""
    prep = payload.get("_prepared")
    if isinstance(prep, dict):
        return prep
    expert = str(payload.get("expertId") or DEFAULT_EXPERT)
    fmt = str(payload.get("format") or "md").lower()
    pkind = str(payload.get("reportKind") or "monthly")
    extra = str(payload.get("extra") or "").strip()
    period = str(payload.get("period") or "").strip()
    try:
        year = int(payload.get("year") or time.localtime().tm_year)
    except (TypeError, ValueError):
        year = time.localtime().tm_year
    codes = _norm_codes(payload.get("datasets"), _PPT_DEFAULT_DATASETS)
    db = SessionLocal()
    try:
        data_md = _build_digest(db, None, codes, year)
    finally:
        db.close()
    prompt = _compose_report_prompt(
        expert=expert, pkind=pkind, year=year, period=period, extra=extra, fmt=fmt
    )
    return {
        "prompt": prompt,
        "dataMd": data_md,
        "template": None,
        "meta": {"format": fmt, "title": payload.get("title") or "octop 生成报告"},
    }


def _save_report_runtime_artifact(
    *, uid: int, conversation_id: int, run_id: Optional[int], title: str, fmt: str, data: bytes
) -> Dict[str, Any]:
    """最终交付登记为 Self 私有 AiArtifact + 配额账本（仅本人/管理员可下载）。"""
    from app.services import ai_documents as _docs

    if not data:
        raise ValueError("报告交付文件为空")
    if len(data) > _docs.MAX_ARTIFACT_BYTES:
        raise ValueError(f"报告文件过大（{len(data)} 字节），单产物不能超过 5 MiB")
    safe_title = (str(title or "").strip() or "AI 报告")[:120]
    filename = _docs.sanitize_filename(safe_title, fmt)
    mime = _docs.MIME_TYPES.get(fmt) or "application/octet-stream"
    digest = hashlib.sha256(data).hexdigest()
    db = SessionLocal()
    try:
        _docs.enforce_document_quota(db, user_id=int(uid), run_id=run_id, adding_bytes=len(data))
        art = AiArtifact(
            user_id=int(uid),
            conversation_id=int(conversation_id) or None,
            run_id=run_id,
            title=safe_title,
            filename=filename,
            format=fmt,
            mime_type=mime,
            size_bytes=len(data),
            sha256=digest,
            content=data,
        )
        db.add(art)
        db.flush()
        art_id = int(art.id)
        db.add(
            AiDocumentUsage(
                user_id=int(uid),
                conversation_id=int(conversation_id) or None,
                run_id=run_id,
                artifact_id=art_id,
                size_bytes=len(data),
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    return {
        "id": art_id,
        "artifactId": art_id,
        "title": safe_title,
        "filename": filename,
        "format": fmt,
        "mimeType": mime,
        "sizeBytes": len(data),
        "sha256": digest,
        "runId": run_id,
        "conversationId": int(conversation_id),
        "downloadUrl": _docs.artifact_download_url(art_id),
    }


async def _drive_report_runtime(tid: str, payload: Dict[str, Any]) -> None:
    """一次 octop-harness 文字报告 run：冻结 prompt → 事件流 → 渲染/归档 → 任务收尾。"""
    t = TASKS.get(tid)
    if t is None:
        return
    try:
        t["start"] = time.time()
        prepared = _report_runtime_artifact_from_payload(payload)
        prompt = str(prepared.get("prompt") or "")
        meta = prepared.get("meta") or {}
        if not prompt.strip():
            raise ValueError("报告提示词为空，请重新生成预览")
        title = str(t.get("title") or meta.get("title") or "AI 报告").strip() or "AI 报告"
        fmt = str(t.get("format") or meta.get("format") or payload.get("format") or "md").strip().lower()
        if fmt not in ("md", "docx", "pdf"):
            raise ValueError(f"文字报告仅支持 md / docx / pdf，收到 {fmt!r}")
        try:
            uid = int(payload.get("userId") or t.get("userId") or 0)
        except (TypeError, ValueError):
            uid = 0
        if uid <= 0:
            raise ValueError("报告任务缺少登录用户归属，无法启动 octop-harness 运行")
        plan = payload.get("_runtime") if isinstance(payload.get("_runtime"), dict) else None
        if plan is None:
            plan = _report_runtime_plan_from_env(str(payload.get("model") or meta.get("model") or ""))
        db = SessionLocal()
        try:
            provider_row = db.get(AiProvider, int(plan.get("providerId") or 0))
            if provider_row is None or int(provider_row.enabled or 0) != 1:
                raise ValueError("所选 AI 服务商不存在或已停用，请重新生成报告预览")
            from app.services import ai_agent as _ai_agent
            from app.api.v1 import ai_tools as _ai_tools

            snapshot = _ai_agent.snapshot_provider(provider_row)
            model = str(plan.get("model") or provider_row.model or "").strip()
            if not model:
                raise ValueError("所选 AI 服务商没有可用模型")
            conv = AiConversation(
                user_id=uid,
                provider_id=int(provider_row.id),
                model=model[:100],
                title=("AI 报告：" + title)[:200],
            )
            db.add(conv)
            db.commit()
            db.refresh(conv)
            conv_id = int(conv.id)
            provider_id = int(provider_row.id)
            provider_name = str(provider_row.name or "")
        finally:
            db.close()

        t["engine"] = "octop-harness"
        t["providerId"] = provider_id
        t["providerName"] = provider_name
        t["model"] = model
        t["conversationId"] = conv_id
        t["userId"] = uid
        _step(
            tid,
            "连接 Self AI Runtime",
            "run",
            f"octop-harness · 服务商 {provider_name} · 模型 {model}",
        )
        # 模型长时间思考/审批可能没有 delta；独立心跳 ticker 每 20s 刷新，避免被 GET task 误判 stale。
        _start_ticker(tid)
        requested = str(plan.get("requestedModel") or "")
        if requested and requested not in (model, f"{provider_name}/{model}"):
            _step(
                tid,
                "模型选择说明",
                "warn",
                f"预览模型 {requested} 未匹配到 Self 服务商，已使用 {provider_name} / {model}",
            )

        from app.services import ai_runtime

        messages = _report_runtime_messages(prepared)
        parts: List[str] = []
        error_text = ""
        got_done = False
        run_id: Optional[int] = None
        engine_version = ""
        usage: Dict[str, Any] = {}
        last_touch = time.time()
        started = time.time()
        async for ev in ai_runtime.run_runtime_agent_events(
            user_id=uid,
            conversation_id=conv_id,
            provider=snapshot,
            model=model,
            messages=messages,
            params={},
            user_content=prompt,
            provider_id=provider_id,
            provider_name=provider_name,
            started=started,
            allowed_tool_names=None,
            # 无人值守报告只给只读工具：写工具一律不暴露（不是依赖系统提示词约束），
            # 也不提供需要等用户响应的追问，避免审批/提问卡住到 180s 超时。
            excluded_tool_names=list(_ai_tools.WRITE_TOOL_NAMES) + ["ask_user_question"],
        ):
            if not isinstance(ev, dict):
                continue
            etype = str(ev.get("type") or "")
            if etype == "run_start":
                raw_run_id = ev.get("runId")
                if isinstance(raw_run_id, int):
                    run_id = raw_run_id
                trace_id = str(ev.get("traceId") or "")
                engine_version = str(ev.get("engineVersion") or "")
                t["runId"] = run_id
                t["traceId"] = trace_id
                t["engineVersion"] = engine_version
                _step(
                    tid,
                    "self octop-harness 已启动",
                    "ok",
                    f"run #{run_id} · {engine_version or 'unknown'} · trace {trace_id[:12]}",
                )
            elif etype == "delta":
                piece = ev.get("delta")
                if isinstance(piece, str) and piece:
                    parts.append(piece)
                # 流式输出期间也要持续刷新心跳，否则 GET task 的 4 分钟 stale 判定会误杀
                t["partialChars"] = sum(len(p) for p in parts)
                if time.time() - last_touch >= 2:
                    _save_task(tid)
                    last_touch = time.time()
            elif etype == "tool_start":
                name = str(ev.get("name") or "tool")
                _step(tid, "工具 · " + str(ev.get("title") or name)[:80], "run", name[:120])
            elif etype == "tool_result":
                ok = bool(ev.get("ok"))
                res = str(ev.get("result") or "").replace("\n", " ")[:160]
                _step(tid, "工具完成", "ok" if ok else "fail", (("ok " if ok else "失败 ") + res).strip())
            elif etype == "approval_required":
                t["pendingApprovalId"] = ev.get("approvalId")
                _step(
                    tid,
                    "等待人工审批",
                    "warn",
                    f"Agent 请求调用 {str(ev.get('name') or '写入类工具')}；报告任务不会自动批准，"
                    "请在 AI 助手中处理或等待审批超时",
                )
            elif etype == "approval_resolved":
                _step(tid, "人工审批已处理", "ok", f"approval #{ev.get('approvalId')} · {ev.get('status')}")
                t.pop("pendingApprovalId", None)
            elif etype == "question_required":
                _step(
                    tid,
                    "等待用户回答",
                    "warn",
                    "Agent 向用户提问；报告任务无人值守，不会自动回答，请等待超时或重新生成",
                )
            elif etype == "question_resolved":
                _step(tid, "用户已回答", "ok", f"question #{ev.get('questionId')} · {ev.get('status')}")
            elif etype == "error":
                error_text = str(ev.get("error") or "AI Runtime 执行失败")
            elif etype == "done":
                got_done = True
                raw_usage = ev.get("usage")
                if isinstance(raw_usage, dict):
                    usage = raw_usage
                t["usage"] = usage
                if ev.get("latencyMs") is not None:
                    t["latencyMs"] = ev.get("latencyMs")

        if error_text:
            raise RuntimeError(error_text)
        if not got_done:
            raise RuntimeError("AI Runtime 流意外结束，未返回 done 事件")
        markdown = _clean_report_runtime_markdown("".join(parts))
        if not markdown:
            raise RuntimeError("AI Runtime 没有返回报告正文")

        file_info: Optional[Dict[str, Any]] = None
        artifact_bytes = markdown.encode("utf-8")
        if fmt in ("docx", "pdf"):
            try:
                rendered = render_fallback_file(
                    fmt, title, markdown, template=str(payload.get("template") or "simple"), images=None
                )
                if not rendered:
                    raise ValueError("渲染结果为空")
                file_info = save_report_file(tid, rendered, fmt)
                artifact_bytes = rendered
                _step(tid, "生成交付文件", "ok", f"{fmt.upper()} · {max(1, len(rendered) // 1024)} KB")
            except Exception as exc:  # noqa: BLE001
                file_info = None
                artifact_bytes = markdown.encode("utf-8")
                _step(tid, "生成交付文件", "warn", f"{type(exc).__name__}: {str(exc)[:160]}，保留 Markdown")

        artifact_fmt = fmt if file_info else "md"
        artifact_public: Optional[Dict[str, Any]] = None
        artifact_id: Optional[int] = None
        artifact_url = ""
        try:
            artifact_public = _save_report_runtime_artifact(
                uid=uid,
                conversation_id=conv_id,
                run_id=run_id,
                title=title,
                fmt=artifact_fmt,
                data=artifact_bytes,
            )
            artifact_id = int(artifact_public["id"])
            artifact_url = str(artifact_public["downloadUrl"])
            _step(tid, "归档交付物", "ok", f"文档产物 #{artifact_id} · {len(artifact_bytes)} 字节")
        except Exception as exc:  # noqa: BLE001
            _step(tid, "归档交付物", "warn", f"{type(exc).__name__}: {str(exc)[:160]}")

        doc_id: Optional[int] = None
        db = None
        try:
            db = SessionLocal()
            doc = BizPptDoc(
                name=title[:180],
                doc_type=(fmt if file_info and fmt in ("docx", "pdf") else "md"),
                content=markdown,
                file_url=(file_info or {}).get("fileUrl"),
                source="octop",
                task_id=tid,
                username=str(payload.get("username") or ""),
            )
            db.add(doc)
            db.commit()
            doc_id = int(doc.id)
            _step(tid, "保存到我的文档", "ok", f"#{doc_id} · {len(markdown)} 字")
        except Exception as exc:  # noqa: BLE001
            try:
                if db is not None:
                    db.rollback()
            except Exception:  # noqa: BLE001
                pass
            _step(tid, "保存到我的文档", "warn", f"{type(exc).__name__}: {str(exc)[:160]}")
        finally:
            try:
                if db is not None:
                    db.close()
            except Exception:  # noqa: BLE001
                pass

        file_name = safe_file_name(title, fmt) if file_info else ""
        t["format"] = fmt
        t["fileName"] = file_name
        t["filePath"] = (file_info or {}).get("filePath", "")
        t["downloadUrl"] = (file_info or {}).get("downloadUrl", "")
        t["docId"] = doc_id
        t["artifactId"] = artifact_id
        t["artifactDownloadUrl"] = artifact_url
        t["output"] = {
            "markdown": markdown,
            "docId": doc_id,
            "format": fmt,
            "fileName": file_name,
            "downloadUrl": (file_info or {}).get("downloadUrl", ""),
            "fileUrl": (file_info or {}).get("fileUrl", ""),
            "artifactId": artifact_id,
            "artifactDownloadUrl": artifact_url,
            "engine": "octop-harness",
        }
        t["engine"] = "octop-harness"
        t["runId"] = run_id
        if artifact_public:
            t["artifact"] = artifact_public
        _step(
            tid,
            "完成",
            "ok",
            f"{len(markdown)} 字" + (" · 文件已生成" if file_info else "") + (" · 已归档" if artifact_id else ""),
        )
        _finish(tid, ok=True)
    except Exception as exc:  # noqa: BLE001
        # 任何 runtime / 数据库 / 渲染失败都要显式落到任务 error（前端可见）
        _step(tid, "报告生成失败", "fail", f"{type(exc).__name__}: {str(exc)[:200]}")
        _finish(tid, ok=False, error=f"{type(exc).__name__}: {exc}"[:300])


def _run_report_runtime(tid: str, payload: Dict[str, Any]) -> None:
    """后台线程入口：跑一次 asyncio 的 octop-harness 报告 run。"""
    try:
        asyncio.run(_drive_report_runtime(tid, payload))
    except Exception as exc:  # noqa: BLE001
        _step(tid, "报告生成失败", "fail", f"{type(exc).__name__}: {str(exc)[:200]}")
        _finish(tid, ok=False, error=f"{type(exc).__name__}: {exc}"[:300])


_PPT_RUNTIME_PROMPT = (
    "【Self octop-harness PPT 运行约定（最高优先级）】\n"
    "你运行在 self-controlled 的 octop-harness 工作区，不是旧 Octop 控制面。\n"
    "1. 本轮没有 octop 的 inbox/outbox 目录；运行配置已排除写入、编辑、执行、发送文件类工具"
    "和向用户提问工具，PPT 任务不会请求人工审批或等待用户回答。只读工具以运行时实际提供的清单为准。\n"
    "2. 最终回答只输出一个 JSON 对象："
    '{\"slides\":[{\"title\":\"页标题\",\"bullets\":[\"要点1\",\"要点2\"]}]}。'
    "不要输出 Markdown 正文或代码围栏。\n"
    "3. 严格基于给定数据摘要中的事实和数字，不得编造；数字只能来自数据摘要或只读工具返回。\n"
    "4. 系统会解析这份大纲并确定性地渲染成 pptx；不需要也不应该自行写文件。"
)


def _ppt_runtime_dataset_context(
    tid: str, db: Any, user: Any, codes: List[str], year: Any
) -> tuple:
    """读取预览同一口径的数据集，生成 outline prompt 所需的摘要和原生图表数据。

    与本地 PPT 管线保持一致；单个数据集失败只告警，不把整个任务打断。
    """
    from app.api.v1.dataset import DATASETS

    start = end = None
    try:
        if year:
            y = int(year)
            start, end = "%d-01-01" % y, "%d-12-31" % y
    except (TypeError, ValueError):
        start = end = None
    ds_rows: Dict[str, Any] = {}
    ds_brief: Dict[str, Any] = {"period": f"{start or '不限'} ~ {end or '不限'}", "datasets": {}}
    close = {"records": 0, "hours": 0.0, "projects": 0}
    for code in codes:
        cfg = DATASETS.get(code)
        if not cfg:
            _step(tid, f"数据集 {code}", "warn", "不存在，已跳过")
            continue
        try:
            data = cfg["fn"](db, user, {"start": start, "end": end})
            rows = data.get("rows") or []
            ds_rows[code] = data
            ds_brief["datasets"][code] = {
                "name": cfg["name"],
                "digest": data.get("digest") or {},
                "rows": rows[:12],
            }
            if code == "daily_work":
                close["records"] = len(rows)
                close["hours"] = round(sum(r.get("工时", 0) or 0 for r in rows), 1)
                close["projects"] = len({r.get("项目") for r in rows if r.get("项目")})
            elif code == "daily_by_project" and not close["records"]:
                close["records"] = sum(int(r.get("记录数", 0) or 0) for r in rows)
                close["hours"] = round(sum(r.get("工时", 0) or 0 for r in rows), 1)
                close["projects"] = len(rows)
            _step(tid, f"读取数据集：{cfg['name']}", "ok", f"{len(rows)} 行")
        except Exception as exc:  # noqa: BLE001
            try:
                db.rollback()
            except Exception:  # noqa: BLE001
                pass
            _step(tid, f"读取数据集：{cfg['name']}", "warn", str(exc)[:80])
    ds_brief["close"] = close

    charts: List[Dict[str, Any]] = []
    try:
        bp = (ds_rows.get("daily_by_project") or {}).get("rows") or []
        bp_sorted = sorted(
            [r for r in bp if (r.get("工时") or 0) > 0],
            key=lambda r: float(r.get("工时") or 0),
            reverse=True,
        )[:8]
        if bp_sorted:
            charts.append(
                {
                    "title": "项目工时分布（小时）",
                    "kind": "col",
                    "categories": [str(r.get("项目") or "未填写")[:14] for r in bp_sorted],
                    "values": [round(float(r.get("工时") or 0), 1) for r in bp_sorted],
                }
            )
        bm = (ds_rows.get("daily_by_month") or {}).get("rows") or []
        bm_sorted = sorted(bm, key=lambda r: str(r.get("月份") or ""))
        if len(bm_sorted) >= 2:
            charts.append(
                {
                    "title": "按月工时趋势（小时）",
                    "kind": "line",
                    "categories": [str(r.get("月份") or "") for r in bm_sorted],
                    "values": [round(float(r.get("工时") or 0), 1) for r in bm_sorted],
                }
            )
    except Exception as exc:  # noqa: BLE001
        _step(tid, "生成图表", "warn", str(exc)[:80])
    return ds_rows, ds_brief, charts


def _ppt_runtime_template_context(db: Any, prepared: Dict[str, Any]) -> tuple:
    """把预览时冻结的模板引用解析为模板文件与结构；不按当前 templateId 重新选择模板。"""
    tpl = prepared.get("template")
    template_info: Dict[str, Any] = {}
    template_path: Optional[str] = None
    template_kind = "pptx"
    tpl_id: Optional[int] = None
    if not isinstance(tpl, dict):
        return template_info, template_path, template_kind, tpl_id
    try:
        tpl_id = int(tpl.get("id")) if tpl.get("id") not in (None, "") else None
    except (TypeError, ValueError):
        tpl_id = None
    src = str(tpl.get("src") or "").strip()
    if src:
        from app.api.v1 import ai_task as _ppt_ai

        template_kind = _ppt_ai._file_kind_of(src)
        if os.path.exists(src):
            template_path = src
    template_info = {
        "id": tpl_id,
        "name": str(tpl.get("name") or ""),
        "fileName": str(tpl.get("fileName") or "template.pptx"),
    }
    if tpl_id is not None:
        try:
            row = db.get(BizPptTemplate, tpl_id)
            if row is not None:
                template_info["name"] = str(getattr(row, "name", "") or template_info["name"])
                structure = json.loads(getattr(row, "slides_json", "") or "{}")
                if isinstance(structure, dict):
                    template_info.update(structure)
        except Exception:  # noqa: BLE001
            # 模板结构只影响提示词；文件仍在时渲染器仍可沿用模板版式。
            pass
    return template_info, template_path, template_kind, tpl_id


def _ppt_runtime_preview_outline_prompt(
    uid: int, payload: Dict[str, Any], meta: Dict[str, Any], tpl: Optional[Dict[str, Any]]
) -> str:
    """在预览阶段算出确认后真正会发送的 PPT 大纲提示词（数据口径与 worker 一致）。"""
    from app.api.v1 import ai_task as _ppt_ai

    db = SessionLocal()
    try:
        owner = db.get(User, uid) if uid else None
        if owner is None:
            raise ValueError("登录用户不存在，无法生成 PPT 预览")
        template_info, _path, _kind, _tpl_id = _ppt_runtime_template_context(db, {"template": tpl})
        codes = _norm_codes(payload.get("datasets") or meta.get("datasets"), _PPT_DEFAULT_DATASETS)
        _rows, ds_brief, _charts = _ppt_runtime_dataset_context(
            "", db, owner, codes, payload.get("year") or meta.get("year")
        )
    finally:
        db.close()
    prompt_body = dict(payload)
    prompt_body["extra"] = meta.get("extra") if meta.get("extra") is not None else payload.get("extra")
    return _ppt_ai._ppt_outline_prompt(template_info, ds_brief, prompt_body)


async def _drive_ppt_runtime(tid: str, payload: Dict[str, Any]) -> None:
    """单次 octop-harness PPT run：模型只出大纲 JSON → 原生渲染器 → 入库/预览/归档。"""
    t = TASKS.get(tid)
    if t is None:
        return
    try:
        t["start"] = time.time()
        prepared = payload.get("_prepared") if isinstance(payload.get("_prepared"), dict) else None
        if not prepared:
            raise ValueError("PPT 预览数据缺失，请重新生成预览")
        meta = prepared.get("meta") if isinstance(prepared.get("meta"), dict) else {}
        title = str(t.get("title") or meta.get("title") or "AI PPT").strip() or "AI PPT"
        try:
            uid = int(payload.get("userId") or t.get("userId") or 0)
        except (TypeError, ValueError):
            uid = 0
        if uid <= 0:
            raise ValueError("PPT 任务缺少登录用户归属，无法启动 octop-harness 运行")
        plan = payload.get("_runtime") if isinstance(payload.get("_runtime"), dict) else None
        if plan is None:
            plan = _ppt_runtime_plan_from_env(str(payload.get("model") or meta.get("model") or ""))

        db = SessionLocal()
        try:
            provider_row = db.get(AiProvider, int(plan.get("providerId") or 0))
            if provider_row is None or int(provider_row.enabled or 0) != 1:
                raise ValueError("所选 AI 服务商不存在或已停用，请重新生成 PPT 预览")
            from app.services import ai_agent as _ai_agent

            snapshot = _ai_agent.snapshot_provider(provider_row)
            model = str(plan.get("model") or provider_row.model or "").strip()
            if not model:
                raise ValueError("所选 AI 服务商没有可用模型")
            conv = AiConversation(
                user_id=uid,
                provider_id=int(provider_row.id),
                model=model[:100],
                title=("AI PPT：" + title)[:200],
            )
            db.add(conv)
            db.commit()
            db.refresh(conv)
            conv_id = int(conv.id)
            provider_id = int(provider_row.id)
            provider_name = str(provider_row.name or "")
        finally:
            db.close()

        t["engine"] = "octop-harness"
        t["mode"] = "octop"
        t["kind"] = "ppt"
        t["format"] = "pptx"
        t["providerId"] = provider_id
        t["providerName"] = provider_name
        t["model"] = model
        t["conversationId"] = conv_id
        t["userId"] = uid
        _step(
            tid,
            "连接 Self AI Runtime",
            "run",
            f"octop-harness · 服务商 {provider_name} · 模型 {model}",
        )
        _start_ticker(tid)
        requested = str(plan.get("requestedModel") or "")
        if requested and requested not in (model, f"{provider_name}/{model}"):
            _step(
                tid,
                "模型选择说明",
                "warn",
                f"预览模型 {requested} 未匹配到 Self 服务商，已使用 {provider_name} / {model}",
            )

        codes = _norm_codes(payload.get("datasets") or meta.get("datasets"), _PPT_DEFAULT_DATASETS)
        year = payload.get("year") or meta.get("year")
        db = SessionLocal()
        try:
            owner = db.get(User, uid)
            if owner is None:
                raise ValueError("登录用户不存在，无法生成 PPT")
            template_info, template_path, template_kind, tpl_id = _ppt_runtime_template_context(
                db, prepared
            )
            if isinstance(prepared.get("template"), dict) and not template_path:
                _step(tid, "模板文件", "warn", "预览时的模板文件已不可用，改用内置版式")
            ds_rows, ds_brief, charts = _ppt_runtime_dataset_context(tid, db, owner, codes, year)
        finally:
            db.close()

        from app.api.v1 import ai_task as _ppt_ai

        outline_prompt = str(prepared.get("prompt") or "")
        if not outline_prompt.strip():
            raise ValueError("PPT 预览缺少已确认的提示词，请重新生成预览")
        system_prompt = _PPT_RUNTIME_PROMPT
        frozen_data = str(prepared.get("dataMd") or "")
        if frozen_data:
            system_prompt += "\n\n【预览确认时冻结的工作数据摘要（inbox/data.md）】\n" + frozen_data
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": outline_prompt},
        ]
        _step(tid, "组装大纲提示词", "ok", f"{len(outline_prompt)} 字 · 仅要求输出 JSON 大纲")

        from app.services import ai_runtime
        from app.api.v1 import ai_tools as _ai_tools

        parts: List[str] = []
        error_text = ""
        got_done = False
        run_id: Optional[int] = None
        engine_version = ""
        usage: Dict[str, Any] = {}
        last_touch = time.time()
        started = time.time()
        async for ev in ai_runtime.run_runtime_agent_events(
            user_id=uid,
            conversation_id=conv_id,
            provider=snapshot,
            model=model,
            messages=messages,
            params={},
            user_content=outline_prompt,
            provider_id=provider_id,
            provider_name=provider_name,
            started=started,
            allowed_tool_names=None,
            excluded_tool_names=list(_ai_tools.WRITE_TOOL_NAMES) + ["ask_user_question"],
        ):
            if not isinstance(ev, dict):
                continue
            etype = str(ev.get("type") or "")
            if etype == "run_start":
                raw_run_id = ev.get("runId")
                if isinstance(raw_run_id, int):
                    run_id = raw_run_id
                trace_id = str(ev.get("traceId") or "")
                engine_version = str(ev.get("engineVersion") or "")
                t["runId"] = run_id
                t["traceId"] = trace_id
                t["engineVersion"] = engine_version
                _step(
                    tid,
                    "self octop-harness 已启动",
                    "ok",
                    f"run #{run_id} · {engine_version or 'unknown'} · trace {trace_id[:12]}",
                )
            elif etype == "delta":
                piece = ev.get("delta")
                if isinstance(piece, str) and piece:
                    parts.append(piece)
                t["partialChars"] = sum(len(p) for p in parts)
                if time.time() - last_touch >= 2:
                    _save_task(tid)
                    last_touch = time.time()
            elif etype == "tool_start":
                name = str(ev.get("name") or "tool")
                _step(tid, "工具 · " + str(ev.get("title") or name)[:80], "run", name[:120])
            elif etype == "tool_result":
                ok = bool(ev.get("ok"))
                res = str(ev.get("result") or "").replace("\n", " ")[:160]
                _step(tid, "工具完成", "ok" if ok else "fail", (("ok " if ok else "失败 ") + res).strip())
            elif etype == "approval_required":
                t["pendingApprovalId"] = ev.get("approvalId")
                _step(
                    tid,
                    "等待人工审批",
                    "warn",
                    f"Agent 请求调用 {str(ev.get('name') or '写入类工具')}；PPT 任务不会自动批准",
                )
            elif etype == "approval_resolved":
                _step(tid, "人工审批已处理", "ok", f"approval #{ev.get('approvalId')} · {ev.get('status')}")
                t.pop("pendingApprovalId", None)
            elif etype == "question_required":
                _step(tid, "等待用户回答", "warn", "Agent 向用户提问；PPT 任务无人值守，不会自动回答")
            elif etype == "question_resolved":
                _step(tid, "用户已回答", "ok", f"question #{ev.get('questionId')} · {ev.get('status')}")
            elif etype == "error":
                error_text = str(ev.get("error") or "AI Runtime 执行失败")
            elif etype == "done":
                got_done = True
                raw_usage = ev.get("usage")
                if isinstance(raw_usage, dict):
                    usage = raw_usage
                t["usage"] = usage
                if ev.get("latencyMs") is not None:
                    t["latencyMs"] = ev.get("latencyMs")

        if error_text:
            raise RuntimeError(error_text)
        if not got_done:
            raise RuntimeError("AI Runtime 流意外结束，未返回 done 事件")
        text = "".join(parts).strip()
        outline = _ppt_ai._parse_outline(text, 0)
        if outline:
            _step(tid, "解析大纲", "ok", f"{len(outline)} 页 · {len(text)} 字")
        else:
            _step(tid, "解析大纲", "warn", f"模型输出不是可用的大纲 JSON（{len(text)} 字），改用数据驱动大纲")
            outline = _ppt_ai._fallback_outline(ds_brief, title)
        if not outline:
            raise ValueError("未能生成 PPT 大纲")

        try:
            target_pages = int(template_info.get("slideCount") or 0)
        except (TypeError, ValueError):
            target_pages = 0
        if target_pages and len(outline) > target_pages:
            outline = outline[:target_pages]
            _step(tid, "大纲适配模板", "ok", f"按模板页数截断为 {target_pages} 页")
        if not outline:
            raise ValueError("PPT 大纲为空")

        out_name = safe_file_name(f"{title[:30]}-{time.strftime('%Y%m%d%H%M%S')}", "pptx")
        out_dir = _ppt_ai.PPT_OUT_DIR
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, f"{tid}.pptx")
        _step(tid, "填充模板", "run", f"{len(outline)} 页")
        # 模板时把同一份 outline 作为逐页内容交给原生填充器：清空模板旧文字，
        # 避免只做启发式文本替换而遗留上一份汇报的占位内容。
        render_pages = outline if template_path and template_kind == "pptx" else None
        pages = int(
            _ppt_ai._render_pptx(
                out_path,
                outline,
                template_path,
                template_kind,
                charts,
                pages=render_pages,
                ds_rows=ds_rows,
            )
        )
        if pages <= 0 or not os.path.isfile(out_path):
            raise ValueError("PPT 渲染结果为空")
        with open(out_path, "rb") as _fh:
            file_bytes = _fh.read()
        if not file_bytes:
            raise ValueError("PPT 渲染结果为空")
        _step(tid, "保存文件", "ok", f"{out_name} · {round(len(file_bytes) / 1024 / 1024, 2)}MB · {pages} 页")

        artifact_public = _save_report_runtime_artifact(
            uid=uid,
            conversation_id=conv_id,
            run_id=run_id,
            title=title,
            fmt="pptx",
            data=file_bytes,
        )
        artifact_id = int(artifact_public["id"])
        artifact_url = str(artifact_public["downloadUrl"])
        _step(tid, "归档交付物", "ok", f"文档产物 #{artifact_id} · {len(file_bytes)} 字节")

        md = "\n".join(
            f"## {s['title']}\n" + "\n".join(f"- {b}" for b in s["bullets"]) for s in outline
        )
        slides = _ppt_ai.markdown_to_slides(md, title)
        db = SessionLocal()
        try:
            doc = BizPptDoc(
                name=title[:80],
                slides=json.dumps(slides, ensure_ascii=False),
                slide_count=pages,
                cover_color="#1E293B",
                template_id=tpl_id,
                source="ai",
                file_url=f"/uploads/ppt-out/{tid}.pptx",
                task_id=tid,
                username=str(payload.get("username") or ""),
            )
            db.add(doc)
            db.commit()
            db.refresh(doc)
            doc_id = int(doc.id)
        finally:
            db.close()
        _step(tid, "保存到我的 PPT", "ok", f"#{doc_id} {title[:24]} · {pages} 页")

        previews: List[str] = []
        try:
            from app.api.v1.ppt import _slides_of

            _step(tid, "生成预览图", "run", "正在把 pptx 转成页面图片…")
            previews = _slides_of(f"doc-{doc_id}", out_path) or []
            _step(tid, "生成预览图", "ok", f"{len(previews)} 页")
        except Exception as exc:  # noqa: BLE001
            previews = []
            _step(tid, "生成预览图", "warn", str(exc)[:160])

        download_url = f"/api/v1/report/file/{tid}"
        t.update(
            docId=doc_id,
            pageCount=pages,
            previews=previews,
            title=title[:120],
            status="done",
            fileName=out_name,
            filePath=out_path,
            fileUrl=f"/uploads/ppt-out/{tid}.pptx",
            downloadUrl=download_url,
            format="pptx",
            mode="octop",
            engine="octop-harness",
            runId=run_id,
            conversationId=conv_id,
            artifactId=artifact_id,
            artifactDownloadUrl=artifact_url,
            artifact=artifact_public,
            output={
                "docId": doc_id,
                "fileName": out_name,
                "pageCount": pages,
                "downloadUrl": download_url,
                "fileUrl": f"/uploads/ppt-out/{tid}.pptx",
                "format": "pptx",
                "artifactId": artifact_id,
                "artifactDownloadUrl": artifact_url,
                "artifact": artifact_public,
                "sha256": artifact_public.get("sha256"),
                "sizeBytes": artifact_public.get("sizeBytes"),
                "engine": "octop-harness",
            },
        )
        _step(tid, "完成", "ok", f"共 {pages} 页")
        _finish(tid, ok=True)
    except Exception as exc:  # noqa: BLE001
        _step(tid, "PPT 生成失败", "fail", f"{type(exc).__name__}: {str(exc)[:200]}")
        _finish(tid, ok=False, error=f"{type(exc).__name__}: {exc}"[:300])


def _run_ppt_runtime(tid: str, payload: Dict[str, Any]) -> None:
    """后台线程入口：跑一次 asyncio 的 octop-harness PPT run。"""
    try:
        asyncio.run(_drive_ppt_runtime(tid, payload))
    except Exception as exc:  # noqa: BLE001
        _step(tid, "PPT 生成失败", "fail", f"{type(exc).__name__}: {str(exc)[:200]}")
        _finish(tid, ok=False, error=f"{type(exc).__name__}: {exc}"[:300])


def _run_report(tid: str, body: Dict[str, Any]) -> None:
    """octop 专家写文字报告（Markdown），与 PPT 走同一套 inbox/outbox 机制"""
    t = TASKS[tid]
    try:
        expert = body.get("expertId") or DEFAULT_EXPERT
        fmt = (body.get("format") or "md").lower()
        t["format"] = fmt
        t["start"] = time.time()
        # 从任务一开始就用心跳刷新进度，不等 agent/模板/提示词组装完（否则长耗时会被误判 stale）
        _start_ticker(tid)
        _step(tid, "连接 octop", "ok", OCTOP_URL)
        agent = ensure_agent(expert)
        aid = agent.get("agent_id")
        t["agent"] = aid
        _step(tid, "准备专家 agent", "ok", f"{aid} · expert={expert}")

        inbox, outbox = _inbox(aid), _outbox(aid)
        os.makedirs(inbox, exist_ok=True)
        os.makedirs(outbox, exist_ok=True)
        # 上一次投放的模板/任务文件先清掉，避免专家误读
        for _old in glob.glob(os.path.join(inbox, "template*")) + [os.path.join(inbox, "task.md")]:
            try:
                os.remove(_old)
            except OSError:
                pass
        for f in os.listdir(outbox):
            if f.lower().endswith((".md", ".txt", ".markdown", ".docx", ".pdf", ".pptx")):
                try:
                    os.remove(os.path.join(outbox, f))
                except OSError:
                    pass

        prep = body.get("_prepared") if isinstance(body.get("_prepared"), dict) else None
        year = int(body.get("year") or (time.localtime().tm_year if prep is None else (prep.get("meta") or {}).get("year") or time.localtime().tm_year))
        if prep is not None:
            # 确认后的任务使用 prepare 时冻结的数据与最终提示词，保证与用户看到的逐字一致
            data_md = str(prep.get("dataMd") or "")
            codes = _norm_codes(body.get("datasets") or (prep.get("meta") or {}).get("datasets"), _PPT_DEFAULT_DATASETS)
        else:
            codes = _norm_codes(body.get("datasets"), _PPT_DEFAULT_DATASETS)
            from app.core.database import SessionLocal

            db = SessionLocal()
            try:
                data_md = _build_digest(db, None, codes, year)
            finally:
                db.close()
        io.open(os.path.join(inbox, "data.md"), "w", encoding="utf-8").write(data_md)
        _step(tid, "投放数据", "ok", f"{len(data_md)} 字 · {len(codes)} 个数据集")

        kind = str(body.get("reportKind") or "monthly")
        extra = str(body.get("extra") or "").strip()
        period = str(body.get("period") or "").strip()
        # 每次开全新会话（octop 的会话挂在 agent 上，rebind 会重新开 thread）
        try:
            _th = octop_post(f"/api/agents/{aid}/threads?rebind=true", {})
            _step(tid, "新开会话", "ok", str((_th or {}).get("thread_id"))[:16])
        except Exception as _te:  # noqa: BLE001
            _step(tid, "新开会话", "warn", str(_te)[:100])
        # 模板（可选）：任何格式的报告都可以带一个模板做风格/结构参考
        template_file = ""
        _tpl2 = body.get("templateId")
        if prep is not None:
            _tpl = prep.get("template") or {}
            if _tpl.get("src"):
                template_file = str(_tpl.get("fileName") or ("template" + (os.path.splitext(str(_tpl["src"]))[1].lower() or ".pptx")))
                _dst2 = os.path.join(inbox, template_file)
                shutil.copyfile(str(_tpl["src"]), _dst2)
                _step(tid, "投放模板", "ok", str(_tpl.get("name") or template_file)[:20])
        elif _tpl2:
            try:
                _tpl_info = _resolve_template_info(_tpl2)
                if _tpl_info:
                    template_file = str(_tpl_info["fileName"])
                    _dst2 = os.path.join(inbox, template_file)
                    shutil.copyfile(str(_tpl_info["src"]), _dst2)
                    _step(tid, "投放模板", "ok", str(_tpl_info.get("name") or "模板")[:20])
                else:
                    _step(tid, "投放模板", "warn", "模板不存在或文件缺失，按无模板生成")
            except Exception as _te2:  # noqa: BLE001
                _step(tid, "投放模板", "warn", str(_te2)[:100])

        _pkind = str(body.get("reportKind") or body.get("kind") or "monthly")
        if prep is not None:
            prompt = str(prep.get("prompt") or "")
        else:
            prompt = _compose_report_prompt(
                expert=expert,
                pkind=_pkind,
                year=year,
                period=period,
                extra=extra,
                fmt=fmt,
                template_file=template_file,
            )
        t["prompt"] = prompt
        io.open(os.path.join(inbox, "task.md"), "w", encoding="utf-8").write(prompt)

        _mdl = str(body.get("model") or "").strip()

        def _drive_text_once(msg: str, note: str) -> int:
            try:
                return asyncio.run(_drive_text(aid, msg, tid, outbox, _mdl))
            except Exception as exc:  # noqa: BLE001
                _step(tid, note, "warn", f"{type(exc).__name__}: {str(exc)[:120]} · 同一会话再问一次")
                time.sleep(2)
                try:
                    return asyncio.run(_drive_text(aid, msg, tid, outbox, _mdl))
                except Exception as exc2:  # noqa: BLE001
                    _step(tid, note + "失败", "warn", f"{type(exc2).__name__}: {str(exc2)[:120]}")
                    return 0

        frames = _drive_text_once(prompt, "octop 连接中断")
        text = _wait_text_sync(outbox)
        if not text:
            _step(tid, "等文件落盘", "run", "专家还在思考/写文件，先等 2 分钟看有没有 report.md（不打扰会话）")
            for _i in range(24):
                time.sleep(5)
                text = _wait_text_sync(outbox)
                if text:
                    break
        _step(tid, "专家已产出", "ok", f"{frames} 帧" + (" · 已有文件" if text else ""))

        # 没产出文件就继续问：最多 3 轮，每轮等 ~4 分钟
        _ask = (
            "上一轮没有交出报告文件（outbox/report.md 不存在）。继续完成：\n"
            "1) 把报告正文写入 outbox/report.md（Markdown，800-1500 字）\n"
            "2) 不要只在对话里贴文字，必须落盘\n"
            "3) 写完 ls -l outbox 确认文件存在，只回一行 DONE；缺权限就回 FAILED: 原因。"
        )
        for _r in range(3):
            if text:
                break
            _step(tid, f"第 {_r + 1} 次追问", "run", "没拿到报告文件，让它把正文写到 outbox/report.md")
            try:
                _asyncio_run(_send_turn(aid, _ask, _mdl))
            except Exception:  # noqa: BLE001
                pass
            for _i in range(90):
                time.sleep(5)
                text = _wait_text_sync(outbox)
                if text:
                    break
        if not text:
            _step(tid, "同一会话再问一次", "run", "不换 thread：在当前会话里继续问，等更久（最多再等 15 分钟）")
            try:
                _asyncio_run(_send_turn(aid, _ask, _mdl))
            except Exception:  # noqa: BLE001
                pass
            for _i in range(180):
                time.sleep(5)
                text = _wait_text_sync(outbox)
                if text:
                    break
        if not text:
            _finish(tid, ok=False, error="专家追问 3 轮并重连重问后仍未产出报告文件")
            return
        # 1) 图片素材落到 /uploads/report-media/{tid}/，并把 Markdown 里的相对引用改写为可访问 URL
        md2, media = collect_outbox_media(tid, outbox, text)
        title_txt = (t.get("title") or "octop 文字报告").strip() or "octop 文字报告"
        file_info = None
        if fmt in ("docx", "pdf"):
            started = float(t.get("start") or 0)
            artifact = wait_outbox_artifact(outbox, fmt, started_at=started, timeout=180)
            if artifact:
                try:
                    with open(artifact, "rb") as _fh:
                        _fdata = _fh.read()
                    file_info = save_report_file(tid, _fdata, fmt)
                    _step(
                        tid,
                        "取回专家产物",
                        "ok",
                        f"{os.path.basename(artifact)} · {max(1, len(_fdata) // 1024)} KB（图表已嵌入）",
                    )
                except Exception as _ae:  # noqa: BLE001
                    _step(tid, "取回专家产物", "warn", f"{type(_ae).__name__}: {str(_ae)[:160]}")
                    file_info = None
            if not file_info:
                try:
                    _fdata = render_fallback_file(
                        fmt, title_txt, md2, template=(body.get("template") or "simple"), images=media
                    )
                    file_info = save_report_file(tid, _fdata, fmt)
                    _step(
                        tid,
                        "生成文件",
                        "ok",
                        f"专家未落盘 {fmt.upper()}，已由系统转换 · {max(1, len(_fdata) // 1024)} KB",
                    )
                except Exception as _fe:  # noqa: BLE001
                    _step(tid, "生成文件", "warn", f"{type(_fe).__name__}: {str(_fe)[:160]}，本次仅保留 Markdown")
                    file_info = None

        file_name = safe_file_name(title_txt, fmt) if file_info else ""
        doc_id = None
        try:
            _db = SessionLocal()
            _doc = BizPptDoc(
                name=title_txt[:180],
                doc_type=(fmt if file_info and fmt in ("docx", "pdf") else "md"),
                content=md2,
                file_url=(file_info or {}).get("fileUrl"),
                source="octop",
                task_id=tid,
                username=body.get("username") or "admin",
            )
            _db.add(_doc)
            _db.commit()
            doc_id = _doc.id
            _db.close()
            t["docId"] = doc_id
            t["kind"] = "report"
            _step(tid, "入库", "ok", f"我的文档 #{doc_id} · {len(md2)} 字")
        except Exception:  # noqa: BLE001
            pass
        t["format"] = fmt
        t["fileName"] = file_name
        t["filePath"] = (file_info or {}).get("filePath", "")
        t["downloadUrl"] = (file_info or {}).get("downloadUrl", "")
        t["output"] = {
            "markdown": md2,
            "docId": doc_id,
            "format": fmt,
            "fileName": file_name,
            "downloadUrl": (file_info or {}).get("downloadUrl", ""),
            "fileUrl": (file_info or {}).get("fileUrl", ""),
        }
        _step(tid, "完成", "ok", f"{len(md2)} 字" + (" · 文件已生成" if file_info else ""))
        _finish(tid, ok=True)
    except Exception as exc:  # noqa: BLE001
        _finish(tid, ok=False, error=f"{type(exc).__name__}: {exc}"[:300])


async def _drive_text(agent_id: str, prompt: str, tid: str, outbox: str, model: str = "") -> int:
    chat = asyncio.create_task(_chat(agent_id, prompt, tid, None, model))
    poll = asyncio.create_task(_wait_text(outbox))
    frames: List[Dict[str, Any]] = []
    try:
        done, _pending = await asyncio.wait({chat, poll}, return_when=asyncio.FIRST_COMPLETED)
        if poll in done and poll.result():
            _step(tid, "报告已落盘", "ok", "outbox/report.md")
        if chat.done():
            try:
                frames = chat.result()
            except Exception:  # noqa: BLE001
                frames = []
    finally:
        for task in (chat, poll):
            if not task.done():
                task.cancel()
        await asyncio.sleep(0.2)
    return len(frames)


def _wait_text_sync(outbox: str) -> Optional[str]:
    try:
        files = [f for f in os.listdir(outbox) if f.lower().endswith((".md", ".txt", ".markdown"))]
    except OSError:
        return None
    if not files:
        return None
    files.sort(
        key=lambda f: (f.lower() == "report.md", os.path.getmtime(os.path.join(outbox, f))),
        reverse=True,
    )
    return io.open(os.path.join(outbox, files[0]), encoding="utf-8", errors="replace").read()


# ---------------------------------------------------------------------------
# 两阶段 octop 生成：prepare 只组装并预览最终提示词/数据（不访问 octop、不建任务、不起线程）；
# confirm 由本人一次性确认后，才创建原任务并用 prepare 冻结的 prompt/data 启动。
# ---------------------------------------------------------------------------
_PREVIEWS: Dict[str, Dict[str, Any]] = {}
_PREVIEW_LOCK = threading.RLock()


def _preview_ttl_seconds() -> int:
    try:
        v = int(os.environ.get("OCTOP_PREVIEW_TTL", "1800"))
    except (TypeError, ValueError):
        v = 1800
    return max(30, min(v, 86400))


def _preview_max_items() -> int:
    try:
        v = int(os.environ.get("OCTOP_PREVIEW_MAX", "200"))
    except (TypeError, ValueError):
        v = 200
    return max(10, min(v, 5000))


def _preview_sweep(now: float) -> int:
    """调用方必须持有 _PREVIEW_LOCK。清掉已过期的预览（含已使用的）。"""
    expired = [k for k, v in _PREVIEWS.items() if float(v.get("expiresAt") or 0) <= now]
    for k in expired:
        _PREVIEWS.pop(k, None)
    return len(expired)


def _preview_owner_id(user: Any) -> int:
    try:
        return int(getattr(user, "id", 0) or 0)
    except (TypeError, ValueError):
        return 0


def _public_preview(entry: Dict[str, Any]) -> Dict[str, Any]:
    art = entry.get("artifact") or {}
    meta = art.get("meta") or {}
    data_md = str(art.get("dataMd") or "")
    tpl = art.get("template") or None
    template_public = None
    attachments: List[Dict[str, Any]] = [
        {
            "type": "data",
            "name": "inbox/data.md",
            "label": "工作数据摘要 · inbox/data.md",
            "chars": len(data_md),
            "note": "确认后与提示词一并投放到专家工作目录，作为报告/PPT 的数据来源。",
        }
    ]
    if tpl:
        template_public = {"id": tpl.get("id"), "name": tpl.get("name") or "模板", "fileName": tpl.get("fileName") or ""}
        attachments.append(
            {
                "type": "template",
                "name": "inbox/" + str(tpl.get("fileName") or ""),
                "label": "参考模板 · " + str(tpl.get("name") or "模板"),
                "note": "确认后复制到专家工作目录的 inbox 下；报告参考章节结构/标题风格，PPT 参考版式与配色。",
            }
        )
    out = {
        "previewId": entry["previewId"],
        "kind": entry["kind"],
        "prompt": str(art.get("prompt") or ""),
        "promptChars": len(str(art.get("prompt") or "")),
        "dataDigest": data_md,
        "dataDigestChars": len(data_md),
        "expertId": meta.get("expertId") or "",
        "model": meta.get("model") or "",
        "title": meta.get("title") or "",
        "format": meta.get("format") or "",
        "reportKind": meta.get("reportKind") or "",
        "period": meta.get("period") or "",
        "year": meta.get("year") or 0,
        "datasets": list(meta.get("datasets") or []),
        "template": template_public,
        "attachments": attachments,
        "createdAt": int(float(entry.get("createdAt") or 0)),
        "expiresAt": int(float(entry.get("expiresAt") or 0)),
        "ttlSeconds": int(float(entry.get("expiresAt") or 0) - float(entry.get("createdAt") or 0)),
    }
    if entry["kind"] == "ppt":
        out["workHint"] = _PPT_WORK_LABEL
    return out


def _build_octop_preview(body: Dict[str, Any], user: Any) -> Dict[str, Any]:
    """只在本地组装最终提示词 + 数据摘要 + 模板信息；绝不调用 Octop。"""
    kind = str(body.get("kind") or "").strip().lower()
    if kind not in ("report", "ppt"):
        raise ValueError("kind 仅支持 report 或 ppt")
    uname = str(getattr(user, "username", "") or "")
    uid = _preview_owner_id(user)
    expert = str(body.get("expertId") or DEFAULT_EXPERT).strip() or DEFAULT_EXPERT
    model = str(body.get("model") or "").strip()
    extra = str(body.get("extra") or "").strip()
    try:
        year = int(body.get("year") or time.localtime().tm_year)
    except (TypeError, ValueError):
        raise ValueError("年份格式不正确")
    if year < 2000 or year > 2100:
        raise ValueError("年份超出范围（2000-2100）")
    tpl_raw = body.get("templateId")
    tpl = None
    if tpl_raw not in (None, "", 0, "0"):
        tpl = _resolve_template_info(tpl_raw)
        if not tpl:
            raise ValueError("所选模板不存在或文件缺失，请重新选择模板")
    template_file = str((tpl or {}).get("fileName") or "")
    codes = _norm_codes(body.get("datasets"), _PPT_DEFAULT_DATASETS)
    now = time.time()
    ttl = _preview_ttl_seconds()

    if kind == "report":
        fmt = str(body.get("format") or "md").strip().lower()
        if fmt not in ("md", "docx", "pdf"):
            raise ValueError("文字报告仅支持 md / docx / pdf")
        pkind = str(body.get("reportKind") or "monthly").strip() or "monthly"
        period = str(body.get("period") or "").strip()
        title = str(body.get("title") or "octop 生成报告")
        db = SessionLocal()
        try:
            data_md = _build_digest(db, None, codes, year)
        finally:
            db.close()
        prompt = _compose_report_prompt(
            expert=expert,
            pkind=pkind,
            year=year,
            period=period,
            extra=extra,
            fmt=fmt,
            template_file=template_file,
        )
        payload: Dict[str, Any] = {
            "expertId": expert,
            "model": model,
            "title": title,
            "templateId": int(tpl["id"]) if tpl else None,
            "datasets": codes,
            "year": year,
            "extra": extra,
            "reportKind": pkind,
            "period": period,
            "format": fmt,
            "username": uname or "admin",
            "userId": uid,
        }
        meta = {
            "expertId": expert,
            "model": model,
            "title": title,
            "format": fmt,
            "reportKind": pkind,
            "period": period,
            "year": year,
            "datasets": codes,
            "extra": extra,
        }
    else:
        pages = 0
        try:
            pages = int(body.get("pages") or 0)
        except (TypeError, ValueError):
            pages = 0
        author = str(body.get("author") or "").strip()
        title = str(body.get("title") or "octop 生成 PPT")
        digest_in = str(body.get("digest") or "")
        if digest_in:
            data_md = digest_in
        else:
            db = SessionLocal()
            try:
                owner_row = db.query(User).filter(User.id == uid).first() if uid else None
                data_md = _build_digest(db, owner_row, codes, year)
            finally:
                db.close()
        prompt = _compose_ppt_prompt(extra, codes, template_file)
        payload = {
            "expertId": expert,
            "model": model,
            "title": title,
            "templateId": int(tpl["id"]) if tpl else None,
            "datasets": codes,
            "year": year,
            "extra": extra,
            "author": author,
            "pages": pages,
            "username": uname or "",
            "userId": uid,
        }
        meta = {
            "expertId": expert,
            "model": model,
            "title": title,
            "format": "pptx",
            "year": year,
            "datasets": codes,
            "extra": extra,
            "pages": pages,
            "author": author,
        }

    if kind == "ppt" and _report_engine_setting() == "octop_harness":
        # 预览里展示的大纲提示词必须是确认后真正发送的那一份，不能用旧 Octop 提示词。
        prompt = _ppt_runtime_preview_outline_prompt(uid, payload, meta, tpl)

    entry = {
        "previewId": uuid.uuid4().hex[:24],
        "ownerId": uid,
        "ownerName": uname,
        "kind": kind,
        "createdAt": now,
        "expiresAt": now + ttl,
        "used": False,
        "payload": payload,
        "artifact": {"prompt": prompt, "dataMd": data_md, "template": tpl, "meta": meta},
    }
    with _PREVIEW_LOCK:
        sweep_now = time.time()
        _preview_sweep(sweep_now)
        max_items = _preview_max_items()
        while len(_PREVIEWS) >= max_items:
            oldest = min(_PREVIEWS.items(), key=lambda kv: float(kv[1].get("createdAt") or 0))[0]
            _PREVIEWS.pop(oldest, None)
        _PREVIEWS[entry["previewId"]] = entry
    return entry


@router.post("/ppt/octop/prepare", summary="生成 octop 提示词预览（不发送给专家）", dependencies=[Depends(require_perm("report.ai.view"))])
async def octop_prepare(body: Dict[str, Any] = Body(default_factory=dict), user=Depends(get_current_user)):
    try:
        entry = _build_octop_preview(body, user)
    except ValueError as exc:
        return fail_response(message=str(exc), code=4001)
    except Exception as exc:  # noqa: BLE001
        return fail_response(message=f"生成提示词预览失败：{str(exc)[:160]}", code=4002)
    return success_response(_public_preview(entry))


@router.post("/ppt/octop/confirm", summary="确认发送已预览的 octop 提示词并启动任务", dependencies=[Depends(require_perm("report.ai.view"))])
async def octop_confirm(body: Dict[str, Any] = Body(default_factory=dict), user=Depends(get_current_user)):
    pid = str(body.get("previewId") or "").strip()
    if not pid:
        return fail_response(message="缺少 previewId，请重新点「生成报告」查看提示词", code=4000)
    uid = _preview_owner_id(user)
    uname = str(getattr(user, "username", "") or "")
    now = time.time()
    with _PREVIEW_LOCK:
        _preview_sweep(now)
        entry = _PREVIEWS.get(pid)
        if not entry:
            return fail_response(message="提示词预览已过期或不存在，请重新点「生成报告」", code=4004)
        if entry.get("ownerId") != uid or (not uid and entry.get("ownerName") != uname):
            return fail_response(message="无权确认他人的提示词预览", code=4030)
        if entry.get("used"):
            return fail_response(message="这份提示词已确认发送过，请勿重复提交；如需再次生成请重新点「生成报告」", code=4009)
        if float(entry.get("expiresAt") or 0) <= now:
            _PREVIEWS.pop(pid, None)
            return fail_response(message="提示词预览已过期或不存在，请重新点「生成报告」", code=4004)
        runtime_plan: Optional[Dict[str, Any]] = None
        if entry["kind"] in ("report", "ppt") and _report_engine_setting() == "octop_harness":
            _rt_meta = (entry.get("artifact") or {}).get("meta") or {}
            _rt_model = str((entry.get("payload") or {}).get("model") or _rt_meta.get("model") or "")
            try:
                if entry["kind"] == "ppt":
                    runtime_plan = _ppt_runtime_plan_from_env(_rt_model)
                else:
                    runtime_plan = _report_runtime_plan_from_env(_rt_model)
            except ValueError as exc:
                # 配置/服务商问题不能静默退回旧引擎，也不能消费一次性预览
                return fail_response(message=str(exc)[:200], code=4003)
        entry["used"] = True
        entry["usedAt"] = now
        artifact = entry["artifact"]
        meta = artifact.get("meta") or {}
        payload = dict(entry["payload"])
        payload["_prepared"] = artifact
        payload["username"] = uname or ("admin" if entry["kind"] == "report" else "")
        payload["userId"] = uid
        tid = uuid.uuid4().hex[:12]
        if entry["kind"] == "report":
            report_task = {
                "id": tid,
                "status": "running",
                "steps": [],
                "output": None,
                "error": None,
                "start": now,
                "updated": now,
                "heartbeatAt": now,
                "createdAt": int(now),
                "title": meta.get("title") or "octop 生成报告",
                "kind": "report",
                "format": meta.get("format") or "md",
                "expertId": meta.get("expertId") or DEFAULT_EXPERT,
                "username": payload["username"],
                "userId": uid,
                "previewId": pid,
                "prompt": artifact.get("prompt") or "",
                "finished": False,
            }
            if runtime_plan is not None:
                report_task.update(
                    {
                        "engine": "octop-harness",
                        "providerId": runtime_plan["providerId"],
                        "providerName": runtime_plan["providerName"],
                        "model": runtime_plan["model"],
                        "requestedModel": runtime_plan.get("requestedModel") or "",
                        "runId": None,
                        "conversationId": None,
                    }
                )
                payload["_runtime"] = runtime_plan
                worker = _run_report_runtime
            else:
                worker = _run_report
            TASKS[tid] = report_task
        else:
            ppt_task = {
                "id": tid,
                "status": "running",
                "steps": [],
                "engine": "octop",
                "kind": "ppt",
                "username": payload["username"],
                "finished": False,
                "startedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
                "start": now,
                "updated": now,
                "heartbeatAt": now,
                "createdAt": int(now),
                "title": meta.get("title") or "octop 生成 PPT",
                "expertId": meta.get("expertId") or DEFAULT_EXPERT,
                "userId": uid,
                "previewId": pid,
                "prompt": artifact.get("prompt") or "",
            }
            if runtime_plan is not None:
                ppt_task.update(
                    {
                        "mode": "octop",
                        "engine": "octop-harness",
                        "format": "pptx",
                        "output": None,
                        "error": None,
                        "providerId": runtime_plan["providerId"],
                        "providerName": runtime_plan["providerName"],
                        "model": runtime_plan["model"],
                        "requestedModel": runtime_plan.get("requestedModel") or "",
                        "runId": None,
                        "conversationId": None,
                    }
                )
                payload["_runtime"] = runtime_plan
                worker = _run_ppt_runtime
            else:
                worker = _run
            TASKS[tid] = ppt_task
        entry["taskId"] = tid
    threading.Thread(target=worker, args=(tid, payload), daemon=True).start()
    return success_response({"taskId": tid, "id": tid})


@router.post("/ppt/octop/report", summary="用 octop 专家写文字报告", dependencies=[Depends(require_perm("report.ai.view"))])
async def octop_report(body: Dict[str, Any] = Body(default_factory=dict), user=Depends(get_current_user)):
    if _report_engine_setting() == "octop_harness":
        payload = dict(body)
        uid = _preview_owner_id(user)
        uname = str(getattr(user, "username", "") or "")
        if uid <= 0:
            return fail_response(message="无法确定当前登录用户，不能启动报告生成", code=4001)
        try:
            runtime_plan = _report_runtime_plan_from_env(str(payload.get("model") or ""))
        except ValueError as exc:
            return fail_response(message=str(exc)[:200], code=4003)
        now = time.time()
        tid = hashlib.md5(f"{now}{payload.get('title','')}".encode()).hexdigest()[:12]
        TASKS[tid] = {
            "id": tid,
            "status": "running",
            "steps": [],
            "output": None,
            "error": None,
            "start": now,
            "updated": now,
            "heartbeatAt": now,
            "createdAt": int(now),
            "title": payload.get("title") or "octop 生成报告",
            "kind": "report",
            "format": str(payload.get("format") or "md").strip().lower() or "md",
            "expertId": payload.get("expertId") or DEFAULT_EXPERT,
            "engine": "octop-harness",
            "providerId": runtime_plan["providerId"],
            "providerName": runtime_plan["providerName"],
            "model": runtime_plan["model"],
            "requestedModel": runtime_plan.get("requestedModel") or "",
            "runId": None,
            "conversationId": None,
            "username": uname,
            "userId": uid,
            "finished": False,
        }
        # 数据归属以登录用户为准，客户端传的 username/userId 一律忽略
        payload["username"] = uname
        payload["userId"] = uid
        payload["_runtime"] = runtime_plan
        threading.Thread(target=_run_report_runtime, args=(tid, payload), daemon=True).start()
        return success_response({"taskId": tid, "id": tid})
    tid = hashlib.md5(f"{time.time()}{body.get('title','')}".encode()).hexdigest()[:12]
    TASKS[tid] = {
        "id": tid,
        "status": "running",
        "steps": [],
        "output": None,
        "error": None,
        "start": time.time(),
        "createdAt": int(time.time()),
        "title": body.get("title") or "octop 生成报告",
        "kind": "report",
        "expertId": body.get("expertId"),
        "username": getattr(user, "username", "") or "",
        "userId": _preview_owner_id(user),
    }
    body["username"] = getattr(user, "username", "admin")
    threading.Thread(target=_run_report, args=(tid, body), daemon=True).start()
    return success_response({"taskId": tid, "id": tid})


@router.get("/ppt/octop/models", summary="octop 可选模型（provider/model）", dependencies=[Depends(require_perm("report.ai.view"))])
async def octop_models(db=Depends(get_db)):
    if _report_engine_setting() == "octop_harness":
        # Self 运行时：只列能被 _resolve_report_runtime_plan 精确解析回本行的 OpenAI 兼容服务商。
        rows = (
            db.query(AiProvider)
            .filter(AiProvider.enabled == 1)
            .order_by(AiProvider.id.asc())
            .all()
        )
        items = []
        for row in rows:
            pn = str(row.name or "").strip()
            mid = str(row.model or "").strip()
            protocol = str(row.protocol or "openai").strip().lower() or "openai"
            if not pn or not mid or protocol != "openai":
                continue
            ref = f"{pn}/{mid}"
            try:
                plan = _resolve_report_runtime_plan(db, ref)
            except ValueError:
                continue
            # 预览/确认会按同一 ref 解析；解析不到本行（或会产生 fallback warning）的条目不列。
            if (
                int(plan.get("providerId") or 0) != int(row.id)
                or str(plan.get("model") or "") != mid
                or ref != str(plan.get("providerName") or "") + "/" + str(plan.get("model") or "")
            ):
                continue
            items.append({"ref": ref, "label": mid, "provider": pn, "model": mid})
            if len(items) >= 200:
                break
        return success_response({"items": items})
    try:
        rows = octop_get("/api/providers/resolved") or []
    except Exception as e:  # noqa: BLE001
        return success_response({"items": [], "error": str(e)[:200]})
    items = []
    for m in rows or []:
        pn = str(m.get("provider_name") or "").strip()
        mid = str(m.get("model") or "").strip()
        if not pn or not mid:
            continue
        items.append({"ref": f"{pn}/{mid}", "label": (m.get("name") or mid), "provider": pn, "model": mid})
    return success_response({"items": items[:200]})


@router.get("/ppt/octop/experts", summary="octop 专家（实际 agent + 预设）", dependencies=[Depends(require_perm("report.ai.view"))])
async def octop_experts(db=Depends(get_db)):
    """以 octop 里真实存在的 agent 为主（含用户新建的专家），再补上还没建 agent 的预设。"""
    if _report_engine_setting() == "octop_harness":
        rows = (
            db.query(AiExpert)
            .filter(AiExpert.enabled.is_(True))
            .order_by(AiExpert.sort_order.asc(), AiExpert.id.asc())
            .all()
        )
        items: List[Dict[str, Any]] = []
        for expert in rows:
            code = str(expert.code or "").strip()
            if not code:
                continue
            desc = str(expert.tagline or "").strip() or str(expert.description or "").strip()
            items.append(
                {
                    "id": code,
                    "name": str(expert.name or "").strip() or code,
                    "desc": desc[:80],
                    "kind": "agent",
                    "usable": True,
                }
            )
        return success_response(items)
    items: List[Dict[str, Any]] = []
    try:
        names = set()
        for a in _agents():
            nm = a.get("name") or a.get("display_name") or str(a.get("id"))
            names.add(nm)
            items.append(
                {
                    "id": f"agent:{a.get('id')}",
                    "agentId": a.get("id"),
                    "name": nm,
                    "desc": (a.get("description") or a.get("goal") or "已实例化的专家（可直接调用）")[:80],
                    "kind": "agent",
            "mode": _agent_mode(a),
            "usable": _agent_mode(a) != "craft",
                }
            )
    except Exception:  # noqa: BLE001
        names = set()
    try:
        data = octop_get("/api/experts")
        presets = data if isinstance(data, list) else data.get("items", [])
        for e in presets:
            nm = (e.get("label") or {}).get("zh") or e.get("id")
            if nm in names:
                continue
            items.append(
                {
                    "id": e.get("id"),
                    "agentId": None,
                    "name": nm,
                    "desc": ((e.get("description") or {}).get("zh") or "")[:80],
                    "kind": "preset",
                }
            )
    except Exception:  # noqa: BLE001
        pass
    return success_response(items)


def _report_task_visible(task: Dict[str, Any], user: Any, db: Any) -> bool:
    """报告任务按所有者可见；仅真实启用中的管理员角色可查看全部任务。"""
    try:
        if is_superuser(user, db):
            return True
    except Exception:  # noqa: BLE001
        pass
    uid = int(getattr(user, "id", 0) or 0)
    if task.get("userId") not in (None, ""):
        try:
            return uid > 0 and int(task.get("userId") or 0) == uid
        except (TypeError, ValueError):
            return False
    uname = str(getattr(user, "username", "") or "")
    return bool(uname and str(task.get("username") or "") == uname)


@router.get("/ppt/octop/tasks", summary="octop PPT 任务列表（含失败）", dependencies=[Depends(require_perm("report.ai.view"))])
async def octop_tasks(
    limit: int = Query(50, ge=1, le=200),
    db=Depends(get_db),
    user: User = Depends(get_current_user),
):
    items: List[Dict[str, Any]] = []
    try:
        files = sorted(
            (f for f in os.listdir(TASK_DIR) if f.endswith(".json")),
            key=lambda n: os.path.getmtime(os.path.join(TASK_DIR, n)),
            reverse=True,
        )
    except Exception:  # noqa: BLE001
        files = []
    for name in files:
        tid = name[:-5]
        d = _load_task(tid) or {}
        if not _report_task_visible(d, user, db):
            continue
        st = d.get("status")
        if not st:
            steps_txt = " ".join(str(x.get("title") or "") for x in (d.get("steps") or []))
            bad = "没拿到产物" in steps_txt or "失败" in steps_txt or "会话结束" in steps_txt and "没拿到" in steps_txt
            st = "error" if (d.get("error") or bad) else ("done" if d.get("docId") else "running")
        items.append(
            {
                "id": tid,
                "title": d.get("title") or d.get("expertName") or "octop PPT",
                "status": st,
                "pages": d.get("pageCount") or 0,
                "docId": d.get("docId"),
                "kind": d.get("kind") or "ppt",
                "expert": d.get("expertName") or d.get("expertId"),
                "error": d.get("error"),
                "createdAt": d.get("createdAt"),
                "steps": len(d.get("steps") or []),
            }
        )
        if len(items) >= limit:
            break
    return success_response(items)


@router.get("/ppt/octop/health", summary="octop 连通性", dependencies=[Depends(require_perm("report.ai.view"))])
async def octop_health(db=Depends(get_db)):
    if _report_engine_setting() == "octop_harness":
        from app.services import ai_runtime

        try:
            runtime_ok = bool(ai_runtime.runtime_configured())
        except Exception:  # noqa: BLE001
            runtime_ok = False
        try:
            _resolve_report_runtime_plan(db, "")
            provider_ok = True
        except Exception:  # noqa: BLE001
            provider_ok = False
        agents = db.query(AiExpert).filter(AiExpert.enabled.is_(True)).count()
        ok = runtime_ok and provider_ok
        payload: Dict[str, Any] = {
            "ok": ok,
            "engine": "octop-harness",
            "agents": int(agents or 0),
            "runtimeConfigured": runtime_ok,
            "providerReady": provider_ok,
        }
        if not ok:
            payload["error"] = (
                "AI Runtime 未配置" if not runtime_ok else "没有可用的 OpenAI 兼容 AI 服务商"
            )
        return success_response(payload)
    try:
        agents = octop_get("/api/agents")
        n = len(agents) if isinstance(agents, list) else len(agents.get("items", []))
        return success_response({"ok": True, "url": OCTOP_URL, "agents": n})
    except Exception as exc:  # noqa: BLE001
        return success_response({"ok": False, "url": OCTOP_URL, "error": str(exc)[:160]})


@router.post("/ppt/octop/start", summary="用 octop 专家生成 PPT", dependencies=[Depends(require_perm("report.ai.view"))])
async def octop_start(body: Dict[str, Any] = Body(...), user=Depends(get_current_user)):
    tid = uuid.uuid4().hex[:12]
    TASKS[tid] = {
        "id": tid,
        "id": tid,
        "status": "running",
        "steps": [],
        "engine": "octop",
        "kind": "ppt",
        "username": getattr(user, "username", "") or "",
        "userId": getattr(user, "id", None) or 0,
        "finished": False,
        "startedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    payload = dict(body)
    # 数据归属以登录用户为准，客户端传的 userId/username 一律忽略（防越权取数）
    payload["username"] = getattr(user, "username", "") or ""
    payload["userId"] = getattr(user, "id", None) or 0
    threading.Thread(target=_run, args=(tid, payload), daemon=True).start()
    return success_response({"taskId": tid, "id": tid})


@router.get("/ppt/octop/task/{tid}", summary="查询 octop 生成进度", dependencies=[Depends(require_perm("report.ai.view"))])
async def octop_task(
    tid: str,
    db=Depends(get_db),
    user: User = Depends(get_current_user),
):
    with _TASKS_LOCK:
        t = TASKS.get(tid) or _load_task(tid)
        if not t:
            return fail_response(message="任务不存在或已过期", code=4004)
        if not _report_task_visible(t, user, db):
            return fail_response(message="任务不存在或无权查看", code=4004)
        TASKS.setdefault(tid, t)
        t = TASKS[tid]
        # 后端重启/线程挂掉后，磁盘上的任务会一直是 running：超过 4 分钟没有任何心跳就判为中断。
        # 心跳在 _progress / _heartbeat 中持续落盘，不能只依赖 _step（之前原地更新不落盘导致假超时）。
        try:
            if str(t.get("status")) == "running" and not t.get("finished"):
                touched = max(
                    float(t.get("heartbeatAt") or 0),
                    float(t.get("updated") or 0),
                    float(t.get("start") or 0),
                )
                if touched and time.time() - touched > 240:
                    _step(tid, "任务中断", "fail", "超过 4 分钟没有任何新心跳（后端重启或线程退出）")
                    t.update(
                        status="failed",
                        error="任务已中断（后端重启或超时），请重新生成",
                        finished=True,
                        finishedAt=time.strftime("%Y-%m-%d %H:%M:%S"),
                        end=time.time(),
                    )
                    _save_task(tid)
        except Exception:  # noqa: BLE001
            pass
        data = dict(t)
    data["startedAt"] = int(float(t.get("start") or 0))
    data["frames"] = int(t.get("frames") or 0)
    data["finished"] = bool(t.get("finished"))
    return success_response(data)


# ---------------------------------------------------------------------------
# 「我的 PPT」逐页图片 / 下载：挂在 /report 前缀下（外网只放行 /api/report|ppt|...）
# ---------------------------------------------------------------------------
@router.get(
    "/ppt/doc/{doc_id}/slides",
    summary="我的 PPT 逐页图片（report 前缀别名）",
    dependencies=[Depends(require_perm("report.ai.view"))],
)
async def doc_slides_alias(
    doc_id: int,
    refresh: int = Query(0),
    db=Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.api.v1.ppt import doc_slides as _impl
    return await _impl(doc_id=doc_id, refresh=refresh, db=db, current_user=current_user)


@router.get(
    "/ppt/doc/{doc_id}/file",
    summary="下载我的 PPT（report 前缀别名）",
    dependencies=[Depends(require_perm("report.ai.view"))],
)
async def doc_file_alias(
    doc_id: int,
    db=Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.api.v1.ppt import doc_file as _impl
    return await _impl(doc_id=doc_id, db=db, current_user=current_user)
