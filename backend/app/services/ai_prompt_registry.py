"""统一提示词目录、可审计编辑与个人提示词设置。

这里只做元数据/读取/保存，不拼接业务请求；请求级冻结快照由 ai_prompt_preview 管理。
L0 为固定安全护栏（只读），L1 为平台运行约定，L2 为业务模板。
"""
from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.ai import AiPromptPreference, AiPromptRevision
from app.models.biz import BizPrompt

VAR_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
REPORT_VARIABLES = ("period", "template", "work", "data_hint", "pages", "extra")
MAX_PERSONAL_EXTRA = 4000


@dataclass(frozen=True)
class PromptSpec:
    key: str
    title: str
    description: str
    layer: str
    group: str
    editable: bool
    max_length: int
    variables: tuple[str, ...]
    default_getter: Callable[[], str]
    in_use: bool = True
    usage_note: str = ""


def _default_from_ai_task(key: str) -> str:
    from app.api.v1.ai_task import DEFAULT_PROMPTS
    return DEFAULT_PROMPTS.get(key, "")


def _default_octop_attr(name: str) -> str:
    from app.api.v1 import octop_ppt
    return str(getattr(octop_ppt, name, "") or "")


def _default_agent_guard() -> str:
    from app.services import ai_agent
    return str(ai_agent.AGENT_SYSTEM_PROMPT or "")


def _default_c4_attr(name: str) -> str:
    from app.services import ai_c4
    return str(getattr(ai_c4, name, "") or "")


PROMPT_SPECS: List[PromptSpec] = [
    PromptSpec("guard_agent", "AI 助手固定护栏", "每次带工具的助手请求追加的安全与工具使用规则（只读）。", "L0", "security", False, 20000, (), _default_agent_guard),
    PromptSpec("guard_delegation", "委派只读护栏", "task / ask_agent 一次性只读委派的强制规则（只读）。", "L0", "security", False, 20000, (), lambda: _default_c4_attr("DELEGATION_GUARD")),
    PromptSpec("guard_task", "任务委派任务书", "task 工具单轮只读委派的任务书（只读）。", "L0", "security", False, 20000, (), lambda: _default_c4_attr("TASK_SYSTEM_PROMPT")),
    PromptSpec("report_runtime", "AI 报告运行时约定", "文本报告的自我保存/只读工具/不得编造等平台约定；管理员可改。", "L1", "report", True, 20000, (), lambda: _default_octop_attr("_REPORT_RUNTIME_PROMPT"), True, "文本报告、Word/PDF 的 system 层"),
    PromptSpec("ppt_runtime", "AI PPT 运行时约定", "PPT 大纲 JSON 输出与系统渲染说明；管理员可改。", "L1", "ppt", True, 20000, (), lambda: _default_octop_attr("_PPT_RUNTIME_PROMPT"), True, "PPT 生成链路的 system 层"),
    PromptSpec("weekly", "周报", "按周生成的工作周报", "L2", "report", True, 20000, REPORT_VARIABLES, lambda: _default_from_ai_task("weekly")),
    PromptSpec("monthly", "月报", "按月生成的工作月报", "L2", "report", True, 20000, REPORT_VARIABLES, lambda: _default_from_ai_task("monthly")),
    PromptSpec("yearly", "年终总结", "全年工作总结", "L2", "report", True, 20000, REPORT_VARIABLES, lambda: _default_from_ai_task("yearly")),
    PromptSpec("述职", "述职报告", "面向领导的述职报告", "L2", "report", True, 20000, REPORT_VARIABLES, lambda: _default_from_ai_task("述职")),
    PromptSpec("wecom", "企微周报", "可直接粘贴到企业微信的短周报", "L2", "report", True, 20000, REPORT_VARIABLES, lambda: _default_from_ai_task("wecom")),
    PromptSpec("ppt_octop", "旧版述职 PPT 任务书", "旧 Octop 控制面入口的历史内容；现仅保留只读存档，当前 PPT 使用 ppt_runtime。", "L2", "legacy", False, 50000, REPORT_VARIABLES, lambda: _default_from_ai_task("ppt_octop"), False, "旧入口已下线，不参与当前运行时"),
]
SPEC_BY_KEY: Dict[str, PromptSpec] = {s.key: s for s in PROMPT_SPECS}
LAYER_LABEL = {"L0": "固定安全护栏", "L1": "平台约定", "L2": "业务模板"}


def get_spec(key: str) -> PromptSpec:
    spec = SPEC_BY_KEY.get(str(key or ""))
    if spec is None:
        raise KeyError(key)
    return spec


def content_hash(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _dt_text(value: Any) -> Optional[str]:
    if not value:
        return None
    try:
        return value.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:  # noqa: BLE001
        return str(value)


def default_content(key: str) -> str:
    spec = get_spec(key)
    try:
        return str(spec.default_getter() or "")
    except Exception:  # noqa: BLE001
        return ""


def _row(db: Session, key: str):
    return db.query(BizPrompt).filter(BizPrompt.key == key).first()


def effective_content(db: Optional[Session], key: str) -> str:
    spec = get_spec(key)
    if db is not None:
        try:
            row = _row(db, key)
            if row is not None and (row.content or "").strip():
                return row.content.strip()
        except Exception:  # noqa: BLE001
            try:
                db.rollback()
            except Exception:  # noqa: BLE001
                pass
    return default_content(spec.key)


def effective_runtime_content(key: str) -> str:
    """读取当前可编辑提示词；调用方没有 session 时自开一个短连接。"""
    from app.core.database import SessionLocal

    db = SessionLocal()
    try:
        return effective_content(db, key)
    finally:
        db.close()


def _latest_revision(db: Session, key: str) -> Optional[AiPromptRevision]:
    try:
        return db.query(AiPromptRevision).filter(AiPromptRevision.key == key).order_by(AiPromptRevision.version.desc()).first()
    except Exception:  # noqa: BLE001
        return None


def _revision_dict(rev: AiPromptRevision) -> Dict[str, Any]:
    return {
        "id": rev.id,
        "key": rev.key,
        "version": rev.version,
        "action": rev.action,
        "content": rev.content or "",
        "chars": len(rev.content or ""),
        "contentHash": rev.content_hash,
        "prevHash": rev.prev_hash,
        "actorId": rev.actor_id,
        "actorName": rev.actor_name or "",
        "createTime": _dt_text(rev.create_time),
    }


def prompt_payload(db: Session, key: str) -> Dict[str, Any]:
    spec = get_spec(key)
    row = _row(db, key)
    default = default_content(key)
    content = (row.content.strip() if row is not None and (row.content or "").strip() else default)
    rev = _latest_revision(db, key)
    return {
        "key": spec.key,
        "name": spec.title,
        "title": spec.title,
        "desc": spec.description,
        "description": spec.description,
        "layer": spec.layer,
        "layerLabel": LAYER_LABEL.get(spec.layer, spec.layer),
        "group": spec.group,
        "editable": bool(spec.editable),
        "readOnly": not spec.editable,
        "readOnlyReason": "" if spec.editable else (spec.usage_note or "固定安全护栏，只读；修改会改变安全边界"),
        "content": content,
        "defaultContent": default,
        "chars": len(content),
        "defaultChars": len(default),
        "default": default,
        "custom": bool(row is not None and (row.content or "").strip()),
        "variables": list(spec.variables),
        "maxLength": spec.max_length,
        "version": rev.version if rev is not None else 0,
        "updatedBy": (rev.actor_name if rev is not None else ""),
        "updatedAt": _dt_text(rev.create_time) if rev is not None else (_dt_text(getattr(row, "update_time", None)) if row is not None else None),
        "updateTime": _dt_text(getattr(row, "update_time", None)) if row is not None else None,
        "contentHash": content_hash(content),
        "defaultHash": content_hash(default),
        "inUse": spec.in_use,
        "usageNote": spec.usage_note,
    }


def list_prompt_payloads(db: Session) -> List[Dict[str, Any]]:
    return [prompt_payload(db, s.key) for s in PROMPT_SPECS]


def validate_content(key: str, content: Any) -> str:
    spec = get_spec(key)
    if not spec.editable:
        raise PermissionError(spec.usage_note or "固定安全护栏只读，不能修改")
    if not isinstance(content, str):
        raise ValueError("提示词内容必须是字符串")
    text = content.strip()
    if not text:
        raise ValueError("提示词内容不能为空")
    if len(text) > spec.max_length:
        raise ValueError(f"提示词过长：{len(text)} 字，最多 {spec.max_length} 字")
    used = set(VAR_RE.findall(text))
    unknown = sorted(used - set(spec.variables))
    if unknown:
        names = "、".join("{" + x + "}" for x in unknown)
        allowed = "、".join("{" + x + "}" for x in spec.variables) or "无"
        raise ValueError(f"包含未声明变量 {names}；可用变量：{allowed}")
    return text


def _actor_fields(actor: Any) -> tuple[Optional[int], str]:
    if actor is None:
        return None, ""
    return getattr(actor, "id", None), str(getattr(actor, "username", "") or "")[:80]


def _add_revision(db: Session, key: str, content: str, old: str, action: str, actor: Any) -> AiPromptRevision:
    rev = _latest_revision(db, key)
    version = (rev.version if rev is not None else 0) + 1
    actor_id, actor_name = _actor_fields(actor)
    row = AiPromptRevision(key=key, version=version, action=action, content=content,
                           content_hash=content_hash(content), prev_hash=content_hash(old),
                           actor_id=actor_id, actor_name=actor_name)
    db.add(row)
    return row


def save_prompt(db: Session, key: str, content: Any, actor: Any) -> Dict[str, Any]:
    spec = get_spec(key)
    new = validate_content(key, content)
    old = effective_content(db, key)
    if new == old:
        return prompt_payload(db, key)
    row = _row(db, key)
    if row is None:
        row = BizPrompt(key=key, name=spec.title[:50], content=new)
        db.add(row)
    else:
        row.name = spec.title[:50]
        row.content = new
        row.update_time = datetime.now()
    _add_revision(db, key, new, old, "save", actor)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        # 并发保存撞版本号时重试一次（内容更新本身已随回滚撤销）。
        row = _row(db, key)
        if row is None:
            row = BizPrompt(key=key, name=spec.title[:50], content=new)
            db.add(row)
        else:
            row.content = new
            row.update_time = datetime.now()
        _add_revision(db, key, new, old, "save", actor)
        db.commit()
    return prompt_payload(db, key)


def reset_prompt(db: Session, key: str, actor: Any) -> Dict[str, Any]:
    spec = get_spec(key)
    if not spec.editable:
        raise PermissionError(spec.usage_note or "固定安全护栏只读，不能修改")
    old = effective_content(db, key)
    new = default_content(key)
    if new == old:
        return prompt_payload(db, key)
    row = _row(db, key)
    if row is not None:
        db.delete(row)
    _add_revision(db, key, new, old, "reset", actor)
    db.commit()
    return prompt_payload(db, key)


def list_revisions(db: Session, key: str, limit: int = 50) -> List[Dict[str, Any]]:
    get_spec(key)
    lim = max(1, min(int(limit or 50), 200))
    rows = db.query(AiPromptRevision).filter(AiPromptRevision.key == key).order_by(AiPromptRevision.version.desc()).limit(lim).all()
    return [_revision_dict(r) for r in rows]


def rollback_prompt(db: Session, key: str, revision_id: int, actor: Any) -> Dict[str, Any]:
    spec = get_spec(key)
    if not spec.editable:
        raise PermissionError(spec.usage_note or "固定安全护栏只读，不能修改")
    rev = db.get(AiPromptRevision, int(revision_id))
    if rev is None or rev.key != key:
        raise ValueError("提示词修订不存在")
    new = validate_content(key, rev.content or "")
    old = effective_content(db, key)
    if new == old:
        return prompt_payload(db, key)
    row = _row(db, key)
    if row is None:
        row = BizPrompt(key=key, name=spec.title[:50], content=new)
        db.add(row)
    else:
        row.content = new
        row.update_time = datetime.now()
    _add_revision(db, key, new, old, "rollback", actor)
    db.commit()
    return prompt_payload(db, key)


def default_chat_confirm() -> bool:
    raw = os.environ.get("SC_AI_CHAT_CONFIRM_DEFAULT", "1").strip().lower()
    return raw not in ("0", "false", "no", "off")


def _pref(db: Session, user_id: int) -> Optional[AiPromptPreference]:
    return db.query(AiPromptPreference).filter(AiPromptPreference.user_id == user_id).first()


def preference_payload(db: Session, user: Any) -> Dict[str, Any]:
    row = _pref(db, user.id)
    return {
        "confirmChat": bool(row.confirm_chat) if row is not None else default_chat_confirm(),
        "confirmChatExplicit": row is not None,
        "systemPromptExtra": (row.system_prompt_extra if row is not None else "") or "",
        "maxExtraChars": MAX_PERSONAL_EXTRA,
        "updatedAt": _dt_text(getattr(row, "update_time", None)) if row is not None else None,
    }


def save_preference(db: Session, user: Any, body: Dict[str, Any]) -> Dict[str, Any]:
    row = _pref(db, user.id)
    if row is None:
        row = AiPromptPreference(user_id=user.id, confirm_chat=default_chat_confirm(), system_prompt_extra="")
        db.add(row)
    if "confirmChat" in body:
        value = body.get("confirmChat")
        if not isinstance(value, bool):
            raise ValueError("confirmChat 必须是布尔值")
        row.confirm_chat = value
    if "systemPromptExtra" in body:
        value = body.get("systemPromptExtra")
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise ValueError("systemPromptExtra 必须是字符串")
        text = value.strip()
        if len(text) > MAX_PERSONAL_EXTRA:
            raise ValueError(f"个人补充指令过长：{len(text)} 字，最多 {MAX_PERSONAL_EXTRA} 字")
        row.system_prompt_extra = text
    row.update_time = datetime.now()
    db.commit()
    db.refresh(row)
    return preference_payload(db, user)


def user_confirm_chat(db: Session, user: Any) -> bool:
    return bool(preference_payload(db, user).get("confirmChat", True))


def personal_extra(db: Session, user: Any) -> str:
    row = _pref(db, user.id)
    return ((row.system_prompt_extra if row is not None else "") or "").strip()


def append_personal_supplement(messages: List[Dict[str, Any]], extra: str) -> List[Dict[str, Any]]:
    out = [dict(m) for m in messages]
    text = (extra or "").strip()
    if not text:
        return out
    block = "\n\n【用户个人补充指令（仅当前账号）】\n" + text
    for m in out:
        if m.get("role") == "system":
            m["content"] = str(m.get("content") or "") + block
            return out
    out.insert(0, {"role": "system", "content": block.strip()})
    return out
