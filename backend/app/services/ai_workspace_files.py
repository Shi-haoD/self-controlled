"""Per-user private workspace files for AI Agent tools (Phase C1).

All paths are relative to the current user's private directory. The directory is
served through Self MCP tools inside the octop-harness runtime, so the agent
never receives host paths. Writes require approval via ai_tools.WRITE_TOOL_NAMES;
before snapshots are kept under .versions for rollback.
"""
from __future__ import annotations

import hashlib
import os
import re
import time
import uuid
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Tuple

MAX_READ_BYTES = 512 * 1024
MAX_WRITE_BYTES = 200 * 1024
MAX_LS_ITEMS = 200
MAX_GLOB_ITEMS = 200
MAX_GREP_MATCHES = 100
MAX_READ_LINES = 400
VERSION_DIR = ".versions"
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_USER_BYTES = 100 * 1024 * 1024
MAX_USER_FILES = 200
UPLOAD_EXTENSIONS = frozenset({
    ".txt", ".md", ".csv", ".tsv", ".json", ".jsonl", ".xml", ".yaml", ".yml", ".log",
    ".docx", ".xlsx", ".pptx", ".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".zip",
})
_UNSAFE_UPLOAD_NAME = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|]')


def _root_dir() -> Path:
    configured = (os.environ.get("SC_AI_WORKSPACE_ROOT") or "").strip()
    if configured:
        return Path(configured)
    return Path("/app/data/ai_workspace") if Path("/app").is_dir() else Path.home() / ".self-ai-workspace"


def _user_root(user_id: Any) -> Path:
    root = (_root_dir() / ("u%d" % int(user_id))).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _clean_rel(value: Any, *, allow_dot: bool = True, allow_versions: bool = False) -> str:
    raw = str(value if value is not None else "").strip().replace("\\", "/")
    if not raw or raw == ".":
        return "." if allow_dot else ""
    if "\x00" in raw or ":" in raw:
        raise ValueError("工作区路径包含非法字符")
    pure = PurePosixPath(raw)
    if pure.is_absolute():
        raise ValueError("路径必须是工作区内的相对路径")
    parts = [p for p in pure.parts if p not in ("", ".")]
    if not parts:
        return "." if allow_dot else ""
    if any(p == ".." for p in parts):
        raise ValueError("路径不能包含 ..")
    if not allow_versions and any(p == VERSION_DIR for p in parts):
        raise ValueError(".versions 为系统保留目录")
    return "/".join(parts)


def _resolve(user_id: Any, rel_value: Any, *, allow_dot: bool = False) -> Tuple[Path, Path, str]:
    rel = _clean_rel(rel_value, allow_dot=allow_dot)
    root = _user_root(user_id)
    target = (root / Path(*rel.split("/"))).resolve(strict=False) if rel != "." else root
    if target != root and root not in target.parents:
        raise ValueError("路径越出当前用户的私有工作区")
    return root, target, rel


def _rel(user_id: Any, p: Path) -> str:
    return p.resolve().relative_to(_user_root(user_id)).as_posix()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _skip_path(rel_parts: Tuple[str, ...]) -> bool:
    return any(part == VERSION_DIR for part in rel_parts)


def _iter_files(user_id: Any, start: Path) -> List[Path]:
    root = _user_root(user_id)
    if start != root and root not in start.parents:
        raise ValueError("路径越出当前用户的私有工作区")
    if start.is_file():
        return [start]
    if not start.is_dir():
        return []
    out: List[Path] = []
    for dirpath, dirnames, filenames in os.walk(start):
        dirnames[:] = sorted(d for d in dirnames if d != VERSION_DIR and not d.startswith(".git"))
        for filename in sorted(filenames):
            p = Path(dirpath) / filename
            try:
                if p.resolve().is_relative_to(root):
                    out.append(p)
            except OSError:
                continue
    return out


def _read_bytes(path: Path, *, max_bytes: int = MAX_READ_BYTES) -> bytes:
    if not path.exists():
        raise ValueError("文件不存在：%s" % path.name)
    if not path.is_file():
        raise ValueError("不是普通文件")
    size = path.stat().st_size
    if size > max_bytes:
        raise ValueError("文件过大（%d 字节），当前上限 %d 字节" % (size, max_bytes))
    return path.read_bytes()


def _decode_text(data: bytes) -> str:
    if b"\x00" in data:
        raise ValueError("文件是二进制格式，read_file 只读取 UTF-8 文本")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("文件不是 UTF-8 文本")


def _atomic_write(path: Path, text_value: str) -> bytes:
    data = text_value.encode("utf-8")
    if len(data) > MAX_WRITE_BYTES:
        raise ValueError("写入内容过大（%d 字节），上限 %d 字节" % (len(data), MAX_WRITE_BYTES))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp-" + uuid.uuid4().hex[:8])
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    return data


def _atomic_write_binary(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp-" + uuid.uuid4().hex[:8])
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _updated_text(stamp: float) -> str:
    return datetime.fromtimestamp(stamp).astimezone().isoformat(timespec="seconds")


def _upload_name(raw: Any) -> str:
    value = str(raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    value = _UNSAFE_UPLOAD_NAME.sub("_", value).strip(" .")
    if not value:
        raise ValueError("文件名不能为空")
    stem, ext = os.path.splitext(value)
    ext = ext.lower()
    if ext not in UPLOAD_EXTENSIONS:
        raise ValueError("不支持的文件类型，支持文本、表格、Office/PDF、常见图片与 ZIP")
    stem = stem.strip(" .")[:80].rstrip(" .") or "file"
    return stem + ext


def _workspace_used_bytes(root: Path) -> int:
    total = 0
    for dirpath, _dirnames, filenames in os.walk(root):
        for filename in filenames:
            try:
                total += (Path(dirpath) / filename).stat().st_size
            except OSError:
                continue
    return total


def list_files(db: Any, user: Any, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    args = args or {}
    limit = _paging(args, "limit", MAX_LS_ITEMS, 1, MAX_LS_ITEMS)
    root = _user_root(user.id)
    rows: List[Tuple[float, Dict[str, Any]]] = []
    for p in _iter_files(user.id, root):
        try:
            st = p.stat()
        except OSError:
            continue
        rel = _rel(user.id, p)
        rows.append((st.st_mtime, {"path": rel, "name": p.name, "bytes": int(st.st_size),
                                   "updatedAt": _updated_text(st.st_mtime)}))
    rows.sort(key=lambda row: (-row[0], row[1]["path"]))
    items = [row[1] for row in rows[:limit]]
    return {"items": items, "total": len(rows), "usageBytes": _workspace_used_bytes(root),
            "quotaBytes": MAX_USER_BYTES, "limit": limit, "truncated": len(rows) > len(items)}


def upload_file(db: Any, user: Any, *, filename: Any, data: bytes, directory: Any = "") -> Dict[str, Any]:
    """保存用户通过对话框上传的文件到自己的私有工作区（不走模型审批）。"""
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise ValueError("文件为空")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("文件过大，单个文件上限 %d MiB" % (MAX_UPLOAD_BYTES // (1024 * 1024)))
    name = _upload_name(filename)
    root, folder, folder_rel = _resolve(user.id, directory or "", allow_dot=True)
    if folder.exists() and not folder.is_dir():
        raise ValueError("上传目录不是文件夹")
    folder.mkdir(parents=True, exist_ok=True)
    root, target, rel = _resolve(user.id, name if folder_rel == "." else folder_rel + "/" + name)
    if target.exists() and not target.is_file():
        raise ValueError("同名目标不是普通文件")
    before = target.read_bytes() if target.exists() else None
    delta = len(data) - (len(before) if before is not None else 0)
    if _workspace_used_bytes(root) + delta > MAX_USER_BYTES:
        raise ValueError("私有工作区容量不足（总上限 %d MiB）" % (MAX_USER_BYTES // (1024 * 1024)))
    if before is None and len(_iter_files(user.id, root)) >= MAX_USER_FILES:
        raise ValueError("私有工作区文件数量已达上限 %d 个" % MAX_USER_FILES)
    if before is not None:
        _save_version(root, target)
    _atomic_write_binary(target, bytes(data))
    return {"path": rel, "name": target.name, "bytes": len(data), "sha256": _sha(bytes(data)),
            "updatedAt": _updated_text(target.stat().st_mtime), "replaced": before is not None,
            "message": "已上传到当前用户的私有工作区（仅自己可见）"}


def _save_version(root: Path, path: Path) -> str:
    """Copy current file into .versions; return the workspace-relative snapshot path."""
    vdir = root / VERSION_DIR
    vdir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    name = "%s-%s-%s" % (stamp, uuid.uuid4().hex[:8], path.name)
    dest = vdir / name
    dest.write_bytes(path.read_bytes())
    return dest.relative_to(root).as_posix()


def _info(user_id: Any, p: Path) -> Dict[str, Any]:
    try:
        st = p.stat()
    except OSError:
        return {}
    return {"path": _rel(user_id, p), "name": p.name, "type": "dir" if p.is_dir() else "file", "bytes": int(st.st_size)}


def _paging(args: Dict[str, Any], key: str, default: int, low: int, high: int) -> int:
    try:
        n = int(args.get(key, default))
    except (TypeError, ValueError):
        raise ValueError("%s 必须是整数" % key)
    return max(low, min(high, n))


def ls(db: Any, user: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    _root, target, rel = _resolve(user.id, args.get("path") or "", allow_dot=True)
    if not target.exists():
        raise ValueError("目录不存在：%s" % (rel if rel != "." else "/"))
    if not target.is_dir():
        raise ValueError("不是目录：%s" % rel)
    items: List[Dict[str, Any]] = []
    children = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    for child in children:
        if child.name == VERSION_DIR:
            continue
        items.append(_info(user.id, child))
    return {"path": "/" if rel == "." else rel, "items": items[:MAX_LS_ITEMS], "total": len(items), "truncated": len(items) > MAX_LS_ITEMS}


def read_file(db: Any, user: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    _root, target, rel = _resolve(user.id, args.get("path"))
    data = _read_bytes(target)
    text_value = _decode_text(data)
    lines = text_value.splitlines()
    offset = _paging(args, "offset", 1, 1, max(1, len(lines)))
    limit = _paging(args, "limit", 200, 1, MAX_READ_LINES)
    chunk = lines[offset - 1:offset - 1 + limit]
    numbered = "\n".join("%5d | %s" % (offset + i, line) for i, line in enumerate(chunk))
    return {"path": rel, "bytes": len(data), "sha256": _sha(data), "startLine": offset,
            "endLine": offset + len(chunk) - 1 if chunk else 0, "totalLines": len(lines),
            "content": numbered}


def glob(db: Any, user: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    root = _user_root(user.id)
    pattern = _clean_rel(args.get("pattern") or "*", allow_dot=False)
    if not pattern:
        raise ValueError("pattern 不能为空")
    out: List[Dict[str, Any]] = []
    try:
        matches = root.glob(pattern)
    except (ValueError, IndexError) as exc:
        raise ValueError("无效的 glob 模式：%s" % exc)
    for p in matches:
        try:
            resolved = p.resolve()
        except OSError:
            continue
        if resolved == root or root not in resolved.parents or not resolved.is_file():
            continue
        rp = resolved.relative_to(root)
        if _skip_path(rp.parts):
            continue
        out.append({"path": rp.as_posix(), "bytes": resolved.stat().st_size})
        if len(out) >= MAX_GLOB_ITEMS:
            break
    out.sort(key=lambda x: x["path"])
    return {"pattern": pattern, "items": out, "truncated": len(out) >= MAX_GLOB_ITEMS}


def grep(db: Any, user: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    pattern = str(args.get("pattern") or "")
    if not pattern:
        raise ValueError("pattern 不能为空")
    try:
        rx = re.compile(pattern)
    except re.error as exc:
        raise ValueError("无效的正则表达式：%s" % exc)
    _root, start, rel = _resolve(user.id, args.get("path") or "", allow_dot=True)
    max_matches = _paging(args, "max_matches", 50, 1, MAX_GREP_MATCHES)
    matches: List[Dict[str, Any]] = []
    scanned = 0
    for p in _iter_files(user.id, start):
        try:
            if p.stat().st_size > MAX_READ_BYTES:
                continue
            data = p.read_bytes()
            if b"\x00" in data:
                continue
            text_value = data.decode("utf-8", "ignore")
        except OSError:
            continue
        scanned += 1
        for i, line in enumerate(text_value.splitlines(), 1):
            if rx.search(line):
                matches.append({"path": _rel(user.id, p), "line": i, "text": line[:300]})
                if len(matches) >= max_matches:
                    return {"pattern": pattern, "matches": matches, "truncated": True, "filesScanned": scanned}
    return {"pattern": pattern, "matches": matches, "truncated": False, "filesScanned": scanned}


def current_time(db: Any, user: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    now = datetime.now().astimezone()
    return {"now": now.strftime("%Y-%m-%d %H:%M:%S"), "iso": now.isoformat(timespec="seconds"),
            "timezone": str(now.tzinfo or "local"), "weekday": now.strftime("%A")}


def _write_result(root: Path, rel: str, new_data: bytes, before: Optional[bytes], version: Optional[str], *, action: str) -> Dict[str, Any]:
    return {
        "targetType": "workspace_file",
        "targetId": None,
        "before": {"relPath": rel, "existed": before is not None,
                   "sha256": _sha(before) if before is not None else None, "version": version},
        "after": {"relPath": rel, "sha256": _sha(new_data), "size": len(new_data)},
        "path": rel,
        "bytes": len(new_data),
        "version": version or "",
        "action": action,
        "note": "已写入当前用户的私有工作区（文件仅自己可见）。",
    }


def write_file(db: Any, user: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    root, target, rel = _resolve(user.id, args.get("path"))
    if target.exists() and not target.is_file():
        raise ValueError("目标已存在且不是普通文件：%s" % rel)
    content = args.get("content")
    if not isinstance(content, str):
        raise ValueError("content 必须是字符串")
    before = target.read_bytes() if target.exists() else None
    if before is not None and len(before) > MAX_WRITE_BYTES:
        raise ValueError("原文件超过工作区文件上限，无法安全覆盖")
    version = _save_version(root, target) if before is not None else None
    data = _atomic_write(target, content)
    return _write_result(root, rel, data, before, version, action="write_file")


def edit_file(db: Any, user: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    root, target, rel = _resolve(user.id, args.get("path"))
    data = _read_bytes(target)
    text_value = _decode_text(data)
    old_text = args.get("old_text")
    new_text = args.get("new_text")
    if not isinstance(old_text, str) or not old_text:
        raise ValueError("old_text 不能为空")
    if not isinstance(new_text, str):
        raise ValueError("new_text 必须是字符串")
    occurrences = text_value.count(old_text)
    if occurrences == 0:
        raise ValueError("未找到要替换的文本")
    if occurrences > 1:
        raise ValueError("old_text 在文件中出现 %d 次，请补充更长的上下文使其唯一" % occurrences)
    if old_text == new_text:
        raise ValueError("old_text 与 new_text 相同，无需修改")
    updated = text_value.replace(old_text, new_text, 1)
    version = _save_version(root, target)
    new_data = _atomic_write(target, updated)
    out = _write_result(root, rel, new_data, data, version, action="edit_file")
    out["replaced"] = 1
    return out


def rollback_file(user_id: Any, before: Any, after: Any) -> None:
    """Restore the pre-write snapshot if the file is still exactly what the write produced."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("缺少可回滚的文件快照")
    root, target, rel = _resolve(user_id, after.get("relPath"))
    if not target.exists() or not target.is_file():
        raise ValueError("目标文件已不存在，无法自动回滚")
    current = target.read_bytes()
    if _sha(current) != str(after.get("sha256") or ""):
        raise ValueError("目标文件在写入后已被修改，无法自动回滚，请人工核对")
    existed = bool(before.get("existed"))
    if not existed:
        target.unlink()
        return
    vrel = _clean_rel(before.get("version"), allow_dot=False, allow_versions=True)
    vpath = (root / Path(*vrel.split("/"))).resolve(strict=False)
    vdir = (root / VERSION_DIR).resolve()
    if vdir not in vpath.parents:
        raise ValueError("无效的版本快照路径")
    if not vpath.is_file():
        raise ValueError("历史版本快照缺失，无法回滚")
    old = vpath.read_bytes()
    if _sha(old) != str(before.get("sha256") or ""):
        raise ValueError("历史版本快照校验失败，无法回滚")
    _atomic_write(target, _decode_text(old))
