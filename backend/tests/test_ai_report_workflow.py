"""Regression tests for R5 report quality gates and frozen-data digest."""
import json
from app.api.v1 import octop_ppt as octop
from app.services import ai_report_workflow as rwf


def _sample_outline():
    return {"title": "2026 月报", "sections": [
        {"title": "本月概览", "purpose": "概述", "targetChars": 400, "requiredData": [], "dataKeywords": []},
        {"title": "项目进展", "purpose": "进展", "targetChars": 400, "requiredData": [], "dataKeywords": []},
        {"title": "下月计划", "purpose": "计划", "targetChars": 400, "requiredData": [], "dataKeywords": []},
    ]}


def _sample_data_slice():
    return {"text": "总工时1772.0；项目A524.0；项目B99.5；项目数39；已完成3个；2026-07；22.0；16.0；255.0；248.0；84.5；84.0；32.5", "sources": ["关键指标"]}


def test_numeric_traceability_accepts_verifiable_arithmetic_and_rejects_invented_value():
    outline = _sample_outline()
    policy = rwf.quality_policy("monthly")
    slices = [_sample_data_slice() for _ in outline["sections"]]
    text = (
        "## 本月概览\n\n"
        "总工时 1772.0 小时，项目 A 524.0 小时，剩余项目 1248.0 小时；项目 A 比 B 多 424.5 小时。"
        "共 39 个项目，已完成 3 个，还剩 36 个。2026 年 7 月记录了 22.0 与 16.0 的构成，合计 38.0。"
        "另有 84.5 与 84.0 合计 168.5，255.0 与 248.0 合计 503.0，39 与 32.5 合计 71.5。"
    )
    drafts = [{"title": s["title"], "text": text, "citations": ["关键指标"]} for s in outline["sections"]]
    markdown = rwf.compose_report_markdown(outline, drafts)
    det = rwf.deterministic_checks(outline, drafts, markdown, policy, slices, "按大纲写月报")
    numeric = next(c for c in det["checks"] if c["key"] == "numeric_traceability")
    assert numeric["passed"] is True, numeric
    assert "1248.0" in det["derivedNumbers"] and "36" in det["derivedNumbers"]
    assert "7" not in det["derivedNumbers"]  # 07 in frozen data and 7 in prose are the same direct value

    bad = [{"title": s["title"], "text": text + " 另需 9999 小时。", "citations": ["关键指标"]} for s in outline["sections"]]
    bad_md = rwf.compose_report_markdown(outline, bad)
    bad_det = rwf.deterministic_checks(outline, bad, bad_md, policy, slices, "按大纲写月报")
    bad_numeric = next(c for c in bad_det["checks"] if c["key"] == "numeric_traceability")
    assert bad_numeric["passed"] is False and "9999" in bad_numeric["detail"]


def test_review_prompt_includes_authoritative_frozen_data_and_stops_false_requirements():
    outline = _sample_outline()
    policy = rwf.quality_policy("monthly")
    drafts = [{"title": s["title"], "text": "## %s\n\n正文" % s["title"], "citations": []} for s in outline["sections"]]
    msgs = rwf.build_review_messages(outline, "## 本月概览", drafts, policy, source_data="SOURCE-ONLY-987 状态=已完成")
    content = msgs[-1]["content"]
    assert "SOURCE-ONLY-987" in content and "状态=已完成" in content
    assert "唯一权威事实来源" in content and "以冻结数据为准" in content
    assert "数据未提供的指标" in content and "不要要求编造" in content
    assert "简单加减" in content


def test_digest_lists_every_ledger_row_without_truncating_status(monkeypatch):
    from app.api.v1 import dataset
    rows = []
    for i in range(32):
        status = "待处理" if i < 5 else ("处理中" if i == 5 else "已完成")
        rows.append({"日期": "2026-12-%02d" % (i + 1), "项目": "项目%02d" % i,
                     "事项": ("长事项" * 40) if i == 4 else "事项%02d" % i,
                     "类型": "功能", "紧急度": "高", "状态": status,
                     "来源": "self-controlled-learning-record-%02d" % i})
    data = {"rows": rows, "rowCount": 32, "truncated": False, "digest": {"total": 32, "byStatus": {"已完成": 26, "待处理": 5, "处理中": 1}}}
    monkeypatch.setitem(dataset.DATASETS, "ledger", {"name": "工作台账", "fn": lambda db, user, body: data})
    md = octop._build_digest(object(), object(), ["ledger"], 2026)
    detail = [json.loads(line[2:]) for line in md.splitlines() if line.startswith("· ")]
    assert len(detail) == 32
    assert sum(1 for r in detail if r["状态"] == "待处理") == 5
    long_row = next(r for r in detail if r["事项"].startswith("长事项"))
    assert long_row["状态"] == "待处理" and len(json.dumps(long_row, ensure_ascii=False)) > 220
    assert json.dumps(rows[4], ensure_ascii=False) in md
    assert "未返回的行视为未提供" in md


def test_digest_marks_hidden_non_ledger_rows_as_not_provided(monkeypatch):
    from app.api.v1 import dataset
    rows = [{"项目": "项目%02d" % i, "工时": i} for i in range(25)]
    data = {"rows": rows, "rowCount": 25, "truncated": False, "digest": {"hours": 300}}
    monkeypatch.setitem(dataset.DATASETS, "daily_by_project", {"name": "按项目汇总工时", "fn": lambda db, user, body: data})
    md = octop._build_digest(object(), object(), ["daily_by_project"], 2026)
    shown = [line for line in md.splitlines() if line.startswith("· ")]
    assert len(shown) == 20
    assert "明细仅展示前 20 行 / 共 25 行" in md and "禁止推断" in md


def test_numeric_traceability_accepts_verifiable_ratio_and_rejects_invented_ratio():
    outline = _sample_outline()
    policy = rwf.quality_policy("monthly")
    slices = [_sample_data_slice() for _ in outline["sections"]]
    text = "## 本月概览\n\n总工时 1772.0 小时，覆盖 39 个项目；项目数占总工时的比例按 39.0 ÷ 1772.0 × 100% ≈ 2.2%。"
    drafts = [{"title": s["title"], "text": text, "citations": ["关键指标"]} for s in outline["sections"]]
    markdown = rwf.compose_report_markdown(outline, drafts)
    det = rwf.deterministic_checks(outline, drafts, markdown, policy, slices, "按大纲写月报")
    numeric = next(c for c in det["checks"] if c["key"] == "numeric_traceability")
    assert numeric["passed"] is True, numeric
    assert "2.2%" in det["derivedNumbers"]
    assert "÷" in det["derivedNumbers"]["2.2%"]

    bad = [{"title": s["title"], "text": text + " 另称占比为 99.9%。", "citations": ["关键指标"]} for s in outline["sections"]]
    bad_md = rwf.compose_report_markdown(outline, bad)
    bad_det = rwf.deterministic_checks(outline, bad, bad_md, policy, slices, "按大纲写月报")
    bad_numeric = next(c for c in bad_det["checks"] if c["key"] == "numeric_traceability")
    assert bad_numeric["passed"] is False and "99.9%" in bad_numeric["detail"]


def test_section_prompt_forbids_process_leak_but_allows_four_operations():
    outline = _sample_outline()
    policy = rwf.quality_policy("monthly")
    msgs = rwf.build_section_messages([{"role": "system", "content": "护栏"}, {"role": "user", "content": "原始要求"}], outline, 0, _sample_data_slice(), policy)
    text = msgs[-1]["content"]
    assert "四则运算" in text and "占比" in text and "100%" in text
    assert "切片" in text and "不要出现" in text


def test_numeric_traceability_accepts_natural_language_ratio_with_denominator_and_rejects_unquantified_percent():
    outline = _sample_outline()
    policy = rwf.quality_policy("monthly")
    data = {"text": "工作台账 32 项。缺失功能 20 项；技术债 9 项；风险 2 项；新增需求 1 项。", "sources": ["工作台账"]}
    slices = [data for _ in outline["sections"]]
    text = "## 本月概览\n\n按类型看，缺失功能 20 项（62.5%）、技术债 9 项（28.1%）、风险 2 项（6.3%）、新增需求 1 项（3.1%），各项占比均以台账 32 项为分母。"
    drafts = [{"title": s["title"], "text": text, "citations": ["工作台账"]} for s in outline["sections"]]
    markdown = rwf.compose_report_markdown(outline, drafts)
    det = rwf.deterministic_checks(outline, drafts, markdown, policy, slices, "按大纲写月报")
    numeric = next(c for c in det["checks"] if c["key"] == "numeric_traceability")
    assert numeric["passed"] is True, numeric
    assert "28.1%" in det["derivedNumbers"] and "3.1%" in det["derivedNumbers"]

    bad = [dict(d, text=d["text"] + " 另称占比为 99.9%。") for d in drafts]
    bad_md = rwf.compose_report_markdown(outline, bad)
    bad_det = rwf.deterministic_checks(outline, bad, bad_md, policy, slices, "按大纲写月报")
    bad_numeric = next(c for c in bad_det["checks"] if c["key"] == "numeric_traceability")
    assert bad_numeric["passed"] is False and "99.9%" in bad_numeric["detail"]


def test_numeric_traceability_accepts_multi_term_equations_and_all_spellings():
    outline = _sample_outline()
    policy = rwf.quality_policy("monthly")
    data = {"text": "总工时1772.0；新增需求937.5；bug修复255.0；新增项目开发248.0；163.5；89.0；172.0；151.0；145.0；163.0；182.0；158.5；158.0；112.0；150.0；128.0", "sources": ["关键指标"]}
    slices = [data for _ in outline["sections"]]
    text = (
        "## 本月概览\n\n"
        "新增需求、bug修复与新增项目开发合计 1440.5 小时（937.5 + 255.0 + 248.0 = 1440.5）。"
        "上半年共 883.5 小时（163.5 + 89.0 + 172.0 + 151.0 + 145.0 + 163.0 = 883.5）；"
        "下半年共 888.5 小时（182.0 + 158.5 + 158.0 + 112.0 + 150.0 + 128.0 = 888.5）。"
        "新增需求与新增项目开发共 1185.5 小时，占 66.90%（1185.5 ÷ 1772.0 × 100% = 66.90%），也写作 66.9%；"
        "bug修复 255.0 小时约为新增需求 937.5 的 27.20%（255.0 ÷ 937.5 × 100% = 27.20%），也写作 27.2%。"
    )
    drafts = [{"title": s["title"], "text": text, "citations": ["关键指标"]} for s in outline["sections"]]
    markdown = rwf.compose_report_markdown(outline, drafts)
    det = rwf.deterministic_checks(outline, drafts, markdown, policy, slices, "按大纲写月报")
    numeric = next(c for c in det["checks"] if c["key"] == "numeric_traceability")
    assert numeric["passed"] is True, numeric
    for token in ("1440.5", "883.5", "888.5", "66.90%", "66.9%", "27.20%", "27.2%"):
        assert token in det["derivedNumbers"], (token, det["derivedNumbers"])
    assert "=" in det["derivedNumbers"]["1440.5"]

    wrong_sum = [dict(d, text=d["text"] + " 另称三项合计为 1440.0 小时（937.5 + 255.0 + 248.0 = 1440.0）。") for d in drafts]
    wrong_md = rwf.compose_report_markdown(outline, wrong_sum)
    wrong_det = rwf.deterministic_checks(outline, wrong_sum, wrong_md, policy, slices, "按大纲写月报")
    wrong_numeric = next(c for c in wrong_det["checks"] if c["key"] == "numeric_traceability")
    assert wrong_numeric["passed"] is False and "1440.0" in wrong_numeric["detail"]

    wrong_ratio = [dict(d, text=d["text"] + " 另称新增需求占比为 27.30%（255.0 ÷ 937.5 × 100% = 27.30%）。") for d in drafts]
    ratio_md = rwf.compose_report_markdown(outline, wrong_ratio)
    ratio_det = rwf.deterministic_checks(outline, wrong_ratio, ratio_md, policy, slices, "按大纲写月报")
    ratio_numeric = next(c for c in ratio_det["checks"] if c["key"] == "numeric_traceability")
    assert ratio_numeric["passed"] is False and "27.30%" in ratio_numeric["detail"]


def test_numeric_traceability_accepts_three_decimal_rounded_ratio():
    outline = _sample_outline()
    policy = rwf.quality_policy("monthly")
    data = {"text": "总工时 28.0；发展知识中心 17.0；项目数 7。", "sources": ["关键指标"]}
    slices = [data for _ in outline["sections"]]
    text = "## 本月概览\n\n发展知识中心占工时比例的算式为 17.0 ÷ 28.0 ≈ 0.607，四舍五入到一位小数为 60.7%。"
    drafts = [{"title": s["title"], "text": text, "citations": ["关键指标"]} for s in outline["sections"]]
    markdown = rwf.compose_report_markdown(outline, drafts)
    det = rwf.deterministic_checks(outline, drafts, markdown, policy, slices, "按大纲写月报")
    numeric = next(c for c in det["checks"] if c["key"] == "numeric_traceability")
    assert numeric["passed"] is True, numeric
    assert "0.607" in det["derivedNumbers"] and "60.7%" in det["derivedNumbers"]

    wrong = [dict(d, text=d["text"] + " 另写 17.0 ÷ 28.0 ≈ 0.608。") for d in drafts]
    wrong_md = rwf.compose_report_markdown(outline, wrong)
    wrong_det = rwf.deterministic_checks(outline, wrong, wrong_md, policy, slices, "按大纲写月报")
    wrong_numeric = next(c for c in wrong_det["checks"] if c["key"] == "numeric_traceability")
    assert wrong_numeric["passed"] is False and "0.608" in wrong_numeric["detail"]


def test_word_target_is_enforced_as_a_real_interval():
    outline = _sample_outline()
    policy = rwf.quality_policy("monthly")
    assert 1200 == policy["targetMin"] and 9000 == policy["targetMax"]
    slices = [{"text": "总工时 1772.0", "sources": ["关键指标"]} for _ in outline["sections"]]
    body = "总工时 1772.0 小时。" * 40
    drafts = [{"title": s["title"], "text": "## %s\n\n%s" % (s["title"], body), "citations": ["关键指标"]} for s in outline["sections"]]
    markdown = rwf.compose_report_markdown(outline, drafts)
    det = rwf.deterministic_checks(outline, drafts, markdown, policy, slices, "按大纲写月报")
    word = next(c for c in det["checks"] if c["key"] == "word_target")
    assert word["passed"] is True, word
    long_markdown = markdown + ("补充说明" * 2000)
    det2 = rwf.deterministic_checks(outline, drafts, long_markdown, policy, slices, "按大纲写月报")
    word2 = next(c for c in det2["checks"] if c["key"] == "word_target")
    assert word2["passed"] is False and "超出目标" in word2["detail"]

def test_numeric_traceability_accepts_allowed_denominator_percentages_in_distribution_prose():
    outline = _sample_outline()
    policy = rwf.quality_policy("monthly")
    data = {"text": "总工时1772.0；低1583.0；中106.5；高82.5；新增需求937.5；bug修复255.0；0.0", "sources": ["关键指标"]}
    slices = [data for _ in outline["sections"]]
    text = (
        "## 本月概览\n\n"
        "紧急度上，低 1583.0 小时（89.3%）、中 106.5 小时（6.0%）、高 82.5 小时（4.7%）；"
        "bug修复 255.0 小时相当于新增需求的 27.2%。"
    )
    drafts = [{"title": s["title"], "text": text, "citations": ["关键指标"]} for s in outline["sections"]]
    markdown = rwf.compose_report_markdown(outline, drafts)
    det = rwf.deterministic_checks(outline, drafts, markdown, policy, slices, "按大纲写月报")
    numeric = next(c for c in det["checks"] if c["key"] == "numeric_traceability")
    assert numeric["passed"] is True, numeric
    for token in ("89.3%", "6.0%", "4.7%", "27.2%"):
        assert token in det["derivedNumbers"]
