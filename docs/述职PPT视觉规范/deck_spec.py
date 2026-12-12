# -*- coding: utf-8 -*-
"""
deck_spec.py —— 述职 PPT 视觉规范的可执行版本（v1.0）

设计基准：16:9 / 1280x720 px，1 px = 9525 EMU = 0.75 pt。

用法：
    from deck_spec import *
    add_rect(slide, CARD3[0], fill=LIGHT["card"], line=LIGHT["line"])
    add_text(slide, TITLE_BOX, "回款率 92%，超目标 6pt", **T("page_title", "text_1"))

    from deck_spec import validate
    for issue in validate(prs, theme="light"):
        print(issue)

约定（校验器依赖）：
    * 装饰元素 shape.name 以 "deco_" 开头 —— 跳过安全区检查
    * 图表贴图 shape.name 以 "chart_" 开头 —— 跳过栅格宽度检查
    * 卡片/内容块 shape.name 以 "card_" / "blk_" 开头 —— 参与栅格对齐检查
本文件不硬依赖 python-pptx：纯几何/色彩函数可单独运行（python deck_spec.py --demo）。
"""

import math

# ============================================================
# 0. 单位与画布
# ============================================================
EMU_PER_PX = 9525
W, H = 1280, 720
SLIDE_W_EMU, SLIDE_H_EMU = W * EMU_PER_PX, H * EMU_PER_PX      # 12192000 x 6858000

# 纵向分区（所有内容页统一）
Y_TOP_SAFE = 48
Y_TITLE = 48            # 标题带 48-108
Y_TITLE_H = 60
Y_LEAD = 112            # 结论句 112-156（24pt 行距 1.35 = 43.2px）
Y_LEAD_H = 44
Y_RULE = 160            # 1px 分隔线
Y_CONTENT = 184         # 内容区 184-640
Y_CONTENT_H = 456
Y_FOOTER = 656          # 页脚 656-696
Y_FOOTER_H = 40
Y_BOTTOM_SAFE = 696

# ============================================================
# 1. 12 列栅格：列宽 75，槽 20，左右边距 80
# ============================================================
MARGIN_X = 80
COL_W, GUTTER, N_COL = 75, 20, 12
CONTENT_W = N_COL * COL_W + (N_COL - 1) * GUTTER          # 1120
COL_STEP = COL_W + GUTTER                                  # 95


def col_x(i):
    """第 i 列（0-based）的左边缘 px。"""
    return MARGIN_X + COL_STEP * i


def span_w(m):
    """跨 m 列的宽度 px。"""
    return COL_STEP * m - GUTTER


ALLOWED_X = tuple(col_x(i) for i in range(N_COL))          # 80,175,...,1125
ALLOWED_W = tuple(span_w(m) for m in range(1, N_COL + 1))  # 75,170,265,...,1120

# ============================================================
# 2. 字号体系（pt）。比值：32/20=1.6, 20/16=1.25, 16/13=1.23, 13/10=1.3
# ============================================================
TYPE = {
    "cover_title": 54,
    "section_num": 120,
    "section_title": 40,
    "page_title": 32,
    "lead": 24,
    "card_title": 20,
    "body": 16,
    "label": 13,
    "note": 10,
}
TYPE_MIN = {"body": 16, "label": 12, "note": 9}
LINE_SPACING = {
    "cover_title": 1.15, "section_title": 1.20, "page_title": 1.20,
    "lead": 1.35, "card_title": 1.30, "body": 1.40, "label": 1.20, "note": 1.25,
}
# 段距（pt）：卡片标题->正文 6，正文段间 8，列表项 4
SPACE_AFTER = {"card_title": 6, "body": 8, "label": 2, "note": 0}

# ============================================================
# 3. 配色（对比度按 WCAG 相对亮度实算）
# ============================================================
LIGHT = {
    "bg":          "#FFFFFF",
    "bg_alt":      "#F5F7FA",
    "card":        "#FFFFFF",
    "line":        "#E4E9F0",
    "text_1":      "#16202B",   # 16.46:1
    "text_2":      "#3A4450",   # 9.89:1
    "text_3":      "#5F6772",   # 5.72:1
    "accent":      "#2F5BEA",   # 5.52:1
    "accent_tint": "#EAF0FF",
    "pos":         "#0F7B5F",   # 5.23:1
    "neg":         "#B3261E",   # 6.54:1
    "warn":        "#B8730A",   # 3.82:1，仅 >=24pt
}
DARK = {
    "bg":          "#0F1423",
    "bg_alt":      "#171E31",
    "card":        "#1B2338",
    "line":        "#2A3450",
    "text_1":      "#FFFFFF",   # 18.35:1
    "text_2":      "#C9D1E0",   # 11.95:1
    "text_3":      "#8A94A8",   # 6.01:1
    "accent":      "#FFBA55",   # 10.84:1
    "accent_2":    "#58B6E5",   # 8.07:1
    "pos":         "#56CA95",
    "neg":         "#EC5F74",
}
# 数据序列（浅底 / 深底），顺序 = 优先级，第 1 个是强调序列
SERIES_LIGHT = ["#2F5BEA", "#0E8E8E", "#C97A0E", "#D9503F", "#6B4FCB", "#7C8794"]
SERIES_DARK = ["#58B6E5", "#FFBA55", "#56CA95", "#EC5F74", "#B9A0FF", "#5A6B8C"]
SERIES_MUTED_LIGHT = "#7C8794"   # 未强调条形，3.65:1
SERIES_MUTED_DARK = "#5A6B8C"    # 3.42:1

FONT_CN = "微软雅黑"
FONT_CN_BOLD = "微软雅黑"
FONT_NUM = "Inter"

# ============================================================
# 4. 版式矩形（x, y, w, h）px
# ============================================================
def R(x, y, w, h):
    return {"x": x, "y": y, "w": w, "h": h}


TITLE_BOX = R(MARGIN_X, Y_TITLE, CONTENT_W, Y_TITLE_H)
LEAD_BOX = R(MARGIN_X, Y_LEAD, CONTENT_W, Y_LEAD_H)
RULE_BOX = R(MARGIN_X, Y_RULE, CONTENT_W, 1)
FOOT_L_BOX = R(MARGIN_X, Y_FOOTER, 600, Y_FOOTER_H)
FOOT_R_BOX = R(W - MARGIN_X - 120, Y_FOOTER, 120, Y_FOOTER_H)

# cover
COVER_TITLE = R(112, 232, 760, 168)
COVER_BAR = R(112, 208, 48, 4)
COVER_SUB = R(112, 416, 760, 64)
COVER_META = R(112, 560, 760, 24)

# toc（2 列 x 3 行，550x132）
TOC_ITEMS = [R(80 if i % 2 == 0 else 650, 184 + 152 * (i // 2), 550, 132) for i in range(6)]

# section
SECTION_NUM = R(80, 160, 320, 200)
SECTION_TITLE = R(112, 352, 760, 60)
SECTION_LEAD = R(112, 424, 680, 72)

# cards
def cards(n, rows=1, h=None, y=None):
    """返回 n 个卡片的矩形列表。n in {2,3,4,6}"""
    h = h or (Y_CONTENT_H if rows == 1 else 216)
    y = y or Y_CONTENT
    cols = {2: 2, 3: 3, 4: 4, 6: 3}[n] if not (n == 6) else 3
    w = span_w({2: 6, 3: 4, 4: 3, 6: 4}[n])
    out = []
    for i in range(n):
        r, c = divmod(i, cols)
        out.append(R(MARGIN_X + c * (w + GUTTER), y + r * (h + 24), w, h))
    return out


CARD2 = cards(2)
CARD3 = cards(3, rows=1)          # 360x456
CARD3x2 = cards(6)
CARD4 = cards(4, rows=2, h=216)   # 265x216 / 行

# kpi
KPI3 = [R(MARGIN_X + i * 380, Y_CONTENT, 360, 200) for i in range(3)]
KPI4 = [R(MARGIN_X + i * 285, Y_CONTENT, 265, 200) for i in range(4)]
KPI_LEAD = R(MARGIN_X, 416, CONTENT_W, 88)

# chart
CHART_BOX = R(MARGIN_X, Y_CONTENT, 720, Y_CONTENT_H)
CHART_FULL = R(MARGIN_X, Y_CONTENT, CONTENT_W, 416)
INSIGHT_RAIL = R(820, Y_CONTENT, 380, Y_CONTENT_H)
INSIGHT_ITEMS = [R(820, Y_CONTENT + i * 144, 380, 120) for i in range(3)]
SOURCE_BOX = R(MARGIN_X, 648, 900, 16)

# compare
CMP_L = R(MARGIN_X, Y_CONTENT, 550, Y_CONTENT_H)
CMP_R = R(650, Y_CONTENT, 550, Y_CONTENT_H)
CMP_DIVIDER = R(640, Y_CONTENT, 1, Y_CONTENT_H)

# end
END_QUOTE = R(112, 240, 760, 120)
END_NEXT = R(112, 400, 760, 120)
END_SIGN = R(112, 600, 760, 24)

# ============================================================
# 5. 图表几何（PIL 贴图，1x 坐标；渲染时整体 x2）
# ============================================================
CHART_W, CHART_H = 720, 456
CHART_LABEL_COL = 150     # 左侧类目标签列宽
CHART_VALUE_COL = 60      # 右侧数值标签列宽
CHART_PLOT_X0 = CHART_LABEL_COL
CHART_PLOT_X1 = CHART_W - CHART_VALUE_COL - 10
CHART_BAR_H = {5: 32, 8: 24}          # by 类目数上限
CHART_GAP_MIN = 12
CHART_MAX_CATS = 8

# 脑图
MAP_L0 = (240, 72)
MAP_L1 = (176, 56)
MAP_L2 = (152, 48)
MAP_DEPTH_GAP = 56
MAP_SIB_GAP = 20
MAP_MAX_L1, MAP_MAX_L2, MAP_MAX_NODES = 6, 4, 18

# 时间轴
TL_AXIS_Y = 412
TL_NODE_D = 12
TL_MAX, TL_MIN = 6, 3
TL_LABEL_W = 200

# ============================================================
# 6. 色彩工具
# ============================================================
def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def luminance(hex_color):
    def f(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = _rgb(hex_color)
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(fg, bg):
    a, b = luminance(fg), luminance(bg)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def check_palette(theme=None):
    """自检：主题内文字色 vs 背景是否全部达标。返回违规列表。"""
    theme = theme or LIGHT
    bad = []
    for key in ("text_1", "text_2", "text_3", "accent", "pos", "neg"):
        if key not in theme:
            continue
        r = contrast(theme[key], theme["bg"])
        need = 4.5
        if r < need:
            bad.append("%s %s on %s = %.2f < 4.5" % (key, theme[key], theme["bg"], r))
    return bad


# ============================================================
# 7. python-pptx 写入助手
# ============================================================
def emu(px):
    return int(round(px * EMU_PER_PX))


def _require_pptx():
    try:
        import pptx  # noqa: F401
        return True
    except ImportError:
        raise RuntimeError("需要 python-pptx：pip install python-pptx")


def set_cn_font(run, name=FONT_CN, bold=None, size_pt=None, color=None):
    """同时写 a:latin / a:ea / a:cs —— 不写 ea 中文会回落宋体（AI 味来源）。"""
    from pptx.oxml.ns import qn
    from pptx.dml.color import RGBColor
    from pptx.util import Pt

    run.font.name = name
    rPr = run._r.get_or_add_rPr()
    for tag in ("a:ea", "a:cs"):
        el = rPr.find(qn(tag))
        if el is None:
            el = rPr.makeelement(qn(tag), {})
            rPr.append(el)
        el.set("typeface", name)
    if bold is not None:
        run.font.bold = bold
    if size_pt is not None:
        run.font.size = Pt(size_pt)
    if color is not None:
        run.font.color.rgb = RGBColor.from_string(color.lstrip("#").upper())


def set_tracking(run, permille):
    """字距，单位 1/100 pt。中文标题用 0，数字 -200（-2%），英文标签 +800。"""
    run._r.get_or_add_rPr().set("spc", str(int(permille)))


def disable_shadow(shape):
    """add_shape 默认继承主题阴影/蓝色填充 —— 这是"模板填空感"第一来源。"""
    shape.shadow.inherit = False


def add_rect(slide, rect, fill=None, line=None, line_w=1.0, radius=8, name=None):
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.dml.color import RGBColor
    from pptx.util import Pt

    shape = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, emu(rect["x"]), emu(rect["y"]),
        emu(rect["w"]), emu(rect["h"]))
    if radius:
        shape.adjustments[0] = min(0.5, radius / float(min(rect["w"], rect["h"])))
    if fill:
        shape.fill.solid()
        shape.fill.fore_color.rgb = RGBColor.from_string(fill.lstrip("#").upper())
    else:
        shape.fill.background()
    if line:
        shape.line.color.rgb = RGBColor.from_string(line.lstrip("#").upper())
        shape.line.width = Pt(line_w)
    else:
        shape.line.fill.background()
    disable_shadow(shape)
    if name:
        shape.name = name
    return shape


def add_text(slide, rect, text, size=16, color="#3A4450", bold=False,
             align="left", line_spacing=1.4, anchor="top", name=None,
             font=FONT_CN, margins=(0, 0, 0, 0), tracking=None):
    from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
    from pptx.util import Pt
    from pptx.dml.color import RGBColor

    box = slide.shapes.add_textbox(emu(rect["x"]), emu(rect["y"]),
                                   emu(rect["w"]), emu(rect["h"]))
    tf = box.text_frame
    tf.word_wrap = True
    tf.auto_size = None
    tf.margin_left, tf.margin_right, tf.margin_top, tf.margin_bottom = [
        emu(m) for m in margins]
    tf.vertical_anchor = {"top": MSO_ANCHOR.TOP, "middle": MSO_ANCHOR.MIDDLE,
                          "bottom": MSO_ANCHOR.BOTTOM}[anchor]
    align_map = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER,
                 "right": PP_ALIGN.RIGHT, "justify": PP_ALIGN.JUSTIFY}
    for i, line in enumerate(text.split("\n")):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align_map[align]
        p.line_spacing = line_spacing
        p.space_before = Pt(0)
        p.space_after = Pt(0)
        run = p.add_run()
        run.text = line
        set_cn_font(run, font, bold, size, color)
        if tracking is not None:
            set_tracking(run, tracking)
    if name:
        box.name = name
    return box


def T(role, color_key="text_1", theme=None, align="left", bold=None):
    """快捷生成 add_text 的样式参数。T('page_title','text_1')"""
    theme = theme or LIGHT
    bold = bold if bold is not None else role in (
        "cover_title", "section_title", "page_title", "card_title", "section_num")
    return dict(size=TYPE[role], color=theme[color_key], bold=bold,
                align=align, line_spacing=LINE_SPACING.get(role, 1.4))


# ============================================================
# 8. 校验器
# ============================================================
def _px(v):
    return (v or 0) / float(EMU_PER_PX)


def _shape_rect(shape):
    return (_px(shape.left), _px(shape.top), _px(shape.width), _px(shape.height))


def _rgb_of(run):
    try:
        c = run.font.color
        if c and c.type is not None and c.rgb is not None:
            return "#" + str(c.rgb)
    except Exception:
        pass
    return None


def _iter_text_shapes(slide):
    for sh in slide.shapes:
        if getattr(sh, "has_text_frame", False) and sh.text_frame.text.strip():
            yield sh


def est_lines(text, width_px, size_pt):
    """中文近似：1 字宽 = 1 em = size_pt*4/3 px。"""
    per = max(1, int(width_px / (size_pt * 4.0 / 3.0)))
    n = 0
    for seg in text.split("\n"):
        n += max(1, int(math.ceil(len(seg) / float(per))))
    return n


def validate(prs, theme="light", exclusions=()):
    """对整份 deck 跑 10 条硬校验，返回问题列表（字符串）。"""
    th = DARK if theme == "dark" else LIGHT
    skip = set(exclusions)
    issues = []
    layouts = []
    prev_bg = None

    for idx, slide in enumerate(prs.slides, 1):
        tag = "P%02d" % idx
        sizes, chars, blocks = set(), 0, 0
        bg = th["bg"]
        dark_page = theme == "dark"

        for sh in slide.shapes:
            name = (sh.name or "")
            if name in skip:
                continue
            x, y, w, h = _shape_rect(sh)
            is_deco = name.startswith("deco_")

            # --- 1. 安全区 ---
            if not is_deco:
                if x < MARGIN_X - 1 or y < Y_TOP_SAFE - 1 or \
                        x + w > W - MARGIN_X + 1 or y + h > Y_BOTTOM_SAFE + 1:
                    issues.append("%s 安全区溢出 %s @ (%.0f,%.0f,%.0f,%.0f)"
                                  % (tag, name or sh.shape_type, x, y, w, h))

            # --- 8. 栅格对齐 ---
            if (name.startswith("card_") or name.startswith("blk_")):
                if min(abs(x - v) for v in ALLOWED_X) > 1:
                    issues.append("%s 左边缘未对齐栅格 %s x=%.0f" % (tag, name, x))
                if min(abs(w - v) for v in ALLOWED_W) > 1:
                    issues.append("%s 宽度不在跨列集合 %s w=%.0f" % (tag, name, w))

            if not getattr(sh, "has_text_frame", False):
                continue
            tf = sh.text_frame
            if not tf.text.strip():
                continue

            # --- 2/3. 字号与层级 ---
            for p in tf.paragraphs:
                for run in p.runs:
                    if not run.text.strip() or run.font.size is None:
                        continue
                    pt = run.font.size.pt
                    sizes.add(round(pt, 1))
                    if not is_deco:
                        if pt < 9:
                            issues.append("%s 字号 <9pt「%s」%.1fpt"
                                          % (tag, run.text[:12], pt))
                        elif pt < 16 and len(run.text) > 20:
                            issues.append("%s 正文疑似过小「%s」%.1fpt"
                                          % (tag, run.text[:12], pt))

            # --- 4. 溢出（估算）---
            max_pt = max([r.font.size.pt for p in tf.paragraphs for r in p.runs
                          if r.font.size] or [0])
            if max_pt:
                inner_w = w        # add_text 已把文本框四边距设为 0
                inner_h = h
                ls = tf.paragraphs[0].line_spacing or 1.4
                if isinstance(ls, float) and ls < 10:
                    need = est_lines(tf.text, inner_w, max_pt) * max_pt * ls * 4 / 3.0
                    if need > inner_h + 4 and not is_deco:
                        issues.append("%s 文本可能溢出 %s 需 %.0fpx / 有 %.0fpx"
                                      % (tag, name or "text", need, inner_h))

            # --- 6. 行距 ---
            ls = tf.paragraphs[0].line_spacing
            if isinstance(ls, float) and 1.01 < ls < 10:
                if max_pt and max_pt <= 16:
                    if not (1.30 <= ls <= 1.50):
                        issues.append("%s 正文行距异常 %.2f" % (tag, ls))
                elif max_pt and max_pt >= 28 and ls > 1.25:
                    issues.append("%s 标题行距过大 %.2f" % (tag, ls))

            # --- 7. 对比度 ---
            for p in tf.paragraphs:
                for run in p.runs:
                    fg = _rgb_of(run)
                    if not fg or run.font.size is None:
                        continue
                    pt = run.font.size.pt
                    big = pt >= 24 or (pt >= 19 and bool(run.font.bold))
                    need_ratio = 3.0 if big else 4.5
                    r = contrast(fg, bg)
                    if r + 1e-6 < need_ratio:
                        issues.append("%s 对比度不足 %.2f:1（%s on %s）「%s」"
                                      % (tag, r, fg, bg, run.text[:10]))

            chars += len(tf.text.replace("\n", ""))
            blocks += 1

        # --- 3. 层级比 ---
        srt = sorted(s for s in sizes if s >= 10)
        for a, b in zip(srt[::-1], srt[::-1][1:]):
            if a / b < 1.2 and not (b <= 10):
                issues.append("%s 层级比 %.2f/%.2f=%.2f < 1.2"
                              % (tag, a, b, a / b))

        # --- 5. 密度 ---
        if chars > 240:
            issues.append("%s 单页正文 %d 字 > 240" % (tag, chars))
        if blocks > 8:
            issues.append("%s 内容块 %d 个 > 8（观点+页脚+注释）" % (tag, blocks))

        # --- 10. 相邻页版式 ---
        layout = getattr(slide, "_layout_id", "?")
        layouts.append(layout)
        if len(layouts) > 1 and layouts[-2] == layout == "?":
            pass
        elif len(layouts) > 1 and layouts[-2] == layout:
            issues.append("%s 与上一页版式相同（%s）" % (tag, layout))

        if dark_page and prev_bg == "dark":
            issues.append("%s 连续深色页" % tag)
        prev_bg = "dark" if dark_page else "light"

    n = len(layouts)
    if n >= 8:
        kinds = len(set(layouts) - {"?"})
        if kinds < int(math.ceil(n * 0.5)):
            issues.append("版式多样性不足：%d 页仅 %d 种版式（需 >=%d）"
                          % (n, kinds, int(math.ceil(n * 0.5))))
    return issues


# ============================================================
# 9. 自检 demo
# ============================================================
def _demo():
    print("canvas      : %d x %d px  (%d x %d EMU)" % (W, H, SLIDE_W_EMU, SLIDE_H_EMU))
    print("content     : x %d..%d  w=%d, y %d..%d  h=%d"
          % (MARGIN_X, W - MARGIN_X, CONTENT_W, Y_CONTENT, Y_CONTENT + Y_CONTENT_H, Y_CONTENT_H))
    print("col_x       :", ALLOWED_X)
    print("span_w      :", ALLOWED_W)
    print("cards3      :", [(r["x"], r["w"]) for r in CARD3])
    print("cards4      :", [(r["x"], r["y"], r["w"]) for r in CARD4])
    print("palette L   :", "OK" if not check_palette(LIGHT) else check_palette(LIGHT))
    print("palette D   :", "OK" if not check_palette(DARK) else check_palette(DARK))
    print("chars/line  : 16pt in 360px -> %d" % (360 / (16 * 4 / 3)))
    print("est_lines   :", est_lines("回款率 92% 超目标 6pt，主要来自华北与华东两个大区"
                                     "的渠道结构调整与账期前置。", 336, 16))


if __name__ == "__main__":
    _demo()
