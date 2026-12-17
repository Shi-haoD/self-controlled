# -*- coding: utf-8 -*-
"""主机管理：主机列表、实时指标（SSH）、远程命令执行与审计。"""
import base64
import io
import socket
import time
from datetime import datetime
from typing import Optional

import paramiko
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.v1.custom import _dec, _enc
from app.core.deps import get_current_user, get_db
from app.models.host import HostCommandLog, ManagedHost
from app.models.user import Role, User
from app.utils.response import success_response

router = APIRouter()

_CONNECT_TIMEOUT = 8
_MAX_OUTPUT = 100_000


def require_host_admin(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    role_code = ""
    if current_user.role_id:
        role = db.query(Role).filter(Role.id == current_user.role_id).first()
        role_code = ((role.role_code if role else "") or "").strip().lower()
    if (current_user.username or "").strip().lower() == "admin" or role_code == "admin":
        return current_user
    raise HTTPException(status_code=403, detail="仅管理员可使用主机管理")


class HostBody(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    host: str = Field(min_length=1, max_length=200)
    port: int = Field(default=22, ge=1, le=65535)
    username: str = Field(default="root", max_length=100)
    osType: str = Field(default="linux", pattern="^(linux|windows)$")
    authType: str = Field(default="password", pattern="^(password|key)$")
    password: Optional[str] = None
    privateKey: Optional[str] = None
    remark: Optional[str] = Field(default="", max_length=500)
    enabled: bool = True


class ExecBody(BaseModel):
    command: str = Field(min_length=1, max_length=4000)
    timeout: int = Field(default=30, ge=1, le=300)


def _iso(value) -> Optional[str]:
    return (value.isoformat() + "Z") if value else None


def _row(h: ManagedHost) -> dict:
    return {
        "id": h.id,
        "name": h.name,
        "host": h.host,
        "port": h.port,
        "username": h.username,
        "osType": h.os_type,
        "authType": h.auth_type,
        "hasPassword": bool(h.password_enc),
        "hasKey": bool(h.key_enc),
        "remark": h.remark or "",
        "enabled": bool(h.enabled),
        "lastStatus": h.last_status or "unknown",
        "lastCheckAt": _iso(h.last_check_at),
        "lastMessage": h.last_message or "",
    }


def _load_pkey(text: str):
    for cls in (paramiko.RSAKey, paramiko.Ed25519Key, paramiko.ECDSAKey):
        try:
            return cls.from_private_key(io.StringIO(text))
        except Exception:  # noqa: BLE001
            continue
    raise ValueError("无法解析私钥（支持 RSA / Ed25519 / ECDSA）")


def _connect(h: ManagedHost, timeout: int = _CONNECT_TIMEOUT):
    cli = paramiko.SSHClient()
    cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    kwargs = {
        "hostname": h.host,
        "port": int(h.port or 22),
        "username": h.username or "root",
        "timeout": timeout,
        "banner_timeout": max(timeout, 10),
        "auth_timeout": max(timeout, 10),
        "allow_agent": False,
        "look_for_keys": False,
    }
    if (h.auth_type or "password") == "key":
        key_text = _dec(h.key_enc)
        if not key_text:
            raise ValueError("未配置私钥")
        kwargs["pkey"] = _load_pkey(key_text)
    else:
        password = _dec(h.password_enc)
        if password:
            kwargs["password"] = password
    cli.connect(**kwargs)
    return cli


def _ssh_exec(h: ManagedHost, command: str, timeout: int = 30):
    cli = None
    try:
        cli = _connect(h)
        transport = cli.get_transport()
        if transport:
            transport.set_keepalive(10)
        stdin, stdout, stderr = cli.exec_command(command, timeout=timeout)
        chan = stdout.channel
        chan.settimeout(timeout)
        out = b""
        err = b""
        deadline = time.time() + timeout + 5
        while True:
            while chan.recv_ready():
                out += chan.recv(65536)
            while chan.recv_stderr_ready():
                err += chan.recv_stderr(65536)
            if chan.exit_status_ready() and not chan.recv_ready() and not chan.recv_stderr_ready():
                break
            if time.time() > deadline:
                raise TimeoutError("命令执行超时")
            time.sleep(0.05)
        code = chan.recv_exit_status()
        return code, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
    finally:
        if cli:
            try:
                cli.close()
            except Exception:  # noqa: BLE001
                pass


def _parse_cpu(lines):
    for line in lines:
        if line.startswith("cpu "):
            parts = [int(x) for x in line.split()[1:9]]
            while len(parts) < 8:
                parts.append(0)
            return sum(parts), parts[3] + parts[4]
    return 0, 0


def _section(text: str, name: str) -> str:
    marker = "===" + name
    if marker not in text:
        return ""
    part = text.split(marker, 1)[1]
    if part.startswith("\n"):
        part = part[1:]
    if "===" in part:
        part = part.split("===", 1)[0]
    return part.strip()


def _net_total(block: str) -> tuple:
    rx = tx = 0
    for line in block.splitlines():
        if ":" not in line:
            continue
        name, rest = line.split(":", 1)
        if name.strip() == "lo":
            continue
        cols = rest.split()
        if len(cols) >= 9:
            rx += int(cols[0])
            tx += int(cols[8])
    return rx, tx


def _linux_metrics(h: ManagedHost) -> dict:
    cmd = (
        "sh -c 'echo ===STAT1; cat /proc/stat; "
        "echo ===NET1; cat /proc/net/dev; "
        "sleep 1; "
        "echo ===STAT2; cat /proc/stat; "
        "echo ===NET2; cat /proc/net/dev; "
        "echo ===MEM; cat /proc/meminfo; "
        "echo ===LOAD; cat /proc/loadavg; "
        "echo ===UP; cat /proc/uptime; "
        "echo ===DISK; df -B1 / 2>/dev/null | tail -n 1; "
        "echo ===HOST; hostname; "
        "echo ===OS; uname -sr; "
        "echo ===CPU; (nproc 2>/dev/null || grep -c ^processor /proc/cpuinfo)'"
    )
    code, out, err = _ssh_exec(h, cmd, timeout=20)
    if code != 0 and "===" not in out:
        raise RuntimeError((err or out or "SSH 命令失败")[:300])
    s1 = _section(out, "STAT1").splitlines()
    s2 = _section(out, "STAT2").splitlines()
    t1, i1 = _parse_cpu(s1)
    t2, i2 = _parse_cpu(s2)
    cpu = 0.0
    if t2 > t1:
        cpu = max(0.0, min(100.0, (1 - (i2 - i1) / float(t2 - t1)) * 100))
    mem = {}
    for line in _section(out, "MEM").splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            nums = v.strip().split()
            if nums and nums[0].isdigit():
                mem[k.strip()] = int(nums[0]) * 1024
    mem_total = mem.get("MemTotal", 0)
    mem_used = max(0, mem_total - mem.get("MemAvailable", mem_total))
    load = (_section(out, "LOAD").split() + ["0", "0", "0"])[:3]
    up = _section(out, "UP").split()
    disk = _section(out, "DISK").split()
    n1 = _section(out, "NET1")
    n2 = _section(out, "NET2")
    rx1, tx1 = _net_total(n1)
    rx2, tx2 = _net_total(n2)
    return {
        "hostname": _section(out, "HOST") or h.name,
        "os": _section(out, "OS") or "Linux",
        "cpuPercent": round(cpu, 2),
        "cores": int(_section(out, "CPU").split()[0]) if _section(out, "CPU") else 1,
        "memTotal": mem_total,
        "memUsed": mem_used,
        "swapTotal": mem.get("SwapTotal", 0),
        "swapUsed": max(0, mem.get("SwapTotal", 0) - mem.get("SwapFree", 0)),
        "load1": float(load[0] or 0),
        "load5": float(load[1] or 0),
        "load15": float(load[2] or 0),
        "uptimeSeconds": float(up[0]) if up else 0,
        "diskTotal": int(disk[1]) if len(disk) > 1 and disk[1].isdigit() else 0,
        "diskUsed": int(disk[2]) if len(disk) > 2 and disk[2].isdigit() else 0,
        "netDown": max(0, rx2 - rx1),
        "netUp": max(0, tx2 - tx1),
        "timestamp": _iso(datetime.utcnow()),
    }


def _windows_ps(script: str) -> str:
    raw = script.encode("utf-16le")
    return "powershell -NoProfile -EncodedCommand " + base64.b64encode(raw).decode()


def _windows_metrics(h: ManagedHost) -> dict:
    script = (
        "$ErrorActionPreference='SilentlyContinue';"
        "$os=Get-CimInstance Win32_OperatingSystem;"
        "$cs=Get-CimInstance Win32_ComputerSystem;"
        "$cpu=(Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average;"
        "$d=Get-PSDrive -Name C;"
        "'HOST='+$env:COMPUTERNAME;"
        "'OS='+$os.Caption;"
        "'CPU='+$cpu;"
        "'CORES='+$cs.NumberOfLogicalProcessors;"
        "'MEMTOTAL='+$os.TotalVisibleMemorySize;"
        "'MEMAVAIL='+$os.FreePhysicalMemory;"
        "'DISKTOTAL='+($d.Used+$d.Free);"
        "'DISKUSED='+$d.Used;"
        "'UP='+((Get-Date)-$os.LastBootUpTime).TotalSeconds"
    )
    code, out, err = _ssh_exec(h, _windows_ps(script), timeout=25)
    data = {}
    for line in out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            data[k.strip()] = v.strip()
    if not data:
        raise RuntimeError((err or out or "Windows 指标采集失败")[:300])
    mem_total = int(float(data.get("MEMTOTAL", 0) or 0)) * 1024
    mem_avail = int(float(data.get("MEMAVAIL", 0) or 0)) * 1024
    return {
        "hostname": data.get("HOST", h.name),
        "os": data.get("OS", "Windows"),
        "cpuPercent": round(float(data.get("CPU", 0) or 0), 2),
        "cores": int(float(data.get("CORES", 0) or 0)) or 1,
        "memTotal": mem_total,
        "memUsed": max(0, mem_total - mem_avail),
        "swapTotal": 0,
        "swapUsed": 0,
        "load1": 0,
        "load5": 0,
        "load15": 0,
        "uptimeSeconds": float(data.get("UP", 0) or 0),
        "diskTotal": int(float(data.get("DISKTOTAL", 0) or 0)),
        "diskUsed": int(float(data.get("DISKUSED", 0) or 0)),
        "netDown": 0,
        "netUp": 0,
        "timestamp": _iso(datetime.utcnow()),
    }


def _collect(h: ManagedHost) -> dict:
    if (h.os_type or "linux") == "windows":
        return _windows_metrics(h)
    return _linux_metrics(h)


def _touch(db: Session, h: ManagedHost, ok: bool, message: str):
    h.last_status = "online" if ok else "offline"
    h.last_check_at = datetime.utcnow()
    h.last_message = (message or "")[:480]
    db.commit()


@router.get("")
def list_hosts(db: Session = Depends(get_db), _: User = Depends(require_host_admin)):
    rows = db.query(ManagedHost).order_by(ManagedHost.id.asc()).all()
    return success_response([_row(h) for h in rows])


@router.post("")
def create_host(body: HostBody, db: Session = Depends(get_db), _: User = Depends(require_host_admin)):
    if body.authType == "key" and not (body.privateKey or "").strip():
        raise HTTPException(status_code=400, detail="选择私钥登录时必须填写私钥")
    if body.authType == "password" and not (body.password or ""):
        raise HTTPException(status_code=400, detail="选择密码登录时必须填写密码")
    h = ManagedHost(
        name=body.name.strip(),
        host=body.host.strip(),
        port=body.port,
        username=(body.username or "root").strip(),
        os_type=body.osType,
        auth_type=body.authType,
        password_enc=_enc(body.password) if body.password else None,
        key_enc=_enc(body.privateKey) if body.privateKey else None,
        remark=body.remark or "",
        enabled=body.enabled,
        last_status="unknown",
    )
    db.add(h)
    db.commit()
    db.refresh(h)
    return success_response(_row(h))


@router.put("/{host_id}")
def update_host(host_id: int, body: HostBody, db: Session = Depends(get_db), _: User = Depends(require_host_admin)):
    h = db.query(ManagedHost).filter(ManagedHost.id == host_id).first()
    if not h:
        raise HTTPException(status_code=404, detail="主机不存在")
    h.name = body.name.strip()
    h.host = body.host.strip()
    h.port = body.port
    h.username = (body.username or "root").strip()
    h.os_type = body.osType
    h.auth_type = body.authType
    h.remark = body.remark or ""
    h.enabled = body.enabled
    if body.password:
        h.password_enc = _enc(body.password)
    if body.privateKey:
        h.key_enc = _enc(body.privateKey)
    if body.authType == "key" and not h.key_enc:
        raise HTTPException(status_code=400, detail="选择私钥登录时必须填写私钥")
    if body.authType == "password" and not h.password_enc:
        raise HTTPException(status_code=400, detail="选择密码登录时必须填写密码")
    db.commit()
    db.refresh(h)
    return success_response(_row(h))


@router.delete("/{host_id}")
def delete_host(host_id: int, db: Session = Depends(get_db), _: User = Depends(require_host_admin)):
    h = db.query(ManagedHost).filter(ManagedHost.id == host_id).first()
    if not h:
        raise HTTPException(status_code=404, detail="主机不存在")
    db.delete(h)
    db.commit()
    return success_response({"deleted": True})


@router.post("/{host_id}/test")
def test_host(host_id: int, db: Session = Depends(get_db), _: User = Depends(require_host_admin)):
    h = db.query(ManagedHost).filter(ManagedHost.id == host_id).first()
    if not h:
        raise HTTPException(status_code=404, detail="主机不存在")
    started = time.time()
    try:
        if (h.os_type or "linux") == "windows":
            cmd = _windows_ps("'HOST='+$env:COMPUTERNAME; 'OS='+(Get-CimInstance Win32_OperatingSystem).Caption")
        else:
            cmd = "hostname && uname -sr"
        code, out, err = _ssh_exec(h, cmd, timeout=15)
        msg = (out or err or "连接成功").strip()
        _touch(db, h, code == 0, msg)
        if code != 0:
            raise RuntimeError(msg[:300])
        return success_response({"ok": True, "message": msg[:300], "latencyMs": int((time.time() - started) * 1000)})
    except Exception as exc:  # noqa: BLE001
        _touch(db, h, False, str(exc))
        raise HTTPException(status_code=400, detail="连接失败: " + str(exc)[:300])


@router.get("/{host_id}/metrics")
def host_metrics(host_id: int, db: Session = Depends(get_db), _: User = Depends(require_host_admin)):
    h = db.query(ManagedHost).filter(ManagedHost.id == host_id).first()
    if not h:
        raise HTTPException(status_code=404, detail="主机不存在")
    try:
        data = _collect(h)
        _touch(db, h, True, "指标采集正常")
        return success_response(data)
    except Exception as exc:  # noqa: BLE001
        _touch(db, h, False, str(exc))
        raise HTTPException(status_code=400, detail="采集失败: " + str(exc)[:300])


@router.post("/{host_id}/exec")
def host_exec(host_id: int, body: ExecBody, db: Session = Depends(get_db), user: User = Depends(require_host_admin)):
    h = db.query(ManagedHost).filter(ManagedHost.id == host_id).first()
    if not h:
        raise HTTPException(status_code=404, detail="主机不存在")
    started = time.time()
    stdout = stderr = ""
    exit_code = -1
    error = ""
    try:
        exit_code, stdout, stderr = _ssh_exec(h, body.command, timeout=body.timeout)
        _touch(db, h, True, "命令执行完成")
    except Exception as exc:  # noqa: BLE001
        error = str(exc)[:300]
        _touch(db, h, False, error)
    duration = int((time.time() - started) * 1000)
    combined = (stdout + ("\n" + stderr if stderr else "")).strip()
    truncated = len(combined) > _MAX_OUTPUT
    log = HostCommandLog(
        host_id=h.id,
        username=user.username,
        command=body.command,
        output=combined[:_MAX_OUTPUT],
        exit_code=exit_code,
        duration_ms=duration,
    )
    db.add(log)
    db.commit()
    if error:
        raise HTTPException(status_code=400, detail="执行失败: " + error)
    return success_response({
        "stdout": stdout[:_MAX_OUTPUT],
        "stderr": stderr[:_MAX_OUTPUT],
        "output": combined[:_MAX_OUTPUT],
        "exitCode": exit_code,
        "durationMs": duration,
        "truncated": truncated,
    })


@router.get("/{host_id}/logs")
def host_logs(host_id: int, limit: int = Query(default=30, ge=1, le=200), db: Session = Depends(get_db), _: User = Depends(require_host_admin)):
    rows = (
        db.query(HostCommandLog)
        .filter(HostCommandLog.host_id == host_id)
        .order_by(HostCommandLog.id.desc())
        .limit(limit)
        .all()
    )
    return success_response([
        {
            "id": r.id,
            "username": r.username,
            "command": r.command,
            "output": r.output or "",
            "exitCode": r.exit_code,
            "durationMs": r.duration_ms,
            "createdAt": _iso(r.created_at),
        }
        for r in rows
    ])
