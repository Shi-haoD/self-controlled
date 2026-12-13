"""提示词管理：允许在界面上修改 AI 报告/企微周报的默认提示词。

存储：biz_prompt 表（key 唯一），未改过的 key 直接返回内置默认值。
"""

from __future__ import annotations

import logging

from datetime import datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.perms import require_perm
from app.utils.response import fail_response, success_response

logger = logging.getLogger(__name__)

router = APIRouter()

# 提示词元信息：key -> (显示名, 说明)
PROMPT_META: Dict[str, Dict[str, str]] = {
    "weekly": {"name": "周报", "desc": "按周生成的工作周报"},
    "monthly": {"name": "月报", "desc": "按月生成的工作月报"},
    "yearly": {"name": "年终总结", "desc": "全年工作总结"},
    "述职": {"name": "述职报告", "desc": "面向领导的述职报告"},
    "wecom": {"name": "企微周报", "desc": "可直接粘贴到企业微信的短周报"},
    "ppt_octop": {"name": "述职 PPT（octop 专家）", "desc": "交给 octop 专家生成 PPT 时的完整任务书"},
}


def _model():
    from app.models.biz import BizPrompt

    return BizPrompt


def _defaults() -> Dict[str, str]:
    from app.api.v1.ai_task import DEFAULT_PROMPTS

    return DEFAULT_PROMPTS


def get_prompt_text(db: Optional[Session], key: str) -> str:
    """取提示词：优先数据库覆盖，其次内置默认。"""
    defaults = _defaults()
    own = None
    if db is None:
        try:
            from app.core.database import SessionLocal

            own = SessionLocal()
            db = own
        except Exception:
            db = None
    try:
        if db is not None:
            try:
                row = db.query(_model()).filter(_model().key == key).first()
                if row and (row.content or "").strip():
                    return row.content
            except Exception as exc:  # noqa: BLE001
                # 读提示词失败不能让整条报告链路挂掉，但必须留痕 + 回滚事务，
                # 否则 SQLAlchemy 会话进入 PendingRollbackError，后续写库全 500。
                logger.warning("读取提示词 %s 失败，回退内置默认：%s", key, exc, exc_info=True)
                try:
                    db.rollback()
                except Exception:  # noqa: BLE001
                    pass
    finally:
        if own is not None:
            own.close()
    return defaults.get(key, "")


def _rows(db: Session) -> Dict[str, "object"]:
    try:
        return {r.key: r for r in db.query(_model()).all()}
    except Exception:
        return {}


@router.get("/list", dependencies=[Depends(require_perm("report.ai.view"))])
def list_prompts(db: Session = Depends(get_db), user=Depends(get_current_user)):
    defaults = _defaults()
    rows = _rows(db)
    out: List[dict] = []
    for key, text in defaults.items():
        meta = PROMPT_META.get(key, {"name": key, "desc": ""})
        row = rows.get(key)
        out.append(
            {
                "key": key,
                "name": meta["name"],
                "desc": meta["desc"],
                "content": (row.content if row and (row.content or "").strip() else text),
                "default": text,
                "custom": bool(row and (row.content or "").strip()),
                "updateTime": row.update_time.strftime("%Y-%m-%d %H:%M")
                if row and getattr(row, "update_time", None)
                else None,
            }
        )
    return success_response(data=out)


@router.put("/{key}")
def save_prompt(
    key: str,
    body: dict,
    db: Session = Depends(get_db),
    user=Depends(
        require_perm("report.prompt.update")
    ),
):
    defaults = _defaults()
    if key not in defaults:
        return fail_response("提示词不存在", 4004)
    content = (body.get("content") or "").strip()
    if not content:
        return fail_response("内容不能为空", 4004)
    Model = _model()
    row = db.query(Model).filter(Model.key == key).first()
    if row:
        row.content = content
        row.update_time = datetime.now()
    else:
        meta = PROMPT_META.get(key, {"name": key, "desc": ""})
        row = Model(key=key, name=meta["name"], content=content)
        db.add(row)
    db.commit()
    return success_response(data={"key": key})


@router.post("/{key}/reset")
def reset_prompt(
    key: str,
    db: Session = Depends(get_db),
    user=Depends(require_perm("report.prompt.update")),
):
    Model = _model()
    row = db.query(Model).filter(Model.key == key).first()
    if row:
        db.delete(row)
        db.commit()
    return success_response(data={"key": key})
