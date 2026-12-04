import secrets
import string
from datetime import datetime, timedelta
from typing import Any, Union
from passlib.context import CryptContext
from jose import jwt
from app.core.config import settings

# 密码加密上下文
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


# -------------------------- 密码操作 --------------------------
def verify_password(plain_password: str, hashed_password: str) -> bool:
    """验证密码，捕获所有加密相关异常"""
    try:
        return pwd_context.verify(plain_password, hashed_password)
    except (ValueError, RuntimeError):
        # 捕获bcrypt格式错误、长度超限、哈希非法等所有异常
        return False


def get_password_hash(password: str) -> str:
    """生成密码哈希，兜底异常处理"""
    try:
        # 预先检查密码长度
        byte_len = len(password.encode('utf-8'))
        if byte_len > 72:
            raise ValueError(f"密码过长({byte_len}字节)，bcrypt限制为72字节")
        
        return pwd_context.hash(password)
    except ValueError as e:
        # 适配bcrypt 72字节限制等硬性约束
        raise ValueError(f"密码格式非法：{str(e)}") from e


# 临时密码字符集：去掉 0/O/1/l/I 等易混淆字符，避免管理员看错、用户输错
TEMP_PASSWORD_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ" + "abcdefghijkmnopqrstuvwxyz" + "23456789"


def generate_temp_password(length: int = 12) -> str:
    """生成管理员重置用的临时密码。

    规则：默认 12 位，仅含大小写字母与数字（去掉易混淆字符），
    并保证至少包含 1 个字母和 1 个数字，方便口头/聊天工具转达。
    """
    if length < 8:
        length = 8
    while True:
        pwd = "".join(secrets.choice(TEMP_PASSWORD_ALPHABET) for _ in range(length))
        if any(ch in string.digits for ch in pwd) and any(ch in string.ascii_letters for ch in pwd):
            return pwd


# -------------------------- JWT 操作 --------------------------
def create_access_token(subject: Union[str, Any], expires_delta: timedelta = None) -> str:
    """生成 JWT Token"""
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=settings.JWT_EXPIRE_MINUTES)

    to_encode = {"exp": expire, "sub": str(subject)}
    encoded_jwt = jwt.encode(to_encode, settings.JWT_SECRET, algorithm="HS256")
    return encoded_jwt