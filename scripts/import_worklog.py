"""把 工作记录.xlsx 的各个 sheet 解析成 SQL，输出到 out/ 目录。"""

import json
import re
from datetime import date, datetime, time
from pathlib import Path

from openpyxl import load_workbook

SRC = Path(r"<PROJECT_DIR>\工作记录_clean.xlsx")
OUT = Path(r"<PROJECT_DIR>\out")
OUT.mkdir(exist_ok=True)


def s(v):
    if v is None:
        return None
    if isinstance(v, (datetime, date, time)):
        return v.isoformat()
    t = str(v).strip()
    return t or None


def num(v):
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"-?\d+(\.\d+)?", str(v))
    return float(m.group()) if m else None


def d(v):
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    t = str(v).strip()
    m = re.match(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", t)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.match(r"(\d{1,2})[.月](\d{1,2})", t)
    if m:
        return f"2026-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    return None


def tm(v):
    if v is None:
        return None
    if isinstance(v, time):
        return v.strftime("%H:%M")
    if isinstance(v, datetime):
        return v.strftime("%H:%M")
    return str(v).strip() or None


def sql_lit(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        return str(v)
    return "'" + str(v).replace("'", "''") + "'"


def build_insert(table, cols, rows):
    if not rows:
        return ""
    lines = [f"-- {table}: {len(rows)} rows"]
    chunk = 200
    for i in range(0, len(rows), chunk):
        part = rows[i : i + chunk]
        values = ",\n  ".join("(" + ", ".join(sql_lit(r.get(c)) for c in cols) + ")" for r in part)
        lines.append(f"INSERT INTO {table} ({', '.join(cols)}) VALUES\n  {values};")
    return "\n".join(lines) + "\n"


wb = load_workbook(SRC, data_only=True)
stats = {}


def header_map(ws, header_rows, wanted):
    """按表头文字定位列号（支持两行表头）"""
    if isinstance(header_rows, int):
        header_rows = [header_rows]
    idx = {}
    for hr in header_rows:
        for cell in ws[hr]:
            if cell.value is None:
                continue
            label = str(cell.value).strip().replace("\n", "")
            if label not in idx:
                idx[label] = cell.column - 1
    out = {}
    for field, label in wanted.items():
        if label in idx:
            out[field] = idx[label]
    return out


def collect(ws, header_rows, wanted, start_col=0):
    cmap = header_map(ws, header_rows, wanted)
    start = (max(header_rows) if isinstance(header_rows, list) else header_rows) + 1
    rows = []
    for r in range(start, ws.max_row + 1):
        vals = [ws.cell(row=r, column=c + 1).value for c in range(0, ws.max_column)]
        item = {}
        for field, ci in cmap.items():
            item[field] = vals[ci] if ci < len(vals) else None
        if all(v is None or str(v).strip() == "" for v in item.values()):
            continue
        rows.append(item)
    return cmap, rows


# ---------------- 日常记录 ----------------
ws = wb["日常记录"]
wanted = {
    "work_date": "日期",
    "project": "项目",
    "content": "工作内容",
    "start_time": "起始时间",
    "difficulty": "难易程度",
    "urgency": "紧急程度",
    "plan_hours": "预计",
    "work_type": "工作类型",
    "actual_hours": "实际",
    "diff_hours": "实际vs预计",
    "file_note": "文件备注",
    "blocker_note": "干扰因素、解决备注",
    "rest_hours": "休息时间",
}
cmap, raw = collect(ws, 1, wanted)
daily = []
for it in raw:
    work_date = d(it.get("work_date"))
    content = s(it.get("content"))
    project = s(it.get("project"))
    # 项目和工作内容都为空的，是表里的空占位行，跳过
    if not project and not content:
        continue
    plan = num(it.get("plan_hours"))
    actual = num(it.get("actual_hours"))
    diff = num(it.get("diff_hours"))
    if diff is None and plan is not None and actual is not None:
        diff = round(actual - plan, 2)
    daily.append(
        {
            "user_id": 1,
            "user_name": "系统管理员",
            "work_date": work_date,
            "project": s(it.get("project")),
            "content": content,
            "start_time": tm(it.get("start_time")),
            "difficulty": s(it.get("difficulty")),
            "urgency": s(it.get("urgency")),
            "plan_hours": plan,
            "work_type": s(it.get("work_type")),
            "actual_hours": actual,
            "diff_hours": diff,
            "file_note": s(it.get("file_note")),
            "blocker_note": s(it.get("blocker_note")),
            "rest_hours": num(it.get("rest_hours")),
        }
    )
stats["daily"] = len(daily)

# ---------------- 维护项目 ----------------
ws = wb["维护项目"]
wanted = {
    "name": "维护项目名称",
    "local_path": "本地文件名称",
    "online_url": "线上地址",
    "svn_url": "svn地址",
    "nginx_conf": "测试服务器nginx文件地址",
    "remark": "备注",
    "attachment": "附件",
    "node_version": "node版本",
}
cmap, raw = collect(ws, 1, wanted)
maintains = []
for it in raw:
    name = s(it.get("name"))
    if not name:
        continue
    maintains.append(
        {
            "name": name,
            "local_path": s(it.get("local_path")),
            "online_url": s(it.get("online_url")),
            "svn_url": s(it.get("svn_url")),
            "nginx_conf": s(it.get("nginx_conf")),
            "node_version": s(it.get("node_version")),
            "status": "维护中",
            "remark": s(it.get("remark")),
            "attachment": s(it.get("attachment")),
        }
    )
stats["maintains"] = len(maintains)

# ---------------- 计划（三张表） ----------------
plan_sheets = [
    ("2026计划执行更改-实际执行", 2026, "学习计划"),
    ("2027计划", 2027, "学习计划"),
    ("2026个人计划", 2026, "个人计划"),
]
plans = []
plan_stat = {}
for sheet, year, category in plan_sheets:
    if sheet not in wb.sheetnames:
        continue
    ws = wb[sheet]
    # 表头在第 3 行
    wanted = {
        "month": "月份",
        "title": "计划",
        "node": "时间节点",
        "has_doc": "文档",
        "goal": "实现目标",
        "result": "实现结果",
        "finish_date": "实现日期",
        "hours": "实际用时",
        "difficulty": "难度",
        "doc_url": "文档地址",
        "remark": "备注（资源/风险）",
    }
    cmap, raw = collect(ws, [2, 3], wanted)
    if "month" not in cmap:
        # 2027 的表头里可能有“时间节点估算”
        wanted["node"] = "时间节点估算"
        cmap, raw = collect(ws, [2, 3], wanted)
    cnt = 0
    last_month = None
    for it in raw:
        title = s(it.get("title"))
        if not title:
            continue
        m = num(it.get("month"))
        if m is not None:
            last_month = int(m)
        plans.append(
            {
                "year": year,
                "month": last_month,
                "category": category,
                "title": title[:480],
                "node_estimate": s(it.get("node")),
                "has_doc": bool(num(it.get("has_doc")) or 0),
                "goal": s(it.get("goal")),
                "result": s(it.get("result")) or "未开始",
                "finish_date": d(it.get("finish_date")),
                "actual_hours": num(it.get("hours")) or 0,
                "difficulty": s(it.get("difficulty")),
                "doc_url": s(it.get("doc_url")),
                "remark": s(it.get("remark")),
            }
        )
        cnt += 1
    plan_stat[sheet] = cnt
stats["plans"] = len(plans)
stats["plan_sheets"] = plan_stat

# ---------------- 工作问题 ----------------
ws = wb["工作问题"]
wanted = {
    "category": "类别维度",
    "title": "核心问题",
    "root_cause": "根本原因",
    "measure": "整改措施",
    "effect": "整改效果",
    "target": "量化目标",
    "remark": "备注（资源/风险）",
}
cmap, raw = collect(ws, [2, 3], wanted)
issues = []
for it in raw:
    title = s(it.get("title"))
    if not title:
        continue
    effect = s(it.get("effect")) or ""
    if "已解决" in effect:
        status = "已解决"
    elif "部分" in effect:
        status = "处理中"
    elif "未解决" in effect:
        status = "处理中"
    else:
        status = "待处理"
    issues.append(
        {
            "title": title[:480],
            "category": s(it.get("category")) or "问题复盘",
            "severity": "一般",
            "status": status,
            "project": None,
            "reporter": None,
            "assignee": "刘世豪",
            "found_date": "2025-01-01",
            "root_cause": s(it.get("root_cause")),
            "measure": s(it.get("measure")),
            "effect": s(it.get("effect")),
            "target": s(it.get("target")),
            "remark": s(it.get("remark")),
        }
    )

# ---------------- 需求记录 ----------------
ws = wb["需求记录（新增需求）"]
wanted = {"project": "项目2", "title": "需求", "found_date": "开始时间", "fix_date": "结束时间", "severity": "等级"}
cmap, raw = collect(ws, 1, wanted)
req_cnt = 0
for it in raw:
    title = s(it.get("title"))
    if not title:
        continue
    issues.append(
        {
            "title": title[:480],
            "category": "需求",
            "severity": "一般",
            "status": "待处理",
            "project": s(it.get("project")),
            "reporter": None,
            "assignee": "刘世豪",
            "found_date": d(it.get("found_date")),
            "fix_date": d(it.get("fix_date")),
            "root_cause": None,
            "measure": None,
            "effect": None,
            "target": None,
            "remark": None,
        }
    )
    req_cnt += 1
stats["issues"] = len(issues)
stats["issues_from_req"] = req_cnt

# ---------------- 学习明细 ----------------
ws = wb["Solidtime学习明细"]
wanted = {
    "month": "月份",
    "title": "计划",
    "node": "时间节点",
    "goal": "实现目标",
    "result": "实现结果",
    "difficulty": "难度",
    "doc_url": "文档地址",
}
cmap, raw = collect(ws, [1, 2], wanted)
print("studies cmap:", cmap)
studies = []
for it in raw:
    title = s(it.get("title"))
    if not title:
        continue
    result = s(it.get("result")) or ""
    progress = 100 if "完成" in result and "未" not in result else (50 if "进行" in result else 0)
    m = num(it.get("month"))
    study_date = f"2026-{int(m):02d}-01" if m else "2026-01-01"
    studies.append(
        {
            "user_id": 1,
            "study_date": study_date,
            "title": title[:480],
            "category": "Solidtime",
            "source": "文档",
            "hours": 0,
            "progress": progress,
            "doc_url": s(it.get("doc_url")),
            "remark": (
                f"结果：{result or '-'}；难度：{s(it.get('difficulty')) or '-'}；"
                f"时间节点：{s(it.get('node')) or '-'}；目标：{s(it.get('goal')) or '-'}"
            ),
        }
    )
stats["studies"] = len(studies)

# ---------------- 生成 SQL ----------------
sql_parts = ["BEGIN;\n"]
sql_parts.append("DELETE FROM biz_plan;")  # 计划表重导
sql_parts.append("DELETE FROM biz_issue;")
sql_parts.append("DELETE FROM biz_study;")
sql_parts.append("DELETE FROM biz_daily;")
sql_parts.append("DELETE FROM biz_maintain;\n")

sql_parts.append(
    build_insert(
        "biz_daily",
        [
            "user_id", "user_name", "work_date", "project", "content", "start_time",
            "difficulty", "urgency", "plan_hours", "work_type", "actual_hours",
            "diff_hours", "file_note", "blocker_note", "rest_hours",
        ],
        daily,
    )
)
sql_parts.append(
    build_insert(
        "biz_maintain",
        ["name", "local_path", "online_url", "svn_url", "nginx_conf", "node_version", "status", "remark", "attachment"],
        maintains,
    )
)
sql_parts.append(
    build_insert(
        "biz_plan",
        ["year", "month", "category", "title", "node_estimate", "has_doc", "goal", "result", "finish_date", "actual_hours", "difficulty", "doc_url", "remark"],
        plans,
    )
)
sql_parts.append(
    build_insert(
        "biz_issue",
        ["title", "category", "severity", "status", "project", "reporter", "assignee", "found_date", "fix_date", "root_cause", "measure", "effect", "target", "remark"],
        issues,
    )
)
sql_parts.append(
    build_insert(
        "biz_study",
        ["user_id", "study_date", "title", "category", "source", "hours", "progress", "doc_url", "remark"],
        studies,
    )
)
sql_parts.append("COMMIT;\n")

(OUT / "import_worklog.sql").write_text("".join(sql_parts), encoding="utf-8")
(OUT / "import_stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")

print(json.dumps(stats, ensure_ascii=False, indent=2))
print("SQL size:", (OUT / "import_worklog.sql").stat().st_size)
print("\n--- daily 样例 ---")
for r in daily[:3]:
    print(r)
print("\n--- plan 样例 ---")
for r in plans[:3]:
    print(r)
print("\n--- issue 样例 ---")
for r in issues[:3]:
    print(r)
