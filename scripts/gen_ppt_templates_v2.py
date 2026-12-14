"""生成 4 套内置述职 PPT 模板 v2（杂志感 / 瑞士网格 / 几何拼贴 / 暗色数据风）。

用法（后端容器内）：
    python /tmp/gen_ppt_templates_v2.py /app/uploads/ppt-tpl /app/uploads/ppt-tpl/img
"""
from __future__ import annotations

import os
import random
import sys
from typing import Dict, List, Tuple

from PIL import Image, ImageDraw, ImageFilter
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

W, H = Inches(13.333), Inches(7.5)
M = Inches(0.85)
FONT = "Microsoft YaHei"

Theme = Dict[str, Tuple[int, int, int]]
THEMES: Dict[str, Dict] = {
    "深海蓝": {
        "main": (37, 99, 235), "deep": (9, 16, 34), "ink": (12, 20, 38),
        "soft": (240, 244, 250), "accent": (56, 189, 248), "text": (17, 24, 39),
        "muted": (110, 122, 140), "photos": ("a1.jpg", "a2.jpg", "a3.jpg"),
    },
    "墨绿": {
        "main": (15, 118, 96), "deep": (8, 38, 32), "ink": (12, 45, 39),
        "soft": (243, 248, 245), "accent": (217, 160, 58), "text": (22, 33, 30),
        "muted": (105, 118, 112), "photos": ("a2.jpg", "a4.jpg", "a6.jpg"),
    },
    "暖橙": {
        "main": (234, 88, 12), "deep": (45, 20, 10), "ink": (40, 24, 16),
        "soft": (255, 248, 241), "accent": (13, 148, 136), "text": (36, 30, 27),
        "muted": (122, 110, 102), "photos": ("a3.jpg", "a5.jpg", "a1.jpg"),
    },
    "石墨青": {
        "main": (34, 211, 238), "deep": (17, 24, 39), "ink": (15, 23, 42),
        "soft": (244, 246, 249), "accent": (129, 140, 248), "text": (15, 23, 42),
        "muted": (120, 130, 148), "photos": ("a4.jpg", "a6.jpg", "a5.jpg"),
    },
    "红白": {
        "main": (196, 30, 38), "deep": (60, 8, 12), "ink": (28, 12, 14),
        "soft": (252, 246, 246), "accent": (17, 17, 17), "text": (24, 24, 27),
        "muted": (120, 116, 116), "photos": ("a2.jpg", "a3.jpg", "a6.jpg"),
    },
}


def rgb(t: Tuple[int, int, int]) -> RGBColor:
    return RGBColor(*t)


def _no_style(shape) -> None:
    el = shape._element
    ns = "{http://schemas.openxmlformats.org/presentationml/2006/main}style"
    node = el.find(ns)
    if node is not None:
        el.remove(node)


def _rect(slide, l, t, w, h, color, radius=False):
    shp = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE, l, t, w, h
    )
    shp.fill.solid()
    shp.fill.fore_color.rgb = rgb(color)
    shp.line.fill.background()
    shp.shadow.inherit = False
    _no_style(shp)
    if radius:
        try:
            shp.adjustments[0] = 0.06
        except Exception:
            pass
    return shp


def _oval(slide, l, t, w, h, color):
    shp = slide.shapes.add_shape(MSO_SHAPE.OVAL, l, t, w, h)
    shp.fill.solid()
    shp.fill.fore_color.rgb = rgb(color)
    shp.line.fill.background()
    shp.shadow.inherit = False
    _no_style(shp)
    return shp


def _line(slide, x1, y1, x2, y2, color, width=0.9):
    ln = slide.shapes.add_connector(1, x1, y1, x2, y2)
    ln.line.color.rgb = rgb(color)
    ln.line.width = Pt(width)
    ln.shadow.inherit = False
    _no_style(ln)
    return ln


def _text(slide, l, t, w, h, s: str, size: int, color, bold=False, align=PP_ALIGN.LEFT,
          spacing=1.0, anchor=MSO_ANCHOR.TOP, font=FONT):
    box = slide.shapes.add_textbox(l, t, w, h)
    tf = box.text_frame
    tf.clear()
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    para = tf.paragraphs[0]
    para.alignment = align
    para.line_spacing = spacing
    run = para.add_run()
    run.text = s
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.name = font
    run.font.color.rgb = rgb(color)
    return box


# ---------------- 背景 / 照片处理 ----------------
def veil(src: str, dst: str, theme, dark: float = 0.55, wide=True, left=False) -> str:
    """给照片盖一层主题色渐变，做杂志感"""
    im = Image.open(src).convert("RGB")
    tw, th = (1920, 1080) if wide else (1200, 1500)
    im = im.resize((tw, th), Image.LANCZOS)
    layer = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    deep, main = theme["deep"], theme["main"]
    for y in range(th):
        k = y / th
        a = int(255 * (dark * (0.35 + 0.75 * k) if wide else dark))
        c = tuple(int(deep[i] * (1 - k) + main[i] * k * 0.6) for i in range(3))
        d.line([(0, y), (tw, y)], fill=(c[0], c[1], c[2], a))
    if left:
        lg = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
        ld = ImageDraw.Draw(lg)
        for x in range(tw):
            k = min(1.0, x / (tw * 0.62))
            a = int(215 * (1 - k) ** 1.5)
            d0 = theme["deep"]
            ld.line([(x, 0), (x, th)], fill=(d0[0], d0[1], d0[2], a))
        out_layer = Image.alpha_composite(Image.alpha_composite(im.convert("RGBA"), layer), lg)
    else:
        out_layer = Image.alpha_composite(im.convert("RGBA"), layer)
    out = out_layer.convert("RGB")
    out.save(dst, "JPEG", quality=88)
    return dst


def paper(theme, dst: str, corners=True) -> str:
    """浅底纸纹：近白 + 极淡主题色角晕"""
    tw, th = 1920, 1080
    base = (250, 251, 253)
    im = Image.new("RGB", (tw, th), base)
    d = ImageDraw.Draw(im)
    rnd = random.Random(3)
    layer = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    od = ImageDraw.Draw(layer)
    for i in range(3 if corners else 2):
        r = rnd.randint(320, 620)
        cx = rnd.choice([0, tw])
        cy = rnd.choice([0, th])
        c = theme["main"] if i % 2 == 0 else theme["accent"]
        od.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(c[0], c[1], c[2], 10))
    layer = layer.filter(ImageFilter.GaussianBlur(120))
    Image.alpha_composite(im.convert("RGBA"), layer).convert("RGB").save(dst, "JPEG", quality=90)
    return dst


def ink(theme, dst: str) -> str:
    """深色底：主题深色 + 微光"""
    tw, th = 1920, 1080
    im = Image.new("RGB", (tw, th), theme["deep"])
    d = ImageDraw.Draw(im)
    for y in range(th):
        k = y / th
        c = tuple(int(theme["deep"][i] + (theme["ink"][i] - theme["deep"][i]) * k) for i in range(3))
        d.line([(0, y), (tw, y)], fill=c)
    layer = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    od = ImageDraw.Draw(layer)
    rnd = random.Random(11)
    for _ in range(4):
        r = rnd.randint(260, 520)
        cx, cy = rnd.randint(0, tw), rnd.randint(0, th)
        od.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(*theme["main"], 26))
    layer.filter(ImageFilter.GaussianBlur(100))
    Image.alpha_composite(im.convert("RGBA"), layer).convert("RGB").save(dst, "JPEG", quality=90)
    return dst


def blank(prs, bg: str):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    pic = s.shapes.add_picture(bg, 0, 0, W, H)
    s.shapes._spTree.remove(pic._element)
    s.shapes._spTree.insert(2, pic._element)
    return s


def photo(slide, path, l, t, w, h):
    pic = slide.shapes.add_picture(path, l, t, w, h)
    return pic


# ---------------- 页面组件 ----------------
def cover(s, theme, img, title, sub, meta1, meta2, style="magazine"):
    if style == "magazine":
        _text(s, M, Inches(2.35), Inches(9.2), Inches(1.9), title, 54, (255, 255, 255), bold=True, spacing=1.15)
        _rect(s, M, Inches(4.35), Inches(1.15), Inches(0.07), theme["accent"])
        _text(s, M, Inches(4.62), Inches(8.6), Inches(0.5), sub, 15, (203, 213, 225))
        _text(s, M, Inches(6.1), Inches(7.0), Inches(0.4), meta1, 12, (148, 163, 184))
        _text(s, M, Inches(6.55), Inches(7.0), Inches(0.4), meta2, 11, (120, 133, 152))
        _oval(s, W - Inches(1.6), Inches(0.9), Inches(0.5), Inches(0.5), theme["main"])
    elif style == "split":
        # 右侧整块照片（背景已是照片，这里只压字）
        _text(s, M, Inches(1.9), Inches(6.4), Inches(2.0), title, 40, (255, 255, 255), bold=True, spacing=1.2)
        _line(s, M, Inches(4.05), M + Inches(1.4), Inches(4.05), theme["accent"], 2)
        _text(s, M, Inches(4.35), Inches(5.8), Inches(0.9), sub, 14, (214, 222, 233), spacing=1.5)
        _text(s, M, Inches(6.2), Inches(6.0), Inches(0.4), meta1, 12, (150, 163, 180))
    else:  # geo
        _oval(s, W - Inches(4.3), -Inches(1.1), Inches(5.6), Inches(5.6), theme["main"])
        _oval(s, W - Inches(2.2), Inches(3.1), Inches(1.5), Inches(1.5), theme["accent"])
        _text(s, M, Inches(2.2), Inches(7.6), Inches(2.0), title, 46, (255, 255, 255), bold=True, spacing=1.2)
        _text(s, M, Inches(4.35), Inches(7.0), Inches(0.7), sub, 15, (255, 232, 214))
        _text(s, M, Inches(6.15), Inches(6.0), Inches(0.4), meta1, 12, (255, 214, 189))


def toc(s, theme, chapters: List[Tuple[str, str, str]], light=True):
    ink_c = theme["text"] if light else (235, 240, 248)
    _text(s, M, Inches(0.78), Inches(3.2), Inches(0.5), "目录", 26, ink_c, bold=True)
    _text(s, M, Inches(1.28), Inches(3.2), Inches(0.3), "CONTENTS", 9, theme["muted"])
    _line(s, M, Inches(1.72), W - M, Inches(1.72), theme["main"], 1.6)
    y = Inches(2.0)
    for no, name, page in chapters:
        _text(s, M, y, Inches(0.9), Inches(0.7), no, 26, theme["main"], bold=True)
        _text(s, M + Inches(0.95), y + Inches(0.02), Inches(7.0), Inches(0.5), name, 19, ink_c, bold=True)
        _text(s, W - M - Inches(1.1), y + Inches(0.06), Inches(1.0), Inches(0.35), page, 11, theme["muted"],
              align=PP_ALIGN.RIGHT)
        _line(s, M, y + Inches(0.82), W - M, y + Inches(0.82), (226, 232, 240), 0.6)
        y += Inches(0.9)


def chapter(s, theme, no: str, name: str, lead: str, img: str, side="right"):
    """章节页：照片 + 巨大描边数字"""
    pw = Inches(5.2)
    if side == "right":
        photo(s, img, W - pw, 0, pw, H)
    else:
        photo(s, img, 0, 0, pw, H)
    _text(s, M, Inches(2.5), Inches(6.2), Inches(1.6), no, 110, theme["main"], bold=True)
    _line(s, M, Inches(4.35), M + Inches(1.2), Inches(4.35), theme["accent"], 2)
    _text(s, M, Inches(4.65), Inches(7.0), Inches(0.6), name, 28, theme["text"], bold=True)
    _text(s, M, Inches(5.35), Inches(6.8), Inches(0.9), lead, 13, theme["muted"], spacing=1.5)


def kpi(s, theme, title: str, insight: str, cards: List[Tuple[str, str, str]]):
    _text(s, M, Inches(0.68), Inches(10.6), Inches(0.55), title, 25, theme["text"], bold=True)
    _line(s, M, Inches(1.36), W - M, Inches(1.36), (226, 232, 240), 0.8)
    cw, gap = Inches(2.72), Inches(0.34)
    x = M
    for value, unit, label in cards:
        _rect(s, x, Inches(1.85), cw, Inches(1.5), (255, 255, 255), radius=True).line.color.rgb = rgb((232, 237, 243))
        _rect(s, x, Inches(1.85), cw, Inches(0.09), theme["main"])
        _text(s, x + Inches(0.22), Inches(2.1), cw - Inches(0.4), Inches(0.7), value, 30, theme["main"], bold=True)
        _text(s, x + Inches(0.22), Inches(2.78), cw - Inches(0.4), Inches(0.3), unit, 10, theme["muted"])
        _text(s, x + Inches(0.22), Inches(3.02), cw - Inches(0.4), Inches(0.3), label, 10, theme["text"])
        x += cw + gap
    _rect(s, M, Inches(3.62), W - M * 2, Inches(0.58), theme["soft"], radius=True)
    _text(s, M + Inches(0.24), Inches(3.73), Inches(10.8), Inches(0.4), insight, 11, theme["text"])
    return s


def trend(s, theme, title: str, vals: List[float], note: str):
    _text(s, M, Inches(0.75), Inches(8.0), Inches(0.55), title, 24, (240, 245, 250), bold=True)
    _text(s, M, Inches(1.35), Inches(8.0), Inches(0.35), note, 11, (150, 165, 185))
    data = CategoryChartData()
    data.categories = [f"{i+1}月" for i in range(len(vals))]
    data.add_series("工时", tuple(vals))
    gf = s.shapes.add_chart(XL_CHART_TYPE.LINE_MARKERS, M, Inches(1.95), W - M * 2, Inches(4.5), data)
    ch = gf.chart
    ch.has_title = False
    ch.has_legend = False
    ch.font.size = Pt(10)
    ch.font.color.rgb = rgb((200, 212, 228))
    for axis in (ch.value_axis, ch.category_axis):
        axis.format.line.color.rgb = rgb((70, 84, 104))
        axis.tick_labels.font.color.rgb = rgb((170, 184, 202))
    ch.value_axis.major_gridlines.format.line.color.rgb = rgb((44, 56, 74))
    ser = ch.series[0]
    ser.format.line.color.rgb = rgb(theme["accent"])
    ser.format.line.width = Pt(2.4)
    try:
        ser.marker.style = 8  # circle
        ser.marker.size = 6
        ser.marker.format.fill.solid()
        ser.marker.format.fill.fore_color.rgb = rgb(theme["main"])
        ser.marker.format.line.color.rgb = rgb(theme["accent"])
    except Exception:
        pass


def compare(s, theme, left: Tuple[str, str, str], right: Tuple[str, str, str], img_l: str, img_r: str):
    for i, (val, label, delta) in enumerate([left, right]):
        x = M if i == 0 else W / 2 + Inches(0.15)
        w = W / 2 - M - Inches(0.15)
        photo(s, img_l if i == 0 else img_r, x, Inches(1.5), w, Inches(2.05))
        _rect(s, x, Inches(3.55), w, Inches(1.5), (255, 255, 255), radius=True).line.color.rgb = rgb((232, 237, 243))
        _text(s, x + Inches(0.25), Inches(3.72), w - Inches(0.5), Inches(0.35), label, 11, theme["muted"])
        _text(s, x + Inches(0.25), Inches(4.02), w - Inches(0.5), Inches(0.7), val, 30, theme["text"], bold=True)
        _text(s, x + Inches(0.25), Inches(4.62), w - Inches(0.5), Inches(0.35), delta, 12, theme["main"], bold=True)
    _text(s, M, Inches(0.7), Inches(9.0), Inches(0.5), "上半年 vs 下半年：节奏与产出", 22, theme["text"], bold=True)


def timeline(s, theme, title: str, nodes: List[Tuple[str, str]]):
    _text(s, M, Inches(0.7), Inches(10.0), Inches(0.5), title, 23, theme["text"], bold=True)
    y = Inches(3.9)
    _line(s, M + Inches(0.2), y, W - M - Inches(0.4), y, (214, 222, 232), 2)
    step = (W - M * 2 - Inches(0.6)) / max(len(nodes) - 1, 1)
    for i, (label, desc) in enumerate(nodes):
        cx = M + Inches(0.2) + EmuRound(step * i)
        _oval(s, cx - Inches(0.11), y - Inches(0.11), Inches(0.22), Inches(0.22), theme["main"])
        _text(s, cx - Inches(0.7), y + Inches(0.28), Inches(1.6), Inches(0.3), label, 12, theme["text"], bold=True)
        _text(s, cx - Inches(0.7), y + Inches(0.62), Inches(1.7), Inches(0.6), desc, 10, theme["muted"])


def EmuRound(emu):
    return Inches(round(emu / 914400, 3))


def end(s, theme, img, text="谢谢，请指正"):
    _text(s, M, Inches(2.85), Inches(9.0), Inches(0.9), text, 40, (255, 255, 255), bold=True)
    _rect(s, M, Inches(3.95), Inches(1.1), Inches(0.07), theme["accent"])
    _text(s, M, Inches(4.2), Inches(8.0), Inches(0.4), "2026 年度述职 · 刘世豪 · 前端开发", 13, (206, 216, 230))


# ---------------- 四套模板 ----------------
CH = [("01", "日常工作维护及开发内容", "P03"), ("02", "年度工作变化体现", "P07"),
      ("03", "能力提升", "P10"), ("04", "工作亮点及问题", "P13"), ("05", "下一年工作与学习计划", "P16")]


def build_fullbleed(theme, imgs, out):
    """深海蓝：杂志全幅封面 + 暗色数据页"""
    prs = Presentation(); prs.slide_width, prs.slide_height = W, H
    s = blank(prs, veil(imgs[0], out + ".c.jpg", theme, 0.72, left=True))
    cover(s, theme, None, "2026 年度述职报告", "日常工作 · 变化体现 · 能力提升 · 亮点与问题 · 来年计划",
          "汇报人：刘世豪 · 前端开发", "统计周期 2026.01.01 - 2026.12.31", "magazine")
    toc(blank(prs, paper(theme, out + ".p.jpg")), theme, CH)
    chapter(blank(prs, paper(theme, out + ".p.jpg")), theme, "01", "日常工作维护及开发内容",
            "做了什么、投入多少、交付是否稳定", veil(imgs[1], out + ".a.jpg", theme, 0.35, wide=False))
    kpi(blank(prs, paper(theme, out + ".p.jpg")), theme, "全年投入 1712 小时，覆盖 37 个项目",
        "解读：工时集中在统计数据库 4.0 前台（30.6%）与新开发项目，交付节奏平稳",
        [("1712.0", "小时", "全年总工时"), ("549", "条", "工作记录"), ("37", "个", "覆盖项目"), ("25", "项", "台账事项")])
    trend(blank(prs, ink(theme, out + ".i.jpg")), theme, "月度工时：7 月冲到全年峰值 182 小时",
          [163, 89, 182, 152, 144, 176, 182, 168, 168, 121, 161, 68], "全年 12 个月都有记录，没有空月")
    compare(blank(prs, paper(theme, out + ".p.jpg")), theme, ("883.5", "上半年 · 147.2 小时/月", "+5.1% 高于下半年"),
            ("828.5", "下半年 · 138.1 小时/月", "-6.6% 更集中"), veil(imgs[1], out + ".b1.jpg", theme, 0.18),
            veil(imgs[2], out + ".b2.jpg", theme, 0.18))
    timeline(blank(prs, paper(theme, out + ".p.jpg")), theme, "四个节点：从计划到收尾",
             [("3 月", "计划落地"), ("7 月", "峰值 182 小时"), ("10 月", "休息 124 小时"), ("12 月", "收尾复盘")])
    end(blank(prs, veil(imgs[2], out + ".e.jpg", theme, 0.74, left=True)), theme, None)
    prs.save(out + ".pptx")
    return out + ".pptx"


def build_swiss(theme, imgs, out):
    """墨绿：瑞士网格，白底 + 细线 + 左图右文"""
    prs = Presentation(); prs.slide_width, prs.slide_height = W, H
    s = blank(prs, paper(theme, out + ".p.jpg"))
    photo(s, veil(imgs[0], out + ".h.jpg", theme, 0.30, wide=False), W / 2, 0, W / 2, H)
    _rect(s, M, Inches(1.75), Inches(0.06), Inches(2.3), theme["main"])
    _text(s, M + Inches(0.3), Inches(1.7), Inches(5.4), Inches(1.8), "2026\n年度述职报告", 34, theme["text"],
          bold=True, spacing=1.25)
    _text(s, M + Inches(0.3), Inches(4.15), Inches(5.2), Inches(0.8), "日常工作 / 变化体现 / 能力提升 / 亮点与问题 / 来年计划",
          11, theme["muted"], spacing=1.6)
    _text(s, M + Inches(0.3), Inches(6.3), Inches(5.0), Inches(0.35), "刘世豪 · 前端开发 · 2026.12", 11, theme["muted"])
    toc(blank(prs, paper(theme, out + ".p.jpg")), theme, CH)
    chapter(blank(prs, paper(theme, out + ".p.jpg")), theme, "01", "日常工作维护及开发内容",
            "做了什么、投入多少、交付是否稳定", veil(imgs[1], out + ".a.jpg", theme, 0.26, wide=False), side="left")
    kpi(blank(prs, paper(theme, out + ".p.jpg")), theme, "1712 小时，全部落在 37 个项目的交付上",
        "解读：新开发与维护并行，长尾项目多，集中度中等",
        [("1712.0", "小时", "全年总工时"), ("549", "条", "记录"), ("37", "个", "项目"), ("142.7", "小时", "月均")])
    trend(blank(prs, ink(theme, out + ".i.jpg")), theme, "月度节奏：上半年稳、下半年冲",
          [163, 89, 182, 152, 144, 176, 182, 168, 168, 121, 161, 68], "峰值 7 月 / 谷值 12 月（数据截至 12.09）")
    compare(blank(prs, paper(theme, out + ".p.jpg")), theme, ("883.5", "上半年", "+5.1%"),
            ("828.5", "下半年", "-6.6%"), veil(imgs[1], out + ".b1.jpg", theme, 0.2),
            veil(imgs[2], out + ".b2.jpg", theme, 0.2))
    timeline(blank(prs, paper(theme, out + ".p.jpg")), theme, "计划执行：4 个节点，3 个按期",
             [("3 月", "计划落地"), ("7 月", "峰值冲刺"), ("10 月", "休整"), ("12 月", "复盘")])
    end(blank(prs, veil(imgs[2], out + ".e.jpg", theme, 0.62)), theme, None)
    prs.save(out + ".pptx")
    return out + ".pptx"


def build_geo(theme, imgs, out):
    """暖橙：几何拼贴"""
    prs = Presentation(); prs.slide_width, prs.slide_height = W, H
    s = blank(prs, ink(theme, out + ".c.jpg"))
    photo(s, veil(imgs[0], out + ".cband.jpg", theme, 0.78), 0, H - Inches(2.1), W, Inches(2.1))
    _oval(s, W - Inches(4.6), -Inches(1.5), Inches(5.4), Inches(5.4), theme["main"])
    _oval(s, W - Inches(2.1), Inches(2.9), Inches(1.35), Inches(1.35), theme["accent"])
    _text(s, M, Inches(1.85), Inches(7.4), Inches(2.0), "2026 述职：\n把工时变成交付", 44, (255, 255, 255),
          bold=True, spacing=1.2)
    _rect(s, M, Inches(4.05), Inches(1.0), Inches(0.07), theme["accent"])
    _text(s, M, Inches(4.3), Inches(7.0), Inches(0.5), "日常工作 / 变化体现 / 能力提升 / 亮点与问题 / 来年计划",
          13, (255, 220, 200))
    _text(s, M, Inches(5.15), Inches(6.0), Inches(0.35), "刘世豪 · 前端开发 · 2026.12", 11, (200, 200, 200))
    s2 = blank(prs, paper(theme, out + ".p.jpg"))
    _rect(s2, 0, 0, Inches(4.4), H, theme["main"])
    _text(s2, Inches(0.7), Inches(0.9), Inches(3.2), Inches(0.6), "目录", 28, (255, 255, 255), bold=True)
    _text(s2, Inches(0.7), Inches(1.45), Inches(3.2), Inches(0.3), "CONTENTS", 9, (255, 214, 189))
    y = Inches(2.2)
    for no, name, page in CH:
        _text(s2, Inches(0.7), y, Inches(3.4), Inches(0.4), f"{no}  {name}", 13, (255, 255, 255), bold=True)
        _text(s2, Inches(0.7), y + Inches(0.36), Inches(3.2), Inches(0.3), page, 9, (255, 205, 175))
        y += Inches(0.92)
    chapter(blank(prs, paper(theme, out + ".p.jpg")), theme, "01", "日常工作维护及开发内容",
            "做了什么、投入多少、交付是否稳定", veil(imgs[1], out + ".a.jpg", theme, 0.3, wide=False))
    kpi(blank(prs, paper(theme, out + ".p.jpg")), theme, "1712 小时，撑起 37 个项目",
        "解读：新增需求占 54%，维护与修复占 23%，工作是「增量为主、修补为辅」",
        [("1712.0", "小时", "总工时"), ("917.5", "小时", "新增需求"), ("549", "条", "记录"), ("37", "个", "项目")])
    trend(blank(prs, ink(theme, out + ".i.jpg")), theme, "12 个月没有空月，7 月最忙",
          [163, 89, 182, 152, 144, 176, 182, 168, 168, 121, 161, 68], "峰值 182 小时 / 谷值 68 小时（12.09 截止）")
    compare(blank(prs, paper(theme, out + ".p.jpg")), theme, ("883.5", "上半年", "+5.1%"),
            ("828.5", "下半年", "-6.6%"), veil(imgs[1], out + ".b1.jpg", theme, 0.22),
            veil(imgs[2], out + ".b2.jpg", theme, 0.22))
    timeline(blank(prs, paper(theme, out + ".p.jpg")), theme, "年度关键节点",
             [("3 月", "计划落地"), ("7 月", "峰值冲刺"), ("10 月", "休整"), ("12 月", "复盘")])
    end(blank(prs, veil(imgs[2], out + ".e.jpg", theme, 0.6)), theme, None)
    prs.save(out + ".pptx")
    return out + ".pptx"


def build_dark(theme, imgs, out):
    """石墨青：暗色数据风"""
    prs = Presentation(); prs.slide_width, prs.slide_height = W, H
    s = blank(prs, ink(theme, out + ".i.jpg"))
    photo(s, veil(imgs[0], out + ".c2.jpg", theme, 0.72), Inches(7.6), 0, W - Inches(7.6), H)
    _text(s, M, Inches(2.2), Inches(6.6), Inches(2.2), "2026\n述职报告", 44, (236, 242, 250), bold=True, spacing=1.2)
    _text(s, M, Inches(4.55), Inches(6.2), Inches(0.4), "数据说话：工时、结构、节奏、能力", 13, (150, 200, 220))
    _text(s, M, Inches(6.2), Inches(6.0), Inches(0.35), "刘世豪 · 前端开发", 11, (140, 160, 180))
    s2 = blank(prs, paper(theme, out + ".p.jpg"))
    _text(s2, M, Inches(0.75), Inches(5.0), Inches(0.5), "CONTENTS / 目录", 18, theme["text"], bold=True)
    y = Inches(1.6)
    for no, name, page in CH:
        _rect(s2, M, y + Inches(0.06), Inches(0.5), Inches(0.5), theme["ink"])
        _text(s2, M, y + Inches(0.12), Inches(0.5), Inches(0.35), no, 11, (255, 255, 255), align=PP_ALIGN.CENTER)
        _text(s2, M + Inches(0.75), y + Inches(0.08), Inches(7.4), Inches(0.4), name, 16, theme["text"], bold=True)
        _text(s2, W - M - Inches(0.8), y + Inches(0.1), Inches(0.8), Inches(0.3), page, 10, theme["muted"],
              align=PP_ALIGN.RIGHT)
        y += Inches(0.86)
    chapter(blank(prs, paper(theme, out + ".p.jpg")), theme, "01", "日常工作维护及开发内容",
            "做了什么、投入多少、交付是否稳定", veil(imgs[1], out + ".a.jpg", theme, 0.4, wide=False))
    kpi(blank(prs, paper(theme, out + ".p.jpg")), theme, "关键指标：1712 小时 / 549 条 / 37 个项目",
        "解读：月度波动 ±20%，交付稳定；长尾项目 17 个，投入仅 7.4%",
        [("1712.0", "小时", "总工时"), ("549", "条", "记录"), ("37", "个", "项目"), ("25", "项", "台账")])
    trend(blank(prs, ink(theme, out + ".i.jpg")), theme, "月度工时曲线", [163, 89, 182, 152, 144, 176, 182, 168, 168, 121, 161, 68],
          "7 月峰值 182 小时，12 月数据截至 12.09")
    compare(blank(prs, paper(theme, out + ".p.jpg")), theme, ("883.5", "上半年", "+5.1%"),
            ("828.5", "下半年", "-6.6%"), veil(imgs[1], out + ".b1.jpg", theme, 0.3),
            veil(imgs[2], out + ".b2.jpg", theme, 0.3))
    timeline(blank(prs, ink(theme, out + ".i.jpg")), theme, "节点：3 月 / 7 月 / 10 月 / 12 月",
             [("3 月", "计划"), ("7 月", "峰值"), ("10 月", "休整"), ("12 月", "复盘")])
    end(blank(prs, ink(theme, out + ".e.jpg")), theme, None, "Thanks / 谢谢")
    prs.save(out + ".pptx")
    return out + ".pptx"


def main() -> None:
    out_dir = sys.argv[1] if len(sys.argv) > 1 else "/app/uploads/ppt-tpl"
    img_dir = sys.argv[2] if len(sys.argv) > 2 else os.path.join(out_dir, "img")
    os.makedirs(out_dir, exist_ok=True)
    builders = {
        "深海蓝": (build_fullbleed, "shuzhi-1-深海蓝"),
        "墨绿": (build_swiss, "shuzhi-2-墨绿"),
        "暖橙": (build_geo, "shuzhi-3-暖橙"),
        "石墨青": (build_dark, "shuzhi-4-石墨青"),
        "红白": (build_swiss, "shuzhi-5-红白"),
    }
    for name, (fn, stem) in builders.items():
        theme = THEMES[name]
        imgs = [os.path.join(img_dir, p) for p in theme["photos"]]
        out = os.path.join(out_dir, stem)
        path = fn(theme, imgs, out)
        print("OK", path, os.path.getsize(path) // 1024, "KB")


if __name__ == "__main__":
    main()
