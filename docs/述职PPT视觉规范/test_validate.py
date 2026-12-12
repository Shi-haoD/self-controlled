# -*- coding: utf-8 -*-
"""test_validate.py —— 不依赖 python-pptx，用桩对象验证 validate() 的判定逻辑。

运行：python test_validate.py
预期：坏页被逐条命中，好页零告警。
"""
import deck_spec as S


class Color(object):
    def __init__(self, rgb=None):
        self.type = "rgb" if rgb else None
        self.rgb = rgb


class Font(object):
    def __init__(self, pt, color, bold=False):
        self.size = type("Pt", (), {"pt": pt})()
        self.color = Color(color)
        self.bold = bold


class Run(object):
    def __init__(self, text, pt, color, bold=False):
        self.text = text
        self.font = Font(pt, color, bold)


class Para(object):
    def __init__(self, runs, line_spacing=1.4):
        self.runs = runs
        self.line_spacing = line_spacing


class TF(object):
    def __init__(self, paras):
        self.paragraphs = paras

    @property
    def text(self):
        return "\n".join("".join(r.text for r in p.runs) for p in self.paragraphs)


class Shape(object):
    def __init__(self, name, rect, tf=None, shape_type="AUTO_SHAPE"):
        self.name = name
        self.left, self.top, self.width, self.height = [int(v * S.EMU_PER_PX) for v in rect]
        self.has_text_frame = tf is not None
        self.text_frame = tf or TF([])
        self.shape_type = shape_type


class Slide(object):
    _layout_id = "?"

    def __init__(self, shapes, layout="cards3"):
        self.shapes = shapes
        slide = self
        self._layout_id = layout
        Slide._layout_id = layout


class Prs(object):
    def __init__(self, slides):
        self.slides = slides


def _r(text, pt, color, bold=False, ls=1.4):
    return Shape("txt", (80, 184, 1120, 60), TF([Para([Run(text, pt, color, bold)], ls)]))


def good_slide():
    return Slide([
        Shape("txt", (80, 48, 1120, 60), TF([Para([Run("回款率 92%，超目标 6pt", 32,
                                                        "16202B", True)], 1.2)])),
        Shape("txt", (80, 112, 1120, 44), TF([Para([Run("华北与华东两个大区渠道结构调整完成，"
                                                       "账期前置落地。", 24, "3A4450")], 1.35)])),
        Shape("card_1", (80, 184, 360, 456), TF([Para([Run("渠道结构", 20, "16202B", True)], 1.3),
                                                 Para([Run("新增 12 家一级代理，占比 38%", 16,
                                                           "3A4450")], 1.4)])),
        Shape("card_2", (460, 184, 360, 456), TF([Para([Run("账期前置", 20, "16202B", True)], 1.3),
                                                  Para([Run("回款周期 45 天降至 32 天", 16,
                                                            "3A4450")], 1.4)])),
        Shape("card_3", (840, 184, 360, 456), TF([Para([Run("组织效率", 20, "16202B", True)], 1.3),
                                                  Para([Run("人均单产提升 18%", 16, "3A4450")], 1.4)])),
        Shape("deco_glow", (900, 600, 400, 200)),
    ], layout="cards3")


def bad_slide():
    return Slide([
        # 标题 18pt（层级比不够）、颜色 #B5B5B5（对比度不足）
        Shape("txt", (30, 20, 1200, 60), TF([Para([Run("工作概述与相关情况说明如下若干条", 18,
                                                        "B5B5B5")], 1.0)])),
        # 卡片左边缘 84（未对齐），宽 350（不在跨列集合）
        Shape("card_x", (84, 184, 350, 456), TF([Para([Run("内容要点", 16, "3A4450")], 1.9)])),
        # 页码 8pt（低于下限）
        Shape("txt", (1140, 700, 60, 20), TF([Para([Run("12", 8, "5F6772")], 1.25)])),
        # 正文长文本挤在 120px 高框里（溢出）
        Shape("txt", (80, 400, 300, 120), TF([Para([Run("这是一段明显过长的说明文字，用来触发文本溢出检查。"
                                                        "它远远超过容器高度所能容纳的行数。", 16, "3A4450")], 1.4)])),
    ], layout="cards3")


def main():
    print("== palette ==")
    print(" light:", S.check_palette(S.LIGHT) or "OK")
    print(" dark :", S.check_palette(S.DARK) or "OK")

    print("\n== good slide ==")
    issues = S.validate(Prs([good_slide()]), theme="light")
    print(" %d issues" % len(issues))
    for i in issues:
        print("   -", i)

    print("\n== bad slide ==")
    issues = S.validate(Prs([bad_slide()]), theme="light")
    print(" %d issues" % len(issues))
    for i in issues:
        print("   -", i)

    print("\n== adjacent layout repeat ==")
    a, b = good_slide(), good_slide()
    print(" ", S.validate(Prs([a, b]), theme="light") or "none")


if __name__ == "__main__":
    main()
