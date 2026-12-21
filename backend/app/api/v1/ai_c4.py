"""AI 长期记忆（C4）用户自助管理 API。

只提供“查看/删除自己的记忆”这类人工管理动作，不要求任何 ai.chat.* 能力，
所以撤销 ai.chat.memory 后用户仍可管理既有数据。任何账号（含管理员）都只能
读写自己的记忆；Agent 写入仍必须走 ai.chat.write 审批链路。
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.models.user import User
from app.services import ai_c4
from app.utils.response import fail_response, success_response

router = APIRouter()


@router.get("/memories")
def list_my_memories(
    query: str = Query("", max_length=ai_c4.MEMORY_QUERY_MAX),
    limit: int = Query(ai_c4.MEMORY_LIST_DEFAULT, ge=1, le=ai_c4.MEMORY_LIST_MAX),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """列出当前用户自己的长期记忆（可按关键词过滤）；管理员也不能查看他人数据。"""
    data = ai_c4.list_memories(db, current_user, query=query, limit=limit, offset=offset)
    return success_response(data)


@router.delete("/memories/{memory_id}")
def delete_my_memory(
    memory_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """删除当前用户自己的一条长期记忆；不存在或属于他人统一返回 4004。"""
    if not ai_c4.delete_memory(db, current_user, memory_id):
        return fail_response("记忆不存在", code=4004)
    return success_response({"id": memory_id, "deleted": True})
