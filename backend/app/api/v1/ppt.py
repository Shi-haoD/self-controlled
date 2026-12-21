"""PPT 模板库：上传 / 下载 / 结构分析"""

import ast
import json
import os
import re
import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.core.perms import is_superuser, require_perm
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


def _analyze_pptx(path: str, tid: int = 0) -> dict:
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

    images_by_page = {}
    if tid:
        try:
            images_by_page = _extract_slide_media(tid, prs)
        except Exception:  # noqa: BLE001
            images_by_page = {}
    for item in slides:
        item["images"] = images_by_page.get(item["index"], [])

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


def _analyze_any(path: str, kind: str, tid: int = 0) -> dict:
    if kind == "docx":
        return _analyze_docx(path)
    if kind == "pdf":
        return _analyze_pdf(path)
    return _analyze_pptx(path, tid)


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
    if not os.path.splitext(fname)[1]:
        return fail_response(message="文件名缺少扩展名（如 .pptx / .docx / .pdf / .xlsx）", code=4000)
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
        slides_json=json.dumps(structure, ensure_ascii=False)[:60000] if structure else None,
        desc=desc or None,
        is_builtin=False,
        sort_order=100,
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    if kind == "pptx":
        try:
            structure = _analyze_pptx(path, row.id)
            structure["kind"] = kind
            row.slides_json = json.dumps(structure, ensure_ascii=False)[:60000]
            db.commit()
        except Exception:  # noqa: BLE001
            pass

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
        structure = _analyze_pptx(path, row.id)
    except Exception as e:  # noqa: BLE001
        return fail_response(message=f"解析失败：{e}", code=4000)
    row.slides_json = json.dumps(structure, ensure_ascii=False)[:60000]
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


# ---------------- 模板图片抽取 + 转成可编辑 slides（PPTist 格式） ----------------

MEDIA_DIR = os.path.join(UPLOAD_DIR, "ppt-media")


def _hex(color) -> str:
    try:
        return "#%02X%02X%02X" % tuple(color.rgb)
    except Exception:  # noqa: BLE001
        return ""


def _extract_slide_media(tid: int, prs) -> dict:
    """把 pptx 内嵌图片导出到 uploads/ppt-media/<tid>/，返回 {页号: [{url,width,height}]}"""
    import hashlib

    out = os.path.join(MEDIA_DIR, str(tid))
    os.makedirs(out, exist_ok=True)
    result: dict = {}
    for idx, slide in enumerate(prs.slides, start=1):
        items = []
        for shape in slide.shapes:
            try:
                if shape.shape_type != 13:  # 只处理图片
                    continue
                blob = shape.image.blob
                ext = (shape.image.ext or "png").lower().replace("jpeg", "jpg")
                name = hashlib.sha1(blob).hexdigest()[:16] + "." + ext
                fp = os.path.join(out, name)
                if not os.path.exists(fp):
                    with open(fp, "wb") as f:
                        f.write(blob)
                items.append(
                    {
                        "url": f"/uploads/ppt-media/{tid}/{name}",
                        "width": int(shape.width or 0),
                        "height": int(shape.height or 0),
                    }
                )
            except Exception:  # noqa: BLE001
                continue
        result[idx] = items
    return result


def _pptx_to_pptslides(tid: int, path: str) -> dict:
    """把真实 pptx 转成 PPTist 可编辑的 slides（文字 + 图片 + 背景色）。"""
    from pptx import Presentation

    prs = Presentation(path)
    w_emu = prs.slide_width or 12192000
    h_emu = prs.slide_height or 6858000
    canvas_w = 1000
    factor = canvas_w / float(w_emu)
    font_factor = canvas_w / (w_emu / 914400.0 * 72.0)  # pt -> px
    canvas_h = int(round(h_emu * factor))

    out = os.path.join(MEDIA_DIR, str(tid))
    os.makedirs(out, exist_ok=True)
    slides = []
    for idx, slide in enumerate(prs.slides, start=1):
        bg = "FFFFFF"
        try:
            fill = slide.background.fill
            if fill.type == 1 and fill.fore_color and fill.fore_color.rgb is not None:
                bg = "%02X%02X%02X" % tuple(fill.fore_color.rgb)
        except Exception:  # noqa: BLE001
            pass

        elements = []
        n = 0
        for shape in slide.shapes:
            try:
                left = int(round((shape.left or 0) * factor))
                top = int(round((shape.top or 0) * factor))
                width = int(round((shape.width or 0) * factor))
                height = int(round((shape.height or 0) * factor))
                if width <= 2 or height <= 2:
                    continue
                n += 1
                if shape.has_text_frame and (shape.text_frame.text or "").strip():
                    size_pt = None
                    color = ""
                    bold = False
                    for para in shape.text_frame.paragraphs:
                        for run in para.runs:
                            if size_pt is None and run.font.size:
                                size_pt = run.font.size.pt
                            if not color:
                                color = _hex(run.font.color) if run.font.color else ""
                            if run.font.bold:
                                bold = True
                    fs = int(round((size_pt or 18) * font_factor)) or 19
                    paras = [p.text for p in shape.text_frame.paragraphs]
                    import html as _html

                    content = "".join(
                        '<p style="font-size:%dpx;color:%s;%s">%s</p>'
                        % (fs, color or "#333333", "font-weight:700;" if bold else "", _html.escape(t or " "))
                        for t in paras
                    )
                    elements.append(
                        {
                            "id": "s%d-e%d" % (idx, n),
                            "type": "text",
                            "left": left,
                            "top": top,
                            "width": width,
                            "height": height,
                            "rotate": 0,
                            "content": content,
                            "defaultFontName": "微软雅黑",
                            "defaultColor": color or "#333333",
                            "lineHeight": 1.4,
                        }
                    )
                elif shape.shape_type == 13:
                    import hashlib

                    blob = shape.image.blob
                    ext = (shape.image.ext or "png").lower().replace("jpeg", "jpg")
                    name = hashlib.sha1(blob).hexdigest()[:16] + "." + ext
                    fp = os.path.join(out, name)
                    if not os.path.exists(fp):
                        with open(fp, "wb") as f:
                            f.write(blob)
                    elements.append(
                        {
                            "id": "s%d-e%d" % (idx, n),
                            "type": "image",
                            "left": left,
                            "top": top,
                            "width": width,
                            "height": height,
                            "rotate": 0,
                            "src": f"/uploads/ppt-media/{tid}/{name}",
                        }
                    )
            except Exception:  # noqa: BLE001
                continue

        slides.append(
            {
                "id": "tpl-%d-%d" % (tid, idx),
                "elements": elements,
                "background": {"type": "solid", "color": "#" + bg},
                "note": "",
            }
        )

    return {"width": canvas_w, "height": canvas_h, "slides": slides}


@router.get(
    "/{tid}/pptslides",
    summary="把 pptx 模板转成可编辑 slides（文字 + 图片）",
    dependencies=[Depends(require_perm("report.ai.view"))],
)
async def template_pptslides(
    tid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(BizPptTemplate).filter(BizPptTemplate.id == tid).first()
    if not row or not row.file_url:
        return fail_response(message="模板不存在", code=4004)
    path = os.path.join(UPLOAD_DIR, row.file_url.replace("/uploads/", ""))
    if not os.path.exists(path):
        return fail_response(message="模板文件不存在", code=4004)
    if not path.lower().endswith(".pptx"):
        return success_response(data={"width": 1000, "height": 562, "slides": []}, message="仅 pptx 可编辑")
    try:
        data = _pptx_to_pptslides(tid, path)
    except Exception as exc:  # noqa: BLE001
        return fail_response(message=f"解析失败：{exc}"[:180], code=5000)
    return success_response(data=data, message=f"已转换 {len(data['slides'])} 页")

# ---------------- 逐页图片预览（LibreOffice + pdftoppm） ----------------

PREVIEW_DIR = os.path.join(UPLOAD_DIR, "ppt-preview")


def _slides_of(tid, src: str, expect=None) -> list:
    """把 pptx/docx/pdf 转成逐页 PNG，缓存到 uploads/ppt-preview/<tid>/<n>.png。

    tid 可以是模板 id，也可以是 "doc-3" 这类字符串（AI 生成的 pptx 用 doc-<id> 隔离缓存）。
    """
    import shutil
    import subprocess
    import tempfile

    out_dir = os.path.join(PREVIEW_DIR, str(tid))
    os.makedirs(out_dir, exist_ok=True)

    def _num(name: str) -> int:
        stem = os.path.splitext(name)[0]
        m = re.search(r"(\d+)$", stem)
        return int(m.group(1)) if m else 9999

    existing = sorted(
        [
            f
            for f in os.listdir(out_dir)
            if f.lower().endswith(".png") and os.path.getsize(os.path.join(out_dir, f)) > 1000
        ],
        key=_num,
    )
    # 上次转换失败留下的空文件先清掉，否则会被当成"已缓存"
    for f in os.listdir(out_dir):
        full = os.path.join(out_dir, f)
        if f.lower().endswith(".png") and os.path.getsize(full) <= 1000:
            try:
                os.remove(full)
            except OSError:
                pass
    if existing and (expect is None or len(existing) == expect):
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
            def _conv(path: str):
                subprocess.run(
                    [soffice, "--headless", "--norestore", "--convert-to", "pdf", "--outdir", tmp, path],
                    check=True, timeout=300, env=env,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                )

            try:
                _conv(src)
            except subprocess.CalledProcessError:
                # pptxgenjs 之类生成的包 LibreOffice 读不了：用 python-pptx 重存一遍再转
                fixed = os.path.join(tmp, "fixed" + os.path.splitext(src)[1])
                try:
                    from pptx import Presentation as _Prs
                    _Prs(src).save(fixed)
                    _conv(fixed)
                except Exception as exc:  # noqa: BLE001
                    raise RuntimeError(f"转换成 PDF 失败：{str(exc)[:120]}") from exc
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
        expect = 0
        try:
            st = json.loads(row.slides_json or "{}")
            expect = int(st.get("slideCount") or 0) or None
        except Exception:  # noqa: BLE001
            expect = None
        pages = _slides_of(tid, path, expect)
    except Exception as exc:  # noqa: BLE001
        return success_response(data={"pages": [], "error": str(exc)[:300]}, message="无法生成图片预览")
    return success_response(data={"pages": pages, "count": len(pages)})


@router.get(
    "/doc/{doc_id}/slides",
    summary="我的 PPT（AI 生成）逐页图片",
    dependencies=[Depends(require_perm("report.ai.view"))],
)
async def doc_slides(
    doc_id: int,
    refresh: int = Query(0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.models.biz import BizPptDoc

    row = db.query(BizPptDoc).filter(BizPptDoc.id == doc_id).first()
    if not row or not row.file_url:
        return fail_response(message="这份 PPT 没有原始文件（可能是手写的）", code=4004)
    owner = (row.username or "").strip()
    if owner and owner != (current_user.username or "").strip() and not is_superuser(current_user, db):
        return fail_response(message="无权访问该 PPT", code=4003)
    path = os.path.join(UPLOAD_DIR, row.file_url.replace("/uploads/", ""))
    if not os.path.exists(path):
        return fail_response(message="文件不存在", code=4004)
    key = f"doc-{doc_id}"
    if refresh:
        import shutil as _sh

        _sh.rmtree(os.path.join(PREVIEW_DIR, key), ignore_errors=True)
    try:
        pages = _slides_of(key, path, row.slide_count or None)
    except Exception as exc:  # noqa: BLE001
        return success_response(data={"pages": [], "error": str(exc)[:300]}, message="无法生成图片预览")
    return success_response(
        data={
            "pages": pages,
            "count": len(pages),
            "name": row.name or "",
            "fileUrl": row.file_url,
        }
    )


@router.get(
    "/doc/{doc_id}/file",
    summary="下载我的 PPT（AI 生成）的 pptx",
    dependencies=[Depends(require_perm("report.ai.view"))],
)
async def doc_file(
    doc_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from fastapi.responses import FileResponse

    from app.models.biz import BizPptDoc

    row = db.query(BizPptDoc).filter(BizPptDoc.id == doc_id).first()
    if not row or not row.file_url:
        return fail_response(message="文件不存在", code=4004)
    owner = (row.username or "").strip()
    if owner and owner != (current_user.username or "").strip() and not is_superuser(current_user, db):
        return fail_response(message="无权访问该 PPT", code=4003)
    path = os.path.join(UPLOAD_DIR, row.file_url.replace("/uploads/", ""))
    if not os.path.exists(path):
        return fail_response(message="文件不存在", code=4004)
    fn = (row.name or "ppt") + ".pptx"
    return FileResponse(path, filename=fn)


# ---------------- AI 生成产物下载 ----------------

GEN_DIR = os.path.join(UPLOAD_DIR, "ppt-out")


@router.get(
    "/gen/{tid}/file",
    summary="下载 AI 生成的 PPTX",
    dependencies=[Depends(require_perm("report.ai.view"))],
)
def download_generated(
    tid: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """下载 AI 生成的 PPTX。

    - 先看进程内任务缓存（快）；
    - 缓存没有（进程重启 / 被 TTL 驱逐 / 另一个 worker）时回源 biz_ai_task；
    - 归属校验：非管理员只能下自己的任务。生成文件不再走公开静态目录。
    """
    from fastapi.responses import FileResponse

    from app.api.v1.ai_task import AI_TASKS
    from app.core.perms import is_superuser
    from app.models.biz import BizAiTask

    admin = False
    try:
        admin = is_superuser(current_user, db)
    except Exception:  # noqa: BLE001
        admin = False

    user_id = getattr(current_user, "id", None)
    task = AI_TASKS.get(tid) or {}
    owner = task.get("user_id")
    path = (task.get("filePath") or "").strip()
    fname = (task.get("fileName") or "").strip()

    if owner and not admin and owner != user_id:
        return fail_response(message="无权下载该任务的文件", code=4003)

    row = None
    if not (path and os.path.exists(path)):
        row = db.query(BizAiTask).filter(BizAiTask.task_id == tid).first()
        if not row:
            return fail_response(message="任务不存在或已过期", code=4004)
        if row.user_id and not admin and row.user_id != user_id:
            return fail_response(message="无权下载该任务的文件", code=4003)
        path = (row.output_file_path or "").strip()
        fname = (row.output_file_name or "").strip() or os.path.basename(path)
        if not path or not os.path.exists(path):
            return fail_response(message="生成文件不存在或已被清理", code=4004)

    return FileResponse(
        path,
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        filename=fname or os.path.basename(path),
    )
