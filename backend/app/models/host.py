# -*- coding: utf-8 -*-
"""主机管理：可远程连接的主机与命令执行审计。"""
from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, Integer, String, Text

from app.models.base import Base


class ManagedHost(Base):
    __tablename__ = "sys_host"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(100), nullable=False, comment="主机名称")
    host = Column(String(200), nullable=False, comment="IP 或域名")
    port = Column(Integer, default=22, comment="SSH 端口")
    username = Column(String(100), default="root", comment="SSH 用户名")
    os_type = Column(String(20), default="linux", comment="linux / windows")
    auth_type = Column(String(20), default="password", comment="password / key")
    password_enc = Column(Text, comment="加密后的密码")
    key_enc = Column(Text, comment="加密后的私钥")
    remark = Column(String(500), comment="备注")
    enabled = Column(Boolean, default=True, comment="是否启用")
    last_status = Column(String(20), default="unknown", comment="online / offline / unknown")
    last_check_at = Column(DateTime, comment="最近检查时间(UTC)")
    last_message = Column(String(500), comment="最近检查信息")
    create_time = Column(DateTime, default=datetime.utcnow)
    update_time = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class HostCommandLog(Base):
    __tablename__ = "sys_host_command_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    host_id = Column(Integer, index=True, nullable=False)
    username = Column(String(100))
    command = Column(Text, comment="执行命令")
    output = Column(Text, comment="输出（截断）")
    exit_code = Column(Integer, comment="退出码")
    duration_ms = Column(Integer, comment="耗时毫秒")
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
