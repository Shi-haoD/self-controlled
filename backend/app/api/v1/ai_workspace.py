"""AI 专家目录与私有文档产物 API（只读注册表 + 鉴权下载）。"""

from __future__ import annotations

from typing import Any, Dict
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.core.perms import is_superuser, require_perm
from app.models.ai import AiArtifact, AiExpert
from app.models.user import User
from app.services import ai_documents, ai_experts, ai_skill_bindings, ai_workspace_files
from app.utils.response import fail_response, success_response

router = APIRouter()


@router.get("/workspace/files", summary="我的私有工作区文件（仅当前用户）",
            dependencies=[Depends(require_perm("ai.chat.view"))])
def list_workspace_files(
    limit: int = Query(200),
    current_user: User = Depends(get_current_user),
):
    if limit < 1 or limit > 200:
        return fail_response(message="limit 必须在 1 到 200 之间", code=4000)
    return success_response(data=ai_workspace_files.list_files(None, current_user, {"limit": limit}))


@router.post("/workspace/files", summary="上传文件到我的私有工作区")
async def upload_workspace_file(
    file: UploadFile = File(...),
    directory: str = Form(""),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    """只保存用户自己的文件，不执行、不公开；容量和扩展名由服务层校验。"""
    raw = await file.read(ai_workspace_files.MAX_UPLOAD_BYTES + 1)
    try:
        saved = ai_workspace_files.upload_file(
            None, current_user, filename=file.filename or "", data=raw, directory=directory
        )
    except ValueError as exc:
        return fail_response(message=str(exc), code=4000)
    return success_response(data=saved, message="文件已上传到私有工作区")


@router.get("/experts", summary="专家列表（内置只读，不含 instructions）",
            dependencies=[Depends(require_perm("ai.chat.view"))])
def list_experts(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """懒加载幂等种子，返回已启用专家；instructions 永不出现在这里。"""
    from app.api.v1 import ai_platform

    ai_platform.ensure_builtins(db)
    ai_experts.ensure_builtin_experts(db)
    rows = (
        db.query(AiExpert)
        .filter(AiExpert.enabled.is_(True))
        .order_by(AiExpert.sort_order, AiExpert.id)
        .all()
    )
    items = [ai_experts.expert_public_dict(db, e, current_user) for e in rows]
    return success_response(data={"items": items, "total": len(items)})


@router.get("/experts/{expert_id}/skills", summary="专家默认技能绑定（当前用户可见的有效集）")
def get_expert_skills(
    expert_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    from app.api.v1 import ai_platform

    ai_platform.ensure_builtins(db)
    ai_experts.ensure_builtin_experts(db)
    expert = db.get(AiExpert, expert_id)
    admin = bool(is_superuser(current_user, db))
    if expert is None or (not expert.enabled and not admin):
        return fail_response(message="专家不存在或不可用", code=4004)
    plan = ai_skill_bindings.resolve_expert_skill_plan(db, expert, current_user)
    return success_response(data={
        "expertId": expert.id,
        "skillBinding": plan,
        "canEdit": admin,
        "revisions": ai_skill_bindings.revisions_public(db, expert.id) if admin else [],
    })


@router.put("/experts/{expert_id}/skills", summary="管理员配置专家默认技能与技能包")
def put_expert_skills(
    expert_id: int,
    payload: Dict[str, Any] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    from app.api.v1 import ai_platform

    if not is_superuser(current_user, db):
        return fail_response(message="仅管理员可以配置专家技能", code=4003)
    ai_platform.ensure_builtins(db)
    ai_experts.ensure_builtin_experts(db)
    expert = db.get(AiExpert, expert_id)
    if expert is None:
        return fail_response(message="专家不存在", code=4004)
    payload = payload or {}
    try:
        plan = ai_skill_bindings.replace_expert_binding(
            db, expert,
            skill_ids=payload.get("skillIds") or [],
            package_ids=payload.get("packageIds") or [],
            actor=current_user,
        )
    except ValueError as exc:
        return fail_response(message=str(exc), code=4000)
    return success_response(data={
        "expertId": expert.id,
        "skillBinding": plan,
        "canEdit": True,
        "revisions": ai_skill_bindings.revisions_public(db, expert.id),
    }, message="专家技能配置已保存")


@router.get("/artifacts", summary="我的文档产物（管理员可看 all）",
            dependencies=[Depends(require_perm("ai.chat.view"))])
def list_artifacts(
    scope: str = Query("mine"),
    limit: int = Query(30),
    offset: int = Query(0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if scope not in ("all", "mine"):
        return fail_response(message="scope 必须为 all 或 mine", code=4000)
    if limit < 1 or limit > 100 or offset < 0:
        return fail_response(message="分页参数超出范围", code=4000)
    q = db.query(AiArtifact)
    admin = bool(is_superuser(current_user, db))
    # 普通用户即使请求 all 也强制看自己，绝不泄露他人文档元数据。
    if scope == "mine" or not admin:
        q = q.filter(AiArtifact.user_id == current_user.id)
    total = q.count()
    rows = (
        q.order_by(AiArtifact.create_time.desc(), AiArtifact.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return success_response(
        data={"items": [ai_documents.artifact_dict(a) for a in rows], "total": total}
    )


def _content_disposition(filename: str, artifact_id: int, fmt: str) -> str:
    """RFC 5987：ASCII 回退 + UTF-8 百分号编码的 filename*，中文名称可下载。"""
    fallback = "artifact-%d.%s" % (artifact_id, fmt)
    encoded = quote(filename, safe="")
    return "attachment; filename=\"%s\"; filename*=UTF-8''%s" % (fallback, encoded)


@router.get("/artifacts/{artifact_id}/download", summary="下载私有文档产物")
def download_artifact(
    artifact_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    artifact = db.get(AiArtifact, artifact_id)
    if artifact is None:
        return fail_response(message="文档不存在", code=4004)
    admin = bool(is_superuser(current_user, db))
    if not admin and artifact.user_id != current_user.id:
        # 与不存在相同反馈，避免枚举他人产物 id。
        return fail_response(message="文档不存在", code=4004)
    headers = {
        "Content-Disposition": _content_disposition(artifact.filename, artifact.id, artifact.format),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    }
    return Response(
        content=artifact.content,
        media_type=artifact.mime_type,
        headers=headers,
    )
