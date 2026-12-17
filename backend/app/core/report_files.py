"""AI 报告真实文件产物与图片素材处理。

- local 引擎：把模型写的 Markdown 转成真实 Word/PDF，落到 /app/uploads/report-out。
- octop 引擎：取回专家写入 outbox 的 docx/pdf（已含图表），并把 outbox 图片复制到可访问目录。
"""

from __future__ import annotations

import os
import re
import time
from typing import Any

UPLOAD_DIR = os.environ.get("UPLOAD_DIR", "/app/uploads")
REPORT_OUT_DIR = os.path.join(UPLOAD_DIR, "report-out")
REPORT_MEDIA_DIR = os.path.join(UPLOAD_DIR, "report-media")

IMG_EXT = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")
IMG_MD_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\)")

LABELS = {
    "md": "Markdown（.md）",
    "docx": "Word 文档（.docx）",
    "pdf": "PDF 文档（.pdf）",
    "pptx": "PPT（.pptx）",
}


def safe_file_name(title: str, ext: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\r\n]+', " ", str(title or "AI 报告")).strip() or "AI 报告"
    return f"{name[:80]}.{ext}"


def format_instruction(fmt: str, engine: str = "local") -> str:
    """运行时追加的输出格式约束：优先级高于提示词库/默认提示词，避免被 DB 覆盖。"""
    fmt = (fmt or "md").lower()
    label = LABELS.get(fmt, fmt)
    head = "【输出格式（最高优先级，覆盖上文所有关于输出格式的冲突要求）】"
    if engine == "octop":
        if fmt == "md":
            return f"{head}本次最终交付格式：{label}。把报告全文写入 outbox/report.md。"
        ext = "docx" if fmt == "docx" else ("pdf" if fmt == "pdf" else "pptx")
        return (
            f"{head}本次最终交付格式：{label}。"
            f"最终成果必须是一个真实的 {label} 文件：outbox/report.{ext}，图表以图片嵌入该文件、排版完整，可被直接打开；"
            "同时把同一份正文写入 outbox/report.md（Markdown，可包含图表图片引用）供系统预览。"
            "不要只在对话里说已生成文件，也不要在正文中声称「已生成 Word」而不落盘。"
        )
    if fmt == "md":
        return f"{head}本次最终交付格式：{label}。正文按 Markdown 输出。"
    return (
        f"{head}本次最终交付格式：{label}。"
        f"系统会把你的 Markdown 正文转换为真实的 {label} 文件；"
        "请直接用 Markdown 撰写完整正文（不要只给摘要或大纲），不要声称文件已经生成，不要编造图片链接或使用本地图片路径；"
        "需要图表时请用 Markdown 表格给出数据，保证转换后的文件内容完整。"
    )


def save_report_file(tid: str, data: bytes, fmt: str = "docx") -> dict[str, str]:
    fmt = (fmt or "docx").lower()
    os.makedirs(REPORT_OUT_DIR, exist_ok=True)
    name = f"{tid}.{fmt}"
    path = os.path.join(REPORT_OUT_DIR, name)
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)
    return {
        "filePath": path,
        "fileUrl": f"/uploads/report-out/{name}",
        "downloadUrl": f"/api/v1/report/file/{tid}",
        "ext": fmt,
    }


def collect_outbox_media(tid: str, outbox: str, markdown: str) -> tuple[str, dict[str, bytes]]:
    """复制 outbox 内图片到 /uploads/report-media/{tid}/...，并把 Markdown 相对图片引用改写成可访问 URL。"""
    images: dict[str, bytes] = {}
    if outbox and os.path.isdir(outbox):
        base = os.path.abspath(outbox)
        for root, _dirs, files in os.walk(base):
            rel_dir = os.path.relpath(root, base).replace("\\", "/")
            depth = 0 if rel_dir == "." else rel_dir.count("/") + 1
            if depth > 2:
                continue
            for fn in files:
                if not fn.lower().endswith(IMG_EXT):
                    continue
                src = os.path.join(root, fn)
                try:
                    with open(src, "rb") as fh:
                        data = fh.read()
                except OSError:
                    continue
                rel = fn if rel_dir == "." else f"{rel_dir}/{fn}"
                dest = os.path.join(REPORT_MEDIA_DIR, tid, rel.replace("/", os.sep))
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "wb") as fh:
                    fh.write(data)
                images[f"/uploads/report-media/{tid}/{rel}"] = data
                for extra in (rel, f"./{rel}"):
                    images.setdefault(extra, data)

    def repl(m: re.Match[str]) -> str:
        alt, url = m.group(1), m.group(2).strip()
        if url.startswith(("http://", "https://", "data:", "/")):
            return m.group(0)
        key = url.lstrip("./")
        for candidate in (key, key.split("?")[0].split("#")[0]):
            if candidate in images:
                new_url = candidate if candidate.startswith("/") else f"/uploads/report-media/{tid}/{candidate}"
                return f"![{alt}]({new_url})"
            base_name = candidate.rsplit("/", 1)[-1]
            for k, v in images.items():
                if k.startswith("/") and k.rsplit("/", 1)[-1] == base_name:
                    images[k] = v
                    return f"![{alt}]({k})"
        return m.group(0)

    return IMG_MD_RE.sub(repl, markdown or ""), images


def render_fallback_file(
    fmt: str,
    title: str,
    markdown: str,
    template: str = "simple",
    images: dict[str, bytes] | None = None,
) -> bytes:
    from app.core.exporter import render_docx, render_pdf

    fmt = (fmt or "docx").lower()
    if fmt == "docx":
        return render_docx(title, markdown, template, images=images)
    if fmt == "pdf":
        return render_pdf(title, markdown, template, images=images)
    raise ValueError(f"unsupported report format: {fmt}")


def _artifact_candidates(outbox: str, fmt: str, started_at: float) -> list[str]:
    ext = "." + fmt.lower()
    found: list[tuple[int, float, str]] = []
    if not outbox or not os.path.isdir(outbox):
        return []
    base = os.path.abspath(outbox)
    for root, _dirs, files in os.walk(base):
        rel_dir = os.path.relpath(root, base).replace("\\", "/")
        depth = 0 if rel_dir == "." else rel_dir.count("/") + 1
        if depth > 2:
            continue
        for fn in files:
            low = fn.lower()
            if not low.endswith(ext) or low.startswith("template"):
                continue
            src = os.path.join(root, fn)
            try:
                st = os.stat(src)
            except OSError:
                continue
            if st.st_size < 1500:
                continue
            if started_at and st.st_mtime < started_at - 5:
                continue
            rank = 0 if low == "report" + ext else 1
            found.append((rank, -st.st_mtime, src))
    found.sort()
    return [x[2] for x in found]


def wait_outbox_artifact(outbox: str, fmt: str, started_at: float = 0.0, timeout: float = 180.0) -> str | None:
    """等专家把 docx/pdf 写完：优先 report.<ext>，文件体积连续两次不变才返回。"""
    deadline = time.time() + max(0.0, timeout)
    last: dict[str, int] = {}
    while True:
        candidates = _artifact_candidates(outbox, fmt, started_at)
        if candidates:
            src = candidates[0]
            try:
                size = os.path.getsize(src)
            except OSError:
                size = -1
            if size > 0 and last.get(src) == size:
                return src
            last[src] = size
        if time.time() >= deadline:
            return candidates[0] if candidates else None
        time.sleep(2)
