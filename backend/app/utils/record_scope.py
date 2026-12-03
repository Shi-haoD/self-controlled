"""工作记录口径：区分「工作记录」与「纯休息行」。

biz_daily 同时承载工作记录和休息记录（自动化补录、Excel 导入或手填）。
全站「记录条数」统一只统计工作记录；「休息时长 / 休息天数」仍按全部行统计。

纯休息行定义（与业务口径一致）：rest_hours > 0 且 content 为空。
有工作内容（哪怕同时请了半天假）的行仍算工作记录。
"""

from sqlalchemy import and_, func, or_


def is_rest_only(row) -> bool:
    """对象版：判断一行 BizDaily 是否纯休息行（rest_hours > 0 且 content 为空）。"""
    rest_hours = getattr(row, "rest_hours", None)
    content = (getattr(row, "content", "") or "").strip()
    try:
        return float(rest_hours or 0) > 0 and not content
    except (TypeError, ValueError):
        return False


def is_work_record(row) -> bool:
    """对象版：该行是否计入「记录数」（即非纯休息行）。"""
    return not is_rest_only(row)


def work_record_clause(model):
    """SQL 版：工作记录条件，可直接用于 filter / 聚合。

    与 is_rest_only 保持同一口径；显式覆盖 rest_hours 为 NULL 的情况，
    避免 NOT(...) 在 SQL 三值逻辑下把 NULL 行漏掉。
    """
    return or_(
        model.rest_hours.is_(None),
        model.rest_hours <= 0,
        and_(model.content.isnot(None), func.trim(model.content) != ""),
    )
