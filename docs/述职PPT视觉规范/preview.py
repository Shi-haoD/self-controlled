# -*- coding: utf-8 -*-
"""preview.py —— 把 visual-spec.md 的关键数值渲染成一张可核对的图（visual_spec.png）"""
import os
import sys
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import deck_spec as S

FONT = r"C:\Windows\Fonts\msyh.ttc"
FONT_B = r"C:\Windows\Fonts\msyhbd.ttc"
W = 1720
BG, INK, INK2, INK3, WHITE = "#F2F4F7", "#16202B", "#4A5563", "#7A8494", "#FFFFFF"
ACCENT = S.LIGHT["accent"]

_cache = {}


def f(sz, bold=False):
    k = (sz, bold)
    if k not in _cache:
        _cache[k] = ImageFont.truetype(FONT_B if bold else FONT, sz)
    return _cache[k]


img = Image.new("RGB", (W, 1900), BG)
d = ImageDraw.Draw(img)


def text(x, y, s, sz=18, bold=False, color=INK, anchor="la"):
    d.text((x, y), s, font=f(sz, bold), fill=color, anchor=anchor)


def card(x, y, w, h, fill=WHITE, r=14, outline=None):
    d.rounded_rectangle([x, y, x + w, y + h], radius=r, fill=fill, outline=outline, width=1)


def section(y, num, title, sub=""):
    d.rectangle([60, y + 3, 66, y + 38], fill=ACCENT)
    text(80, y, "%s  %s" % (num, title), 26, True, INK)
    tw = d.textlength("%s  %s" % (num, title), font=f(26, True))
    if sub:
        text(80 + tw + 18, y + 9, sub, 15, False, INK3)
    return y + 46


# ============================== header
text(60, 40, "述职 PPT 视觉与信息设计规范  v1.0", 40, True, INK)
text(60, 94, "画布 1280×720 px（13.333×7.5 in）· 1 px = 9525 EMU = 0.75 pt · 12 列栅格（列 75 / 槽 20 / 边距 80）· 内容区 1120×456 · 正文 16pt / 注释 10pt",
     16, False, INK2)
d.line([60, 132, 1660, 132], fill="#D8DFE8", width=1)

# ============================== A. 栅格
cur = section(154, "A", "栅格与纵向分区",
              "标题带 48–108 · 结论句 112–156 · 分隔线 160 · 内容区 184–640 · 页脚 656–696")
GS = 0.5
gx, gy = 60, cur
gw, gh = int(S.W * GS), int(S.H * GS)
card(gx - 12, gy - 12, gw + 24, gh + 24)
d.rectangle([gx, gy, gx + gw, gy + gh], fill=WHITE)

# 内容区底 + 列条纹
d.rectangle([gx + int(S.MARGIN_X * GS), gy + int(S.Y_CONTENT * GS),
             gx + int((S.W - S.MARGIN_X) * GS), gy + int((S.Y_CONTENT + S.Y_CONTENT_H) * GS)],
            fill="#F7FAFF")
for i in range(12):
    if i % 2:
        continue
    x = gx + int(S.col_x(i) * GS)
    d.rectangle([x, gy + int(S.Y_CONTENT * GS), x + int(S.COL_W * GS),
                 gy + int((S.Y_CONTENT + S.Y_CONTENT_H) * GS)], fill="#E1E9FB")

# 分区带
d.rectangle([gx, gy, gx + gw, gy + int(48 * GS)], fill="#FAFBFC")
d.rectangle([gx, gy + int(48 * GS), gx + gw, gy + int(108 * GS)], fill="#FFF6E6")
d.rectangle([gx, gy + int(112 * GS), gx + gw, gy + int(156 * GS)], fill="#FFF6E6")
d.rectangle([gx, gy + int(160 * GS), gx + gw, gy + int(161 * GS)], fill="#D97706")
d.rectangle([gx, gy + int(656 * GS), gx + gw, gy + int(696 * GS)], fill="#FAFBFC")

# 3 卡
for r in S.CARD3:
    d.rounded_rectangle([gx + r["x"] * GS, gy + r["y"] * GS,
                         gx + (r["x"] + r["w"]) * GS, gy + (r["y"] + r["h"]) * GS],
                        radius=6, fill=WHITE, outline="#9DB3F0", width=2)

text(gx + int(84 * GS), gy + int(184 * GS) - 15, "x=80, y=184", 12, False, INK3)
text(gx + int(1196 * GS), gy + int(640 * GS) + 3, "x=1200, y=640", 12, False, INK3, "ra")
text(gx, gy + gh + 12, "3 卡：360×456 @ x=80/460/840，间距恒 20 · 列起点 80 + 95k", 14, False, INK2)

tx = gx + gw + 46
text(tx, cur, "纵向分区", 19, True, INK)
rows = [("上空", "0–48", "不放元素", "#FAFBFC"), ("标题带", "48–108", "32pt，单行 ≤18 字", "#FFF6E6"),
        ("结论句", "112–156", "24pt，单行 ≤34 字", "#FFF6E6"),
        ("分隔线", "160", "宽 1120，1px", "#D97706"), ("内容区", "184–640", "456 高", "#F7FAFF"),
        ("页脚", "656–696", "10pt / 页码", "#FAFBFC")]
yy = cur + 42
for a, b, c, col in rows:
    d.rounded_rectangle([tx, yy + 4, tx + 12, yy + 16], radius=2, fill=col, outline="#D8DFE8")
    text(tx + 22, yy, a, 15, True, INK)
    text(tx + 92, yy, b, 15, False, ACCENT)
    text(tx + 196, yy, c, 14, False, INK3)
    yy += 31
text(tx, yy + 16, "列起点", 14, True, INK3)
text(tx, yy + 38, "80 175 270 365 460 555 650 745 840 935 1030 1125", 14, False, INK2)
text(tx, yy + 64, "跨列宽  w = 95m − 20 → 265 / 360 / 550 / 1120", 14, False, INK2)

cur = gy + gh + 62

# ============================== B. 版式缩略
cur = section(cur, "B", "七类页面 + 三个特殊版式",
              "所有矩形都落在 A 的栅格上；相邻页版式必须不同；12 页 ≥ 6 种")
WS = 300.0 / 1280.0
cw, ch = 300, int(720 * WS)
gapx, gapy = 24, 64

CARDW = WHITE
T1, T2, T3 = "#16202B", "#8A94A8", "#C9D2DE"
AC, TINT, LINE, BGALT, MUTED = ACCENT, "#EAF0FF", "#E4E9F0", "#F5F7FA", S.SERIES_MUTED_LIGHT


def wf(ox, oy, items, title, meta):
    card(ox - 6, oy - 6, cw + 12, ch + 40)
    for it in items:
        r = it[0]
        fill = it[1]
        rad = it[2] if len(it) > 2 else 3
        outline = it[3] if len(it) > 3 else None
        d.rounded_rectangle([ox + r[0] * WS, oy + r[1] * WS,
                             ox + (r[0] + r[2]) * WS, oy + (r[1] + r[3]) * WS],
                            radius=rad, fill=fill, outline=outline,
                            width=1 if outline else 0)
    text(ox, oy + ch + 8, title, 16, True, INK)
    tw = d.textlength(title, font=f(16, True))
    text(ox + tw + 8, oy + ch + 9, meta, 13, False, INK3)


# 1 cover
it_cover = [((112, 208, 48, 4), AC, 0), ((112, 232, 620, 46), T1), ((112, 290, 430, 46), T1),
            ((112, 418, 520, 18), T2), ((112, 470, 380, 18), T2), ((112, 560, 340, 13), T3)]
# 2 toc
it_toc = [((80, 48, 260, 24), T1), ((560, 52, 120, 14), T2)]
for r in S.TOC_ITEMS:
    it_toc += [((r["x"], r["y"], 34, 22), AC), ((r["x"] + 56, r["y"], 190, 15), T1),
               ((r["x"] + 56, r["y"] + 28, 300, 9), T3),
               ((r["x"], r["y"] + r["h"] - 3, r["w"], 1), LINE, 0)]
# 3 section
it_sec = [((80, 158, 210, 120), "#E3EAFB"), ((112, 352, 430, 36), T1),
          ((112, 428, 480, 13), T3), ((1024, 0, 256, 720), TINT, 0)]
# 4 cards3
it_c3 = [((80, 52, 420, 26), T1), ((80, 118, 620, 15), "#8FA6E8"), ((80, 160, 1120, 1), LINE, 0)]
for r in S.CARD3:
    it_c3 += [((r["x"], r["y"], r["w"], r["h"]), WHITE, 6, LINE),
              ((r["x"] + 24, r["y"] + 24, 26, 26), AC),
              ((r["x"] + 24, r["y"] + 74, 210, 14), T1)]
    it_c3 += [((r["x"] + 24, r["y"] + 110 + i * 26, 300 if i < 2 else 190, 10), T3) for i in range(3)]
    it_c3 += [((r["x"] + 24, r["y"] + r["h"] - 30, 90, 10), "#B9C4D6")]
# 5 kpi
it_kpi = [((80, 52, 420, 26), T1), ((80, 160, 1120, 1), LINE, 0)]
for r in S.KPI3:
    it_kpi += [((r["x"], r["y"], r["w"], r["h"]), WHITE, 6, LINE),
               ((r["x"] + 24, r["y"] + 40, 150, 34), AC),
               ((r["x"] + 176, r["y"] + 54, 26, 14), T2),
               ((r["x"] + 24, r["y"] + 112, 170, 10), T3),
               ((r["x"] + 24, r["y"] + 148, 86, 10), "#7FBFA8")]
it_kpi += [((80, 432, 940, 17), T1)]
# 6 chart
it_ch = [((80, 52, 460, 26), T1), ((80, 160, 1120, 1), LINE, 0),
         ((80, 184, 720, 456), WHITE, 6, LINE)]
for i in range(6):
    by = 184 + 46 + i * 66
    it_ch.append(((150, by + 7, 120, 9), T3))
    it_ch.append(((282, by, [430, 372, 306, 250, 186, 128][i], 26), AC if i == 0 else MUTED))
    it_ch.append(((282 + [430, 372, 306, 250, 186, 128][i] + 8, by + 6, 30, 12), T2))
it_ch.append(((150, 636, 510, 1), T3))
for r in S.INSIGHT_ITEMS:
    it_ch += [((r["x"], r["y"], r["w"], 11), T1), ((r["x"], r["y"] + 32, r["w"], 8), T3),
              ((r["x"], r["y"] + 48, int(r["w"] * 0.82), 8), T3)]
# 7 compare
it_cmp = [((80, 52, 400, 26), T1), ((80, 160, 1120, 1), LINE, 0),
          ((80, 184, 550, 456), TINT, 6), ((650, 184, 550, 456), BGALT, 6),
          ((640, 184, 1, 456), "#C9D2DE", 0),
          ((104, 206, 130, 16), T1), ((674, 206, 130, 16), T1)]
for i in range(4):
    it_cmp += [((104, 276 + i * 92, 380, 10), T1), ((674, 276 + i * 92, 380, 10), T2),
               ((80, 340 + i * 92, 550, 1), LINE, 0), ((650, 340 + i * 92, 550, 1), LINE, 0)]
# 8 mindmap
it_mm = [((80, 52, 400, 26), T1), ((80, 160, 1120, 1), LINE, 0)]
CX, CY = 640, 412
it_mm.append(((CX - 120, CY - 36, 240, 72), AC, 6))
for side in (-1, 1):
    for k, cyy in enumerate([CY - 118, CY - 28, CY + 62]):
        nx = CX + side * 176 if side > 0 else CX - 176 - 176
        it_mm.append(((nx, cyy, 176, 56), TINT, 6))
        ex = CX + side * 120
        midx = CX + side * 148
        it_mm.append(((min(ex, midx), CY - 1, 28, 2), "#C9D2DE", 0))
        it_mm.append(((midx - 1, min(CY, cyy), 2, abs(cyy - CY)), "#C9D2DE", 0))
        it_mm.append(((midx if side > 0 else nx + 176, cyy + 27, 28, 2), "#C9D2DE", 0))
        it_mm += [((nx + 22, cyy + 12, 104, 11), T1), ((nx + 22, cyy + 32, 74, 9), T3)]
# 9 timeline
it_tl = [((80, 52, 380, 26), T1), ((80, 160, 1120, 1), LINE, 0),
         ((80, S.TL_AXIS_Y - 1, 1120, 2), "#C9D2DE", 0)]
xs = [104, 330, 580, 830, 1070]
for i, x in enumerate(xs):
    it_tl.append(((x - 6, S.TL_AXIS_Y - 6, 12, 12), AC, 6))
    top = i % 2 == 0
    ly = 292 if top else 440
    it_tl += [((x - 46, ly, 92, 11), AC), ((x - 98, ly + 22, 196, 15), T1),
              ((x - 98, ly + 46, 168, 9), T3), ((x - 98, ly + 60, 132, 9), T3)]
# 10 end
it_end = [((112, 240, 700, 42), T1), ((112, 292, 500, 42), T1),
          ((112, 402, 560, 13), T3), ((112, 428, 440, 13), T3), ((112, 600, 300, 11), T3)]

COLS = [("封面 cover", "大标题左对齐·右留白", it_cover),
        ("目录 toc", "2×3 项 550×132", it_toc),
        ("章节 section", "只有 3 个元素", it_sec),
        ("要点卡 cards3", "360×456 工作马", it_c3),
        ("数据概览 kpi", "3×360×200 大数字", it_kpi),
        ("图表 chart", "720 图 + 380 洞察", it_ch),
        ("对比 compare", "550+550 中缝 1px", it_cmp),
        ("脑图 mindmap", "L0 240×72 ≤18 节点", it_mm),
        ("时间轴 timeline", "等比定位·上下交替", it_tl),
        ("结尾 end", "结论 + 下一步", it_end)]

for i, (title, meta, items) in enumerate(COLS):
    r, c = divmod(i, 5)
    ox = 66 + c * (cw + gapx)
    oy = cur + r * (ch + gapy)
    wf(ox, oy, items, title, meta)

cur = cur + 2 * (ch + gapy) - 6

# ============================== C. 字号
cur = section(cur, "C", "字号层级与行距",
              "相邻层级比 ≥1.2：32/24=1.33 · 24/20=1.20 · 20/16=1.25 · 16/13=1.23 · 13/10=1.30")
card(60, cur, 1600, 302)
specs = [("封面主标题", 54, 1.15, "≤20 字"), ("页面标题", 32, 1.20, "≤18 字，单行"),
         ("结论句", 24, 1.35, "≤34 字，单行"), ("卡片标题", 20, 1.30, "≤12 字"),
         ("正文", 16, 1.40, "16pt 是硬下限"), ("注释 / 页码", 10, 1.25, "≥9pt")]
yy = cur + 16
for name, pt, ls, note in specs:
    px = int(round(pt * 4 / 3))
    text(88, yy + 2, name, 14, True, INK3)
    text(212, yy + 2, "%dpt / %dpx" % (pt, px), 14, False, ACCENT)
    show = px
    text(372, yy + (6 if px < 44 else 0), "回款率 92%，超目标 6pt", show, pt >= 18, INK)
    text(1290, yy + 2, "行距 %.2f ｜ %s" % (ls, note), 13, False, INK2)
    yy += max(px + 6, 38)
cur += 302 + 28

# ============================== D. 配色
cur = section(cur, "D", "两套配色", "对比度为 WCAG 相对亮度实算；正文 ≥4.5:1，大字号与信息性图形 ≥3:1")
for i, (name, th) in enumerate([("浅色 light　默认主题", S.LIGHT),
                                ("深色 dark　封面 / 章节 / 金句页", S.DARK)]):
    bx = 60 + i * 812
    card(bx, cur, 788, 216)
    text(bx + 24, cur + 14, name, 17, True, INK)
    keys = [k for k in ("bg", "bg_alt", "card", "line", "text_1", "text_2",
                        "text_3", "accent", "pos", "neg") if k in th]
    for j, k in enumerate(keys):
        sx = bx + 24 + (j % 5) * 152
        sy = cur + 50 + (j // 5) * 84
        d.rounded_rectangle([sx, sy, sx + 58, sy + 54], radius=8, fill=th[k], outline="#D8DFE8")
        text(sx, sy + 56, k, 12, False, INK3)
        text(sx, sy + 71, th[k], 13, True, INK)

cur += 216 + 26
text(60, cur, "完整规则：visual-spec.md　｜　可执行常量 / 版式矩形 / 10 条自动校验：deck_spec.py　｜　本图：visual_spec.png",
     15, False, INK2)
cur += 56

img = img.crop((0, 0, W, min(int(cur), 1900)))
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "visual_spec.png")
img.save(out, optimize=True)
print("saved", out, img.size)
