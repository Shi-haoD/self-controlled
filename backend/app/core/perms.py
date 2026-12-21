"""
权限定义与校验

- 权限码即「页面.操作」，如 work.daily.create
- 角色持有权限码集合，存在 sys_role.permissions(JSONB)
- 超级管理员（role_code=admin 或 username=admin）拥有全部权限
"""

from typing import Dict, List, Optional, Set

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.models.user import Role, User

# ---------------------------------------------------------------------------
# 权限树：模块 -> 页面 -> 操作
# 说明：这里既是权限清单，也是前端授权页的树结构来源
# ---------------------------------------------------------------------------
PERMISSION_TREE: List[Dict] = [
    {
        "code": "work",
        "name": "工作记录",
        "children": [
            {"code": "work.daily", "name": "日常记录", "actions": ["view", "create", "update", "delete"]},
            {"code": "work.ledger", "name": "\u5de5\u4f5c\u53f0\u8d26", "actions": ["view", "create", "update", "delete"]},
            {"code": "work.plan", "name": "年度计划", "actions": ["view", "create", "update", "delete"]},
            {"code": "work.issue", "name": "问题/Bug", "actions": ["view", "create", "update", "delete"]},
            {"code": "work.study", "name": "学习记录", "actions": ["view", "create", "update", "delete"]},
            {"code": "work.stats", "name": "工作统计", "actions": ["view"]},
        ],
    },
    {
        "code": "project",
        "name": "项目管理",
        "children": [
            {"code": "project.list", "name": "项目列表", "actions": ["view", "create", "update", "delete"]},
            {"code": "work.maintain", "name": "维护项目", "actions": ["view", "create", "update", "delete"]},
            {"code": "project.link", "name": "项目链接", "actions": ["view", "create", "update", "delete"]},
            {"code": "project.detail", "name": "项目信息", "actions": ["view", "create", "update", "delete"]},
            {"code": "project.config", "name": "项目配置", "actions": ["view", "manage"]},
        ],
    },
    {
        "code": "report",
        "name": "汇报中心",
        "children": [
            {"code": "report.board", "name": "数据看板", "actions": ["view"]},
            {"code": "report.mindmap", "name": "思维导图", "actions": ["view"]},
                        {"code": "report.tools", "name": "AI 工具与 Skill", "actions": ["view", "use"]},
            {"code": "report.ai", "name": "AI 报告", "actions": ["view", "generate"]},
            {"code": "report.prompt", "name": "提示词管理", "actions": ["view", "update"]},
            {"code": "ai.automation", "name": "自动化", "actions": ["view", "update", "run"]},
        ],
    },
    {
        "code": "ai",
        "name": "AI 助手",
        "children": [
            {"code": "ai.chat", "name": "AI 对话", "actions": ["view", "write", "approve", "web", "memory", "delegate", "schedule"]},
            {"code": "ai.settings", "name": "配置与测试", "actions": ["view", "update"]},
            {"code": "ai.manage", "name": "AI 管理", "actions": ["view", "create", "update", "delete"]},
            {"code": "ai.console", "name": "AI 控制台", "actions": ["view"]},
        ],
    },
    {
        "code": "study",
        "name": "学习中心",
        "children": [
            {"code": "study.doc", "name": "学习资料", "actions": ["view", "create", "update", "delete"]},
            {"code": "study.frontend", "name": "前端", "actions": ["view"]},
            {"code": "study.backend", "name": "后端", "actions": ["view"]},
            {"code": "study.bigdata", "name": "大数据", "actions": ["view"]},
            {"code": "study.ai", "name": "AI", "actions": ["view"]},
        ],
    },
    {
        "code": "system",
        "name": "系统管理",
        "children": [
            {"code": "system.user", "name": "用户管理", "actions": ["view", "create", "update", "delete", "resetPwd"]},
            {"code": "system.role", "name": "角色管理", "actions": ["view", "create", "update", "delete", "assign"]},
            {"code": "system.menu", "name": "菜单管理", "actions": ["view", "create", "update", "delete"]},
            {"code": "system.dept", "name": "部门管理", "actions": ["view", "create", "update", "delete"]},
        ],
    },
    {
        "code": "project",
        "name": "\u9879\u76ee",
        "children": [
            {"code": "project.detail", "name": "\u9879\u76ee\u4fe1\u606f\u77e5\u8bc6\u5e93", "actions": ["view"]},
        ],
    },
    {
        "code": "demo",
        "name": "\u6f14\u793a\u4e0e\u793a\u4f8b\uff08\u4ec5\u7ba1\u7406\u5458\uff09",
        "children": [
            {"code": "demo.super", "name": "\u7ba1\u7406\u5458\u4e13\u5c5e\u83dc\u5355", "actions": ["view", "manage"]},
        ],
    },
    {
        "code": "custom",
        "name": "自定义页面",
        "children": [
            {"code": "custom.conn", "name": "数据连接", "actions": ["view", "create", "update", "delete", "test"]},
            {"code": "custom.screen", "name": "自定义大屏", "actions": ["view", "create", "update", "delete"]},
            {"code": "custom.report", "name": "自定义报表", "actions": ["view", "create", "update", "delete"]},
        ],
    },
]

ACTION_LABEL = {
    "view": "查看",
    "create": "新增",
    "update": "编辑",
    "delete": "删除",
    "manage": "配置管理",
    "assign": "分配权限",
    "resetPwd": "重置密码",
    "write": "批准写入",
    "approve": "审批操作",
    "web": "联网研究",
    "memory": "长期记忆",
    "delegate": "委派子任务",
    "schedule": "定时任务",
}


def _build_tree() -> List[Dict]:
    tree = []
    for module in PERMISSION_TREE:
        m = {"code": module["code"], "name": module["name"], "type": "module", "children": []}
        for page in module["children"]:
            p = {"code": page["code"], "name": page["name"], "type": "page", "children": []}
            for action in page["actions"]:
                code = f"{page['code']}.{action}"
                p["children"].append(
                    {
                        "code": code,
                        "name": ACTION_LABEL.get(action, action),
                        "type": "button",
                        "action": action,
                    }
                )
            m["children"].append(p)
        tree.append(m)
    return tree


def all_codes() -> List[str]:
    codes: List[str] = []
    for module in PERMISSION_TREE:
        for page in module["children"]:
            for action in page.get("actions") or []:
                codes.append(f"{page['code']}.{action}")
    return codes


ALL_CODES: Set[str] = set(all_codes())


def tree_with_counts() -> List[Dict]:
    return _build_tree()


# ---------------------------------------------------------------------------
# 用户权限解析
# ---------------------------------------------------------------------------
def _load_role(db: Optional[Session], user: Optional[User]) -> Optional[Role]:
    if db is None or user is None or not user.role_id:
        return None
    return db.query(Role).filter(Role.id == user.role_id).first()


def is_superuser(user: Optional[User], db: Optional[Session] = None) -> bool:
    # 超管也是账号：停用后不能因为 admin 角色还在就继续绕过权限。
    if user is None or getattr(user, "status", 1) != 1:
        return False
    role = _load_role(db, user)
    # 必须实际加载到启用中的 admin 角色；无角色、角色缺失或停用均 fail-closed，
    # 不能再按 username == "admin" 放行（role_id 可被 ON DELETE SET NULL 清空）。
    return role is not None and role.status == 1 and role.role_code == "admin"


def get_user_permissions(db: Session, user: User) -> List[str]:
    # 账号被停用后（即使仍有旧 JWT）不产生任何权限；正常请求另由 get_current_user 拒绝。
    if getattr(user, "status", 1) != 1:
        return []
    if is_superuser(user, db):
        return sorted(ALL_CODES)
    role = _load_role(db, user)
    # 角色被停用后不再授予其 permissions 中的任何权限码。
    if not role or role.status != 1 or not isinstance(role.permissions, list):
        return []
    return [c for c in role.permissions if c in ALL_CODES]


def require_perm(code: str):
    """依赖：要求当前用户拥有某个权限码"""

    def dependency(
        db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
    ) -> User:
        perms = get_user_permissions(db, current_user)
        if code not in perms:
            raise HTTPException(status_code=403, detail=f"无权限：{code}")
        return current_user

    return dependency


def require_any(*codes: str):
    def dependency(
        db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
    ) -> User:
        perms = set(get_user_permissions(db, current_user))
        if not perms.intersection(codes):
            raise HTTPException(status_code=403, detail=f"无权限：{'/'.join(codes)}")
        return current_user

    return dependency
