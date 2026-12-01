"""自定义页面 · 数据连接（连接管理 + 连接测试）"""

import base64
import socket
import time
from datetime import date
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends
from sqlalchemy import Column, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.core.perms import require_perm
from app.models.base import Base
from app.models.user import User
from app.utils.response import fail_response, success_response

router = APIRouter()


class BizConn(Base):
    """数据连接（只存连接信息，不存业务数据）"""

    __tablename__ = "biz_conn"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(100), nullable=False, comment="连接名称")
    db_type = Column(String(20), nullable=False, comment="postgres/mysql/sqlserver/oracle/other")
    host = Column(String(200), nullable=False)
    port = Column(Integer, default=5432)
    db_name = Column(String(100))
    username = Column(String(100))
    password = Column(Text, comment="加密保存")
    params = Column(String(500), comment="附加参数，如 ?sslmode=disable")
    remark = Column(String(500))
    alias = Column(String(100), comment="别名")
    advanced = Column(Text, comment="高级参数 JSON：字符集/连接池/校验语句等")
    status = Column(String(20), default="未测试", comment="未测试/正常/失败")
    last_test_at = Column(DateTime)
    last_test_msg = Column(String(500))
    create_time = Column(DateTime, server_default=func.now())
    update_time = Column(DateTime, server_default=func.now(), onupdate=func.now())


def _enc(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    try:
        from app.core.config import settings  # type: ignore

        key = (getattr(settings, "SECRET_KEY", "") or "self-controlled")[:32].ljust(32, "0").encode()
        from cryptography.fernet import Fernet

        f = Fernet(base64.urlsafe_b64encode(key))
        return f.encrypt(raw.encode()).decode()
    except Exception:
        return base64.b64encode(raw.encode()).decode()


def _dec(raw: Optional[str]) -> str:
    if not raw:
        return ""
    try:
        from app.core.config import settings  # type: ignore

        key = (getattr(settings, "SECRET_KEY", "") or "self-controlled")[:32].ljust(32, "0").encode()
        from cryptography.fernet import Fernet

        f = Fernet(base64.urlsafe_b64encode(key))
        return f.decrypt(raw.encode()).decode()
    except Exception:
        try:
            return base64.b64decode(raw.encode()).decode()
        except Exception:
            return ""


DEFAULT_PORT = {"postgres": 5432, "mysql": 3306, "sqlserver": 1433, "oracle": 1521, "other": 0}


def _test_connection(
    db_type: str, host: str, port: int, db_name: str, username: str, password: str,
    params: str = "", validation_sql: str = "",
) -> Dict[str, Any]:
    """真正连一次库，返回连通性、耗时、版本号"""
    started = time.time()
    db_type = (db_type or "").lower()
    try:
        if db_type == "postgres":
            import psycopg

            conn = psycopg.connect(
                host=host,
                port=int(port or 5432),
                dbname=db_name or "postgres",
                user=username or "postgres",
                password=password or "",
                connect_timeout=6,
            )
            try:
                with conn.cursor() as cur:
                    cur.execute(validation_sql or "select version()")
                    ver = str(cur.fetchone()[0])
                    cur.execute("select current_database(), current_user")
                    dbn, usr = cur.fetchone()
            finally:
                conn.close()
            return {
                "ok": True,
                "message": f"连接成功（库 {dbn} / 用户 {usr}）",
                "elapsedMs": int((time.time() - started) * 1000),
                "serverVersion": ver.split(",")[0],
                "driver": "psycopg3",
            }

        if db_type == "mysql":
            try:
                import pymysql  # type: ignore
            except ImportError:
                return {
                    "ok": False,
                    "message": "后端未安装 pymysql 驱动，请先安装（pip install pymysql）",
                    "elapsedMs": int((time.time() - started) * 1000),
                }
            conn = pymysql.connect(
                host=host,
                port=int(port or 3306),
                database=db_name or None,
                user=username or "root",
                password=password or "",
                connect_timeout=6,
                charset="utf8mb4",
            )
            try:
                with conn.cursor() as cur:
                    cur.execute(validation_sql or "select version()")
                    ver = str(cur.fetchone()[0])
            finally:
                conn.close()
            return {
                "ok": True,
                "message": "连接成功",
                "elapsedMs": int((time.time() - started) * 1000),
                "serverVersion": ver,
                "driver": "pymysql",
            }

        # 其它类型：先做端口连通性探测
        sock = socket.create_connection((host, int(port or 0)), timeout=6)
        sock.close()
        return {
            "ok": True,
            "message": f"端口 {port} 可达（未安装 {db_type} 官方驱动，仅做了 TCP 探测）",
            "elapsedMs": int((time.time() - started) * 1000),
            "serverVersion": "",
            "driver": "socket",
        }
    except Exception as e:  # noqa: BLE001
        return {
            "ok": False,
            "message": f"{e.__class__.__name__}: {str(e)[:300]}",
            "elapsedMs": int((time.time() - started) * 1000),
            "serverVersion": "",
        }


def _adv_load(raw: Optional[str]) -> Dict[str, Any]:
    import json as _json

    if not raw:
        return {}
    try:
        v = _json.loads(raw)
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}


def _adv_dump(v: Any) -> Optional[str]:
    import json as _json

    if not v:
        return None
    try:
        return _json.dumps(v, ensure_ascii=False)
    except Exception:
        return None


def _row(c: BizConn) -> Dict[str, Any]:
    return {
        "id": c.id,
        "name": c.name,
        "db_type": c.db_type,
        "host": c.host,
        "port": c.port,
        "db_name": c.db_name,
        "username": c.username,
        "has_password": bool(c.password),
        "params": c.params,
        "remark": c.remark,
        "alias": c.alias or "",
        "advanced": _adv_load(c.advanced),
        "status": c.status or "未测试",
        "last_test_at": c.last_test_at.strftime("%Y-%m-%d %H:%M:%S") if c.last_test_at else None,
        "last_test_msg": c.last_test_msg,
    }


@router.get("/custom/conns", summary="数据连接列表", dependencies=[Depends(require_perm("custom.conn.view"))])
def list_conns(
    keyword: str = "",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(BizConn)
    if keyword:
        q = q.filter(BizConn.name.ilike(f"%{keyword}%"))
    rows = q.order_by(BizConn.id.desc()).all()
    return success_response(data=[_row(c) for c in rows])


@router.post("/custom/conns", summary="新增数据连接", dependencies=[Depends(require_perm("custom.conn.create"))])
def create_conn(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not body.get("name") or not body.get("host"):
        return fail_response(message="连接名称和主机必填")
    c = BizConn(
        name=str(body["name"])[:100],
        db_type=body.get("db_type") or "postgres",
        host=str(body["host"])[:200],
        port=int(body.get("port") or DEFAULT_PORT.get(body.get("db_type") or "postgres", 5432)),
        db_name=(body.get("db_name") or "")[:100] or None,
        username=(body.get("username") or "")[:100] or None,
        password=_enc(body.get("password")),
        params=(body.get("params") or "")[:500] or None,
        remark=(body.get("remark") or "")[:500] or None,
        alias=(body.get("alias") or "")[:100] or None,
        advanced=_adv_dump(body.get("advanced")),
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return success_response(data=_row(c), message="已创建")


@router.put("/custom/conns/{cid}", summary="修改数据连接", dependencies=[Depends(require_perm("custom.conn.update"))])
def update_conn(
    cid: int,
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    c = db.query(BizConn).get(cid)
    if not c:
        return fail_response(message="连接不存在", code=4004)
    for f in ("name", "db_type", "host", "db_name", "username", "params", "remark", "alias"):
        if f in body:
            setattr(c, f, body[f])
    if "advanced" in body:
        c.advanced = _adv_dump(body["advanced"])
    if body.get("port") is not None:
        c.port = int(body["port"])
    if body.get("password"):
        c.password = _enc(body["password"])
    db.commit()
    db.refresh(c)
    return success_response(data=_row(c), message="已保存")


@router.delete(
    "/custom/conns/{cid}", summary="删除数据连接", dependencies=[Depends(require_perm("custom.conn.delete"))]
)
def delete_conn(
    cid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    c = db.query(BizConn).get(cid)
    if not c:
        return fail_response(message="连接不存在", code=4004)
    db.delete(c)
    db.commit()
    return success_response(message="已删除")


@router.post(
    "/custom/conns/{cid}/test", summary="测试已保存的连接", dependencies=[Depends(require_perm("custom.conn.test"))]
)
def test_conn(
    cid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    c = db.query(BizConn).get(cid)
    if not c:
        return fail_response(message="连接不存在", code=4004)
    res = _test_connection(
        c.db_type, c.host or "", int(c.port or 0), c.db_name or "", c.username or "", _dec(c.password),
        c.params or "", (_adv_load(c.advanced) or {}).get("validationSql") or "",
    )
    c.status = "正常" if res["ok"] else "失败"
    c.last_test_at = func.now()
    c.last_test_msg = (res["message"] or "")[:500]
    db.commit()
    return success_response(data=res, message=res["message"])


@router.post(
    "/custom/conns/test", summary="测试未保存的连接参数", dependencies=[Depends(require_perm("custom.conn.test"))]
)
def test_conn_adhoc(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    password = body.get("password") or ""
    if not password and body.get("id"):
        c = db.query(BizConn).get(int(body["id"]))
        if c:
            password = _dec(c.password)
    res = _test_connection(
        body.get("db_type") or "postgres",
        body.get("host") or "127.0.0.1",
        int(body.get("port") or DEFAULT_PORT.get(str(body.get("db_type") or "postgres"), 5432)),
        body.get("db_name") or "",
        body.get("username") or "",
        password,
        body.get("params") or "",
    )
    return success_response(data=res, message=res["message"])
