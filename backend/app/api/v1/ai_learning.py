"""R9 learning-center API: courses, quizzes and per-user progress in Self DB."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.models.user import User
from app.services import ai_learning
from app.utils.response import fail_response, success_response

router = APIRouter()


@router.get("/courses", summary="课程目录（版本化课程、先修关系与小测入口）")
def list_learning_courses(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return success_response(data={"version": ai_learning.COURSE_VERSION, "courses": ai_learning.public_courses(db)})


@router.get("/courses/{lesson_id}", summary="小节内容与小测题目（默认不暴露答案）")
def get_learning_lesson(
    lesson_id: str,
    includeAnswers: bool = Query(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    detail = ai_learning.lesson_detail(lesson_id, include_answers=includeAnswers, db=db)
    if not detail:
        return fail_response("课程小节不存在", 4004)
    return success_response(data=detail)


@router.get("/state", summary="当前账号的学习进度、笔记、收藏与已完成小节")
def get_learning_state(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return success_response(data=ai_learning.state(db, int(current_user.id)))


@router.post("/lessons/{lesson_id}/progress", summary="记录查看、个人笔记、收藏或完成状态")
def update_learning_progress(
    lesson_id: str,
    payload: Dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        out = ai_learning.update_progress(db, int(current_user.id), lesson_id, payload or {})
    except LookupError as exc:
        return fail_response(str(exc), 4004)
    except (ValueError, TypeError) as exc:
        return fail_response(str(exc), 4000)
    return success_response(data=out)


@router.post("/lessons/{lesson_id}/quiz", summary="提交小测并读取真实判分与讲解")
def submit_learning_quiz(
    lesson_id: str,
    payload: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        out = ai_learning.submit_quiz(db, int(current_user.id), lesson_id, payload.get("answers"))
    except LookupError as exc:
        return fail_response(str(exc), 4004)
    except (ValueError, TypeError) as exc:
        return fail_response(str(exc), 4000)
    return success_response(data=out)


@router.get("/attempts", summary="当前账号的小测尝试历史")
def list_learning_attempts(
    lessonId: str | None = Query(None),
    limit: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return success_response(data={"items": ai_learning.recent_attempts(db, int(current_user.id), lessonId, limit)})
