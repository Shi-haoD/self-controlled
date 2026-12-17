"""服务器监控：基于 /host/proc 采样宿主机指标并提供查询接口。"""

import asyncio
import logging
import math
import os
import re
import shutil
import socket
import time
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.deps import get_current_user, get_db
from app.models.system import SystemMonitorSample, SystemMonitorSetting
from app.models.user import Role, User
from app.utils.response import success_response

logger = logging.getLogger(__name__)
router = APIRouter()

_PROC = Path(os.environ.get("MONITOR_PROC_DIR", "/host/proc"))
if not _PROC.exists():
    _PROC = Path("/proc")

_DEFAULT_INTERVAL = 30
_DEFAULT_RETENTION = 7
_MIN_INTERVAL, _MAX_INTERVAL = 10, 300
_MIN_RETENTION, _MAX_RETENTION = 1, 90
_MAX_HISTORY_POINTS = 600
_BLOCK_DEVICE = re.compile(r"^(?:sd[a-z]+|vd[a-z]+|hd[a-z]+|xvd[a-z]+|nvme\d+n\d+|mmcblk\d+)$")

try:
    _CLK_TCK = os.sysconf("SC_CLK_TCK")
except Exception:  # noqa: BLE001
    _CLK_TCK = 100


def require_monitor_admin(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    role_code = ""
    if current_user.role_id:
        role = db.query(Role).filter(Role.id == current_user.role_id).first()
        role_code = ((role.role_code if role else "") or "").strip().lower()
    if (current_user.username or "").strip().lower() == "admin" or role_code == "admin":
        return current_user
    raise HTTPException(status_code=403, detail="仅管理员可使用服务器监控")


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except Exception:  # noqa: BLE001
        return ""


def _load_setting(db: Session, key: str, default: int) -> int:
    row = db.query(SystemMonitorSetting).filter(SystemMonitorSetting.key == key).first()
    try:
        return int(row.value) if row else default
    except Exception:  # noqa: BLE001
        return default


def _load_settings(db: Session):
    interval = _load_setting(db, "interval", _DEFAULT_INTERVAL)
    retention = _load_setting(db, "retention_days", _DEFAULT_RETENTION)
    interval = min(max(interval, _MIN_INTERVAL), _MAX_INTERVAL)
    retention = min(max(retention, _MIN_RETENTION), _MAX_RETENTION)
    return interval, retention


def _save_setting(db: Session, key: str, value: int) -> None:
    row = db.query(SystemMonitorSetting).filter(SystemMonitorSetting.key == key).first()
    if row:
        row.value = str(value)
    else:
        db.add(SystemMonitorSetting(key=key, value=str(value)))


def _cpu_times():
    text = _read_text(_PROC / "stat")
    for line in text.splitlines():
        if line.startswith("cpu ") or line.startswith("cpu\t"):
            parts = [int(x) for x in line.split()[1:9]]
            while len(parts) < 8:
                parts.append(0)
            total = sum(parts)
            idle = parts[3] + parts[4]
            return total, idle
    return 0, 0


def _cpu_cores() -> int:
    cores = 0
    for line in _read_text(_PROC / "stat").splitlines():
        if re.match(r"^cpu\d+\s", line):
            cores += 1
    return cores or (os.cpu_count() or 1)


def _meminfo():
    info = {}
    for line in _read_text(_PROC / "meminfo").splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        nums = v.strip().split()
        if nums and nums[0].isdigit():
            info[k.strip()] = int(nums[0]) * 1024
    return info


def _net_bytes():
    rx_total = tx_total = 0
    # /host/proc/net 指向 self/net，会落到容器自身的网络命名空间；
    # 宿主机网络计数需要用 PID 1（pid: host 时即宿主机 init）的 net/dev。
    text = _read_text(_PROC / "1" / "net" / "dev")
    if not text:
        text = _read_text(_PROC / "net" / "dev")
    for line in text.splitlines()[2:]:
        if ":" not in line:
            continue
        name, data = line.split(":", 1)
        if name.strip() == "lo":
            continue
        vals = data.split()
        if len(vals) >= 9:
            try:
                rx_total += int(vals[0])
                tx_total += int(vals[8])
            except ValueError:
                continue
    return rx_total, tx_total


def _disk_bytes():
    read_total = write_total = 0
    for line in _read_text(_PROC / "diskstats").splitlines():
        parts = line.split()
        if len(parts) < 10:
            continue
        name = parts[2]
        if not _BLOCK_DEVICE.match(name):
            continue
        try:
            read_total += int(parts[5]) * 512
            write_total += int(parts[9]) * 512
        except ValueError:
            continue
    return read_total, write_total


def _disk_usage():
    for p in ("/host/proc/1/root", "/"):
        try:
            usage = shutil.disk_usage(p)
            if usage.total > 0:
                return float(usage.used), float(usage.total)
        except Exception:  # noqa: BLE001
            continue
    return 0.0, 0.0


def _uptime() -> float:
    nums = _read_text(Path("/proc/uptime")).split()
    try:
        return float(nums[0]) if nums else 0.0
    except Exception:  # noqa: BLE001
        return 0.0


def _top_processes(total_delta_ticks: float, state: dict, mem_total: int):
    prev: dict = state.get("procs") or {}
    proc_dir = _PROC
    cache = {}
    try:
        names = [e for e in os.listdir(proc_dir) if e.isdigit()]
    except Exception:  # noqa: BLE001
        names = []
    uptime = _uptime()
    current = {}
    rows = []
    for pid_str in names:
        pid_dir = proc_dir / pid_str
        stat = _read_text(pid_dir / "stat")
        if not stat:
            continue
        rparen = stat.rfind(")")
        lparen = stat.find("(")
        if lparen < 0 or rparen < 0:
            continue
        name = stat[lparen + 1 : rparen]
        rest = stat[rparen + 2 :].split()
        if len(rest) < 20:
            continue
        try:
            utime = int(rest[11])
            stime = int(rest[12])
            starttime = int(rest[19])
        except (ValueError, IndexError):
            continue
        ticks = utime + stime
        if total_delta_ticks > 0 and pid_str in prev:
            cpu = max(0.0, (ticks - prev[pid_str]) / total_delta_ticks * 100.0)
        else:
            elapsed = uptime - starttime / _CLK_TCK
            cpu = (ticks / _CLK_TCK / elapsed * 100.0) if elapsed > 0.5 else 0.0
        current[pid_str] = ticks
        status = _read_text(pid_dir / "status")
        rss = 0
        for line in status.splitlines():
            if line.startswith("VmRSS:"):
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    rss = int(parts[1]) * 1024
                break
        cache[pid_str] = cpu, rss
    for pid_str, (cpu, rss) in cache.items():
        if rss <= 0 and cpu <= 0.0:
            continue
        rows.append(
            {
                "pid": int(pid_str),
                "name": "",
                "cpu": round(min(cpu, 100.0 * _cpu_cores()), 2),
                "rss": rss,
                "memPct": round((rss / mem_total * 100.0) if mem_total else 0.0, 2),
            }
        )
    state["procs"] = current
    rows.sort(key=lambda x: (x["cpu"], x["rss"]), reverse=True)
    return rows[:8]


def _proc_name(pid: int) -> str:
    stat = _read_text(_PROC / str(pid) / "stat")
    lparen = stat.find("(")
    rparen = stat.rfind(")")
    if lparen >= 0 and rparen > lparen:
        return stat[lparen + 1 : rparen]
    return ""


def _collect_sample(state: dict) -> dict:
    now = time.monotonic()
    prev_ts = state.get("ts")
    prev_cpu = state.get("cpu")
    prev_net = state.get("net")
    prev_disk = state.get("disk")
    cpu_total, cpu_idle = _cpu_times()
    cores = _cpu_cores()
    if prev_cpu and cpu_total > prev_cpu[0]:
        d_total = cpu_total - prev_cpu[0]
        d_idle = cpu_idle - prev_cpu[1]
        cpu_pct = max(0.0, min(100.0, (1.0 - d_idle / d_total) * 100.0)) if d_total else 0.0
        total_delta = float(d_total)
    else:
        cpu_pct = max(0.0, min(100.0, (1.0 - cpu_idle / cpu_total) * 100.0)) if cpu_total else 0.0
        total_delta = 0.0
    dt = (now - prev_ts) if prev_ts else 0.0
    mem = _meminfo()
    mem_total_b = int(mem.get("MemTotal", 0))
    mem_avail = int(mem.get("MemAvailable", mem.get("MemFree", 0)))
    swap_total_b = int(mem.get("SwapTotal", 0))
    swap_free_b = int(mem.get("SwapFree", 0))
    rx, tx = _net_bytes()
    rd, wr = _disk_bytes()
    if prev_net and dt > 0:
        net_down = max(0.0, (rx - prev_net[0]) / dt)
        net_up = max(0.0, (tx - prev_net[1]) / dt)
    else:
        net_down = net_up = 0.0
    if prev_disk and dt > 0:
        disk_read = max(0.0, (rd - prev_disk[0]) / dt)
        disk_write = max(0.0, (wr - prev_disk[1]) / dt)
    else:
        disk_read = disk_write = 0.0
    disk_used, disk_total_b = _disk_usage()
    load = _read_text(_PROC / "loadavg").split()
    loads = [float(x) for x in load[:3]] + [0.0, 0.0, 0.0]
    top = _top_processes(total_delta, state, mem_total_b)
    for row in top:
        row["name"] = _proc_name(row["pid"])
    state.update(
        {
            "ts": now,
            "cpu": (cpu_total, cpu_idle),
            "net": (rx, tx),
            "disk": (rd, wr),
        }
    )
    return {
        "cpu": round(cpu_pct, 2),
        "mem_used": float(max(0, mem_total_b - mem_avail)),
        "mem_total": float(mem_total_b),
        "swap_used": float(max(0, swap_total_b - swap_free_b)),
        "swap_total": float(swap_total_b),
        "load1": loads[0],
        "load5": loads[1],
        "load15": loads[2],
        "net_up": round(net_up, 2),
        "net_down": round(net_down, 2),
        "disk_read": round(disk_read, 2),
        "disk_write": round(disk_write, 2),
        "disk_used": disk_used,
        "disk_total": disk_total_b,
        "top_json": top,
        "_cores": cores,
    }


def _sample_to_dict(row: SystemMonitorSample, cores: int = 0) -> dict:
    return {
        "id": row.id,
        "ts": (row.ts.isoformat() + "Z") if row.ts else None,
        "cpu": row.cpu or 0,
        "memUsed": row.mem_used or 0,
        "memTotal": row.mem_total or 0,
        "swapUsed": row.swap_used or 0,
        "swapTotal": row.swap_total or 0,
        "load1": row.load1 or 0,
        "load5": row.load5 or 0,
        "load15": row.load15 or 0,
        "netUp": row.net_up or 0,
        "netDown": row.net_down or 0,
        "diskRead": row.disk_read or 0,
        "diskWrite": row.disk_write or 0,
        "diskUsed": row.disk_used or 0,
        "diskTotal": row.disk_total or 0,
        "cores": cores,
        "top": row.top_json or [],
    }


def _host_info() -> dict:
    hostname = _read_text(_PROC / "sys" / "kernel" / "hostname") or socket.gethostname()
    uname = os.uname()
    cpu_model = ""
    for line in _read_text(Path("/proc/cpuinfo")).splitlines():
        if line.lower().startswith("model name"):
            cpu_model = line.split(":", 1)[-1].strip()
            break
    return {
        "hostname": hostname,
        "kernel": uname.release,
        "arch": uname.machine,
        "cpuModel": cpu_model,
        "cores": _cpu_cores(),
        "uptimeSeconds": _uptime(),
        "procDir": str(_PROC),
    }


async def sampler_loop():
    """后台采样：默认每 30 秒一次，并清理超出保留期的数据。"""
    state: dict = {}
    # 等首启时的建表完成
    await asyncio.sleep(2)
    while True:
        interval = _DEFAULT_INTERVAL
        try:
            def _tick():
                db = SessionLocal()
                try:
                    interval_local, retention = _load_settings(db)
                    data = _collect_sample(state)
                    data.pop("_cores", None)
                    db.add(SystemMonitorSample(ts=datetime.utcnow(), **data))
                    cutoff = datetime.utcnow() - timedelta(days=retention)
                    db.query(SystemMonitorSample).filter(SystemMonitorSample.ts < cutoff).delete(
                        synchronize_session=False
                    )
                    db.commit()
                    return interval_local
                finally:
                    db.close()

            interval = await asyncio.to_thread(_tick)
        except Exception:  # noqa: BLE001
            logger.exception("服务器监控采样失败")
        try:
            await asyncio.sleep(interval)
        except asyncio.CancelledError:
            break


@router.get("/overview")
def monitor_overview(
    db: Session = Depends(get_db),
    _: User = Depends(require_monitor_admin),
):
    row = db.query(SystemMonitorSample).order_by(SystemMonitorSample.ts.desc()).first()
    cores = _cpu_cores()
    interval, retention = _load_settings(db)
    return success_response(
        data={
            "sample": _sample_to_dict(row, cores) if row else None,
            "host": _host_info(),
            "settings": {"interval": interval, "retentionDays": retention},
        }
    )


@router.get("/history")
def monitor_history(
    minutes: int = Query(60, ge=1, le=1440),
    db: Session = Depends(get_db),
    _: User = Depends(require_monitor_admin),
):
    since = datetime.utcnow() - timedelta(minutes=minutes)
    rows = (
        db.query(SystemMonitorSample)
        .filter(SystemMonitorSample.ts >= since)
        .order_by(SystemMonitorSample.ts.asc())
        .all()
    )
    if len(rows) > _MAX_HISTORY_POINTS:
        step = int(math.ceil(len(rows) / _MAX_HISTORY_POINTS))
        rows = rows[::step]
    cores = _cpu_cores()
    return success_response(
        data={
            "minutes": minutes,
            "items": [_sample_to_dict(r, cores) for r in rows],
        }
    )


@router.get("/settings")
def monitor_get_settings(
    db: Session = Depends(get_db),
    _: User = Depends(require_monitor_admin),
):
    interval, retention = _load_settings(db)
    return success_response(data={"interval": interval, "retentionDays": retention})


@router.put("/settings")
def monitor_put_settings(
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    _: User = Depends(require_monitor_admin),
):
    interval = payload.get("interval")
    retention = payload.get("retentionDays", payload.get("retention_days"))
    if interval is not None:
        try:
            interval = int(interval)
        except (TypeError, ValueError):
            raise ValueError("采样间隔必须是整数")
        if interval < _MIN_INTERVAL or interval > _MAX_INTERVAL:
            raise ValueError("采样间隔需在 %d–%d 秒之间" % (_MIN_INTERVAL, _MAX_INTERVAL))
        _save_setting(db, "interval", interval)
    if retention is not None:
        try:
            retention = int(retention)
        except (TypeError, ValueError):
            raise ValueError("保留天数必须是整数")
        if retention < _MIN_RETENTION or retention > _MAX_RETENTION:
            raise ValueError("保留天数需在 %d–%d 天之间" % (_MIN_RETENTION, _MAX_RETENTION))
        _save_setting(db, "retention_days", retention)
    db.commit()
    new_interval, new_retention = _load_settings(db)
    return success_response(
        data={"interval": new_interval, "retentionDays": new_retention},
        message="设置已保存",
    )


@router.post("/clean")
def monitor_clean(
    db: Session = Depends(get_db),
    _: User = Depends(require_monitor_admin),
):
    _, retention = _load_settings(db)
    cutoff = datetime.utcnow() - timedelta(days=retention)
    deleted = (
        db.query(SystemMonitorSample)
        .filter(SystemMonitorSample.ts < cutoff)
        .delete(synchronize_session=False)
    )
    db.commit()
    return success_response(data={"deleted": int(deleted or 0)}, message="清理完成")
