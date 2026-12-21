"""AI 定时任务：计算下一次运行、原子 claim 与异步执行。"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import update

from app.models.ai import AiConversation, AiSchedule, AiScheduleRun, AiSkill, AiRun, AiMessage
from app.models.notification import SysMessage
from app.models.user import User

logger = logging.getLogger(__name__)

TICK_SECONDS = 30


def _as_dict(value: Any) -> Dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}
    return {}


def _parse_hhmm(value: Any) -> tuple:
    text = str(value or "").strip()
    parts = text.split(":")
    if len(parts) != 2:
        raise ValueError("time 必须为 HH:MM")
    hour, minute = int(parts[0]), int(parts[1])
    if hour < 0 or hour > 23 or minute < 0 or minute > 59:
        raise ValueError("time 必须为 HH:MM")
    return hour, minute


def compute_next_run(schedule_type: str, config: Any, now: Optional[datetime] = None) -> datetime:
    """根据调度类型与配置计算下一次运行时间（本地 naive 时间）。"""
    current = now or datetime.now()
    conf = _as_dict(config)
    if schedule_type == "interval":
        raw = conf.get("intervalMinutes", conf.get("interval_minutes"))
        try:
            minutes = int(raw)
        except (TypeError, ValueError):
            raise ValueError("intervalMinutes 必须为 5–1440 的整数")
        if minutes < 1:
            raise ValueError("intervalMinutes 必须为 5–1440 的整数")
        return current + timedelta(minutes=minutes)
    if schedule_type == "daily":
        hour, minute = _parse_hhmm(conf.get("time"))
        candidate = current.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if candidate <= current:
            candidate += timedelta(days=1)
        return candidate
    if schedule_type == "weekly":
        hour, minute = _parse_hhmm(conf.get("time"))
        try:
            weekday = int(conf.get("weekday"))
        except (TypeError, ValueError):
            raise ValueError("weekday 必须为 0–6")
        if weekday < 0 or weekday > 6:
            raise ValueError("weekday 必须为 0–6")
        days = (weekday - current.weekday()) % 7
        candidate = (current + timedelta(days=days)).replace(
            hour=hour, minute=minute, second=0, microsecond=0
        )
        if candidate <= current:
            candidate += timedelta(days=7)
        return candidate
    raise ValueError("未知的 scheduleType")


def _record_schedule_run(
    session_factory,
    schedule_id: int,
    status: str,
    summary: str = "",
    error: str = "",
    conversation_id: Optional[int] = None,
    run_id: Optional[int] = None,
) -> Optional[int]:
    """写入一次运行记录，并同步 schedule 状态 / 可选通知。"""
    db = session_factory()
    try:
        schedule = db.get(AiSchedule, schedule_id)
        if schedule is None:
            return None
        now = datetime.now()
        summary_text = (summary or "")[:4000]
        error_text = (error or "")[:4000]
        row = AiScheduleRun(
            schedule_id=schedule_id,
            user_id=schedule.user_id,
            conversation_id=conversation_id,
            run_id=run_id,
            status=status,
            summary=summary_text,
            error=error_text,
            create_time=now,
        )
        db.add(row)
        db.flush()
        schedule.last_run_at = now
        schedule.last_status = status
        schedule.last_message = (summary_text or error_text or "")[:4000]
        schedule.update_time = now
        if schedule.notify:
            content = (summary_text or error_text or "定时任务已执行")[:4000]
            db.add(
                SysMessage(
                    receiver_id=schedule.user_id,
                    sender_id=1,
                    title=("[AI 定时] " + (schedule.name or ""))[:200],
                    content=content,
                    msg_type="ai_schedule",
                    priority="normal",
                    is_read=0,
                    related_id=schedule.id,
                    related_type="ai_schedule",
                    create_time=now,
                )
            )
        db.commit()
        return row.id
    except Exception:
        db.rollback()
        logger.exception("记录定时任务运行结果失败 schedule=%s", schedule_id)
        return None
    finally:
        db.close()


def _prepare_schedule(session_factory, schedule_id: int) -> Optional[Dict[str, Any]]:
    from app.api.v1 import ai as ai_api
    from app.api.v1 import ai_tools
    from app.services import ai_agent
    from app.core.perms import is_superuser

    db = session_factory()
    try:
        cfg = ai_api._get_config(db)
        schedule = db.get(AiSchedule, schedule_id)
        if schedule is None:
            return None
        user_id = schedule.user_id
        name = schedule.name or ""
        prompt = (schedule.prompt or "").strip()
        if not prompt:
            raise ValueError("定时任务 prompt 为空")
        user = db.get(User, user_id)
        if user is None:
            raise ValueError("定时任务所属用户不存在")
        if getattr(user, "status", 1) != 1:
            raise PermissionError("定时任务所属用户已停用")
        if getattr(user, "must_change_password", False):
            raise PermissionError("定时任务所属用户需先修改密码")
        # 权限可能在创建任务后被撤回：每次准备执行前按当前权限复核，不建立空会话。
        if not ai_agent.has_ai_permission(db, user, "ai.chat.view"):
            raise PermissionError("定时任务所属用户当前无 ai.chat.view 权限")
        provider = ai_api._pick_provider(db, schedule.provider_id)
        if provider is None:
            raise ValueError("还没有配置可用的服务商，请先到 AI 管理添加")
        model = (schedule.model or provider.model or cfg.model or "").strip()
        if not model:
            raise ValueError("未配置可用模型")
        skill = None
        if schedule.skill_id:
            skill = db.get(AiSkill, schedule.skill_id)
            visible = skill is not None and (
                bool(skill.builtin)
                or skill.owner_id == user_id
                or is_superuser(user, db)
            )
            if not visible or not skill.enabled:
                raise ValueError("定时任务关联的技能不存在或不可用")
        global_allowed = ai_agent.agent_tool_names(db, user)
        if skill is not None:
            allowed = [
                str(t)
                for t in (skill.allowed_tools or [])
                if str(t) not in ai_tools.WRITE_TOOL_NAMES
            ]
            extra_instructions = skill.instructions
            skill_meta = {
                "id": skill.id,
                "title": skill.title,
                "code": skill.code,
                "version": skill.version,
            }
        else:
            allowed = [
                n for n in global_allowed if n not in ai_tools.WRITE_TOOL_NAMES
            ]
            extra_instructions = None
            skill_meta = None
        # 定时任务无人审批，永远不把写工具交给模型（即使技能配置里包含）。
        allowed = [n for n in allowed if n not in ai_tools.WRITE_TOOL_NAMES]
        messages = []
        if (cfg.system_prompt or "").strip():
            messages.append({"role": "system", "content": cfg.system_prompt})
        messages.append({"role": "user", "content": prompt})
        messages = ai_agent.append_agent_system_prompt(messages)
        payload = ai_api._build_payload(cfg, provider, messages, None, True)
        payload["model"] = model
        params = ai_api._chat_params(payload)
        snapshot = ai_agent.snapshot_provider(provider)
        provider_id = provider.id
        provider_name = provider.name
        conv = AiConversation(
            user_id=user_id,
            title=("[定时] " + name)[:200],
            provider_id=provider_id,
            model=model,
            message_count=0,
        )
        db.add(conv)
        db.flush()
        conversation_id = conv.id
        db.commit()
        return {
            "user_id": user_id,
            "name": name,
            "prompt": prompt,
            "conversation_id": conversation_id,
            "provider_snapshot": snapshot,
            "provider_id": provider_id,
            "provider_name": provider_name,
            "model": model,
            "messages": messages,
            "params": params,
            "extra_instructions": extra_instructions,
            "allowed_tool_names": allowed,
            "skill_meta": skill_meta,
        }
    finally:
        db.close()


async def execute_schedule(session_factory, schedule_id: int) -> Optional[int]:
    """执行一次定时任务（调用方负责 claim / 权限检查）。返回 AiScheduleRun.id。"""
    from app.services import ai_agent, ai_runtime

    try:
        prepared = _prepare_schedule(session_factory, schedule_id)
    except Exception as exc:
        logger.exception("准备定时任务失败 schedule=%s", schedule_id)
        return _record_schedule_run(
            session_factory, schedule_id, "error", error="定时任务准备失败：" + str(exc)
        )
    if prepared is None:
        return None

    started_at = time_time()
    run_id: Optional[int] = None
    deltas: List[str] = []
    error_text = ""
    usage: Dict[str, Any] = {}
    try:
        async for event in ai_runtime.agent_runner_for(prepared["provider_snapshot"])(
            user_id=prepared["user_id"],
            conversation_id=prepared["conversation_id"],
            provider=prepared["provider_snapshot"],
            model=prepared["model"],
            messages=[dict(m) for m in prepared["messages"]],
            params=prepared["params"],
            user_content=prepared["prompt"],
            provider_id=prepared["provider_id"],
            provider_name=prepared["provider_name"],
            started=started_at,
            extra_instructions=prepared["extra_instructions"],
            allowed_tool_names=prepared["allowed_tool_names"],
            skill_meta=prepared["skill_meta"],
        ):
            etype = event.get("type")
            if etype == "run_start":
                run_id = event.get("runId")
            elif etype == "delta":
                deltas.append(event.get("delta") or "")
            elif etype == "error":
                error_text = str(event.get("error") or "运行失败")
            elif etype == "done":
                usage = event.get("usage") or {}
            elif etype == "approval_required":
                error_text = "定时任务不允许写操作审批"
    except Exception as exc:
        logger.exception("定时任务运行异常 schedule=%s", schedule_id)
        error_text = "定时任务运行异常：" + str(exc)

    run_status = "error"
    answer = ""
    db = session_factory()
    try:
        if run_id:
            run_row = db.get(AiRun, run_id)
            if run_row is not None:
                run_status = run_row.status or "error"
                if run_row.error and not error_text:
                    error_text = run_row.error
                if run_row.assistant_message_id:
                    msg = db.get(AiMessage, run_row.assistant_message_id)
                    if msg is not None and msg.content:
                        answer = msg.content
    finally:
        db.close()
    if not answer:
        answer = "".join(deltas)
    if run_status == "success" and answer.strip():
        return _record_schedule_run(
            session_factory, schedule_id, "success", summary=answer,
            conversation_id=prepared["conversation_id"], run_id=run_id,
        )
    if not error_text:
        error_text = "定时任务运行未成功"
    return _record_schedule_run(
        session_factory, schedule_id, "error", error=error_text,
        conversation_id=prepared["conversation_id"], run_id=run_id,
    )


def time_time() -> float:
    import time
    return time.time()


async def tick(session_factory, now: Optional[datetime] = None) -> List[int]:
    """处理所有到期的定时任务；返回成功 claim 并执行的 schedule id。"""
    current = now or datetime.now()
    db = session_factory()
    claimed: List[int] = []
    try:
        rows = (
            db.query(AiSchedule)
            .join(User, User.id == AiSchedule.user_id)
            .filter(
                AiSchedule.enabled.is_(True),
                AiSchedule.next_run_at.isnot(None),
                AiSchedule.next_run_at <= current,
                User.status == 1,
                User.must_change_password.isnot(True),
            )
            .order_by(AiSchedule.next_run_at.asc(), AiSchedule.id.asc())
            .limit(100)
            .all()
        )
        candidates = [
            (r.id, r.next_run_at, r.schedule_type, r.config) for r in rows
        ]
        for sid, expected, stype, config in candidates:
            try:
                nxt = compute_next_run(stype, config, current)
            except Exception:
                logger.exception("计算 next_run_at 失败 schedule=%s", sid)
                continue
            result = db.execute(
                update(AiSchedule)
                .where(
                    AiSchedule.id == sid,
                    AiSchedule.enabled.is_(True),
                    AiSchedule.next_run_at == expected,
                )
                .values(next_run_at=nxt, update_time=datetime.now())
            )
            db.commit()
            try:
                rc = result.rowcount
            except Exception:
                rc = 0
            if rc == 1:
                claimed.append(sid)
    finally:
        db.close()

    for sid in claimed:
        try:
            await execute_schedule(session_factory, sid)
        except Exception:
            logger.exception("执行定时任务失败 schedule=%s", sid)
    return claimed


async def scheduler_loop(session_factory) -> None:
    """每 30 秒 tick 一次的后台循环（与 automation/monitor 同处启动）。"""
    while True:
        try:
            await tick(session_factory)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("AI 定时任务 tick 失败")
        await asyncio.sleep(TICK_SECONDS)
