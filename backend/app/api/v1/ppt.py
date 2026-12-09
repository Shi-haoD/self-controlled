"""PPT 模板库：上传 / 下载 / 结构分析"""

import ast
import json
import os
import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.core.perms import require_perm
from app.models.biz import BizPptTemplate
from app.models.user import User
from app.utils.response import fail_response, success_response

router = APIRouter()

UPLOAD_DIR = os.environ.get("UPLOAD_DIR", "/app/uploads")
PPT_DIR = os.path.join(UPLOAD_DIR, "ppt")
COVER_DIR = os.path.join(UPLOAD_DIR, "ppt-cover")


def _ensure_dirs():
    os.makedirs(PPT_DIR, exist_ok=True)
    os.makedirs(COVER_DIR, exist_ok=True)


def _safe_name(name: str) -> str:
    keep = []
    for ch in name:
        if ch.isalnum() or ch in ("-", "_", "."):
            keep.append(ch)
        elif "\u4e00" <= ch <= "\u9fa5":
            keep.append(ch)
        else:
            keep.append("_")
    return "".join(keep)[:60] or "file"


def _analyze_pptx(path: str) -> dict:
    """解析 pptx 结构：页数、每页标题、版式、图表/图片/表格数量"""
    from pptx import Presentation
    from pptx.util import Emu

    prs = Presentation(path)
    slides = []
    total_pictures = 0
    total_tables = 0
    total_charts = 0

    for idx, slide in enumerate(prs.slides, start=1):
        title = ""
        texts = []
        pics = tables = charts = 0
        for shape in slide.shapes:
            try:
                if shape.has_text_frame:
                    t = (shape.text_frame.text or "").strip()
                    if t:
                        texts.append(t.replace("\n", " ")[:40])
                        if not title:
                            title = t.split("\n")[0][:30]
                if shape.shape_type == 13:  # PICTURE
                    pics += 1
                if getattr(shape, "has_table", False):
                    tables += 1
                if getattr(shape, "has_chart", False):
                    charts += 1
            except Exception:  # noqa: BLE001
                continue
        total_pictures += pics
        total_tables += tables
        total_charts += charts
        slides.append(
            {
                "index": idx,
                "title": title or f"第 {idx} 页",
                "texts": texts[:5],
                "pictures": pics,
                "tables": tables,
                "charts": charts,
                "layout": slide.slide_layout.name if slide.slide_layout else "",
            }
        )

    width = round(Emu(prs.slide_width).inches, 2) if prs.slide_width else 0
    height = round(Emu(prs.slide_height).inches, 2) if prs.slide_height else 0
    ratio = "16:9" if abs((width / height if height else 0) - 16 / 9) < 0.08 else f"{width}:{height}"

    return {
        "slideCount": len(slides),
        "size": {"width": width, "height": height, "ratio": ratio},
        "pictures": total_pictures,
        "tables": total_tables,
        "charts": total_charts,
        "slides": slides,
        "layouts": sorted({s["layout"] for s in slides if s["layout"]}),
    }


def _analyze_docx(path: str) -> dict:
    """解析 docx 大纲：标题层级 / 段落 / 表格数"""
    from docx import Document

    doc = Document(path)
    sections = []
    idx = 0
    for p in doc.paragraphs:
        txt = (p.text or "").strip()
        if not txt:
            continue
        style = (p.style.name if p.style else "") or ""
        level = 0
        if style.lower().startswith("heading"):
            try:
                level = int(style.split()[-1])
            except Exception:  # noqa: BLE001
                level = 1
        if level:
            idx += 1
            sections.append(
                {
                    "index": idx,
                    "title": txt[:60],
                    "texts": [],
                    "pictures": 0,
                    "tables": 0,
                    "charts": 0,
                    "layout": f"标题{level}",
                }
            )
        elif sections:
            sections[-1]["texts"].append(txt.replace("\n", " ")[:80])
            sections[-1]["texts"] = sections[-1]["texts"][:6]
    return {
        "slideCount": len(sections),
        "size": {"width": 0, "height": 0, "ratio": "文档"},
        "pictures": 0,
        "tables": len(doc.tables),
        "charts": 0,
        "slides": sections,
        "layouts": [],
        "kind": "docx",
    }


def _analyze_pdf(path: str) -> dict:
    """PDF 只抽文字（按页），无版面信息"""
    pages = []
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(path)
        for i, page in enumerate(reader.pages[:60], start=1):
            try:
                txt = (page.extract_text() or "").strip()
            except Exception:  # noqa: BLE001
                txt = ""
            lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
            pages.append(
                {
                    "index": i,
                    "title": (lines[0][:60] if lines else f"第 {i} 页"),
                    "texts": lines[1:6],
                    "pictures": 0,
                    "tables": 0,
                    "charts": 0,
                    "layout": "pdf",
                }
            )
    except ImportError:
        return {
            "slideCount": 0,
            "size": {"width": 0, "height": 0, "ratio": "PDF"},
            "pictures": 0,
            "tables": 0,
            "charts": 0,
            "slides": [],
            "layouts": [],
            "kind": "pdf",
            "error": "服务端未安装 pypdf，PDF 仅归档不解析",
        }
    except Exception as e:  # noqa: BLE001
        return {"slideCount": 0, "slides": [], "error": str(e)[:200], "kind": "pdf"}

    return {
        "slideCount": len(pages),
        "size": {"width": 0, "height": 0, "ratio": "PDF"},
        "pictures": 0,
        "tables": 0,
        "charts": 0,
        "slides": pages,
        "layouts": [],
        "kind": "pdf",
    }


def _file_kind(name_or_url: str) -> str:
    low = (name_or_url or "").lower()
    for ext in ("pptx", "docx", "pdf"):
        if low.endswith("." + ext) or ("." + ext + "?") in low:
            return ext
    return "pptx"


def _analyze_any(path: str, kind: str) -> dict:
    if kind == "docx":
        return _analyze_docx(path)
    if kind == "pdf":
        return _analyze_pdf(path)
    return _analyze_pptx(path)


@router.post(
    "/upload",
    summary="上传 PPT 模板",
    dependencies=[Depends(require_perm("report.ai.view"))],
)
async def upload_template(
    file: UploadFile = File(...),
    name: str = Form(""),
    category: str = Form("通用"),
    desc: str = Form(""),
    cover: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _ensure_dirs()
    raw = await file.read()
    if not raw:
        return fail_response(message="文件是空的", code=4000)
    if len(raw) > 30 * 1024 * 1024:
        return fail_response(message="文件超过 30MB", code=4000)

    fname = file.filename or "template.pptx"
    if not fname.lower().endswith((".pptx", ".docx", ".pdf")):
        return fail_response(message="只支持 .pptx / .docx / .pdf", code=4000)
    kind = _file_kind(fname)

    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    stored = f"{stamp}-{uuid.uuid4().hex[:6]}-{_safe_name(fname)}"
    path = os.path.join(PPT_DIR, stored)
    with open(path, "wb") as f:
        f.write(raw)

    cover_url = None
    if cover is not None and cover.filename:
        cdata = await cover.read()
        if cdata:
            cname = f"{stamp}-{uuid.uuid4().hex[:6]}-{_safe_name(cover.filename)}"
            with open(os.path.join(COVER_DIR, cname), "wb") as f:
                f.write(cdata)
            cover_url = f"/uploads/ppt-cover/{cname}"

    structure = {}
    try:
        structure = _analyze_any(path, kind)
        structure["kind"] = kind
    except Exception as e:  # noqa: BLE001
        structure = {"error": str(e)[:200], "kind": kind}

    row = BizPptTemplate(
        name=(name or os.path.splitext(fname)[0])[:100],
        category=category or "通用",
        cover_url=cover_url,
        file_url=f"/uploads/ppt/{stored}",
        slides_json=json.dumps(structure, ensure_ascii=False)[:20000] if structure else None,
        desc=desc or None,
        is_builtin=False,
        sort_order=100,
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    return success_response(
        data={"id": row.id, "name": row.name, "structure": structure},
        message="上传成功",
    )


@router.get(
    "/{tid}/structure",
    summary="模板结构（上传时已解析）",
    dependencies=[Depends(require_perm("report.ai.view"))],
)
async def get_structure(
    tid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(BizPptTemplate).filter(BizPptTemplate.id == tid).first()
    if not row:
        return fail_response(message="模板不存在", code=4004)
    parsed = {}
    if row.slides_json:
        try:
            parsed = json.loads(row.slides_json)
        except Exception:  # 兼容早期用 str(dict) 存的格式
            try:
                parsed = ast.literal_eval(row.slides_json)
            except Exception:
                parsed = {}
    return success_response(
        data={
            "id": row.id,
            "name": row.name,
            "fileUrl": row.file_url,
            "coverUrl": row.cover_url,
            "structure": parsed,
            "desc": row.desc,
        }
    )


@router.post(
    "/{tid}/reanalyze",
    summary="重新解析模板结构",
    dependencies=[Depends(require_perm("report.ai.view"))],
)
async def reanalyze(
    tid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(BizPptTemplate).filter(BizPptTemplate.id == tid).first()
    if not row or not row.file_url:
        return fail_response(message="模板不存在或没有文件", code=4004)
    rel = row.file_url.replace("/uploads/", "")
    path = os.path.join(UPLOAD_DIR, rel)
    if not os.path.exists(path):
        return fail_response(message="模板文件不存在", code=4004)
    try:
        structure = _analyze_pptx(path)
    except Exception as e:  # noqa: BLE001
        return fail_response(message=f"解析失败：{e}", code=4000)
    row.slides_json = json.dumps(structure, ensure_ascii=False)[:20000]
    db.commit()
    return success_response(data={"structure": structure})


@router.get(
    "/{tid}/download",
    summary="下载模板文件",
    dependencies=[Depends(require_perm("report.ai.view"))],
)
async def download(
    tid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(BizPptTemplate).filter(BizPptTemplate.id == tid).first()
    if not row or not row.file_url:
        return fail_response(message="模板不存在", code=4004)
    rel = row.file_url.replace("/uploads/", "")
    path = os.path.join(UPLOAD_DIR, rel)
    if not os.path.exists(path):
        return fail_response(message="文件不存在", code=4004)
    return FileResponse(path, filename=os.path.basename(row.file_url))


# ---------------- 逐页图片预览（LibreOffice + pdftoppm） ----------------

PREVIEW_DIR = os.path.join(UPLOAD_DIR, "ppt-preview")


def _slides_of(tid: int, src: str) -> list:
    """把 pptx/docx/pdf 转成逐页 PNG，缓存到 uploads/ppt-preview/<tid>/<n>.png。"""
    import shutil
    import subprocess
    import tempfile

    out_dir = os.path.join(PREVIEW_DIR, str(tid))
    os.makedirs(out_dir, exist_ok=True)

    def _num(name: str) -> int:
        stem = os.path.splitext(name)[0]
        return int(stem) if stem.isdigit() else 9999

    existing = sorted([f for f in os.listdir(out_dir) if f.lower().endswith(".png")], key=_num)
    if existing:
        return [f"/uploads/ppt-preview/{tid}/{f}" for f in existing]

    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        raise RuntimeError("服务器未安装 LibreOffice，无法生成图片预览")

    tmp = tempfile.mkdtemp(prefix="ppt-prev-")
    env = dict(os.environ)
    env["HOME"] = tmp
    try:
        if src.lower().endswith(".pdf"):
            pdf = src
        else:
            subprocess.run(
                [soffice, "--headless", "--norestore", "--convert-to", "pdf", "--outdir", tmp, src],
                check=True, timeout=300, env=env,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
            pdfs = [os.path.join(tmp, f) for f in os.listdir(tmp) if f.lower().endswith(".pdf")]
            if not pdfs:
                raise RuntimeError("转换成 PDF 失败")
            pdf = pdfs[0]
        subprocess.run(
            ["pdftoppm", "-png", "-r", "110", pdf, os.path.join(tmp, "page")],
            check=True, timeout=300,
        )
        pages = [f for f in os.listdir(tmp) if f.startswith("page") and f.lower().endswith(".png")]
        pages.sort(key=_num)
        for i, f in enumerate(pages, start=1):
            shutil.move(os.path.join(tmp, f), os.path.join(out_dir, f"{i}.png"))
        return [f"/uploads/ppt-preview/{tid}/{i}.png" for i in range(1, len(pages) + 1)]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@router.get(
    "/{tid}/slides",
    summary="模板逐页图片（首次访问会等几秒做转换，之后走缓存）",
    dependencies=[Depends(require_perm("report.ai.view"))],
)
async def template_slides(
    tid: int,
    refresh: int = Query(0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(BizPptTemplate).filter(BizPptTemplate.id == tid).first()
    if not row or not row.file_url:
        return fail_response(message="模板不存在", code=4004)
    path = os.path.join(UPLOAD_DIR, row.file_url.replace("/uploads/", ""))
    if not os.path.exists(path):
        return fail_response(message="模板文件不存在", code=4004)
    if refresh:
        import shutil as _sh

        _sh.rmtree(os.path.join(PREVIEW_DIR, str(tid)), ignore_errors=True)
    try:
        pages = _slides_of(tid, path)
    except Exception as exc:  # noqa: BLE001
        return success_response(data={"pages": [], "error": str(exc)[:300]}, message="无法生成图片预览")
    return success_response(data={"pages": pages, "count": len(pages)})


# ---------------- AI 生成产物下载 ----------------

GEN_DIR = os.path.join(UPLOAD_DIR, "ppt-out")


@router.get(
    "/gen/{tid}/file",
    summary="下载 AI 生成的 PPTX",
    dependencies=[Depends(require_perm("report.ai.view"))],
)
async def download_generated(tid: str):
    from fastapi.responses import FileResponse

    from app.api.v1.ai_task import AI_TASKS

    task = AI_TASKS.get(tid)
    if not task:
        return fail_response(message="任务不存在或已过期", code=4004)
    path = (task.get("filePath") or "").strip()
    if not path or not os.path.exists(path):
        return fail_response(message="生成文件不存在", code=4004)
    fname = task.get("fileName") or os.path.basename(path)
    return FileResponse(
        path,
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        filename=fname,
    )
