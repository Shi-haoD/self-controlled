"""Isolated Python execution for one approved Self Agent tool call.

The parent service is trusted; the job runs under bubblewrap with a fresh
user/mount/PID/UTS/cgroup/network namespace. It only sees read-only system
files and its own /workspace copy. All temporary files are removed on exit.
"""
from __future__ import annotations

import base64
import hashlib
import mimetypes
import os
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Tuple

BWRAP = "/usr/bin/bwrap"
MAX_CODE_CHARS = 18000
DEFAULT_TIMEOUT_SECONDS = 20
MAX_TIMEOUT_SECONDS = 30
MAX_INPUT_BYTES = 24 * 1024 * 1024
MAX_INPUT_FILES = 300
MAX_OUTPUT_FILES = 12
MAX_OUTPUT_FILE_BYTES = 5 * 1024 * 1024
MAX_OUTPUT_TOTAL_BYTES = 16 * 1024 * 1024
MAX_STREAM_BYTES = 16384
MAX_FSIZE_BYTES = 64 * 1024 * 1024
# The container's cgroup memory limit is the hard bound; this is an earlier
# allocator guard inside the child so numpy/pandas raise MemoryError instead
# of pushing the whole service into OOM.
RLIMIT_AS_BYTES = int(os.environ.get("SC_AI_SANDBOX_RLIMIT_AS_MB", "900")) * 1024 * 1024
MAX_PROCESSES = 48

_SCRIPT_NAME = "__self_run__.py"
_OUTPUT_PREFIX = "__self_"


class SandboxInputError(ValueError):
    """The request or copied private workspace exceeds a safe input cap."""


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 256), b""):
            h.update(chunk)
    return h.hexdigest()


def _clean_rel(value: Any) -> str:
    raw = str(value or "").replace("\\", "/")
    if not raw or raw.startswith("/") or "\x00" in raw or ":" in raw:
        raise SandboxInputError("invalid relative path")
    pure = PurePosixPath(raw)
    if any(p == ".." for p in pure.parts):
        raise SandboxInputError("path traversal denied")
    return pure.as_posix()


def _copy_workspace(src: Path, job_dir: Path) -> Tuple[Dict[str, str], List[str], int, Optional[str]]:
    """Copy only regular files of this user's private workspace (no .versions)."""
    before: Dict[str, str] = {}
    names: List[str] = []
    total = 0
    omitted: Optional[str] = None
    if not src.exists():
        return before, names, total, omitted
    if not src.is_dir():
        raise SandboxInputError("workspace root is invalid")
    for dirpath, dirnames, filenames in os.walk(src, followlinks=False):
        keep_dirs = []
        for d in dirnames:
            p = Path(dirpath) / d
            if d in (".versions", ".git") or p.is_symlink():
                continue
            keep_dirs.append(d)
        dirnames[:] = sorted(keep_dirs)
        for filename in sorted(filenames):
            if filename.startswith(_OUTPUT_PREFIX):
                continue
            p = Path(dirpath) / filename
            if p.is_symlink() or not p.is_file():
                continue
            rel = p.relative_to(src).as_posix()
            _clean_rel(rel)
            try:
                size = p.stat().st_size
            except OSError:
                continue
            if len(names) >= MAX_INPUT_FILES:
                raise SandboxInputError("私有工作区文件数超过沙箱输入上限（最多 %d 个）" % MAX_INPUT_FILES)
            if total + size > MAX_INPUT_BYTES:
                raise SandboxInputError(
                    "私有工作区文件超过沙箱输入上限（最多 %d MiB）；请只保留本次分析需要的文件"
                    % (MAX_INPUT_BYTES // (1024 * 1024))
                )
            dst = job_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, dst)
            before[rel] = _sha256_file(dst)
            names.append(rel)
            total += size
    return before, names, total, omitted


def _clean_env() -> Dict[str, str]:
    return {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "HOME": "/tmp",
        "TMPDIR": "/tmp",
        "MPLBACKEND": "Agg",
        "MPLCONFIGDIR": "/tmp/.mpl",
        "XDG_CACHE_HOME": "/tmp/.cache",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONHASHSEED": "0",
        "OPENBLAS_NUM_THREADS": "1",
        "OMP_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "NUMEXPR_NUM_THREADS": "1",
        "VECLIB_MAXIMUM_THREADS": "1",
    }


def _build_bwrap_command(job_dir: Path) -> List[str]:
    """Build a no-network, private-filesystem bubblewrap command for one job."""
    cmd = [
        BWRAP,
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--ro-bind", "/", "/",
        "--tmpfs", "/data",
        "--tmpfs", "/app",
        "--tmpfs", "/opt",
        "--tmpfs", "/srv",
        "--tmpfs", "/tmp",
        "--proc", "/proc",
        "--dev", "/dev",
        "--bind", str(job_dir), "/workspace",
        "--chdir", "/workspace",
        "--clearenv",
    ]
    env = _clean_env()
    for k in sorted(env):
        cmd += ["--setenv", k, env[k]]
    cmd += ["--", sys.executable, "-I", "-B", "/workspace/" + _SCRIPT_NAME]
    return cmd


def _apply_limits(timeout_seconds: int) -> None:
    cpu = max(2, int(timeout_seconds) + 1)
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    resource.setrlimit(resource.RLIMIT_AS, (RLIMIT_AS_BYTES, RLIMIT_AS_BYTES))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_FSIZE_BYTES, MAX_FSIZE_BYTES))
    resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))
    try:
        resource.setrlimit(resource.RLIMIT_NPROC, (MAX_PROCESSES, MAX_PROCESSES))
    except (OSError, ValueError):
        pass


def _read_limited(fh: Any) -> Tuple[str, bool]:
    fh.seek(0)
    raw = fh.read(MAX_STREAM_BYTES + 1)
    return raw[:MAX_STREAM_BYTES].decode("utf-8", "replace"), len(raw) > MAX_STREAM_BYTES


def _collect_outputs(job_dir: Path, before: Dict[str, str]) -> Tuple[List[Dict[str, Any]], List[str], int]:
    """Return new/changed regular files; skip the runner script and artifacts
    with a symlink or a location outside the job directory."""
    outputs: List[Dict[str, Any]] = []
    skipped: List[str] = []
    total = 0
    root = job_dir.resolve()
    for dirpath, dirnames, filenames in os.walk(job_dir, followlinks=False):
        dirnames[:] = sorted(
            d for d in dirnames
            if d != "__pycache__" and not (Path(dirpath) / d).is_symlink()
        )
        for filename in sorted(filenames):
            if filename.startswith(_OUTPUT_PREFIX):
                continue
            p = Path(dirpath) / filename
            if p.is_symlink() or not p.is_file():
                continue
            rel = p.relative_to(job_dir).as_posix()
            try:
                resolved = p.resolve(strict=True)
            except OSError:
                continue
            if resolved != root and root not in resolved.parents:
                continue
            try:
                digest = _sha256_file(p)
                size = p.stat().st_size
            except OSError:
                continue
            if before.get(rel) == digest:
                continue
            if size > MAX_OUTPUT_FILE_BYTES:
                skipped.append(rel + "（超过单文件 5 MiB）")
                continue
            if len(outputs) >= MAX_OUTPUT_FILES:
                skipped.append(rel + "（超过最多 %d 个输出文件）" % MAX_OUTPUT_FILES)
                continue
            if total + size > MAX_OUTPUT_TOTAL_BYTES:
                skipped.append(rel + "（超过输出总大小 %d MiB）" % (MAX_OUTPUT_TOTAL_BYTES // (1024 * 1024)))
                continue
            try:
                raw = p.read_bytes()
            except OSError:
                continue
            mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
            outputs.append({
                "path": rel,
                "name": filename,
                "sizeBytes": size,
                "sha256": digest,
                "mimeType": mime,
                "dataBase64": base64.b64encode(raw).decode("ascii"),
            })
            total += size
    return outputs, skipped, total


def run_job(
    *,
    workspace_source: Path,
    user_id: int,
    run_id: int,
    code: str,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    run_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Execute one code block in a fresh sandbox and return its bounded result."""
    if not isinstance(code, str) or not code.strip():
        raise SandboxInputError("code 必须是非空字符串")
    if len(code) > MAX_CODE_CHARS:
        raise SandboxInputError("code 不能超过 %d 个字符" % MAX_CODE_CHARS)
    try:
        timeout = int(timeout_seconds)
    except (TypeError, ValueError):
        raise SandboxInputError("timeoutSeconds 必须是整数")
    if timeout < 1 or timeout > MAX_TIMEOUT_SECONDS:
        raise SandboxInputError("timeoutSeconds 必须在 1-%d 之间" % MAX_TIMEOUT_SECONDS)

    root_base = run_root or Path(os.environ.get("SC_AI_SANDBOX_RUN_ROOT", "/tmp/sc-sandbox-runs"))
    root_base.mkdir(parents=True, exist_ok=True)
    job_dir = Path(tempfile.mkdtemp(prefix="job-", dir=str(root_base)))
    started = time.monotonic()
    try:
        before, inputs, input_bytes, _ = _copy_workspace(workspace_source, job_dir)
        (job_dir / _SCRIPT_NAME).write_text(code, encoding="utf-8", newline="\n")
        cmd = _build_bwrap_command(job_dir)
        timed_out = False
        with tempfile.TemporaryFile(dir="/tmp") as out_fh, tempfile.TemporaryFile(dir="/tmp") as err_fh:
            env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8"}
            proc = subprocess.Popen(
                cmd,
                cwd="/tmp",
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=out_fh,
                stderr=err_fh,
                start_new_session=True,
                preexec_fn=lambda: _apply_limits(timeout),
            )
            try:
                rc = proc.wait(timeout=timeout + 3)
            except subprocess.TimeoutExpired:
                timed_out = True
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    try:
                        proc.kill()
                    except Exception:
                        pass
                try:
                    rc = proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    rc = -9
            if rc in (-signal.SIGXCPU,):
                timed_out = True
            stdout, stdout_truncated = _read_limited(out_fh)
            stderr, stderr_truncated = _read_limited(err_fh)
        outputs, skipped, output_bytes = _collect_outputs(job_dir, before)
        duration_ms = int((time.monotonic() - started) * 1000)
        message = "；".join(skipped[:8])
        if len(skipped) > 8:
            message += " 等 %d 项" % len(skipped)
        return {
            "ok": rc == 0 and not timed_out,
            "exitCode": int(rc),
            "timedOut": bool(timed_out),
            "durationMs": duration_ms,
            "stdout": stdout,
            "stderr": stderr,
            "stdoutTruncated": stdout_truncated,
            "stderrTruncated": stderr_truncated,
            "inputs": inputs[:200],
            "inputFiles": len(inputs),
            "inputBytes": input_bytes,
            "outputs": outputs,
            "outputTotalBytes": output_bytes,
            "skippedOutputs": skipped[:20],
            "note": message,
        }
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)
