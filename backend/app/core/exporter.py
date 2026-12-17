"""报告导出：Markdown → Word / PDF / PPT

不依赖 LibreOffice / Chromium，纯 Python 生成：
- Word:  python-docx
- PPT:   python-pptx
- PDF:   reportlab（中文用内置 STSong-Light CID 字体，不需要额外字体文件）
"""

from __future__ import annotations

import io
import re
from datetime import datetime

# ---------------------------------------------------------------- 模板

TEMPLATES = {
    "simple": {
        "name": "简约",
        "accent": "2563EB",
        "accent_rgb": (0x25, 0x63, 0xEB),
        "heading_color": "1F2937",
        "docx_heading_rgb": (0x1F, 0x29, 0x37),
        "cover": False,
        "font": "微软雅黑",
    },
    "formal": {
        "name": "正式",
        "accent": "111827",
        "accent_rgb": (0x11, 0x18, 0x27),
        "heading_color": "111827",
        "docx_heading_rgb": (0x11, 0x18, 0x27),
        "cover": True,
        "font": "宋体",
    },
    "color": {
        "name": "彩色",
        "accent": "7C3AED",
        "accent_rgb": (0x7C, 0x3A, 0xED),
        "heading_color": "5B21B6",
        "docx_heading_rgb": (0x5B, 0x21, 0xB6),
        "cover": True,
        "font": "微软雅黑",
    },
}


def _tpl(name: str) -> dict:
    return TEMPLATES.get(name or "simple", TEMPLATES["simple"])


# ---------------------------------------------------------------- markdown 解析


def parse_markdown(md: str) -> list[tuple[str, str]]:
    """返回 [(kind, text)]，kind ∈ h1|h2|h3|li|p|code|table|img"""
    blocks: list[tuple[str, str]] = []
    lines = (md or "").replace("\r", "").split("\n")
    in_code = False
    code_buf: list[str] = []

    for raw in lines:
        line = raw.rstrip()
        if line.strip().startswith("```"):
            if in_code:
                blocks.append(("code", "\n".join(code_buf)))
                code_buf = []
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_buf.append(line)
            continue

        stripped = line.strip()
        if not stripped:
            continue
        img_m = re.match(r"^!\[([^\]]*)\]\(([^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\)\s*$", stripped)
        if img_m:
            blocks.append(("img", (img_m.group(1) or "").strip() + "\n" + img_m.group(2).strip()))
        elif re.match(r"^#{1,3}\s+", stripped):
            level = len(stripped) - len(stripped.lstrip("#"))
            blocks.append((f"h{level}", stripped.lstrip("#").strip()))
        elif re.match(r"^[-*+]\s+", stripped):
            blocks.append(("li", re.sub(r"^[-*+]\s+", "", stripped)))
        elif re.match(r"^\d+[.)]\s+", stripped):
            blocks.append(("li", re.sub(r"^\d+[.)]\s+", "", stripped)))
        elif stripped.startswith("|") and stripped.endswith("|"):
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if all(set(c) <= set("-: ") for c in cells):
                continue
            blocks.append(("table", "|".join(cells)))
        else:
            blocks.append(("p", stripped))

    if code_buf:
        blocks.append(("code", "\n".join(code_buf)))
    return blocks


def _plain(text: str) -> str:
    """去掉 markdown 行内标记"""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"\[(.+?)\]\((.*?)\)", r"\1", text)
    return text.strip()


def _resolve_image(url: str, images: dict | None) -> bytes | None:
    """按完整 URL / 相对路径 / 文件名匹配图片字节。"""
    if not images:
        return None
    url = (url or "").strip()
    if not url:
        return None
    if url in images:
        return images[url]
    clean = url.split("?")[0].split("#")[0]
    if clean in images:
        return images[clean]
    base = clean.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    for key, val in images.items():
        kname = str(key).split("?")[0].split("#")[0].rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
        if kname == base:
            return val
    return None


def _img_parts(text: str) -> tuple[str, str]:
    alt, _, url = (text or "").partition("\n")
    return alt.strip(), url.strip()


# ---------------------------------------------------------------- Word


def render_docx(title: str, markdown: str, template: str = "simple", images: dict | None = None) -> bytes:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    tpl = _tpl(template)
    doc = Document()

    style = doc.styles["Normal"]
    style.font.name = tpl["font"]
    style.font.size = Pt(10.5)
    style.element.rPr.rFonts.set(qn("w:eastAsia"), tpl["font"])

    if tpl["cover"]:
        for _ in range(6):
            doc.add_paragraph()
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(title)
        run.bold = True
        run.font.size = Pt(26)
        run.font.color.rgb = RGBColor(*tpl["docx_heading_rgb"])
        sub = doc.add_paragraph()
        sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
        srun = sub.add_run(datetime.now().strftime("%Y 年 %m 月 %d 日"))
        srun.font.size = Pt(12)
        srun.font.color.rgb = RGBColor(0x6B, 0x72, 0x80)
        doc.add_page_break()
    else:
        h = doc.add_paragraph()
        run = h.add_run(title)
        run.bold = True
        run.font.size = Pt(18)
        run.font.color.rgb = RGBColor(*tpl["docx_heading_rgb"])

    for kind, text in parse_markdown(markdown):
        if kind == "h1":
            p = doc.add_paragraph()
            run = p.add_run(_plain(text))
            run.bold = True
            run.font.size = Pt(16)
            run.font.color.rgb = RGBColor(*tpl["docx_heading_rgb"])
        elif kind in ("h2", "h3"):
            p = doc.add_paragraph()
            run = p.add_run(_plain(text))
            run.bold = True
            run.font.size = Pt(13 if kind == "h2" else 11.5)
            run.font.color.rgb = RGBColor(*tpl["docx_heading_rgb"])
        elif kind == "img":
            alt, url = _img_parts(text)
            data = _resolve_image(url, images)
            if data:
                try:
                    p = doc.add_paragraph()
                    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    p.add_run().add_picture(io.BytesIO(data), width=Cm(15))
                    if alt:
                        cap = doc.add_paragraph()
                        cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                        cr = cap.add_run(alt)
                        cr.italic = True
                        cr.font.size = Pt(9)
                        cr.font.color.rgb = RGBColor(0x6B, 0x72, 0x80)
                    continue
                except Exception:  # noqa: BLE001
                    pass
            doc.add_paragraph("[图片] " + (alt or url))
        elif kind == "li":
            doc.add_paragraph(_plain(text), style="List Bullet")
        elif kind == "table":
            cells = text.split("|")
            table = doc.add_table(rows=1, cols=len(cells))
            table.style = "Light Grid Accent 1"
            for i, cell in enumerate(cells):
                table.rows[0].cells[i].text = _plain(cell)
        elif kind == "code":
            p = doc.add_paragraph()
            run = p.add_run(text)
            run.font.name = "Consolas"
            run.font.size = Pt(9)
        else:
            doc.add_paragraph(_plain(text))

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- PPT


def render_pptx(title: str, markdown: str, template: str = "simple") -> bytes:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.util import Emu, Pt

    tpl = _tpl(template)
    prs = Presentation()
    prs.slide_width = Emu(12192000)  # 16:9
    prs.slide_height = Emu(6858000)

    blank = prs.slide_layouts[6]
    accent = RGBColor(*tpl["accent_rgb"])

    # 封面
    slide = prs.slides.add_slide(blank)
    tb = slide.shapes.add_textbox(Emu(700000), Emu(2300000), Emu(10800000), Emu(1400000))
    tf = tb.text_frame
    para = tf.paragraphs[0]
    run = para.add_run()
    run.text = title
    run.font.size = Pt(40)
    run.font.bold = True
    run.font.color.rgb = accent

    tb2 = slide.shapes.add_textbox(Emu(700000), Emu(3800000), Emu(10800000), Emu(600000))
    p2 = tb2.text_frame.paragraphs[0]
    r2 = p2.add_run()
    r2.text = datetime.now().strftime("%Y-%m-%d")
    r2.font.size = Pt(16)
    r2.font.color.rgb = RGBColor(0x6B, 0x72, 0x80)

    # 正文：每个 h2 一页
    slides: list[tuple[str, list[str]]] = []
    cur_title = ""
    cur_items: list[str] = []
    for kind, text in parse_markdown(markdown):
        plain = _plain(text)
        if kind in ("h1", "h2"):
            if cur_title or cur_items:
                slides.append((cur_title or title, cur_items))
            cur_title = plain
            cur_items = []
        elif kind == "li":
            cur_items.append(f"• {plain}")
        elif kind == "p":
            if len(plain) < 120:
                cur_items.append(plain)
            else:
                cur_items.append(plain[:110] + "…")
        elif kind == "table":
            cur_items.append(" | ".join(text.split("|")))
        elif kind == "img":
            alt, _url = _img_parts(text)
            if alt:
                cur_items.append("[图片] " + alt)
    if cur_title or cur_items:
        slides.append((cur_title or title, cur_items))

    for page_title, items in slides:
        s = prs.slides.add_slide(blank)
        hb = s.shapes.add_textbox(Emu(600000), Emu(400000), Emu(11000000), Emu(900000))
        hp = hb.text_frame.paragraphs[0]
        hr = hp.add_run()
        hr.text = page_title
        hr.font.size = Pt(28)
        hr.font.bold = True
        hr.font.color.rgb = accent

        body = s.shapes.add_textbox(Emu(600000), Emu(1500000), Emu(11000000), Emu(4600000))
        tf = body.text_frame
        tf.word_wrap = True
        for i, item in enumerate(items[:9]):
            para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            run = para.add_run()
            run.text = item
            run.font.size = Pt(18)
            para.space_after = Pt(10)

    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- PDF


def render_pdf(title: str, markdown: str, template: str = "simple", images: dict | None = None) -> bytes:
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.platypus import Image as RLImage
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

    tpl = _tpl(template)
    font_name = "STSong-Light"
    try:
        pdfmetrics.registerFont(UnicodeCIDFont(font_name))
    except Exception:  # noqa: BLE001
        font_name = "Helvetica"

    accent_hex = "#" + tpl["accent"]
    heading_hex = "#" + tpl["heading_color"]

    styles = {
        "title": ParagraphStyle(
            "title", fontName=font_name, fontSize=22, leading=30, alignment=TA_CENTER, textColor=accent_hex
        ),
        "h1": ParagraphStyle("h1", fontName=font_name, fontSize=16, leading=24, spaceBefore=14, spaceAfter=8, textColor=heading_hex),
        "h2": ParagraphStyle("h2", fontName=font_name, fontSize=13.5, leading=20, spaceBefore=10, spaceAfter=6, textColor=heading_hex),
        "h3": ParagraphStyle("h3", fontName=font_name, fontSize=11.5, leading=18, spaceBefore=8, spaceAfter=4, textColor=heading_hex),
        "p": ParagraphStyle("p", fontName=font_name, fontSize=10.5, leading=18, spaceAfter=5),
        "li": ParagraphStyle("li", fontName=font_name, fontSize=10.5, leading=18, leftIndent=14, bulletIndent=4, spaceAfter=3),
        "sub": ParagraphStyle("sub", fontName=font_name, fontSize=10, leading=16, alignment=TA_CENTER, textColor="#6B7280"),
    }

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=20 * mm, bottomMargin=18 * mm,
        title=title,
    )
    story = [Paragraph(_escape(title), styles["title"]), Spacer(1, 6)]
    story.append(Paragraph(datetime.now().strftime("%Y-%m-%d"), styles["sub"]))
    story.append(Spacer(1, 14))
    if tpl["cover"]:
        story.append(PageBreak())

    for kind, text in parse_markdown(markdown):
        plain = _escape(_plain(text))
        if kind in ("h1", "h2", "h3"):
            story.append(Paragraph(plain, styles[kind]))
        elif kind == "li":
            story.append(Paragraph(plain, styles["li"], bulletText="•"))
        elif kind == "table":
            story.append(Paragraph(_escape(" | ".join(text.split("|"))), styles["p"]))
        elif kind == "code":
            story.append(Paragraph(_escape(text).replace("\n", "<br/>"), styles["p"]))
        elif kind == "img":
            alt, url = _img_parts(text)
            data = _resolve_image(url, images)
            added = False
            if data:
                try:
                    from PIL import Image as PILImage

                    with PILImage.open(io.BytesIO(data)) as im:
                        iw, ih = im.size
                    max_w = 160 * mm
                    w = min(max_w, float(iw))
                    h = float(ih) * (w / float(iw)) if iw else w
                    story.append(RLImage(io.BytesIO(data), width=w, height=h))
                    added = True
                except Exception:  # noqa: BLE001
                    added = False
            if alt:
                story.append(Paragraph(_escape(alt), styles["sub"]))
            if not added:
                story.append(Paragraph(_escape("[图片] " + (alt or url)), styles["p"]))
        else:
            story.append(Paragraph(plain, styles["p"]))

    doc.build(story)
    return buf.getvalue()


def _escape(text: str) -> str:
    return (
        (text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


EXPORTERS = {"docx": render_docx, "pptx": render_pptx, "pdf": render_pdf}

MIME = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "pdf": "application/pdf",
}
