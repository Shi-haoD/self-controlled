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


LEAVE_KEYWORD = "请假"


def is_leave(row) -> bool:
    """该休息行是否属于「请假」（rest_type 含「请假」）。"""
    return LEAVE_KEYWORD in (getattr(row, "rest_type", "") or "")


def sum_rest_hours(rows):
    """拆分休息小时：返回 (非请假休息小时, 请假小时)，均保留 1 位小数。

    「休息天数」只统计双休/法定节假日/补班/单休等，请假单独一列，避免半天假
    被同时算进休息天数和请假天数（此前的重复计算问题）。
    """
    rest = 0.0
    leave = 0.0
    for r in rows:
        try:
            h = float(getattr(r, "rest_hours", 0) or 0)
        except (TypeError, ValueError):
            h = 0.0
        if h <= 0:
            continue
        if is_leave(r):
            leave += h
        else:
            rest += h
    return round(rest, 1), round(leave, 1)
