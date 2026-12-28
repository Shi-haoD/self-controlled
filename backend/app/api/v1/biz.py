"""
业务与系统管理通用 CRUD

设计目标：一套通用增删改查 + 少量专用接口，覆盖
  日常记录 / 维护项目 / 项目 / 年度计划 / 问题Bug / 学习记录 / 项目配置
  用户 / 角色 / 部门 / 菜单

路由：
  /api/v1/biz/{entity}        biz 实体
  /api/v1/admin/{entity}      系统管理实体
  /api/v1/biz/stats/*         统计
  /api/v1/biz/options         下拉选项聚合
"""

import ast
import json
import logging
import os
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from sqlalchemy import Date as SADate
from sqlalchemy import DateTime as SADateTime
from sqlalchemy import Boolean as SABoolean
from sqlalchemy import Float as SAFloat
from sqlalchemy import Integer as SAInteger
from sqlalchemy import String as SAString
from sqlalchemy import Text as SAText
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.core.perms import get_user_permissions, is_superuser, require_any, require_perm
from app.core.security import generate_temp_password, get_password_hash
from app.models.biz import (
    BizProjLink,
    BizBug,
    BizLedger,
    BizDaily,
    BizIssue,
    BizLearn,
    BizMaintain,
    BizSiteContent,
    BizPlan,
    BizProject,
    BizPptTemplate,
    BizMindmap,
    BizPptDoc,
    BizStudy,
    SysDict,
    SysDictItem,
)
from app.models.department import Department
from app.models.system import Menu
from app.models.user import Role, User
from app.utils.record_scope import is_rest_only, work_record_clause
from app.utils.response import fail_response, success_response

router = APIRouter()
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 实体注册表：(模型, 中文名, 可搜索字段, 默认排序列, 是否按用户隔离)
# ---------------------------------------------------------------------------
BIZ_ENTITIES: Dict[str, Tuple] = {
    "daily": (BizDaily, "日常记录", ["content", "project", "work_type"], BizDaily.work_date, True),
    "maintains": (BizMaintain, "维护项目", ["name", "remark", "online_url"], BizMaintain.id, False),
    "projects": (BizProject, "项目", ["name", "code", "owner", "tags"], BizProject.id, False),
    "plans": (BizPlan, "年度计划", ["title", "goal", "remark"], BizPlan.id, False),
    "ledgers": (BizLedger, "工作台账", ["project", "title", "detail"], BizLedger.id, False),
    "issues": (BizIssue, "问题/Bug", ["title", "project", "root_cause"], BizIssue.id, False),
    "pptDocs": (BizPptDoc, "PPT", ["name"], BizPptDoc.update_time, True),
    "mindmaps": (BizMindmap, "思维导图", ["name", "kind"], BizMindmap.update_time, True),
    "pptTemplates": (BizPptTemplate, "PPT模板", ["name", "category", "desc"], BizPptTemplate.sort_order, False),
    "learns": (BizLearn, "学习资料", ["title", "category", "tags"], BizLearn.sort_order, False),
    "studies": (BizStudy, "学习记录", ["title", "category", "remark"], BizStudy.study_date, True),
    "projLinks": (BizProjLink, "项目链接", ["name", "online_url", "test_url", "svn_url", "remark"], BizProjLink.id, False),
}

ADMIN_ENTITIES: Dict[str, Tuple] = {
    "users": (User, "用户", ["username", "real_name", "email", "phone"], User.id, False),
    "roles": (Role, "角色", ["role_name", "role_code"], Role.id, False),
    "depts": (Department, "部门", ["dept_name", "dept_code"], Department.id, False),
    "menus": (Menu, "菜单", ["name", "path"], Menu.sort_order, False),
}

HIDDEN_FIELDS = {"password"}

# 实体 -> 权限页面码（按钮级权限由 页面码.动作 组成）
ENTITY_PERM: Dict[str, str] = {
    "daily": "work.daily",
    "maintains": "work.maintain",
    "projects": "project.list",
    "plans": "work.plan",
    "ledgers": "work.ledger",
    "issues": "work.issue",
    "pptTemplates": "work.daily",
    "mindmaps": "work.daily",
    "pptDocs": "work.daily",
    "learns": "study.doc",
    "studies": "work.study",
    "projLinks": "project.link",
    "users": "system.user",
    "roles": "system.role",
    "depts": "system.dept",
    "menus": "system.menu",
}


def _ensure(db: Session, user: User, code: str):
    """按钮级权限校验：无权限直接 403"""
    from app.core.perms import get_user_permissions

    if code not in get_user_permissions(db, user):
        raise HTTPException(status_code=403, detail=f"无权限：{code}")


def _can_operate(db: Session, user: User, obj) -> bool:
    """非管理员操作单条记录时的归属校验。

    优先按 created_by 判断（工作台账等后有创建人的实体）：创建人可以操作，
    created_by 为空的历史数据也放行；其余实体依次退回 user_id / user_name / username。
    没有归属字段的共享实体不做限制。
    """
    if is_superuser(user, db):
        return True
    # 系统用户由 system.user.* 权限控制，不能按「只能操作本人账号」处理
    if isinstance(obj, User):
        return True
    # created_by 优先：历史数据为空时保持可操作，避免升级后旧台账全部锁死
    if hasattr(obj, "created_by"):
        created_by = getattr(obj, "created_by", None)
        return created_by is None or created_by == user.id
    uid = getattr(obj, "user_id", None)
    if uid is not None:
        return uid == user.id
    name = getattr(obj, "user_name", None)
    if name:
        # 日常记录的 user_name 存的是「真实姓名」，历史数据也可能是登录名
        return name in {user.username, user.real_name}
    username = getattr(obj, "username", None)
    if username:
        return username == user.username
    return True


# ---------------------------------------------------------------------------
# 序列化 / 取值转换
# ---------------------------------------------------------------------------
def _to_json(col, value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    return value


def _dict(obj) -> Dict[str, Any]:
    out = {}
    for col in obj.__table__.columns:
        if col.name in HIDDEN_FIELDS:
            continue
        val = _to_json(col, getattr(obj, col.name))
        # owner_ids / dept_ids 这类多选字段库里存的是 JSON 字符串，这里还原成数组
        if (col.name.endswith("_ids") or col.name == "attachments") and isinstance(val, str) and val.strip().startswith("["):
            try:
                val = json.loads(val)
            except Exception:
                try:
                    val = ast.literal_eval(val)
                except Exception:
                    pass
        out[col.name] = val
    return out


# 必填字段的中文名：空值给友好提示，而不是让数据库抛 NotNullViolation
FIELD_LABELS = {
    "title": "事项",
    "content": "内容",
    "plan_content": "计划内容",
    "name": "名称",
    "work_date": "日期",
    "issue_content": "问题内容",
    "problem": "问题",
    "record_date": "日期",
}


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def _check_required(model, body: Dict[str, Any]) -> Optional[str]:
    """返回第一条非法必填字段的中文提示；全部合法则返回 None。"""
    for col in _writable_columns(model):
        if col.name not in body or col.nullable:
            continue
        if col.primary_key:
            continue
        if col.server_default is not None or col.default is not None:
            continue
        if not isinstance(col.type, (SAString, SAText)):
            continue
        if _blank(body[col.name]):
            label = FIELD_LABELS.get(col.name) or col.name
            return f"「{label}」不能为空"
    return None


def _attachments_error(model, body: Dict[str, Any]) -> Optional[str]:
    """拒绝把表格展示文本（如「📎1 文件1」）等非数组值写进附件列。"""
    if "attachments" not in body or "attachments" not in model.__table__.columns:
        return None
    value = body["attachments"]
    if value is None:
        return None
    if isinstance(value, str):
        if value.strip() == "":
            return None
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return "附件格式无效：请通过附件弹框上传并保存（须为 JSON 数组）"
    if not isinstance(value, (list, tuple)) or any(not isinstance(item, dict) for item in value):
        return "附件格式无效：请通过附件弹框上传并保存（须为对象数组）"
    return None


def _coerce(col, value):
    if value is None:
        return None
    if isinstance(value, str) and value.strip() == "":
        return None
    t = col.type
    try:
        if isinstance(t, SADateTime):
            if isinstance(value, (int, float)):
                return datetime.fromtimestamp(value)
            s = str(value).replace("T", " ").replace("Z", "")
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
                try:
                    return datetime.strptime(s[: len(fmt) + 4].strip(), fmt)
                except ValueError:
                    continue
            return datetime.fromisoformat(s)
        if isinstance(t, SADate):
            s = str(value)[:10]
            return date.fromisoformat(s)
        if isinstance(t, SABoolean):
            if isinstance(value, str):
                return value.lower() in ("1", "true", "yes", "on")
            return bool(value)
        if isinstance(t, SAFloat):
            return float(value)
        if isinstance(t, SAInteger):
            return int(float(value))
        # owner_ids / dept_ids / attachments 等 Text 列存 JSON 数组
        # 注意：SQLAlchemy 里 Text 是 String 的子类，这段必须放在 SAString 之前
        if getattr(col, "name", "").endswith("_ids") or getattr(col, "name", "") == "attachments":
            if isinstance(value, (list, tuple)):
                return json.dumps(list(value), ensure_ascii=False)
            return str(value)
        if isinstance(t, SAString):
            return str(value)
    except (ValueError, TypeError):
        return None
    return value


def _writable_columns(model):
    server_managed = {"id", "create_time", "update_time"}
    # 首次登录改密标记只能由服务端显式赋值（建号/重置/改密），不能由通用 CRUD 请求改写。
    if model is User:
        server_managed.add("must_change_password")
    return [
        c
        for c in model.__table__.columns
        if c.name not in server_managed
    ]


# ---------------------------------------------------------------------------
# 通用查询
# ---------------------------------------------------------------------------
def _apply_filters(query, model, params, searchable, db: Session, user: Optional[User], scoped: bool):
    cols = {c.name: c for c in model.__table__.columns}

    for key, raw in params.items():
        if key in ("page", "pageSize", "keyword", "orderBy", "orderDir", "dateFrom", "dateTo"):
            continue
        if key not in cols:
            continue
        col = cols[key]
        if raw in (None, ""):
            continue
        if isinstance(col.type, SAString):
            query = query.filter(col == raw)
        else:
            query = query.filter(col == _coerce(col, raw))

    keyword = params.get("keyword")
    if keyword and searchable:
        like = f"%{keyword}%"
        conds = [cols[f].ilike(like) for f in searchable if f in cols]
        if conds:
            query = query.filter(or_(*conds))

    # 日期区间
    date_col = None
    for name in ("work_date", "study_date", "found_date", "start_date", "create_time"):
        if name in cols:
            date_col = cols[name]
            break
    if date_col is not None:
        if params.get("dateFrom"):
            query = query.filter(date_col >= _coerce(date_col, params["dateFrom"]))
        if params.get("dateTo"):
            query = query.filter(date_col <= _coerce(date_col, params["dateTo"]))

    if scoped and user is not None and "user_id" in cols:
        # 日常记录/学习记录默认只看自己；管理员看全部
        if not is_superuser(user, db):
            query = query.filter(cols["user_id"] == user.id)

    return query



ENRICH_KEY = {
    "sys_user": "users",
    "sys_role": "roles",
    "sys_department": "depts",
    "sys_menu": "menus",
}


def project_order_key():
    """项目统一排序键 —— 与「项目信息」页一致：

    未设置排序（NULL 或 0）的排到最后，其余按 sort_order 升序，再按 id。
    所有项目下拉（台账/日常/问题/学习/Bug/项目链接）都用这个顺序。
    """
    return (
        (BizProject.sort_order.is_(None)) | (BizProject.sort_order == 0),
        BizProject.sort_order,
        BizProject.id,
    )


def ordered_project_names(db: Session, include_scrapped: bool = False) -> List[str]:
    q = db.query(BizProject.name).filter(BizProject.name.isnot(None))
    if not include_scrapped:
        q = q.filter((BizProject.status.is_(None)) | (BizProject.status != "已废弃"))
    return [r[0] for r in q.order_by(*project_order_key()).all() if r[0]]


def order_names_by_project(db: Session, names: List[str]) -> List[str]:
    """把任意项目名列表按「项目信息」的排序重排；库里没有的名字按拼音/字面排在最后。"""
    rank = {n: i for i, n in enumerate(ordered_project_names(db, include_scrapped=True))}
    known = sorted([n for n in names if n in rank], key=lambda n: rank[n])
    unknown = sorted([n for n in names if n not in rank])
    return known + unknown


def _enrich(entity: str, items: List[Dict[str, Any]], db: Session) -> List[Dict[str, Any]]:
    """给系统管理实体补充关联名称 / 统计，让页面不显示裸 ID"""
    if not items:
        return items

    if entity == "users":
        roles = {r.id: r for r in db.query(Role).all()}
        depts = {d.id: d for d in db.query(Department).all()}
        for it in items:
            r = roles.get(it.get("role_id"))
            d = depts.get(it.get("dept_id"))
            it["roleName"] = r.role_name if r else None
            it["roleCode"] = r.role_code if r else None
            it["deptName"] = d.dept_name if d else None
        return items

    if entity == "roles":
        counts = dict(
            db.query(User.role_id, func.count(User.id)).group_by(User.role_id).all()
        )
        for it in items:
            it["userCount"] = counts.get(it.get("id"), 0)
            perms = it.get("permissions")
            it["permCount"] = len(perms) if isinstance(perms, list) else 0
        return items

    if entity == "depts":
        counts = dict(
            db.query(User.dept_id, func.count(User.id)).group_by(User.dept_id).all()
        )
        depts = {d.id: d for d in db.query(Department).all()}
        users = {u.id: u for u in db.query(User).all()}
        for it in items:
            it["userCount"] = counts.get(it.get("id"), 0)
            parent = depts.get(it.get("parent_id"))
            it["parentName"] = parent.dept_name if parent else None
            mgr = users.get(it.get("manager_id"))
            it["managerName"] = (mgr.real_name or mgr.username) if mgr else None
        return items

    if entity == "menus":
        rows = db.query(Menu).all()
        by_id = {m.id: m for m in rows}
        for it in items:
            parent = by_id.get(it.get("pid"))
            it["parentName"] = parent.name if parent else None
        return items

    return items


def _list_entity(model, searchable, order_col, scoped, db, user, request: Request):
    params = dict(request.query_params)
    page = int(params.get("page") or 1)
    page_size = min(int(params.get("pageSize") or 20), 5000)

    query = db.query(model)
    query = _apply_filters(query, model, params, searchable, db, user, scoped)

    order_by = params.get("orderBy")
    if order_by and hasattr(model, order_by):
        col = getattr(model, order_by)
        query = query.order_by(col.desc() if params.get("orderDir") != "asc" else col.asc())
    elif getattr(model, "__tablename__", "") == "biz_project":
        # 项目默认排序与「项目信息」页保持一致：未设置排序(0/NULL)的排最后
        query = query.order_by(*project_order_key())
    elif getattr(model, "__tablename__", "") == "biz_ledger":
        # 工作台账默认排序：
        #   ① 未解决（待处理/处理中）排前面，且日期越久远越靠上（积压最久的先处理）
        #   ② 已解决/已关闭沉到最后，按日期倒序（最近解决的在前）
        from sqlalchemy import case as _case

        done_flag = _case((BizLedger.status.in_(("已解决", "已完成", "关闭", "已关闭")), 1), else_=0)
        query = query.order_by(
            done_flag.asc(),
            _case((done_flag == 0, BizLedger.record_date)).asc().nulls_last(),
            _case((done_flag == 1, BizLedger.record_date)).desc().nulls_last(),
            BizLedger.id.asc(),
        )
    else:
        query = query.order_by(order_col.desc() if hasattr(order_col, "desc") else order_col)

    total = query.count()
    rows = query.offset((page - 1) * page_size).limit(page_size).all()
    items = _enrich(ENRICH_KEY.get(getattr(model, "__tablename__", ""), ""), [_dict(r) for r in rows], db)
    if getattr(model, "__tablename__", "") == "biz_ppt_doc":
        # 列表不返回正文（可能几十 KB），正文走详情接口
        for _it in items:
            if isinstance(_it, dict):
                _c = _it.get("content")
                if _c:
                    _it["content_len"] = len(str(_c))
                _it.pop("content", None)
    return success_response(
        data={"total": total, "page": page, "pageSize": page_size, "items": items}
    )


# ---------------------------------------------------------------------------
# 通用 CRUD 路由（biz 与 admin 共用同一套实现）
# ---------------------------------------------------------------------------
def _sync_project_names(db: Session, obj):
    """owner_ids / dept_ids → owner / dept 文本，方便看板与统计"""
    import json as _json

    def names(raw, model, id_col, name_col):
        try:
            ids = _json.loads(raw) if raw else []
        except Exception:
            return None
        ids = [int(x) for x in ids] if isinstance(ids, list) else []
        if not ids:
            return ""
        rows = db.query(model).filter(id_col.in_(ids)).all()
        return "、".join([getattr(r, name_col) or "" for r in rows if getattr(r, name_col)])

    if getattr(obj, "owner_ids", None) is not None:
        v = names(obj.owner_ids, User, User.id, "real_name")
        if v is not None:
            obj.owner = v
    if getattr(obj, "dept_ids", None) is not None:
        v = names(obj.dept_ids, Department, Department.id, "dept_name")
        if v is not None:
            obj.dept = v


def _register(prefix: str, entities: Dict[str, Tuple], tag: str):
    @router.get(f"/{prefix}/{{entity}}", tags=[tag], summary="列表")
    def list_items(
        entity: str,
        request: Request,
        db: Session = Depends(get_db),
        current_user: User = Depends(get_current_user),
    ):
        if entity not in entities:
            return fail_response(message=f"未知实体 {entity}", code=4004)
        _ensure(db, current_user, f"{ENTITY_PERM.get(entity, entity)}.view")
        model, _, searchable, order_col, scoped = entities[entity]
        return _list_entity(model, searchable, order_col, scoped, db, current_user, request)

    @router.get(f"/{prefix}/{{entity}}/{{item_id}}", tags=[tag], summary="详情")
    def get_item(
        entity: str,
        item_id: int,
        db: Session = Depends(get_db),
        current_user: User = Depends(get_current_user),
    ):
        if entity not in entities:
            return fail_response(message=f"未知实体 {entity}", code=4004)
        _ensure(db, current_user, f"{ENTITY_PERM.get(entity, entity)}.view")
        model = entities[entity][0]
        obj = db.query(model).filter(model.id == item_id).first()
        if not obj:
            return fail_response(message="记录不存在", code=4004)
        if not _can_operate(db, current_user, obj):
            return fail_response(message="无权操作他人记录", code=4003)
        return success_response(data=_dict(obj))

    @router.post(f"/{prefix}/{{entity}}", tags=[tag], summary="新增")
    def create_item(
        entity: str,
        body: Dict[str, Any],
        db: Session = Depends(get_db),
        current_user: User = Depends(get_current_user),
    ):
        if entity not in entities:
            return fail_response(message=f"未知实体 {entity}", code=4004)
        _ensure(db, current_user, f"{ENTITY_PERM.get(entity, entity)}.create")
        model = entities[entity][0]
        # 必填校验：避免空值直接落到 NOT NULL 列，抛 NotNullViolation
        missing = _check_required(model, body)
        if missing:
            return fail_response(message=missing, code=4003)
        bad_attachments = _attachments_error(model, body)
        if bad_attachments:
            return fail_response(message=bad_attachments, code=4000)
        obj = model()

        for col in _writable_columns(model):
            if col.name in body:
                setattr(obj, col.name, _coerce(col, body[col.name]))

        # 项目：多选负责人/部门 → 同步成名称字符串（看板/统计按名称匹配）
        if model is BizProject:
            _sync_project_names(db, obj)
        # 用户：密码加密 + 新建账号一律首次登录强制改密（含管理员，避免临时口令长期有效）
        if model is User:
            pwd = body.get("password") or "123456"
            obj.password = get_password_hash(pwd)
            if not obj.real_name:
                obj.real_name = obj.username
            obj.must_change_password = True
        # 日常记录：自动补填报人 + 计算工时差
        if model is BizDaily:
            obj.user_id = current_user.id
            obj.user_name = current_user.real_name or current_user.username
            obj.diff_hours = round((obj.actual_hours or 0) - (obj.plan_hours or 0), 2)
        if model is BizStudy and not obj.user_id:
            obj.user_id = current_user.id
        # 台账：记录创建人，供 _can_operate 做越权判断（服务端写入，忽略前端传值）
        if hasattr(model, "created_by"):
            obj.created_by = current_user.id
        if hasattr(model, "created_by_name"):
            obj.created_by_name = current_user.real_name or current_user.username

        try:
            db.add(obj)
            db.commit()
            db.refresh(obj)
        except Exception as e:  # noqa: BLE001
            db.rollback()
            return fail_response(message=f"保存失败: {e}", code=4001)
        return success_response(data=_dict(obj), message="新增成功")

    @router.put(f"/{prefix}/{{entity}}/{{item_id}}", tags=[tag], summary="修改")
    def update_item(
        entity: str,
        item_id: int,
        body: Dict[str, Any],
        db: Session = Depends(get_db),
        current_user: User = Depends(get_current_user),
    ):
        if entity not in entities:
            return fail_response(message=f"未知实体 {entity}", code=4004)
        _ensure(db, current_user, f"{ENTITY_PERM.get(entity, entity)}.update")
        model = entities[entity][0]
        # 必填校验：清空必填项时给友好提示（而不是 NotNullViolation 500）
        missing = _check_required(model, body)
        if missing:
            return fail_response(message=missing, code=4003)
        bad_attachments = _attachments_error(model, body)
        if bad_attachments:
            return fail_response(message=bad_attachments, code=4000)
        obj = db.query(model).filter(model.id == item_id).first()
        if not obj:
            return fail_response(message="记录不存在", code=4004)
        if not _can_operate(db, current_user, obj):
            return fail_response(message="无权操作他人记录", code=4003)

        old_name = None
        if model is BizProject:
            old_name = obj.name

        for col in _writable_columns(model):
            if col.name in body and col.name != "password":
                setattr(obj, col.name, _coerce(col, body[col.name]))

        if model is User and body.get("password"):
            obj.password = get_password_hash(body["password"])
            # 管理员经通用编辑接口改密后，同样要求用户下次登录先改密。
            obj.must_change_password = True
        if model is BizDaily:
            obj.diff_hours = round((obj.actual_hours or 0) - (obj.plan_hours or 0), 2)
        if model is BizProject:
            _sync_project_names(db, obj)
            # RENAME_SYNC：项目改名后，把按名称关联的表一起改掉（否则统计/看板会对不上）
            new_name = (obj.name or "").strip()
            if old_name and new_name and old_name != new_name:
                changed = 0
                for m, col in (
                    (BizDaily, BizDaily.project),
                    (BizLedger, BizLedger.project),
                    (BizBug, BizBug.project_name),
                    (BizPlan, None),
                ):
                    if col is None:
                        continue
                    changed += db.query(m).filter(col == old_name).update(
                        {col: new_name}, synchronize_session=False
                    )
                if changed:
                    print(f"[rename] {old_name} -> {new_name}, 同步 {changed} 条关联记录")

        try:
            db.commit()
            db.refresh(obj)
        except Exception as e:  # noqa: BLE001
            db.rollback()
            return fail_response(message=f"保存失败: {e}", code=4001)
        return success_response(data=_dict(obj), message="修改成功")

    @router.delete(f"/{prefix}/{{entity}}/{{item_id}}", tags=[tag], summary="删除")
    def delete_item(
        entity: str,
        item_id: int,
        db: Session = Depends(get_db),
        current_user: User = Depends(get_current_user),
    ):
        if entity not in entities:
            return fail_response(message=f"未知实体 {entity}", code=4004)
        _ensure(db, current_user, f"{ENTITY_PERM.get(entity, entity)}.delete")
        model = entities[entity][0]
        obj = db.query(model).filter(model.id == item_id).first()
        if not obj:
            return fail_response(message="记录不存在", code=4004)
        if not _can_operate(db, current_user, obj):
            return fail_response(message="无权操作他人记录", code=4003)
        db.delete(obj)
        db.commit()
        return success_response(message="已删除")


# ---------------------------------------------------------------------------
# 项目配置：字典
# ---------------------------------------------------------------------------
@router.get("/biz/dicts", tags=["Biz"], summary="字典类型列表", dependencies=[Depends(require_perm("project.config.view"))])
def list_dicts(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    rows = db.query(SysDict).order_by(SysDict.id).all()
    result = []
    for d in rows:
        count = db.query(SysDictItem).filter(SysDictItem.dict_code == d.code).count()
        item = _dict(d)
        item["itemCount"] = count
        result.append(item)
    return success_response(data=result)


@router.get("/biz/dicts/{code}/items", tags=["Biz"], summary="字典项列表", dependencies=[Depends(require_perm("project.config.view"))])
def list_dict_items(
    code: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    rows = (
        db.query(SysDictItem)
        .filter(SysDictItem.dict_code == code)
        .order_by(SysDictItem.sort, SysDictItem.id)
        .all()
    )
    return success_response(data=[_dict(r) for r in rows])


@router.post("/biz/dicts", tags=["Biz"], summary="新增字典", dependencies=[Depends(require_perm("project.config.manage"))])
def create_dict(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not body.get("name") or not body.get("code"):
        return fail_response(message="名称和编码不能为空", code=4000)
    if db.query(SysDict).filter(SysDict.code == body["code"]).first():
        return fail_response(message="编码已存在", code=4001)
    row = SysDict(name=body["name"], code=body["code"], remark=body.get("remark"))
    db.add(row)
    db.commit()
    db.refresh(row)
    return success_response(data=_dict(row), message="新增成功")


@router.delete("/biz/dicts/{dict_id}", tags=["Biz"], summary="删除字典", dependencies=[Depends(require_perm("project.config.manage"))])
def delete_dict(
    dict_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    row = db.query(SysDict).filter(SysDict.id == dict_id).first()
    if not row:
        return fail_response(message="字典不存在", code=4004)
    db.query(SysDictItem).filter(SysDictItem.dict_code == row.code).delete()
    db.delete(row)
    db.commit()
    return success_response(message="已删除")


@router.post("/biz/dict-items", tags=["Biz"], summary="新增字典项", dependencies=[Depends(require_perm("project.config.manage"))])
def create_dict_item(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not body.get("dict_code") or not body.get("label"):
        return fail_response(message="字典编码和文本不能为空", code=4000)
    row = SysDictItem(
        dict_code=body["dict_code"],
        label=body["label"],
        value=str(body.get("value") or body["label"]),
        sort=int(body.get("sort") or 0),
        status=int(body.get("status", 1)),
        remark=body.get("remark"),
        bg_color=body.get("bg_color"),
        fg_color=body.get("fg_color"),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return success_response(data=_dict(row), message="新增成功")


@router.put("/biz/dict-items/{item_id}", tags=["Biz"], summary="修改字典项", dependencies=[Depends(require_perm("project.config.manage"))])
def update_dict_item(
    item_id: int,
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(SysDictItem).filter(SysDictItem.id == item_id).first()
    if not row:
        return fail_response(message="字典项不存在", code=4004)
    for k in ("label", "value", "sort", "status", "remark", "bg_color", "fg_color"):
        if k in body:
            setattr(row, k, body[k])
    db.commit()
    return success_response(data=_dict(row), message="修改成功")


@router.delete("/biz/dict-items/{item_id}", tags=["Biz"], summary="删除字典项", dependencies=[Depends(require_perm("project.config.manage"))])
def delete_dict_item(
    item_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    row = db.query(SysDictItem).filter(SysDictItem.id == item_id).first()
    if not row:
        return fail_response(message="字典项不存在", code=4004)
    db.delete(row)
    db.commit()
    return success_response(message="已删除")


# ---------------------------------------------------------------------------
# 下拉选项聚合：字典 + 实际数据里的去重值
# ---------------------------------------------------------------------------
D_UP_DIR = os.path.join(os.environ.get("UPLOAD_DIR", "/app/uploads"), "daily")
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}
D_ALLOW = IMAGE_EXT | {
    ".pdf",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".ppt",
    ".pptx",
    ".txt",
    ".md",
    ".csv",
    ".zip",
    ".rar",
    ".7z",
}
D_MAX = 20 * 1024 * 1024


def _d_kind(ext: str) -> str:
    if ext in IMAGE_EXT:
        return "image"
    if ext == ".pdf":
        return "pdf"
    return "file"


def _d_safe(name: str) -> str:
    keep = []
    for ch in name:
        if ch.isalnum() or ch in ("-", "_", "."):
            keep.append(ch)
        elif "\u4e00" <= ch <= "\u9fa5":
            keep.append(ch)
        else:
            keep.append("_")
    return "".join(keep)[:60] or "file"


@router.post(
    "/biz/daily/upload",
    tags=["Biz"],
    summary="上传日常记录附件（图片 / PDF / 文档 / 压缩包）",
    dependencies=[Depends(require_perm("work.daily.create"))],
)
async def daily_upload(file: UploadFile = File(...), current_user: User = Depends(get_current_user)):
    import uuid as _uuid

    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in D_ALLOW:
        return fail_response(
            message="不支持的文件类型（支持图片 / PDF / Word / Excel / PPT / txt / md / csv / zip / rar / 7z）",
            code=4000,
        )
    raw = await file.read()
    if not raw:
        return fail_response(message="文件为空", code=4000)
    if len(raw) > D_MAX:
        return fail_response(message="文件超过 20MB", code=4000)
    os.makedirs(D_UP_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    stored = f"{stamp}-{_uuid.uuid4().hex[:6]}-{_d_safe(file.filename or 'file')}"
    with open(os.path.join(D_UP_DIR, stored), "wb") as f:
        f.write(raw)
    return success_response(
        data={
            "name": file.filename,
            "url": f"/uploads/daily/{stored}",
            "size": len(raw),
            "type": _d_kind(ext),
            "ext": ext.lstrip("."),
        },
        message="已上传",
    )


@router.get(
    "/biz/options",
    tags=["Biz"],
    summary="下拉选项集合",
    # PERMISSION_TREE 中不存在 biz.view；options 被日常/台账/计划/项目等多个页面共用，
    # 改为任意一个只读权限即可访问，避免只开了单页权限的用户被 403
    dependencies=[
        Depends(
            require_any(
                "work.daily.view",
                "work.ledger.view",
                "work.plan.view",
                "work.issue.view",
                "work.study.view",
                "work.maintain.view",
                "project.list.view",
                "project.detail.view",
                "project.link.view",
                "report.board.view",
            )
        )
    ],
)
def options(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    def dict_values(code: str) -> List[str]:
        return [
            r.label
            for r in db.query(SysDictItem)
            .filter(SysDictItem.dict_code == code, SysDictItem.status == 1)
            .order_by(SysDictItem.sort)
            .all()
        ]

    def distinct(col, limit=200) -> List[str]:
        rows = db.query(col).filter(col.isnot(None)).distinct().limit(limit).all()
        return sorted({r[0] for r in rows if r[0]})

    # 已废弃的项目不出现在任何下拉里（其它地方查不到）
    active_names = ordered_project_names(db)
    projects = active_names or distinct(BizDaily.project)

    # 字典项配色：{ 字典code: { label: {bg, fg} } }
    color_rows = (
        db.query(SysDictItem)
        .filter(SysDictItem.status == 1)
        .filter((SysDictItem.bg_color.isnot(None)) | (SysDictItem.fg_color.isnot(None)))
        .all()
    )
    # 字典 code -> 下拉 key 的别名（前端用的是复数 key）
    DICT_TO_OPTION_KEY = {
        "work_type": "workTypes",
        "difficulty": "difficulties",
        "urgency": "urgencies",
        "rest_type": "restTypes",
        "plan_category": "planCategories",
        "plan_result": "planResults",
        "issue_status": "issueStatus",
        "issue_severity": "issueSeverities",
        "issue_category": "issueCategories",
        "project_status": "projectStatus",
        "maintain_status": "maintainStatus",
    }
    colors: Dict[str, Dict[str, Dict[str, str]]] = {}
    for r in color_rows:
        item = {"bg": r.bg_color or "", "fg": r.fg_color or ""}
        colors.setdefault(r.dict_code, {})[r.label] = item
        alias = DICT_TO_OPTION_KEY.get(r.dict_code)
        if alias:
            colors.setdefault(alias, {})[r.label] = item
    return success_response(
        data={
            "projects": projects,
            "_colors": colors,
            "workTypes": dict_values("work_type")
            or ["维护任务", "新增需求", "需求变更", "bug修复", "学习", "文档编辑", "会议", "其他"],
            "difficulties": dict_values("difficulty") or ["简单", "一般", "困难", "从零开始"],
            "urgencies": dict_values("urgency") or ["低", "中", "高"],
            "restTypes": sorted(
                set(dict_values("rest_type") or [])
                | {"法定年假", "公司福利假", "调休", "请假", "双休", "补班"},
                key=lambda x: ["法定年假", "公司福利假", "调休"].index(x) if x in ("法定年假", "公司福利假", "调休") else 99,
            )
            or [
                "双休", "单休", "请假", "请假一天", "请假半天", "请假4小时", "请假2小时", "请假1小时",
                "元旦放假", "过年放假", "法定放假", "工会团建(一天)", "工会团建(半天)", "工会团建(2小时)",
                "提前下班2小时", "外出4小时", "外出小时", "补班",
            ],
            "planCategories": dict_values("plan_category") or ["学习计划", "工作计划", "个人计划"],
            "planResults": dict_values("plan_result") or ["未开始", "进行中", "完成", "放弃"],
            "issueStatus": dict_values("issue_status")
            or ["待处理", "处理中", "已解决", "已关闭", "重复"],
            "issueSeverities": dict_values("issue_severity") or ["致命", "严重", "一般", "轻微"],
            "issueCategories": dict_values("issue_category")
            or ["功能", "性能", "界面", "数据", "安全", "其他"],
            "projectStatus": dict_values("project_status") or ["规划中", "进行中", "已完成", "暂停"],
            "maintainStatus": dict_values("maintain_status") or ["维护中", "暂停", "已归档"],
            "ledgerCategories": dict_values("ledger_category")
            or ["缺失功能", "功能优化", "技术债", "已知问题", "风险", "文档缺失"],
            "ledgerSources": dict_values("ledger_source")
            or ["自测", "客户反馈", "评审", "复盘", "领导安排"],
            "ledgerStatus": dict_values("ledger_status") or ["待处理", "处理中", "已完成", "已搁置"],
            "ledgerPriorities": dict_values("ledger_priority") or ["高", "中", "低"],
            "ledgerOwners": [
                r[0] for r in db.query(User.real_name).filter(User.real_name.isnot(None)).distinct().all() if r[0]
            ] or ["刘世豪"],
            # Bug 提出人/处理人下拉用：id + 真实姓名 + 用户名
            "bugUsers": [
                {"id": u.id, "name": u.real_name or u.username, "username": u.username}
                for u in db.query(User).order_by(User.id).all()
            ],
            # 日常记录的「项目」筛选用：取记录里真实出现过的项目值（含未建档的项目，如「其他非开发工作」）
            # 顺序跟「项目信息」页一致，未建档的项目排在最后
            "dailyProjects": order_names_by_project(
                db,
                sorted(
                    {
                        r[0]
                        for r in db.query(BizDaily.project)
                        .filter(BizDaily.project.isnot(None), func.btrim(BizDaily.project) != "")
                        .distinct()
                        .all()
                        if r[0]
                    }
                ),
            ),
            # 负责人 / 负责部门 多选（来自系统管理的用户管理、部门管理）
            "ownerOptions": [
                {"id": u.id, "name": u.real_name or u.username, "username": u.username}
                for u in db.query(User).order_by(User.id).all()
            ],
            "deptOptions": [
                {"id": d.id, "name": d.dept_name, "code": d.dept_code}
                for d in db.query(Department).order_by(Department.sort_order, Department.id).all()
            ],
            "deptNames": [
                d.dept_name
                for d in db.query(Department).order_by(Department.sort_order, Department.id).all()
            ],
        }
    )


# ---------------------------------------------------------------------------
# 统计
# ---------------------------------------------------------------------------
@router.get("/biz/stats/work", tags=["Biz"], summary="工作统计", dependencies=[Depends(require_perm("work.stats.view"))])
def work_stats(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    group_by: str = "project",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(BizDaily)
    if date_from:
        q = q.filter(BizDaily.work_date >= date.fromisoformat(date_from[:10]))
    if date_to:
        q = q.filter(BizDaily.work_date <= date.fromisoformat(date_to[:10]))
    if not is_superuser(current_user, db):
        q = q.filter(BizDaily.user_id == current_user.id)

    rows = q.all()
    total_actual = round(sum(r.actual_hours or 0 for r in rows), 2)
    total_rest = round(sum(r.rest_hours or 0 for r in rows), 2)

    field_map = {
        "project": BizDaily.project,
        "workType": BizDaily.work_type,
        "work_type": BizDaily.work_type,
        "difficulty": BizDaily.difficulty,
        "urgency": BizDaily.urgency,
        "user": BizDaily.user_name,
    }
    # 纯休息行（rest_hours > 0 且 content 为空）不参与工作维度统计，
    # 统一走 utils/record_scope，避免各处判据分裂
    work_rows = [r for r in rows if not is_rest_only(r)]

    groups: List[Dict[str, Any]] = []
    col = field_map.get(group_by, BizDaily.project)
    bucket: Dict[str, Dict[str, float]] = {}
    for r in work_rows:
        key = getattr(r, col.key if hasattr(col, "key") else "project") or "未填写"
        key = str(key).strip()
        if key in ("", "未填写", "未填", "未分类"):
            continue
        b = bucket.setdefault(key, {"actual": 0.0, "count": 0})
        b["actual"] += r.actual_hours or 0
        b["count"] += 1
    for k, v in sorted(bucket.items(), key=lambda x: -x[1]["actual"]):
        groups.append(
            {"name": k, "actual": round(v["actual"], 2), "count": v["count"]}
        )

    # 按工作类型（固定维度，方便前端做「类型分布」）
    type_bucket: Dict[str, Dict[str, float]] = {}
    for r in work_rows:
        key = (r.work_type or "未填写").strip() or "未填写"
        b = type_bucket.setdefault(key, {"actual": 0.0, "count": 0})
        b["actual"] += r.actual_hours or 0
        b["count"] += 1
    by_type = [
        {
            "name": k,
            "hours": round(v["actual"], 2),
            "count": int(v["count"]),
            "percent": round(v["count"] * 100 / len(work_rows), 1) if work_rows else 0,
        }
        for k, v in sorted(type_bucket.items(), key=lambda x: -x[1]["count"])
    ]

    by_day: Dict[str, float] = {}
    for r in rows:
        if r.work_date:
            k = r.work_date.strftime("%Y-%m-%d")
            by_day[k] = round(by_day.get(k, 0) + (r.actual_hours or 0), 2)

    by_month: Dict[str, float] = {}
    for r in rows:
        if r.work_date:
            k = r.work_date.strftime("%Y-%m")
            by_month[k] = round(by_month.get(k, 0) + (r.actual_hours or 0), 2)

    return success_response(
        data={
            "total": {
                "records": len(work_rows),
                "actualHours": total_actual,
                "restHours": total_rest,
                "avgPerRecord": round(total_actual / len(work_rows), 2) if work_rows else 0,
            },
            "groups": groups,
            "byType": by_type,
            "byDay": [{"day": k, "hours": v} for k, v in sorted(by_day.items())],
            "byMonth": [{"month": k, "hours": v} for k, v in sorted(by_month.items())],
        }
    )


@router.get("/biz/stats/overview", tags=["Biz"], summary="全局看板", dependencies=[Depends(require_perm("work.stats.view"))])
def overview(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    today = date.today()
    month_start = today.replace(day=1)
    # 下月 1 号作为开区间上界，只统计当月，避免把未来月份/历史数据算进来
    month_end = (
        date(today.year + 1, 1, 1)
        if today.month == 12
        else date(today.year, today.month + 1, 1)
    )

    def count(model, *conds):
        q = db.query(func.count(model.id))
        for c in conds:
            q = q.filter(c)
        return q.scalar() or 0

    month_q = db.query(func.coalesce(func.sum(BizDaily.actual_hours), 0)).filter(
        BizDaily.work_date >= month_start,
        BizDaily.work_date < month_end,
    )
    # 非管理员只看自己的本月工时
    if not is_superuser(current_user, db):
        month_q = month_q.filter(BizDaily.user_id == current_user.id)
    month_hours = month_q.scalar() or 0

    return success_response(
        data={
            "projects": count(BizProject),
            "projectsActive": count(BizProject, BizProject.status == "进行中"),
            "maintains": count(BizMaintain),
            "issuesOpen": count(BizIssue, BizIssue.status.in_(["待处理", "处理中"])),
            "issuesTotal": count(BizIssue),
            "plansThisYear": count(BizPlan, BizPlan.year == today.year),
            "plansDone": count(BizPlan, BizPlan.year == today.year, BizPlan.result == "完成"),
            "studyHours": round(
                db.query(func.coalesce(func.sum(BizStudy.hours), 0)).scalar() or 0, 2
            ),
            "monthHours": round(float(month_hours), 2),
            "dailyRecords": count(BizDaily, work_record_clause(BizDaily)),
            "users": count(User),
        }
    )


@router.get("/biz/stats/plan", tags=["Biz"], summary="年度计划统计", dependencies=[Depends(require_perm("work.stats.view"))])
def plan_stats(
    year: int = Query(default=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not year:
        year = date.today().year
    rows = db.query(BizPlan).filter(BizPlan.year == year).all()
    by_month: Dict[int, Dict[str, int]] = {}
    by_category: Dict[str, Dict[str, int]] = {}
    by_result: Dict[str, int] = {}
    for r in rows:
        m = by_month.setdefault(r.month or 0, {"total": 0, "done": 0})
        m["total"] += 1
        m["done"] += 1 if r.result == "完成" else 0
        c = by_category.setdefault(r.category or "未分类", {"total": 0, "done": 0})
        c["total"] += 1
        c["done"] += 1 if r.result == "完成" else 0
        by_result[r.result or "未开始"] = by_result.get(r.result or "未开始", 0) + 1

    total = len(rows)
    done = by_result.get("完成", 0)
    return success_response(
        data={
            "year": year,
            "total": total,
            "done": done,
            "rate": round(done / total * 100, 1) if total else 0,
            "byMonth": [
                {"month": k, "total": v["total"], "done": v["done"]}
                for k, v in sorted(by_month.items())
            ],
            "byCategory": [
                {"name": k, "total": v["total"], "done": v["done"]} for k, v in by_category.items()
            ],
            "byResult": [{"name": k, "value": v} for k, v in by_result.items()],
        }
    )


# ---------------------------------------------------------------------------
# 系统管理：菜单树 / 用户改密
# ---------------------------------------------------------------------------
@router.get("/admin/menus/tree", tags=["Admin"], summary="菜单树", dependencies=[Depends(require_perm("system.menu.view"))])
def menu_tree(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    rows = db.query(Menu).order_by(Menu.sort_order, Menu.id).all()
    nodes = {r.id: {**_dict(r), "children": []} for r in rows}
    roots = []
    for r in rows:
        node = nodes[r.id]
        if r.pid and r.pid in nodes:
            nodes[r.pid]["children"].append(node)
        else:
            roots.append(node)
    return success_response(data=roots)


@router.post("/admin/users/{user_id}/password", tags=["Admin"], summary="重置密码", dependencies=[Depends(require_perm("system.user.resetPwd"))])
def reset_password(
    user_id: int,
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(User).filter(User.id == user_id).first()
    if not row:
        return fail_response(message="用户不存在", code=4004)
    pwd = body.get("password") or "123456"
    row.password = get_password_hash(pwd)
    row.must_change_password = True
    db.commit()
    return success_response(message="密码已重置，用户下次登录需修改密码")


@router.post(
    "/admin/users/{user_id}/reset-password",
    tags=["Admin"],
    summary="管理员重置用户密码（生成临时密码）",
    dependencies=[Depends(require_perm("system.user.resetPwd"))],
)
def admin_reset_user_password(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    管理员重置指定用户密码：
    - 随机生成 12 位临时密码（字母+数字，去掉 0/O/1/l/I 易混淆字符）
    - 同时写入 must_change_password=True，用户下次登录必须先改密
    - 明文临时密码仅在本接口返回一次，数据库只保存哈希
    鉴权：system.user.resetPwd 权限（与「重置密码」按钮同权限码）。
    """
    row = db.query(User).filter(User.id == user_id).first()
    if not row:
        return fail_response(message="用户不存在", code=4004)

    temp_password = generate_temp_password(12)
    try:
        row.password = get_password_hash(temp_password)
    except ValueError as e:  # 理论上不会发生，兜底 bcrypt 长度限制
        return fail_response(message=f"重置失败：{e}", code=4001)
    row.must_change_password = True
    db.commit()

    logger.info(
        "管理员重置用户密码：操作人=%s 目标用户=%s(ID:%s)",
        current_user.username, row.username, row.id,
    )
    return success_response(
        data={"password": temp_password},
        message="密码已重置，用户首次登录需修改密码",
    )




# ---------------------------------------------------------------------------
# 权限管理：权限树 / 角色授权
# ---------------------------------------------------------------------------
@router.get(
    "/admin/permissions/tree",
    tags=["Admin"],
    summary="权限树",
    dependencies=[Depends(require_perm("system.role.view"))],
)
def permission_tree():
    from app.core.perms import tree_with_counts

    return success_response(data=tree_with_counts())


@router.get(
    "/admin/roles/{role_id}/permissions",
    tags=["Admin"],
    summary="角色已授权限码",
    dependencies=[Depends(require_perm("system.role.view"))],
)
def get_role_permissions(
    role_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role = db.query(Role).filter(Role.id == role_id).first()
    if not role:
        return fail_response(message="角色不存在", code=4004)
    codes = role.permissions if isinstance(role.permissions, list) else []
    return success_response(data={"roleId": role_id, "roleCode": role.role_code, "codes": codes})


@router.put(
    "/admin/roles/{role_id}/permissions",
    tags=["Admin"],
    summary="保存角色权限",
    dependencies=[Depends(require_perm("system.role.assign"))],
)
def set_role_permissions(
    role_id: int,
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.core.perms import ALL_CODES

    role = db.query(Role).filter(Role.id == role_id).first()
    if not role:
        return fail_response(message="角色不存在", code=4004)
    raw = body.get("codes") or []
    codes = sorted({c for c in raw if c in ALL_CODES})
    role.permissions = codes
    db.commit()
    return success_response(data={"roleId": role_id, "codes": codes}, message="权限已保存")




# ---------------------------------------------------------------------------
# 系统管理：关联选项 / 树 / 成员
# ---------------------------------------------------------------------------
@router.get("/admin/options", tags=["Admin"], summary="角色/部门/用户下拉")
def admin_options(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    roles = db.query(Role).order_by(Role.id).all()
    depts = db.query(Department).order_by(Department.sort_order, Department.id).all()
    users = db.query(User).order_by(User.id).all()
    menus = db.query(Menu).order_by(Menu.sort_order, Menu.id).all()
    return success_response(
        data={
            "roles": [{"label": r.role_name, "value": r.id, "code": r.role_code} for r in roles],
            "depts": [{"label": d.dept_name, "value": d.id} for d in depts],
            "users": [
                {"label": f"{u.real_name or u.username}（{u.username}）", "value": u.id}
                for u in users
            ],
            "menus": [{"label": m.name, "value": m.id} for m in menus],
        }
    )


@router.get("/admin/depts/tree", tags=["Admin"], summary="部门树")
def dept_tree(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    rows = db.query(Department).order_by(Department.sort_order, Department.id).all()
    counts = dict(db.query(User.dept_id, func.count(User.id)).group_by(User.dept_id).all())
    nodes = {}
    for d in rows:
        item = _dict(d)
        item["userCount"] = counts.get(d.id, 0)
        item["children"] = []
        nodes[d.id] = item
    roots = []
    for d in rows:
        node = nodes[d.id]
        if d.parent_id and d.parent_id in nodes:
            nodes[d.parent_id]["children"].append(node)
        else:
            roots.append(node)
    return success_response(data=roots)


@router.get("/admin/roles/{role_id}/users", tags=["Admin"], summary="角色下的用户")
def role_users(
    role_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = db.query(User).filter(User.role_id == role_id).order_by(User.id).all()
    return success_response(
        data=[
            {
                "id": u.id,
                "username": u.username,
                "realName": u.real_name,
                "email": u.email,
                "status": u.status,
            }
            for u in rows
        ]
    )


@router.get("/admin/depts/{dept_id}/users", tags=["Admin"], summary="部门下的用户")
def dept_users(
    dept_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = db.query(User).filter(User.dept_id == dept_id).order_by(User.id).all()
    return success_response(
        data=[
            {
                "id": u.id,
                "username": u.username,
                "realName": u.real_name,
                "position": u.position,
                "status": u.status,
            }
            for u in rows
        ]
    )


@router.get("/biz/site-content/{key}", tags=["Biz"], summary="读取站点动态内容（学习中心概览 / 关于）")
def get_site_content(
    key: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(BizSiteContent).filter(BizSiteContent.key == key).first()
    return success_response(
        data={
            "key": key,
            "title": row.title if row else "",
            "content": row.content if row else "",
            "source": row.source if row else "",
            "updateTime": row.update_time.strftime("%Y-%m-%d %H:%M") if (row and row.update_time) else "",
        }
    )


# ---------------------------------------------------------------------------
# 通用 CRUD 放在最后注册：/biz/{entity} 会吞掉后面的具体路径
# ---------------------------------------------------------------------------
_register('biz', BIZ_ENTITIES, 'Biz')
_register('admin', ADMIN_ENTITIES, 'Admin')
