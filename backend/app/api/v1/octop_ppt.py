"""AI 报告 / PPT 生成（Self octop-harness runtime）。

所有生成路径都只走 Self octop-harness：预览只在本机组装最终提示词与数据摘要，
用户确认后创建任务并由后台 worker 调用 ai_runtime 驱动模型产出报告或 PPT。
旧版 Octop 控制面直连（HTTP / WebSocket / inbox-outbox）已全部下线，不存在引擎开关。

保留的配置：
  OCTOP_EXPERT           默认专家编码，默认 drcnet-report
  OCTOP_TASK_DIR         任务状态落盘目录
  OCTOP_PREVIEW_TTL      预览有效期（秒），默认 1800（完整快照落 DB，确认后一次性消费）
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import io
import json
import os
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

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
    format_instruction,
    render_fallback_file,
    safe_file_name,
    save_report_file,
)

router = APIRouter()

DEFAULT_EXPERT = os.getenv("OCTOP_EXPERT", "drcnet-report")
TASKS: Dict[str, Dict[str, Any]] = {}
# 任务字典会被多个线程同时改：worker、进度 ticker、以及查询接口的 stale 检测
_TASKS_LOCK = threading.RLock()

TASK_DIR = os.environ.get("OCTOP_TASK_DIR") or "/app/uploads/ppt-tasks"

# 旧 Octop 知识库同步脚本 scripts/sync_octop_kb.py 仍复用下列签名配置与助手。
# 它们不属于报告/PPT 生成路径：Self octop-harness runtime 从不调用。
OCTOP_URL = os.getenv("OCTOP_URL", "http://octop:8088").rstrip("/")
OCTOP_SECRET_B64 = os.getenv("OCTOP_JWT_SECRET_B64", "")
OCTOP_UID = int(os.getenv("OCTOP_USER_ID", "1"))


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

def _progress(tid: str, note: str = "") -> None:
    """每 20 秒刷新一次「进度」步骤：已用时长 + 已收到的流式字数，保证界面一直有正向反馈。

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
        chars = int(t.get("partialChars") or 0)
        steps = t["steps"]
        title = f"进度 · 已 {el // 60} 分 {el % 60:02d} 秒"
        detail = f"octop-harness 运行中 · 已收到 {chars} 字" + (f" · {note}" if note else "")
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
    """后台线程：每 20 秒推进一次进度步骤，同时刷新任务心跳。"""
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

_PPT_DEFAULT_DATASETS = ["daily_by_project", "daily_by_month", "ledger"]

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

def _report_template_note(template_file: str) -> str:
    if not template_file:
        return ""
    return f"\n参考模板：{template_file} —— 参考它的章节结构、标题风格与用词，但不要照抄内容。"

def _compose_report_prompt(
    *, expert: str, pkind: str, year: int, period: str, extra: str, fmt: str, template_file: str = ""
) -> str:
    """文字报告的最终提示词；prepare 与确认后的 worker 必须使用同一份。"""
    _period_txt = period or (str(year) + " 年")
    _tpl_note = _report_template_note(template_file)
    _lib = _prompt_lib(pkind)
    _tpl_name = template_file or "无"
    _extra_txt = str(extra or "").strip()
    if _lib:
        prompt = _lib
        _has_extra_var = "{extra}" in prompt
        if _extra_txt and not _has_extra_var:
            prompt += "\n\n补充要求：" + _extra_txt
        prompt += (
            "\n\n数据：以下随提示提供的工作数据摘要 —— 真实工作记录，数字必须原样使用，不许编造。"
            "\n仅可调用本轮运行时实际提供的只读工具查询明细；没有提供的工具不要调用或声称已调用。"
            "\n交付：在最终回答中直接输出完整 Markdown 正文；系统会保存并按所选格式生成交付文件，"
            "不需要也不要尝试写入文件。"
        )
    else:
        prompt = (
            f"请以「{expert}」的专业身份，基于本次提供的工作数据摘要里的真实工作数据，"
            f"写一份 {_period_txt} 的{PROMPT_KIND_CN.get(pkind, '工作总结报告')}。\n"
            "要求：Markdown 输出；所有数字必须来自工作数据摘要或只读工具返回，不要编造；"
            "每段先用一句话给结论再给依据。"
            + _tpl_note + "\n"
            f"请在最终回答中直接输出完整正文，不要尝试写入文件。{('补充要求：' + _extra_txt) if _extra_txt else ''}"
        )
    if _tpl_note and _tpl_note not in prompt:
        prompt += _tpl_note
    # 旧 BizPrompt 里可能残留占位符；在真正发送前统一替换，绝不让 {work} 这类占位符发给模型。
    _values = {
        "period": _period_txt,
        "template": _tpl_name,
        "work": "本轮无文件工作目录；工作数据已随消息提供",
        "data_hint": "见随消息提供的工作数据摘要",
        "pages": "按内容需要完整呈现，不限制页数",
        "extra": _extra_txt or "无",
    }
    for _k, _v in _values.items():
        prompt = prompt.replace("{" + _k + "}", _v)
    # 运行时格式约束：覆盖提示词库里的「输出纯 Markdown」等冲突要求
    # 运行时把最终回答保存为交付内容并渲染文件，不再要求模型写 outbox。
    prompt += format_instruction(fmt, "local")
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

# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Self octop-harness 运行时（报告 / PPT 唯一生成引擎）
# ---------------------------------------------------------------------------
# 没有旧 Octop 回退路径，也没有 SC_AI_REPORT_ENGINE 开关：缺运行时配置、
# 服务商或用户归属都会显式失败（fail_response 或任务 error）。

_REPORT_RUNTIME_PROMPT = (
    "【Self octop-harness 报告运行约定（最高优先级）】\n"
    "你运行在 self-controlled 的 octop-harness 工作区。\n"
    "1. 本次工作数据已随本消息提供（见下方【工作数据摘要】），这是提示词中所有数据的唯一来源，"
    "内容与用户确认的预览一致。\n"
    "2. 请在最终回答里直接输出完整的 Markdown 报告正文：从标题开始，不要只给提纲或摘要，"
    "不要用 Markdown 代码围栏包住整篇报告。系统会把最终回答保存为交付内容，"
    "并按用户选择的格式生成交付文件；不需要也不应该自行写文件。\n"
    "3. 不要调用 write_file / edit_file / execute / send_file_to_user 等写入或执行类工具；"
    "这些调用会进入人工审批，而报告任务不会自动批准。"
    "只读工具以本轮运行时实际提供的清单为准，没有提供的工具不要调用或声称已调用。\n"
    "4. 数字只能来自工作数据摘要或工具返回，不得编造。\n"
)

def _resolve_report_runtime_plan(db: Any, model_ref: str, label: str = "报告") -> Dict[str, Any]:
    """从 Self 的 ai_provider 表选出本次 run 的 OpenAI 兼容服务商（不访问旧 Octop）。"""
    from app.services.ai_provider_catalog import provider_availability

    rows = db.query(AiProvider).order_by(AiProvider.id.asc()).all()
    ref = str(model_ref or "").strip()
    chosen = None
    model = ""
    matched = None
    if ref:
        prefix, _, suffix = ref.partition("/")
        prefix, suffix = prefix.strip(), suffix.strip()
        if prefix:
            for row in rows:
                if str(row.name or "").strip().casefold() == prefix.casefold():
                    matched = row
                    model = suffix or str(row.model or "").strip()
                    break
        if matched is None:
            for row in rows:
                if str(row.model or "").strip() == ref:
                    matched = row
                    model = ref
                    break
        if matched is None:
            raise ValueError(f"所选模型引用「{ref}」不可用，请重新选择模型")
        ok, reason = provider_availability(matched)
        if not ok:
            raise ValueError(reason)
        chosen = matched
    else:
        openai_rows = [
            r for r in rows
            if provider_availability(r)[0]
            and ((str(r.protocol or "openai").strip().lower() or "openai") == "openai")
        ]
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

def _frozen_messages(prepared: Dict[str, Any]) -> List[Dict[str, str]]:
    """Only send the exact messages frozen into the confirmed preview snapshot."""
    frozen = prepared.get("messages")
    if isinstance(frozen, list) and frozen:
        clean: List[Dict[str, str]] = []
        for item in frozen:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "").strip()
            if role not in ("system", "user", "assistant"):
                continue
            clean.append({"role": role, "content": str(item.get("content") or "")})
        if clean:
            return clean
    return []

def _report_runtime_messages(prepared: Dict[str, Any]) -> List[Dict[str, str]]:
    """Use the confirmed snapshot messages verbatim; never rebuild user-visible prompts here."""
    frozen = _frozen_messages(prepared)
    if frozen:
        return frozen
    prompt = str(prepared.get("prompt") or "")
    data_md = str(prepared.get("dataMd") or "")
    from app.services import ai_prompt_registry as _prompt_registry

    convention = _prompt_registry.effective_runtime_content("report_runtime") or _REPORT_RUNTIME_PROMPT
    system = convention + "\n\n【工作数据摘要（冻结预览）】\n" + data_md
    return [{"role": "system", "content": system}, {"role": "user", "content": prompt}]

def _ppt_runtime_messages(prepared: Dict[str, Any]) -> List[Dict[str, str]]:
    """Use the confirmed snapshot messages verbatim; never rebuild the outline prompt here."""
    frozen = _frozen_messages(prepared)
    if frozen:
        return frozen
    outline_prompt = str(prepared.get("prompt") or "")
    from app.services import ai_prompt_registry as _prompt_registry

    system_prompt = _prompt_registry.effective_runtime_content("ppt_runtime") or _PPT_RUNTIME_PROMPT
    frozen_data = str(prepared.get("dataMd") or "")
    if frozen_data:
        system_prompt += "\n\n【预览确认时冻结的工作数据摘要】\n" + frozen_data
    return [{"role": "system", "content": system_prompt}, {"role": "user", "content": outline_prompt}]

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
    "你运行在 self-controlled 的 octop-harness 工作区。\n"
    "1. 运行配置已排除写入、编辑、执行、发送文件类工具"
    "和向用户提问工具，PPT 任务不会请求人工审批或等待用户回答。"
    "只读工具以本轮运行时实际提供的清单为准；没有提供的工具不要调用或声称已调用。\n"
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
        messages = _ppt_runtime_messages(prepared)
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

# ---------------------------------------------------------------------------
# 两阶段 octop 生成：prepare 只组装并预览最终提示词/数据（不访问 octop、不建任务、不起线程）；
# confirm 由本人一次性确认后，才创建原任务并用 prepare 冻结的 prompt/data 启动。
# ---------------------------------------------------------------------------
def _preview_ttl_seconds() -> int:
    try:
        v = int(os.environ.get("OCTOP_PREVIEW_TTL", "1800"))
    except (TypeError, ValueError):
        v = 1800
    return max(30, min(v, 86400))

def _preview_owner_id(user: Any) -> int:
    try:
        return int(getattr(user, "id", 0) or 0)
    except (TypeError, ValueError):
        return 0

def _preview_display_messages(messages: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    last = len(messages) - 1
    for idx, message in enumerate(messages):
        role = str(message.get("role") or "")
        content = str(message.get("content") or "")
        if role == "system":
            label = "系统提示（最终合并文本）"
        elif role == "assistant":
            label = "历史回答"
        elif role == "user" and idx == last:
            label = "本次用户输入（含本次指令）"
        else:
            label = "历史用户输入"
        out.append({"index": idx + 1, "role": role, "label": label, "chars": len(content), "content": content})
    return out

def _octop_preview_manifest(kind: str, messages: List[Dict[str, str]], meta: Dict[str, Any], uid: int) -> Dict[str, Any]:
    from app.api.v1 import ai_tools as _ai_tools
    from app.services import ai_agent as _agent
    from app.services import ai_runtime as _runtime

    excluded = list(_ai_tools.WRITE_TOOL_NAMES) + ["ask_user_question"]
    warnings: List[str] = ["本次报告运行不设置采样参数，采用模型服务商的默认值。"]
    names: List[str] = []
    db = SessionLocal()
    try:
        row = db.get(User, int(uid)) if uid else None
        if row is not None:
            base_names = _agent.agent_tool_names(db, row)
            names = _runtime._filter_runtime_tool_names(base_names, None, excluded_tool_names=excluded)
        else:
            warnings.append("预览时未能确认当前登录用户，可用工具清单为空；确认后由运行时再次鉴权。")
    except Exception:  # noqa: BLE001
        warnings.append("预览时未能读取可用工具清单；确认后由运行时再次鉴权。")
    finally:
        db.close()
    tools: List[Dict[str, Any]] = []
    for name in names:
        spec = _ai_tools.TOOL_MAP.get(name) or {}
        tools.append({
            "name": name,
            "title": str(spec.get("title") or name),
            "kind": str(spec.get("kind") or "read"),
            "needsApproval": name in _ai_tools.WRITE_TOOL_NAMES,
        })
    if not names and not warnings[1:]:
        warnings.append("当前账号未启用 report.tools.use 或 Agent 工具权限，本次运行只使用模型本身。")
    return {
        "mode": kind,
        "engine": "octop-harness",
        "messages": _preview_display_messages(messages),
        "messageCount": len(messages),
        "totalChars": sum(len(m.get("content") or "") for m in messages),
        "params": {},
        "allowedToolNames": names,
        "tools": tools,
        "toolCount": len(names),
        "excludedTools": [
            {"name": name, "reason": "写操作需审批，报告任务不提供审批入口" if name in _ai_tools.WRITE_TOOL_NAMES else "报告任务不提供交互式提问"}
            for name in excluded
        ],
        "limits": {
            "maxModelRounds": _runtime.RUNTIME_MAX_MODEL_ROUNDS,
            "maxToolCalls": _runtime.RUNTIME_MAX_TOOL_CALLS,
            "timeoutSeconds": _runtime.RUNTIME_TIMEOUT_SECONDS,
        },
        "warnings": warnings,
    }

def _public_preview(entry: Dict[str, Any]) -> Dict[str, Any]:
    art = entry.get("artifact") or {}
    meta = art.get("meta") or {}
    data_md = str(art.get("dataMd") or "")
    tpl = art.get("template") or None
    template_public = None
    attachments: List[Dict[str, Any]] = [
        {
            "type": "data",
            "name": "工作数据摘要",
            "label": "工作数据摘要",
            "chars": len(data_md),
            "note": "已随预览冻结，确认后作为报告/PPT 的数据来源。",
        }
    ]
    if tpl:
        template_public = {"id": tpl.get("id"), "name": tpl.get("name") or "模板", "fileName": tpl.get("fileName") or ""}
        attachments.append(
            {
                "type": "template",
                "name": str(tpl.get("fileName") or "模板"),
                "label": "参考模板 · " + str(tpl.get("name") or "模板"),
                "note": "已随预览冻结；报告参考章节结构/标题风格，PPT 参考版式与配色。",
            }
        )
    manifest = entry.get("manifest") or {}
    out = {
        "previewId": entry["previewId"],
        "previewHash": str(entry.get("previewHash") or ""),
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
        "manifest": manifest,
    }
    for key in ("mode", "engine", "messages", "messageCount", "totalChars", "params", "allowedToolNames", "tools", "toolCount", "excludedTools", "limits", "warnings", "providerId", "providerName", "requestedModel", "resolvedModel"):
        if key in manifest:
            out[key] = manifest[key]
    return out

def _build_octop_preview(body: Dict[str, Any], user: Any) -> Dict[str, Any]:
    """只在本地组装最终提示词 + 数据摘要 + 模板信息，并把完整快照落 DB；绝不调用模型。"""
    from app.services import ai_prompt_preview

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

    if kind == "ppt":
        # 预览里展示的大纲提示词必须与确认后真正发送的那一份完全一致。
        prompt = _ppt_runtime_preview_outline_prompt(uid, payload, meta, tpl)

    artifact = {"prompt": prompt, "dataMd": data_md, "template": tpl, "meta": meta}
    if kind == "ppt":
        messages = _ppt_runtime_messages(artifact)
    else:
        messages = _report_runtime_messages(artifact)
    artifact["messages"] = messages
    manifest = _octop_preview_manifest(kind, messages, meta, uid)
    # 预览不消费、不发送、不创建任务，只解析服务商/模型供用户确认。
    try:
        runtime_plan = _ppt_runtime_plan_from_env(model) if kind == "ppt" else _report_runtime_plan_from_env(model)
    except ValueError as exc:
        manifest["warnings"].append("模型服务商尚未就绪：" + str(exc)[:200])
    else:
        manifest["providerId"] = runtime_plan.get("providerId")
        manifest["providerName"] = runtime_plan.get("providerName") or ""
        manifest["resolvedModel"] = runtime_plan.get("model") or ""
        manifest["requestedModel"] = runtime_plan.get("requestedModel") or ""
    entry: Dict[str, Any] = {
        "previewId": uuid.uuid4().hex[:24],
        "ownerId": uid,
        "ownerName": uname,
        "kind": kind,
        "used": False,
        "payload": payload,
        "artifact": artifact,
        "messages": messages,
        "manifest": manifest,
    }
    snapshot: Dict[str, Any] = {"schema": 1, "kind": kind, "entry": entry}
    db = SessionLocal()
    try:
        created = ai_prompt_preview.create_preview(
            db, user, kind, snapshot, preview_id=entry["previewId"], ttl_seconds=ttl
        )
    finally:
        db.close()
    entry["previewHash"] = created["previewHash"]
    entry["createdAt"] = created["createdAtEpoch"]
    entry["expiresAt"] = created["expiresAtEpoch"]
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

@router.post("/ppt/octop/confirm", summary="确认已预览的 octop 提示词并启动 Self runtime 任务", dependencies=[Depends(require_perm("report.ai.view"))])
async def octop_confirm(body: Dict[str, Any] = Body(default_factory=dict), user=Depends(get_current_user)):
    from app.services import ai_prompt_preview

    pid = str(body.get("previewId") or "").strip()
    digest = str(body.get("previewHash") or "").strip()
    if not pid:
        return fail_response(message="缺少 previewId，请重新点「生成报告」查看提示词", code=4000)
    if not digest:
        return fail_response(message="缺少 previewHash，请重新点「生成报告」查看并确认提示词", code=4020)
    uid = _preview_owner_id(user)
    uname = str(getattr(user, "username", "") or "")
    db = SessionLocal()
    try:
        try:
            row = ai_prompt_preview.validate_preview(db, user, pid, digest, None)
        except ai_prompt_preview.PreviewError as exc:
            return fail_response(message=exc.message, code=exc.code)
        snap = dict(row.snapshot or {})
        entry = snap.get("entry") or {}
        if str(row.mode or "") != str(entry.get("kind") or ""):
            return fail_response(message="提示词预览内容异常，请重新生成预览", code=4004)
        if not isinstance(entry.get("messages"), list) or not entry.get("messages"):
            return fail_response(message="提示词预览缺少已确认的消息快照，请重新生成预览", code=4004)
        _rt_meta = (entry.get("artifact") or {}).get("meta") or {}
        _rt_model = str((entry.get("payload") or {}).get("model") or _rt_meta.get("model") or "")
        try:
            if entry["kind"] == "ppt":
                runtime_plan = _ppt_runtime_plan_from_env(_rt_model)
            else:
                runtime_plan = _report_runtime_plan_from_env(_rt_model)
        except ValueError as exc:
            # 配置/服务商问题不能消费一次性预览。
            return fail_response(message=str(exc)[:200], code=4003)
        try:
            snap = ai_prompt_preview.consume_preview(db, user, pid, digest, row.mode)
        except ai_prompt_preview.PreviewError as exc:
            return fail_response(message=exc.message, code=exc.code)
    finally:
        db.close()
    entry = snap.get("entry") or {}
    if not isinstance(entry.get("messages"), list) or not entry.get("messages"):
        return fail_response(message="提示词预览缺少已确认的消息快照，请重新生成预览", code=4004)
    now = time.time()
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
            "engine": "octop-harness",
            "providerId": runtime_plan["providerId"],
            "providerName": runtime_plan["providerName"],
            "model": runtime_plan["model"],
            "requestedModel": runtime_plan.get("requestedModel") or "",
            "runId": None,
            "conversationId": None,
        }
        payload["_runtime"] = runtime_plan
        worker = _run_report_runtime
        TASKS[tid] = report_task
    else:
        ppt_task = {
            "id": tid,
            "status": "running",
            "steps": [],
            "engine": "octop-harness",
            "mode": "octop",
            "kind": "ppt",
            "format": "pptx",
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
            "output": None,
            "error": None,
            "providerId": runtime_plan["providerId"],
            "providerName": runtime_plan["providerName"],
            "model": runtime_plan["model"],
            "requestedModel": runtime_plan.get("requestedModel") or "",
            "runId": None,
            "conversationId": None,
        }
        payload["_runtime"] = runtime_plan
        worker = _run_ppt_runtime
        TASKS[tid] = ppt_task
    threading.Thread(target=worker, args=(tid, payload), daemon=True).start()
    return success_response({"taskId": tid, "id": tid})

@router.post("/ppt/octop/report", summary="旧文字报告直连接口（已停用，请改用 prepare + confirm）", dependencies=[Depends(require_perm("report.ai.view"))])
async def octop_report(body: Dict[str, Any] = Body(default_factory=dict), user=Depends(get_current_user)):
    return fail_response(
        message="文字报告已改为先预览、确认后再发送：请先生成提示词预览，再确认发送。",
        code=4020,
    )

@router.get("/ppt/octop/models", summary="AI 服务商可选模型（provider/model）", dependencies=[Depends(require_perm("report.ai.view"))])
async def octop_models(db=Depends(get_db)):
    # Self 运行时：只列能被 _resolve_report_runtime_plan 精确解析回本行的 OpenAI 兼容服务商。
    from app.services.ai_provider_catalog import available_providers
    rows = sorted(available_providers(db), key=lambda row: row.id)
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

@router.get("/ppt/octop/experts", summary="Self 专家（AI 专家配置）", dependencies=[Depends(require_perm("report.ai.view"))])
async def octop_experts(db=Depends(get_db)):
    """以 Self 中启用的 AI 专家配置为准（不再查询旧 Octop agent / 预设）。"""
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

@router.get("/ppt/octop/health", summary="Self octop-harness 连通性", dependencies=[Depends(require_perm("report.ai.view"))])
async def octop_health(db=Depends(get_db)):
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

@router.post("/ppt/octop/start", summary="旧版 Octop 直接生成 PPT 接口（已下线）", dependencies=[Depends(require_perm("report.ai.view"))])
async def octop_start(body: Dict[str, Any] = Body(default_factory=dict), user=Depends(get_current_user)):
    """旧版 Octop 直连任务入口已下线：不建任务、不起线程，明确提示改用预览 → 确认流程。"""
    return fail_response(
        message="旧版 Octop 直接生成接口已下线，请使用报告/PPT 的预览（prepare）→ 确认（confirm）流程（Self octop-harness）",
        code=410,
    )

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
        # 心跳由 _progress / _step 持续落盘，不能只依赖某一次步骤更新。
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
