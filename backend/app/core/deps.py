import logging
from typing import Generator, Optional
from fastapi import Depends, HTTPException, status, Request
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.config import settings
from app.crud.user import user_crud

logger = logging.getLogger(__name__)

# OAuth2 认证规则
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")

# 当 must_change_password=True 时仍必须放行的「认证必需」接口。
# 对应约定：仅允许读取自身信息、权限码、改密、刷新令牌、退出登录；
# 其余受保护业务 API 一律返回 403，直到密码修改完成。
PASSWORD_CHANGE_ALLOWED_PATHS = frozenset(
    {
        "/api/v1/auth/change-password",
        "/api/v1/auth/codes",
        "/api/v1/auth/logout",
        "/api/v1/auth/refresh",
        "/api/v1/user/info",
    }
)


def get_current_user(
        request: Request, db: Session = Depends(get_db)
):
    """
    依赖项：解析 Token，获取当前登录用户
    支持两种格式：'Bearer token' 或直接 'token'
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="无效的认证凭证，请重新登录",
        headers={"WWW-Authenticate": "Bearer"},
    )
    
    # 从请求头中获取Authorization
    authorization: str = request.headers.get("Authorization")
    if not authorization:
        raise credentials_exception
    
    # 自动处理Bearer前缀
    token = authorization
    if authorization.startswith("Bearer "):
        token = authorization[7:]  # 移除"Bearer "前缀
    
    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=["HS256"])
        user_id: str = payload.get("sub")
        if user_id is None:
            logger.debug("JWT 校验失败：缺少 sub")
            raise credentials_exception
    except JWTError as e:
        # 不打印 token / payload，避免敏感信息进入日志
        logger.debug("JWT 解析失败: %s", e.__class__.__name__)
        raise credentials_exception

    # 查询数据库用户
    try:
        user_id_int = int(user_id)
        user = user_crud.get(db, id=user_id_int)
    except Exception as e:  # noqa: BLE001
        logger.debug("用户查询失败: %s", e.__class__.__name__)
        raise credentials_exception

    if user is None:
        logger.debug("JWT 对应用户不存在: %s", user_id_int)
        raise credentials_exception

    # 每次请求都从数据库重新读取 status：管理员停用账号后，已签发的 token 立即失效。
    if user.status != 1:
        logger.debug("JWT 对应用户已停用: %s", user_id_int)
        raise credentials_exception

    # 首次登录 / 密码被重置后，仅放行认证必需接口；其余业务接口明确 403。
    if user.must_change_password and request.url.path not in PASSWORD_CHANGE_ALLOWED_PATHS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="首次登录或密码重置后需先修改密码，请调用 /api/v1/auth/change-password 完成修改",
        )

    return user
