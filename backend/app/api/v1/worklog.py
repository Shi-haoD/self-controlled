# -*- coding: utf-8 -*-
"""工时填报（旧接口，保留兼容）

注意：本模块被 main.py 以 prefix="/api/v1/worklog" 注册，
因此 router 自身不能带 "/worklog" 前缀，否则实际路径会变成
/api/v1/worklog/worklog。历史上前端未使用该接口，这里补上鉴权，
避免未授权读取全部工时数据。
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.schemas.worklog import WorkLogCreate, WorkLogOut
from app.models.worklog import WorkDaily
from app.models.user import User

router = APIRouter(tags=["工时填报"])


@router.get("")
def list_worklogs(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    worklogs = db.query(WorkDaily).all()
    return [WorkLogOut.from_orm(worklog) for worklog in worklogs]


@router.post("")
def create_worklog(
    data: WorkLogCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    obj = WorkDaily(**data.dict())
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return WorkLogOut.from_orm(obj)
