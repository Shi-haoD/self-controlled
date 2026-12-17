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
from app.core.perms import require_perm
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


TASK_DIR = os.environ.get("OCTOP_TASK_DIR") or "/app/uploads/ppt-tasks"


def _save_task(tid: str) -> None:
    """任务落盘：后端重启后历史步骤仍然可看"""
    t = TASKS.get(tid)
    if not t:
        return
    t["updated"] = time.time()
    try:
        os.makedirs(TASK_DIR, exist_ok=True)
        path = os.path.join(TASK_DIR, f"{tid}.json")
        tmp = path + ".tmp"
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
    t = TASKS.get(tid)
    if not t:
        return
    try:
        _mcp_audit_steps(tid)
    except Exception:  # noqa: BLE001
        pass
    t["status"] = "done" if ok else "failed"
    t["error"] = error
    t["end"] = time.time()
    t["cost"] = round(t["end"] - t.get("start", t["end"]), 1)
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
    t["updated"] = time.strftime("%H:%M:%S")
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
    """每 20 秒刷新一次「进度」步骤：已用时长 + 帧数 + outbox 状态，保证界面一直有正向反馈"""
    t = TASKS.get(tid)
    if not t or t.get("finished"):
        return
    started = float(t.get("start") or time.time())
    el = int(time.time() - started)
    frames = int(t.get("frames") or 0)
    steps = t["steps"]
    box = t.get("outbox") or ""
    files = 0
    if box and os.path.isdir(box):
        files = len([x for x in os.listdir(box) if x.lower().endswith((".pptx", ".ppt"))])
    title = f"进度 · 已 {el // 60} 分 {el % 60:02d} 秒"
    detail = f"收到 {frames} 帧 · outbox {files} 个文件" + (f" · {note}" if note else "")
    if steps and steps[-1]["title"].startswith("进度"):
        steps[-1].update(title=title, at=time.strftime("%H:%M:%S"), detail=detail, status="ok")
    else:
        _step(tid, title, "ok", detail)
    try:
        _mcp_audit_steps(tid)
    except Exception:  # noqa: BLE001
        pass
    else_note = None
    _ = else_note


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
    """长任务给个「还在跑」的活口：同一条步骤原地更新，不刷屏"""
    t = TASKS.get(tid)
    if not t:
        return
    t["frames"] = int(frames)
    started = float(t.get("start") or time.time())
    mins = max(1, int((time.time() - started) / 60))
    title = f"octop 处理中 · 已 {mins} 分钟 · {frames} 帧"
    steps = t["steps"]
    detail = "专家在逐页分析模板并改写内容，页数越多越久（20 页约 10-20 分钟）"
    if steps and steps[-1]["title"].startswith("octop 处理中"):
        steps[-1].update(title=title, at=time.strftime("%H:%M:%S"), detail=detail)
    else:
        _step(tid, title, "ok", detail)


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

        tpl_path = ""
        tpl_id = body.get("templateId")
        if tpl_id:
            db = SessionLocal()
            try:
                tpl = db.query(BizPptTemplate).filter(BizPptTemplate.id == int(tpl_id)).first()
                if tpl and tpl.file_url:
                    src = os.path.join("/app", tpl.file_url.lstrip("/"))
                    if os.path.exists(src):
                        _ext = os.path.splitext(src)[1].lower() or ".pptx"
                        tpl_path = os.path.join(inbox, "template" + _ext)
                        shutil.copyfile(src, tpl_path)
                db.close()
            finally:
                db.close()
            _step(tid, "投放模板", "ok" if tpl_path else "warn", os.path.basename(tpl_path) if tpl_path else "无模板，按纯文本生成")
        else:
            _step(tid, "不传模板", "ok", "未选模板，inbox 里不会放任何模板文件（专家自行设计版式）")

        data_md = inbox + "/data.md"
        digest = str(body.get("digest") or "")
        if not digest:
            try:
                db2 = SessionLocal()
                try:
                    user2 = db2.query(User).filter(User.id == int(body.get("userId") or 1)).first()
                    codes = body.get("datasets") or ["daily_by_project", "daily_by_month", "ledger"]
                    if isinstance(codes, str):
                        codes = [codes]
                    year = int(body.get("year") or time.localtime().tm_year)
                    digest = _build_digest(db2, user2, list(codes), year)
                finally:
                    db2.close()
            except Exception as exc:  # noqa: BLE001
                digest = ""
                _step(tid, "组装数据失败", "warn", str(exc)[:200])
        with open(data_md, "w", encoding="utf-8") as f:
            f.write(digest)
        _step(tid, "投放数据", "ok" if digest else "warn", f"{len(digest)} 字 → data.md")

        work = f"/data/.octop/agents/{aid}"
        extra = str(body.get("extra") or "").strip()
        codes = body.get("datasets") or []
        if isinstance(codes, str):
            codes = [codes]
        dims = ""
        if codes:
            try:
                from app.api.v1.dataset import DATASETS

                names = []
                for c in codes:
                    for d in DATASETS:
                        if d.get("code") == c:
                            names.append(f"{d.get('name')}（{d.get('desc')}）")
                            break
                if names:
                    dims = "；".join(names)
            except Exception:  # noqa: BLE001
                dims = ""

        # 提示词：优先读「提示词管理 → 述职 PPT（octop 专家）」（用户改过就用用户的），
        # 再拼上本次的 数据 / 模板 / 产物位置 / MCP 说明
        parts: List[str] = []
        _lib = _prompt_lib("ppt_octop")
        _tpl_desc = f"inbox/{os.path.basename(tpl_path)}" if tpl_path else "无模板（自行设计版式）"
        if _lib:
            parts.append(
                _lib.replace("{work}", str(work))
                .replace("{template}", _tpl_desc)
                .replace("{data_hint}", "inbox/data.md（摘要）+ 可调 MCP 工具查真实数据库")
                .replace("{pages}", "按模板页数；没有模板就 15-22 页")
                .replace("{extra}", extra or "无")
            )
        else:
            if extra:
                parts.append(extra)
            parts.append("数据：inbox/data.md —— 真实工作记录，数字必须原样使用，不许编造。")
            if dims:
                parts.append("数据维度：" + dims)
            if tpl_path:
                parts.append(f"模板：inbox/{os.path.basename(tpl_path)} —— 沿用它的版式与配色。")
        if extra and "{extra}" not in (_lib or ""):
            parts.append("补充要求：" + extra)
        if tpl_path and "{template}" not in (_lib or ""):
            parts.append(f"模板：inbox/{os.path.basename(tpl_path)} —— 沿用它的版式与配色。")
        parts.append(
            "你已接入 self-controlled MCP 服务（工具：project_overview / list_tables / describe_table / "
            "list_datasets / preview_dataset / report_history / query_readonly / api_routes）。"
            "需要核对明细数据时请直接调用 MCP 工具查真实数据库，不要只依赖 data.md，也不要编造数字。"
        )
        prompt = "\n\n".join(parts)
        if "outbox/result.pptx" not in prompt:
            prompt += f"\n\n产物：{work}/outbox/result.pptx（写完只回一行 DONE）。"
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
            t.update(status="failed", error=f"octop 未产出 pptx（已追问 {_rounds} 轮并重连重问）", finished=True)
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
        qc = _deck_check(dest, pages, int(body.get("pages") or 0))
        t["qc"] = qc
        if qc:
            _step(tid, "成品自检", "warn", "；".join(qc[:4]))
        else:
            _step(tid, "成品自检", "ok", f"{pages} 页 · 结构/视觉/页脚均通过")

        _step(tid, "完成", "ok", f"{pages} 页")
    except Exception as exc:  # noqa: BLE001
        t.update(status="failed", error=str(exc)[:300], finished=True)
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


def _run_report(tid: str, body: Dict[str, Any]) -> None:
    """octop 专家写文字报告（Markdown），与 PPT 走同一套 inbox/outbox 机制"""
    t = TASKS[tid]
    try:
        expert = body.get("expertId") or DEFAULT_EXPERT
        fmt = (body.get("format") or "md").lower()
        t["format"] = fmt
        t["start"] = time.time()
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

        year = int(body.get("year") or time.localtime().tm_year)
        codes = [str(c) for c in (body.get("datasets") or ["daily_by_project", "daily_by_month", "ledger"])]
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
        _start_ticker(tid)
        # 模板（可选）：任何格式的报告都可以带一个模板做风格/结构参考
        _tpl_note2 = ""
        _tpl2 = body.get("templateId")
        if _tpl2:
            try:
                _dbx2 = SessionLocal()
                try:
                    _row2 = _dbx2.query(BizPptTemplate).filter(BizPptTemplate.id == int(_tpl2)).first()
                    if _row2 and _row2.file_url:
                        _src2 = os.path.join("/app", _row2.file_url.lstrip("/"))
                        if os.path.exists(_src2):
                            _ext2 = os.path.splitext(_src2)[1].lower() or ".pptx"
                            _dst2 = os.path.join(inbox, "template" + _ext2)
                            shutil.copyfile(_src2, _dst2)
                            _tpl_note2 = f"\n模板：inbox/{os.path.basename(_dst2)} —— 参考它的章节结构、标题风格与用词，但不要照抄内容。"
                            _step(tid, "投放模板", "ok", (_row2.name or "模板")[:20])
                finally:
                    _dbx2.close()
            except Exception as _te2:  # noqa: BLE001
                _step(tid, "投放模板", "warn", str(_te2)[:100])

        _pkind = str(body.get("reportKind") or body.get("kind") or "monthly")
        _period_txt = period or (str(year) + " 年")
        _lib2 = _prompt_lib(_pkind)
        try:
            _tpl_name2 = os.path.basename(_dst2) if _tpl_note2 else "无"
        except Exception:  # noqa: BLE001
            _tpl_name2 = "无"
        if _lib2:
            prompt = _lib2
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
                f"写一份 {_period_txt} 的{PROMPT_KIND_CN.get(_pkind, '工作总结报告')}。\n"
                "要求：Markdown 输出；所有数字必须来自 data.md 或 MCP 查询，不要编造；"
                "每段先用一句话给结论再给依据。"
                + _tpl_note2 + "\n"
                f"写完后把全文保存到 outbox/report.md。{('补充要求：' + extra) if extra else ''}"
            )
        if _tpl_note2 and _tpl_note2 not in prompt:
            prompt += _tpl_note2
        prompt = prompt.replace("{period}", _period_txt).replace("{template}", _tpl_name2)
        # 运行时格式约束：覆盖提示词库里的「输出纯 Markdown」等冲突要求
        prompt += format_instruction(fmt, "octop")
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


@router.post("/ppt/octop/report", summary="用 octop 专家写文字报告", dependencies=[Depends(require_perm("report.ai.view"))])
async def octop_report(body: Dict[str, Any] = Body(default_factory=dict), user=Depends(get_current_user)):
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
    }
    body["username"] = getattr(user, "username", "admin")
    threading.Thread(target=_run_report, args=(tid, body), daemon=True).start()
    return success_response({"taskId": tid, "id": tid})


@router.get("/ppt/octop/models", summary="octop 可选模型（provider/model）", dependencies=[Depends(require_perm("report.ai.view"))])
async def octop_models():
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
async def octop_experts():
    """以 octop 里真实存在的 agent 为主（含用户新建的专家），再补上还没建 agent 的预设。"""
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


@router.get("/ppt/octop/tasks", summary="octop PPT 任务列表（含失败）", dependencies=[Depends(require_perm("report.ai.view"))])
async def octop_tasks(limit: int = Query(50, ge=1, le=200)):
    items: List[Dict[str, Any]] = []
    try:
        files = sorted(
            (f for f in os.listdir(TASK_DIR) if f.endswith(".json")),
            key=lambda n: os.path.getmtime(os.path.join(TASK_DIR, n)),
            reverse=True,
        )[:limit]
    except Exception:  # noqa: BLE001
        files = []
    for name in files:
        tid = name[:-5]
        d = _load_task(tid) or {}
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
    return success_response(items)


@router.get("/ppt/octop/health", summary="octop 连通性", dependencies=[Depends(require_perm("report.ai.view"))])
async def octop_health():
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
async def octop_task(tid: str):
    t = TASKS.get(tid) or _load_task(tid)
    if not t:
        return fail_response(message="任务不存在或已过期", code=4004)
    TASKS.setdefault(tid, t)
    # 后端重启/线程挂掉后，磁盘上的任务会一直是 running：超过 4 分钟没有任何心跳就判为中断
    try:
        if str(t.get("status")) == "running" and not t.get("finished"):
            touched = float(t.get("updated") or t.get("start") or 0)
            if touched and time.time() - touched > 240:
                _step(tid, "任务中断", "fail", "超过 4 分钟没有进度（后端重启或线程退出）")
                t.update(
                    status="failed",
                    error="任务已中断（后端重启或超时），请重新生成",
                    finished=True,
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
@router.get("/ppt/doc/{doc_id}/slides", summary="我的 PPT 逐页图片（report 前缀别名）")
async def doc_slides_alias(
    doc_id: int,
    refresh: int = Query(0),
    db=Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.api.v1.ppt import doc_slides as _impl
    return await _impl(doc_id=doc_id, refresh=refresh, db=db, current_user=current_user)


@router.get("/ppt/doc/{doc_id}/file", summary="下载我的 PPT（report 前缀别名）")
async def doc_file_alias(
    doc_id: int,
    db=Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.api.v1.ppt import doc_file as _impl
    return await _impl(doc_id=doc_id, db=db, current_user=current_user)
