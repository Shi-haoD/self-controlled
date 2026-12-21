"""AI 文档产物：Markdown → Office/PDF 的受限生成、配额与归档字段。

生成只在当前 agent run 的 ContextVar 上下文中进行；二进制仅写入 ai_artifact，
不落公共静态目录。所有模型文本只是排版内容，xlsx 不写公式/宏/外部链接。
"""

from __future__ import annotations

import hashlib
import io
import re
from contextvars import ContextVar
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.exporter import parse_markdown, render_docx, render_pdf, render_pptx
from app.models.ai import AiArtifact, AiDocumentUsage

MAX_CONTENT_CHARS = 30000
MAX_TITLE_CHARS = 120
MAX_DOCS_PER_RUN = 3
MAX_DOCS_PER_USER_24H = 40
MAX_USER_BYTES_24H = 20 * 1024 * 1024
MAX_ARTIFACT_BYTES = 5 * 1024 * 1024
ARTIFACT_FORMATS = ("docx", "xlsx", "pptx", "pdf", "md")

MIME_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "pdf": "application/pdf",
    "md": "text/markdown; charset=utf-8",
    "txt": "text/plain; charset=utf-8",
    "csv": "text/csv; charset=utf-8",
    "json": "application/json; charset=utf-8",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "zip": "application/zip",
}

# 由 run_agent_events 在 claim_run 成功后绑定；asyncio.to_thread 会复制当前 context。
_RUN_CONTEXT: ContextVar[Optional[Dict[str, Any]]] = ContextVar("ai_document_run_context", default=None)


def bind_run_context(run_id: int, conversation_id: int, user_id: int):
    """绑定当前协程的 run 上下文，返回 ContextVar token。"""
    return _RUN_CONTEXT.set({
        "run_id": int(run_id),
        "conversation_id": int(conversation_id),
        "user_id": int(user_id),
    })


def reset_run_context(token: Any) -> None:
    try:
        _RUN_CONTEXT.reset(token)
    except (ValueError, LookupError):
        pass


def current_run_context() -> Optional[Dict[str, Any]]:
    return _RUN_CONTEXT.get()


def artifact_download_url(artifact_id: int) -> str:
    return "/api/v1/ai/artifacts/%d/download" % int(artifact_id)


def artifact_dict(artifact: AiArtifact) -> Dict[str, Any]:
    """列表/接口返回的元数据（绝不含 content 二进制）。"""
    return {
        "id": artifact.id,
        "artifactId": artifact.id,
        "userId": artifact.user_id,
        "title": artifact.title,
        "filename": artifact.filename,
        "format": artifact.format,
        "mimeType": artifact.mime_type,
        "sizeBytes": artifact.size_bytes,
        "sha256": artifact.sha256,
        "runId": artifact.run_id,
        "conversationId": artifact.conversation_id,
        "createTime": artifact.create_time.isoformat() if artifact.create_time else "",
        "downloadUrl": artifact_download_url(artifact.id),
    }


_UNSAFE_FILENAME = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')


def sanitize_title(title: Any) -> str:
    """"""
    if not isinstance(title, str):
        raise ValueError("文档标题必须为文本")
    value = re.sub(r"\s+", " ", title).strip()
    if not value:
        raise ValueError("文档标题不能为空")
    if len(value) > MAX_TITLE_CHARS:
        raise ValueError("文档标题不能超过 %d 个字符" % MAX_TITLE_CHARS)
    return value


def sanitize_filename(title: str, fmt: str) -> str:
    """保留中文，去除路径分隔符/控制字符/Windows 非法字符，不产生目录跳转。"""
    stem = _UNSAFE_FILENAME.sub("_", title or "")
    stem = re.sub(r"\s+", " ", stem).strip(" .")
    if not stem:
        stem = "文档"
    stem = stem[:80].rstrip(" .") or "文档"
    return "%s.%s" % (stem, fmt)


def _xlsx_text(value: Any) -> str:
    text = str(value if value is not None else "")
    # Excel 单元格的非法控制字符与超长文本保护；不解释任何公式。
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    text = ILLEGAL_CHARACTERS_RE.sub("", text)
    return text[:32767]


def _write_cell(ws: Any, row: int, column: int, value: Any):
    cell = ws.cell(row=row, column=column)
    text = _xlsx_text(value)
    cell.value = text
    if isinstance(text, str):
        # 强制为字符串类型，即使内容以 = 开头也绝不生成公式。
        cell.data_type = "s"
    return cell


def render_xlsx(title: str, markdown: str) -> bytes:
    """轻量 Markdown 标题/章节/表格 → 工作簿。无宏、无公式、无外部链接。"""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    blocks = parse_markdown(markdown)
    sections: List[Dict[str, Any]] = []
    current: Dict[str, Any] = {"heading": "正文", "lines": []}
    tables: List[List[List[str]]] = []
    i = 0
    while i < len(blocks):
        kind, text = blocks[i]
        if kind == "table":
            rows: List[List[str]] = []
            while i < len(blocks) and blocks[i][0] == "table":
                rows.append([c.strip() for c in blocks[i][1].split("|")])
                i += 1
            tables.append(rows)
            current["lines"].append("[表格 %d 见「表格%d」工作表]" % (len(tables), len(tables)))
            continue
        if kind in ("h1", "h2", "h3"):
            if current["heading"] != "正文" or current["lines"]:
                sections.append(current)
            current = {"heading": text, "lines": []}
        elif kind == "li":
            current["lines"].append("• " + text)
        elif kind == "img":
            # 不抓取外链，图片仅保留文字说明。
            alt = (text.split("\n", 1)[0] or "").strip()
            if alt:
                current["lines"].append("[图片] " + alt)
        elif kind == "code":
            current["lines"].append(text)
        else:
            current["lines"].append(text)
        i += 1
    if current["heading"] != "正文" or current["lines"]:
        sections.append(current)
    if not sections:
        sections.append({"heading": "正文", "lines": [markdown]})

    wb = Workbook()
    ws = wb.active
    ws.title = "文档"
    ws.sheet_view.showGridLines = False
    title_font = Font(bold=True, size=18, color="1F2937")
    header_font = Font(bold=True, color="1F2937")
    header_fill = PatternFill("solid", fgColor="E8F0FE")
    wrap = Alignment(vertical="top", wrap_text=True)

    _write_cell(ws, 1, 1, title)
    ws.cell(row=1, column=1).font = title_font
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=2)
    ws.row_dimensions[1].height = 30
    h1 = _write_cell(ws, 3, 1, "章节")
    h2 = _write_cell(ws, 3, 2, "内容")
    for cell in (h1, h2):
        cell.font = header_font
        cell.fill = header_fill
    row_no = 4
    for section in sections:
        c1 = _write_cell(ws, row_no, 1, section["heading"])
        c1.font = Font(bold=True)
        c1.alignment = wrap
        c2 = _write_cell(ws, row_no, 2, "\n".join(section["lines"]))
        c2.alignment = wrap
        row_no += 1
    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 100
    ws.freeze_panes = "A4"

    for table_no, rows in enumerate(tables, start=1):
        tsh = wb.create_sheet("表格%d" % table_no)
        tsh.sheet_view.showGridLines = False
        max_cols = max((len(r) for r in rows), default=1) or 1
        for r_idx, row in enumerate(rows, start=1):
            for c_idx in range(1, max_cols + 1):
                val = row[c_idx - 1] if c_idx - 1 < len(row) else ""
                cell = _write_cell(tsh, r_idx, c_idx, val)
                cell.alignment = wrap
                if r_idx == 1:
                    cell.font = header_font
                    cell.fill = header_fill
        for c_idx in range(1, max_cols + 1):
            longest = max(
                (len(str(row[c_idx - 1])) for row in rows if c_idx - 1 < len(row)),
                default=8,
            )
            tsh.column_dimensions[get_column_letter(c_idx)].width = min(50, max(10, longest + 2))
        tsh.freeze_panes = "A2"

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def render_document(fmt: str, title: str, content: str) -> bytes:
    """把已校验的 Markdown 渲染为指定格式字节；不支持格式给清晰中文错误。"""
    if fmt == "md":
        return content.encode("utf-8")
    if fmt == "xlsx":
        return render_xlsx(title, content)
    if fmt == "docx":
        return render_docx(title, content)
    if fmt == "pptx":
        return render_pptx(title, content)
    if fmt == "pdf":
        return render_pdf(title, content)
    raise ValueError("不支持的文档格式：%s（仅支持 docx/xlsx/pptx/pdf/md）" % (fmt or ""))


def enforce_document_quota(db: Session, *, user_id: int, run_id: Optional[int], adding_bytes: int) -> None:
    """校验与 generate_document 共用的 AiDocumentUsage 账本（按 run / 24h / 字节）。"""
    now = datetime.now()
    cutoff = now - timedelta(hours=24)
    if run_id is not None:
        run_count = (
            db.query(AiDocumentUsage.id)
            .filter(AiDocumentUsage.run_id == run_id, AiDocumentUsage.user_id == int(user_id))
            .count()
        )
        if run_count >= MAX_DOCS_PER_RUN:
            raise ValueError("本轮最多生成 %d 个文档，已达到上限" % MAX_DOCS_PER_RUN)
    day_count = (
        db.query(AiDocumentUsage.id)
        .filter(AiDocumentUsage.user_id == int(user_id), AiDocumentUsage.create_time >= cutoff)
        .count()
    )
    if day_count >= MAX_DOCS_PER_USER_24H:
        raise ValueError("近 24 小时最多生成 %d 个文档，已达到上限" % MAX_DOCS_PER_USER_24H)
    used_bytes = int(
        db.query(func.coalesce(func.sum(AiDocumentUsage.size_bytes), 0))
        .filter(AiDocumentUsage.user_id == int(user_id), AiDocumentUsage.create_time >= cutoff)
        .scalar()
        or 0
    )
    if used_bytes >= MAX_USER_BYTES_24H:
        raise ValueError("近 24 小时文档产出总大小不能超过 20 MiB")
    if used_bytes + int(adding_bytes) > MAX_USER_BYTES_24H:
        raise ValueError("近 24 小时文档产出总大小不能超过 20 MiB")


def generate_document(db: Session, user: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    """generate_document 工具实现。返回元数据，不返回二进制。"""
    ctx = current_run_context()
    if not ctx or not ctx.get("run_id"):
        raise PermissionError("generate_document 仅可在 AI 对话运行中调用")
    if int(ctx.get("user_id") or 0) != int(getattr(user, "id", 0) or 0):
        raise PermissionError("文档运行上下文与当前用户不一致")
    run_id = int(ctx["run_id"])
    conversation_id = int(ctx.get("conversation_id") or 0)

    fmt_raw = args.get("format")
    fmt = str(fmt_raw or "").strip().lower()
    if fmt not in ARTIFACT_FORMATS:
        raise ValueError("不支持的文档格式：%s（仅支持 docx/xlsx/pptx/pdf/md）" % (fmt or ""))
    title = sanitize_title(args.get("title"))
    content = args.get("content")
    if not isinstance(content, str):
        raise ValueError("文档内容必须为 Markdown 文本")
    if not content.strip():
        raise ValueError("文档内容不能为空")
    if len(content) > MAX_CONTENT_CHARS:
        raise ValueError("文档内容不能超过 %d 个字符" % MAX_CONTENT_CHARS)

    now = datetime.now()
    cutoff = now - timedelta(hours=24)
    run_count = (
        db.query(AiDocumentUsage.id)
        .filter(AiDocumentUsage.run_id == run_id, AiDocumentUsage.user_id == int(user.id))
        .count()
    )
    if run_count >= MAX_DOCS_PER_RUN:
        raise ValueError("本轮最多生成 %d 个文档，已达到上限" % MAX_DOCS_PER_RUN)
    day_count = (
        db.query(AiDocumentUsage.id)
        .filter(AiDocumentUsage.user_id == int(user.id), AiDocumentUsage.create_time >= cutoff)
        .count()
    )
    if day_count >= MAX_DOCS_PER_USER_24H:
        raise ValueError("近 24 小时最多生成 %d 个文档，已达到上限" % MAX_DOCS_PER_USER_24H)
    used_bytes = (
        db.query(func.coalesce(func.sum(AiDocumentUsage.size_bytes), 0))
        .filter(AiDocumentUsage.user_id == int(user.id), AiDocumentUsage.create_time >= cutoff)
        .scalar()
    )
    used_bytes = int(used_bytes or 0)
    if used_bytes >= MAX_USER_BYTES_24H:
        raise ValueError("近 24 小时文档产出总大小不能超过 20 MiB")

    try:
        data = render_document(fmt, title, content)
    except ValueError:
        raise
    except Exception as exc:  # 文档渲染器库错误 → 中文可回传错误，不创建半成品
        raise ValueError("文档生成失败，请检查内容格式后重试") from exc
    if not data:
        raise ValueError("文档生成失败：内容为空")
    size = len(data)
    if size > MAX_ARTIFACT_BYTES:
        raise ValueError("文档过大（%d 字节），单产物不能超过 5 MiB" % size)
    if used_bytes + size > MAX_USER_BYTES_24H:
        raise ValueError("近 24 小时文档产出总大小不能超过 20 MiB")

    filename = sanitize_filename(title, fmt)
    digest = hashlib.sha256(data).hexdigest()
    artifact = AiArtifact(
        user_id=int(user.id),
        conversation_id=conversation_id or None,
        run_id=run_id,
        title=title,
        filename=filename,
        format=fmt,
        mime_type=MIME_TYPES[fmt],
        size_bytes=size,
        sha256=digest,
        content=data,
        create_time=now,
    )
    db.add(artifact)
    try:
        db.flush()
        artifact_id = int(artifact.id)
        # 额度账本与产物同一事务写入，但删会话/产物时只删 AiArtifact，不删本表。
        db.add(AiDocumentUsage(
            user_id=int(user.id),
            conversation_id=conversation_id or None,
            run_id=run_id,
            artifact_id=artifact_id,
            size_bytes=size,
            create_time=now,
        ))
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {
        "artifactId": artifact_id,
        "filename": filename,
        "format": fmt,
        "mimeType": MIME_TYPES[fmt],
        "sizeBytes": size,
        "sha256": digest,
        "downloadUrl": artifact_download_url(artifact_id),
        "note": "文档已保存。下载需要登录并携带 Authorization；仅本人或管理员可读取。",
    }


def send_file_to_user(db: Session, user: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    """把当前用户私有工作区中已有文件登记为 AiArtifact（不复制到公开目录）。

    与 generate_document 共用 run/24h 配额账本；不渲染、不改写原文件内容。
    """
    from app.services import ai_workspace_files

    ctx = current_run_context()
    if not ctx or not ctx.get("run_id"):
        raise PermissionError("send_file_to_user 仅可在 AI 对话运行中调用")
    if int(ctx.get("user_id") or 0) != int(getattr(user, "id", 0) or 0):
        raise PermissionError("文件运行上下文与当前用户不一致")
    _root, target, rel = ai_workspace_files._resolve(int(user.id), args.get("path"))
    data = ai_workspace_files._read_bytes(target, max_bytes=MAX_ARTIFACT_BYTES)
    if not data:
        raise ValueError("不能发送空文件")
    size = len(data)
    raw_name = _UNSAFE_FILENAME.sub("_", target.name).strip(" .")[:160] or "文件"
    suffix = target.suffix.lower().lstrip(".")
    fmt = suffix if suffix and re.fullmatch(r"[a-z0-9]{1,16}", suffix) else "file"
    mime = MIME_TYPES.get(fmt) or "application/octet-stream"
    run_id = int(ctx["run_id"])
    conversation_id = int(ctx.get("conversation_id") or 0)
    now = datetime.now()
    cutoff = now - timedelta(hours=24)

    run_count = db.query(AiDocumentUsage.id).filter(
        AiDocumentUsage.run_id == run_id, AiDocumentUsage.user_id == int(user.id)
    ).count()
    if run_count >= MAX_DOCS_PER_RUN:
        raise ValueError("本轮最多产生 %d 个文件产物，已达到上限" % MAX_DOCS_PER_RUN)
    day_count = db.query(AiDocumentUsage.id).filter(
        AiDocumentUsage.user_id == int(user.id), AiDocumentUsage.create_time >= cutoff
    ).count()
    if day_count >= MAX_DOCS_PER_USER_24H:
        raise ValueError("近 24 小时最多产生 %d 个文件产物，已达到上限" % MAX_DOCS_PER_USER_24H)
    used_bytes = db.query(func.coalesce(func.sum(AiDocumentUsage.size_bytes), 0)).filter(
        AiDocumentUsage.user_id == int(user.id), AiDocumentUsage.create_time >= cutoff
    ).scalar()
    if int(used_bytes or 0) + size > MAX_USER_BYTES_24H:
        raise ValueError("近 24 小时文件产出总大小不能超过 20 MiB")

    digest = hashlib.sha256(data).hexdigest()
    artifact = AiArtifact(
        user_id=int(user.id),
        conversation_id=conversation_id or None,
        run_id=run_id,
        title=raw_name[:MAX_TITLE_CHARS],
        filename=raw_name,
        format=fmt,
        mime_type=mime,
        size_bytes=size,
        sha256=digest,
        content=data,
        create_time=now,
    )
    db.add(artifact)
    try:
        db.flush()
        artifact_id = int(artifact.id)
        db.add(AiDocumentUsage(
            user_id=int(user.id),
            conversation_id=conversation_id or None,
            run_id=run_id,
            artifact_id=artifact_id,
            size_bytes=size,
            create_time=now,
        ))
        db.commit()
    except Exception:
        db.rollback()
        raise
    out = artifact_dict(artifact)
    out["note"] = "私有工作区文件已提供给用户下载（路径：%s）。仅本人或管理员可读取。" % rel
    return out
