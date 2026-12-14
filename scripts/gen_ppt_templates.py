"""生成 4 套内置述职 PPT 模板（图文并茂），写入 uploads 与 biz_ppt_template。

用法（服务器容器内）：
    python /tmp/gen_ppt_templates.py /app/uploads/ppt-tpl

依赖：python-pptx、Pillow（后端镜像已装）。
"""
from __future__ import annotations

import os
import random
import sys
from typing import Dict, List, Tuple

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

W, H = Inches(13.333), Inches(7.5)
MARGIN = Inches(0.9)

FONT = "Microsoft YaHei"
FONT_LIGHT = "Microsoft YaHei Light"

# 4 套配色：主色 / 深色 / 浅底 / 强调 / 文字
THEMES: Dict[str, Dict[str, Tuple[int, int, int]]] = {
    "深海蓝": {"main": (37, 99, 235), "deep": (15, 23, 42), "soft": (241, 245, 249),
             "accent": (14, 165, 233), "text": (30, 41, 59), "muted": (100, 116, 139)},
    "墨绿": {"main": (16, 122, 87), "deep": (12, 46, 39), "soft": (243, 248, 245),
           "accent": (202, 138, 4), "text": (28, 43, 38), "muted": (106, 118, 112)},
    "暖橙": {"main": (234, 88, 12), "deep": (67, 20, 7), "soft": (255, 247, 237),
           "accent": (13, 148, 136), "text": (41, 37, 36), "muted": (120, 113, 108)},
    "石墨青": {"main": (13, 148, 136), "deep": (23, 23, 23), "soft": (244, 244, 245),
             "accent": (99, 102, 241), "text": (24, 24, 27), "muted": (113, 113, 122)},
}


def rgb(t: Tuple[int, int, int]) -> RGBColor:
    return RGBColor(*t)


def _bg(theme: Dict[str, Tuple[int, int, int]], path: str, variant: str) -> str:
    """用 PIL 画渐变 + 柔光球背景，提升「美术感」"""
    from PIL import Image, ImageDraw, ImageFilter

    iw, ih = 1920, 1080
    main, deep, soft = theme["main"], theme["deep"], theme["soft"]
    img = Image.new("RGB", (iw, ih), soft if variant != "cover" else deep)
    d = ImageDraw.Draw(img)

    if variant == "cover":
        for y in range(ih):
            k = y / ih
            c = tuple(int(deep[i] + (main[i] - deep[i]) * (k ** 1.4) * 0.75) for i in range(3))
            d.line([(0, y), (iw, y)], fill=c)
    else:
        base = (251, 252, 253)
        for y in range(ih):
            d.line([(0, y), (iw, y)], fill=base)

    overlay = Image.new("RGBA", (iw, ih), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    rnd = random.Random(7)
    for _ in range(6 if variant == "cover" else 2):
        r = rnd.randint(220, 520)
        cx, cy = rnd.randint(-100, iw), rnd.randint(-100, ih)
        col = main if variant == "cover" else theme["accent"]
        alpha = rnd.randint(28, 70) if variant == "cover" else rnd.randint(8, 14)
        od.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(col[0], col[1], col[2], alpha))
    overlay = overlay.filter(ImageFilter.GaussianBlur(90))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")

    if variant == "cover":
        veil = Image.new("RGBA", (iw, ih), (deep[0], deep[1], deep[2], 120))
        img = Image.alpha_composite(img.convert("RGBA"), veil).convert("RGB")

    img.save(path, "PNG")
    return path


def _set(tf, text: str, size: int, color: Tuple[int, int, int], bold=False,
         font=FONT, spacing: float = 1.0, align=PP_ALIGN.LEFT):
    tf.word_wrap = True
    para = tf.paragraphs[0]
    para.alignment = align
    para.line_spacing = spacing
    run = para.add_run()
    run.text = text
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.name = font
    run.font.color.rgb = rgb(color)


def _textbox(slide, l, t, w, h, text: str, size: int, color, bold=False, font=FONT,
             align=PP_ALIGN.LEFT, spacing=1.0, anchor=MSO_ANCHOR.TOP):
    box = slide.shapes.add_textbox(l, t, w, h)
    tf = box.text_frame
    tf.clear()
    tf.vertical_anchor = anchor
    _set(tf, text, size, color, bold, font, spacing, align)
    return box


def _no_style(shape):
    """删除 <p:style>，避免 LibreOffice/PowerPoint 套用主题阴影"""
    el = shape._element
    for tag in ("{http://schemas.openxmlformats.org/presentationml/2006/main}style",):
        node = el.find(tag)
        if node is not None:
            el.remove(node)


def _rect(slide, l, t, w, h, color, radius=False, alpha=None):
    shape = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE, l, t, w, h
    )
    shape.fill.solid()
    shape.fill.fore_color.rgb = rgb(color)
    shape.line.fill.background()
    shape.shadow.inherit = False
    _no_style(shape)
    if radius:
        try:
            shape.adjustments[0] = 0.08
        except Exception:
            pass
    return shape


def _line(slide, x1, y1, x2, y2, color, width=1.2):
    ln = slide.shapes.add_connector(1, x1, y1, x2, y2)
    ln.line.color.rgb = rgb(color)
    ln.line.width = Pt(width)
    try:
        ln.shadow.inherit = False
        _no_style(ln)
    except Exception:
        pass
    return ln


def _circle(slide, l, t, size, color):
    s = slide.shapes.add_shape(MSO_SHAPE.OVAL, l, t, size, size)
    s.fill.solid()
    s.fill.fore_color.rgb = rgb(color)
    s.line.fill.background()
    s.shadow.inherit = False
    try:
        _no_style(s)
    except Exception:
        pass
    return s


def _blank(prs: Presentation, theme, bg_map, kind="body"):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    pic = slide.shapes.add_picture(bg_map[kind], 0, 0, W, H)
    slide.shapes._spTree.remove(pic._element)
    slide.shapes._spTree.insert(2, pic._element)
    return slide


def build(name: str, theme_name: str, out_dir: str) -> str:
    theme = THEMES[theme_name]
    main, deep, soft, accent = theme["main"], theme["deep"], theme["soft"], theme["accent"]
    text_c, muted = theme["text"], theme["muted"]

    bg_cover = _bg(theme, os.path.join(out_dir, f".bg_{theme_name}_cover.png"), "cover")
    bg_body = _bg(theme, os.path.join(out_dir, f".bg_{theme_name}_body.png"), "body")
    bg_map = {"cover": bg_cover, "body": bg_body}

    prs = Presentation()
    prs.slide_width, prs.slide_height = W, H

    # ---------- 1 封面 ----------
    s = _blank(prs, theme, bg_map, "cover")
    _rect(s, MARGIN, Inches(2.55), Inches(0.08), Inches(2.0), main)
    _textbox(s, MARGIN + Inches(0.28), Inches(2.45), Inches(8.4), Inches(1.0),
             "2026 年度述职报告", 44, (255, 255, 255), bold=True)
    _textbox(s, MARGIN + Inches(0.28), Inches(3.55), Inches(8.4), Inches(0.5),
             "日常工作 · 变化体现 · 能力提升 · 亮点与问题 · 来年计划", 15, (203, 213, 225))
    _textbox(s, MARGIN + Inches(0.28), Inches(5.55), Inches(6.0), Inches(0.4),
             "汇报人：刘世豪 · 前端开发", 13, (148, 163, 184))
    _textbox(s, MARGIN + Inches(0.28), Inches(6.05), Inches(6.0), Inches(0.4),
             "统计周期 2026.01.01 - 2026.12.31", 11, (100, 116, 139))
    _circle(s, Inches(11.2), Inches(0.9), Inches(0.55), main)
    _circle(s, Inches(12.0), Inches(1.55), Inches(0.28), accent)

    # ---------- 2 目录（5 章） ----------
    s = _blank(prs, theme, bg_map, "body")
    _textbox(s, MARGIN, Inches(0.72), Inches(4.0), Inches(0.5), "目录", 30, text_c, bold=True)
    _textbox(s, MARGIN, Inches(1.28), Inches(5.0), Inches(0.35), "CONTENTS", 10, muted)
    _line(s, MARGIN, Inches(1.72), W - MARGIN, Inches(1.72), (226, 232, 240), 1)

    chapters = [
        ("01", "日常工作维护及开发内容", "统计周期内的项目、工时与交付", "03"),
        ("02", "年度工作变化体现", "较上一年的变化与原因", "07"),
        ("03", "能力提升", "技术、协作与工具化的成长", "10"),
        ("04", "工作亮点及问题", "亮点、问题与改进动作", "13"),
        ("05", "下一年工作与学习计划", "目标、抓手与时间节点", "16"),
    ]
    y = Inches(2.0)
    for idx, (no, title, sub, page) in enumerate(chapters):
        _textbox(s, MARGIN, y, Inches(0.8), Inches(0.4), no, 16, main, bold=True)
        _textbox(s, MARGIN + Inches(0.85), y - Inches(0.06), Inches(6.6), Inches(0.45), title, 20, text_c, bold=True)
        _textbox(s, MARGIN + Inches(0.85), y + Inches(0.42), Inches(7.2), Inches(0.35), sub, 11, muted)
        _textbox(s, W - MARGIN - Inches(0.9), y + Inches(0.05), Inches(0.9), Inches(0.35), f"P{page}", 11, muted)
        _line(s, MARGIN, y + Inches(0.92), W - MARGIN, y + Inches(0.92), (226, 232, 240), 0.9)
        y += Inches(1.0)

    # ---------- 章节页 ----------
    def chapter_page(no: str, title: str, lead: str):
        sp = _blank(prs, theme, bg_map, "body")
        _rect(sp, 0, 0, Inches(0.26), H, main)
        _textbox(sp, Inches(1.1), Inches(2.75), Inches(3.2), Inches(1.4), no, 96, main, bold=True)
        _textbox(sp, Inches(1.1), Inches(4.25), Inches(9.0), Inches(0.6), title, 28, text_c, bold=True)
        _textbox(sp, Inches(1.1), Inches(4.95), Inches(9.4), Inches(0.9), lead, 14, muted, spacing=1.5)
        return sp

    chapter_page("01", "日常工作维护及开发内容", "做了什么、投入多少、交付是否稳定")
    chapter_page("02", "年度工作变化体现", "和上一年比，工作方式与结果发生了什么变化")
    chapter_page("03", "能力提升", "技术深度、协作方式、工具化沉淀")

    # ---------- 内容页 A：KPI 四卡 ----------
    s = _blank(prs, theme, bg_map, "body")
    _textbox(s, W - MARGIN - Inches(2.2), Inches(0.5), Inches(2.2), Inches(0.3),
             "01 日常工作", 9, muted, align=PP_ALIGN.RIGHT)
    _textbox(s, MARGIN, Inches(0.62), Inches(10.5), Inches(0.5),
             "全年投入 1712 小时，覆盖 37 个项目", 26, text_c, bold=True)
    _line(s, MARGIN, Inches(1.32), W - MARGIN, Inches(1.32), (226, 232, 240), 1)
    cards = [("1712.0", "小时", "全年总工时"), ("549", "条", "工作记录"),
             ("37", "个", "覆盖项目"), ("25", "项", "台账事项")]
    cw, gap = Inches(2.75), Inches(0.36)
    x = MARGIN
    for value, unit, label in cards:
        card = _rect(s, x, Inches(1.8), cw, Inches(1.55), (255, 255, 255), radius=True)
        card.line.color.rgb = rgb((232, 237, 243))
        card.line.width = Pt(0.75)
        _line(s, x, Inches(1.8), x + Inches(0.55), Inches(1.8), main, 3)
        _textbox(s, x + Inches(0.2), Inches(1.98), cw - Inches(0.3), Inches(0.7), value, 32, main, bold=True)
        _textbox(s, x + Inches(0.2), Inches(2.68), cw - Inches(0.3), Inches(0.3), unit, 11, muted)
        _textbox(s, x + Inches(0.2), Inches(2.95), cw - Inches(0.3), Inches(0.3), label, 11, text_c)
        x += cw + gap
    _rect(s, MARGIN, Inches(3.7), W - MARGIN * 2, Inches(0.62), soft, radius=True)
    _textbox(s, MARGIN + Inches(0.25), Inches(3.83), Inches(10.6), Inches(0.4),
             "解读：工时集中在统计数据库 4.0 前台（30.6%）与新开发项目，交付节奏平稳", 12, text_c)

    # 列表 + 条形图混排
    _textbox(s, MARGIN, Inches(4.75), Inches(5.4), Inches(0.4), "结构：项目集中度", 14, text_c, bold=True)
    bars = [("统计数据库 4.0-前台", 0.86), ("医学教研支撑平台", 0.62), ("邮政储蓄", 0.58), ("自控学习项目", 0.42)]
    by = Inches(5.25)
    for label, ratio in bars:
        _textbox(s, MARGIN, by - Inches(0.04), Inches(2.5), Inches(0.3), label, 10, muted)
        _rect(s, MARGIN + Inches(2.6), by, Inches(2.5 * ratio), Inches(0.18), main, radius=True)
        by += Inches(0.42)

    chart_data = CategoryChartData()
    chart_data.categories = ["Q1", "Q2", "Q3", "Q4"]
    chart_data.add_series("工时", (380.0, 430.0, 452.0, 450.0))
    graphic = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(6.9), Inches(4.6),
                                 Inches(5.5), Inches(2.3), chart_data)
    chart = graphic.chart
    chart.has_title = False
    chart.has_legend = False
    plot = chart.plots[0]
    plot.has_data_labels = True
    plot.data_labels.font.size = Pt(9)
    plot.data_labels.font.name = FONT
    ser = plot.series[0]
    ser.format.fill.solid()
    ser.format.fill.fore_color.rgb = rgb(main)
    try:
        chart.value_axis.format.line.color.rgb = rgb((226, 232, 240))
        chart.category_axis.format.line.color.rgb = rgb((226, 232, 240))
        chart.value_axis.has_major_gridlines = True
        chart.value_axis.major_gridlines.format.line.color.rgb = rgb((240, 243, 247))
        plot.data_labels.font.color.rgb = rgb(muted)
    except Exception:
        pass

    # ---------- 内容页 B：对比 ----------
    s = _blank(prs, theme, bg_map, "body")
    _textbox(s, MARGIN, Inches(0.62), Inches(10.5), Inches(0.5),
             "下半年节奏更快，7 月冲到全年峰值", 26, text_c, bold=True)
    _line(s, MARGIN, Inches(1.32), W - MARGIN, Inches(1.32), (226, 232, 240), 1)
    _rect(s, MARGIN, Inches(1.75), Inches(5.6), Inches(2.1), (255, 255, 255), radius=True)
    _textbox(s, MARGIN + Inches(0.3), Inches(1.95), Inches(3.0), Inches(0.35), "上半年", 12, muted)
    _textbox(s, MARGIN + Inches(0.3), Inches(2.3), Inches(3.0), Inches(0.8), "883.5", 34, text_c, bold=True)
    _textbox(s, MARGIN + Inches(0.3), Inches(3.1), Inches(3.2), Inches(0.35), "147.2 小时 / 月", 11, muted)
    _rect(s, MARGIN + Inches(3.6), Inches(1.75), Inches(2.0), Inches(2.1), soft, radius=True)
    _textbox(s, MARGIN + Inches(3.75), Inches(1.95), Inches(1.7), Inches(0.35), "差异", 12, muted)
    _textbox(s, MARGIN + Inches(3.75), Inches(2.3), Inches(1.7), Inches(0.8), "+5.1%", 24, accent, bold=True)

    _rect(s, Inches(7.1), Inches(1.75), Inches(5.33), Inches(2.1), (255, 255, 255), radius=True)
    _textbox(s, Inches(7.4), Inches(1.95), Inches(3.0), Inches(0.35), "下半年", 12, muted)
    _textbox(s, Inches(7.4), Inches(2.3), Inches(3.0), Inches(0.8), "828.5", 34, text_c, bold=True)
    _textbox(s, Inches(7.4), Inches(3.1), Inches(3.2), Inches(0.35), "138.1 小时 / 月", 11, muted)
    _rect(s, Inches(10.4), Inches(1.75), Inches(2.0), Inches(2.1), soft, radius=True)
    _textbox(s, Inches(10.55), Inches(1.95), Inches(1.7), Inches(0.35), "差异", 12, muted)
    _textbox(s, Inches(10.55), Inches(2.3), Inches(1.7), Inches(0.8), "-6.6%", 24, main, bold=True)

    _textbox(s, MARGIN, Inches(4.2), Inches(11.4), Inches(0.4),
             "结论：下半年投入更集中，月度波动变小，交付可预期性提升", 13, text_c)

    _rect(s, MARGIN, Inches(4.95), W - MARGIN * 2, Inches(1.5), (255, 255, 255), radius=True)
    _textbox(s, MARGIN + Inches(0.3), Inches(5.15), Inches(5.0), Inches(0.35), "三个关键节点", 12, muted)
    nodes = [("3 月", "计划落地"), ("7 月", "峰值 182 小时"), ("12 月", "收尾复盘")]
    nx = MARGIN + Inches(0.3)
    for label, desc in nodes:
        _circle(s, nx, Inches(5.62), Inches(0.18), main)
        _textbox(s, nx - Inches(0.05), Inches(5.9), Inches(2.6), Inches(0.3), label, 11, text_c, bold=True)
        _textbox(s, nx - Inches(0.05), Inches(6.18), Inches(2.6), Inches(0.3), desc, 10, muted)
        nx += Inches(3.2)
    _line(s, MARGIN + Inches(0.38), Inches(5.71), W - MARGIN - Inches(1.2), Inches(5.71), (226, 232, 240), 1)

    # ---------- 结束页 ----------
    s = _blank(prs, theme, bg_map, "cover")
    _textbox(s, MARGIN, Inches(2.9), Inches(9.0), Inches(1.0), "谢谢，请指正", 40, (255, 255, 255), bold=True)
    _textbox(s, MARGIN, Inches(3.95), Inches(9.0), Inches(0.5),
             "2026 年度述职 · 刘世豪 · 前端开发", 14, (203, 213, 225))
    _rect(s, MARGIN, Inches(4.75), Inches(1.2), Inches(0.06), main)

    out = os.path.join(out_dir, f"{name}.pptx")
    prs.save(out)
    os.path.exists(bg_cover) and os.remove(bg_cover)
    os.path.exists(bg_body) and os.remove(bg_body)
    return out


def main() -> None:
    out_dir = sys.argv[1] if len(sys.argv) > 1 else "/app/uploads/ppt-tpl"
    os.makedirs(out_dir, exist_ok=True)
    made: List[str] = []
    for idx, theme_name in enumerate(THEMES.keys(), 1):
        name = f"述职模板 {idx} · {theme_name}"
        path = build(f"shuzhi-{idx}-{theme_name}", theme_name, out_dir)
        made.append(path)
        print("OK", path, os.path.getsize(path) // 1024, "KB")


if __name__ == "__main__":
    main()
