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
        if user is None:
            logger.debug("JWT 对应用户不存在: %s", user_id_int)
            raise credentials_exception
        return user
    except Exception as e:  # noqa: BLE001
        logger.debug("用户查询失败: %s", e.__class__.__name__)
        raise credentials_exception