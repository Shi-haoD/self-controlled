"""Machine-readable migration evidence for the AI runtime truth board.

The overview page reads this registry from the API.  A feature is only listed
as online when its commit and a real acceptance datapoint exist; remaining
product limits stay in the separate gaps list instead of being hidden.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List

FEATURES: List[Dict[str, Any]] = [
    {
        "key": "A", "title": "专家页与能力边界", "state": "online", "stateLabel": "已上线",
        "commit": "1a53394", "docsCommit": "1213b3b", "evidenceDate": "2026-12-21",
        "summary": "专家卡、能力抽屉、真实 runtime/技能状态与开始对话入口。",
        "evidence": "线上实测专家卡三列布局、能力抽屉、开始对话预选默认技能与 Agent 工具；截图留档。",
        "limits": [],
    },
    {
        "key": "B", "title": "octop-harness 1.0.15 独立内核", "state": "online", "stateLabel": "已上线",
        "commit": "1a53394", "docsCommit": "1213b3b", "evidenceDate": "2026-12-21",
        "summary": "ai-runtime 独立服务，真实 HarnessAgent 事件流与 SSE 转译。",
        "evidence": "真实模型 run28 的 engine=octop-harness、engine_version=1.0.15；健康检查与线上对话通过。",
        "limits": ["非 OpenAI 协议或 runtime 未配置时，普通对话仍会走 legacy 手写循环。"],
    },
    {
        "key": "C1", "title": "私有工作区、交互工具与上传", "state": "online", "stateLabel": "已上线",
        "commit": "f8f1a67 / 3911e7a / 1246c8a", "docsCommit": "d001825 / f10ca8e / 467d777",
        "evidenceDate": "2026-12-21",
        "summary": "每用户私有工作区读写（审批+版本+回滚）、提问、待办、交付文件与上传选择。",
        "evidence": "run29/30 经审批写入并读回；交互问答与文件卡实测；上传引用后 run39 read_file 成功。",
        "limits": ["工作区 UI 只有上传/引用，没有完整目录树编辑器；旧版本以 .versions 快照保留。"],
    },
    {
        "key": "C2", "title": "隔离沙箱 execute", "state": "online", "stateLabel": "已上线",
        "commit": "245c465", "docsCommit": "607cb46", "evidenceDate": "2026-12-21",
        "summary": "bwrap 隔离、非 root、无网络、每次临时工作区副本；写代码需人工审批。",
        "evidence": "线上 run41 审批 execute 后产出 CSV 并登记 AiArtifact；回滚后产物下载返回不存在。",
        "limits": ["沙箱作业当前串行执行；依赖容器的 seccomp/apparmor unconfined 设置启动 bwrap。"],
    },
    {
        "key": "C3", "title": "管理员配置的联网研究", "state": "online", "stateLabel": "已上线",
        "commit": "2e68158", "docsCommit": "ff3cd7b", "evidenceDate": "2026-12-21",
        "summary": "web_fetch 与 7 家搜索适配器、权限/配额/缓存与 SSRF 公私网校验。",
        "evidence": "run42 searchfree_search、run43 web_fetch 均返回 citations；验收后总开关恢复关闭。",
        "limits": ["联网总开关和搜索服务商默认关闭，需管理员显式启用；免费搜索服务需自行判断风险。"],
    },
    {
        "key": "C4", "title": "记忆、单轮只读委派与定时任务工具", "state": "online", "stateLabel": "已上线",
        "commit": "e282cf8", "docsCommit": "e403e8b", "evidenceDate": "2026-12-22",
        "summary": "memory_search/get/save、task/ask_agent、cronjob_* 共 11 个 Self MCP 工具。",
        "evidence": "真实审批保存/搜索/回滚记忆；ask_agent/task 审计；cron 创建/改/删/回滚与记忆页验收。",
        "limits": ["task/ask_agent 是一次性只读委派（无工具），不是自主长期子代理；定时任务由 Self 调度器执行。"],
    },
    {
        "key": "D1", "title": "共享 runtime 分发与报告迁移", "state": "online", "stateLabel": "已上线",
        "commit": "b50f722", "docsCommit": "b21bf5c", "evidenceDate": "2026-12-22",
        "summary": "对话、团队、评测、定时和报告共用 ai_runtime.agent_runner_for 的真实事件流。",
        "evidence": "团队/评测/定时/报告路径测试通过；首次运行时报告 run52 验收。",
        "limits": [],
    },
    {
        "key": "D2", "title": "报告运行时加固", "state": "online", "stateLabel": "已上线",
        "commit": "adce949", "docsCommit": "f1b68b2", "evidenceDate": "2026-12-22",
        "summary": "按 owner 隔离、文档配额、报告专用只读工具范围与人工审批边界。",
        "evidence": "报告任务 owner 隔离/配额/工具范围回归通过并线上验收。",
        "limits": [],
    },
    {
        "key": "D3", "title": "PPT runtime 生成与文档安全", "state": "online", "stateLabel": "已上线",
        "commit": "dc2f407 / 3128a2e", "docsCommit": "0139b45 / 495b03b", "evidenceDate": "2026-12-22",
        "summary": "Self 元数据、PPT runtime 逐轮大纲与确定性渲染；文档 owner/转义加固。",
        "evidence": "run60 PPT 4 页 38095B；run58 DOCX、run59 PDF；预览提示词与确认消息逐字一致。",
        "limits": [],
    },
    {
        "key": "D4", "title": "报告/PPT 单一路径与旧提示词清理", "state": "online", "stateLabel": "已上线",
        "commit": "ac8eaf7", "docsCommit": "dc33c26", "evidenceDate": "2026-12-22",
        "summary": "移除旧 Octop 报告控制面分支与旧提示词，报告只能经确认后的运行时路径。",
        "evidence": "旧入口 /start 返回 410 退役，报告仅 preview→confirm→runtime；回归 226 通过。",
        "limits": ["上传的 DOCX/PDF 报告模板当前只作章节结构参考，未套用字体、标题样式或页眉；预览与时间线会明确提示。"],
    },
    {
        "key": "R1", "title": "可用模型单一来源", "state": "online", "stateLabel": "已上线",
        "commit": "34dde8a", "docsCommit": "639c7bc", "evidenceDate": "2026-12-22",
        "summary": "服务端过滤停用/未配置服务商；前端只读 available 目录，停用火山不再出现。",
        "evidence": "线上停用 provider 1 后 /providers/{id}/models 拒绝，聊天选项仅 deepseek-chat/deepseek-flash/qwen3-8b。",
        "limits": [],
    },
    {
        "key": "R2/R3", "title": "提示词注册表与冻结预览确认", "state": "online", "stateLabel": "已上线",
        "commit": "0fce90a", "docsCommit": "3a7fb0b", "evidenceDate": "2026-12-22",
        "summary": "L0–L2 提示词分层与版本审计；一次性、owner 绑定、有哈希的发送前预览。",
        "evidence": "提示词 tab、聊天预览、报告预览服务商/模型元数据线上实测；篡改/重放哈希返回 4009。",
        "limits": [],
    },
    {
        "key": "R4", "title": "真正的技能包与专家多技能绑定", "state": "online", "stateLabel": "已上线",
        "commit": "f7f91f5", "docsCommit": "c426bcb", "evidenceDate": "2026-12-23",
        "summary": "有序技能包、专家直绑与包绑定、有效技能解析、绑定修订与 run manifest。",
        "evidence": "线上 API 验收 2 技能+2 成员包去重、禁用隔离与运行清单；UI 创建/排序/配置/保存实测。",
        "limits": ["技能包只支持一层成员，不支持嵌套包。"],
    },
    {
        "key": "R5", "title": "可信报告工作流 S0–S6", "state": "online", "stateLabel": "已上线（质量抽样未达 3/3）",
        "commit": "9a9b3ac", "docsCommit": "370996c", "evidenceDate": "2026-12-23",
        "summary": "持久化阶段/事件、大纲与逐节撰写、确定性检查+模型复核、渲染与重试。",
        "evidence": "月报 76a3f4b48d11（8407 字/7 道检查通过/173061 token）、周报与 PPT 均完成；旧失败任务可重试续跑。",
        "limits": ["后续同数据月报质量抽样 2 个未通过 S4（数字可追溯/复核），尚需复测收敛。"],
    },
]

GAPS: List[Dict[str, Any]] = [
    {
        "key": "legacy-fallback", "title": "legacy 手写循环仍在", "state": "仍存在",
        "detail": "非 OpenAI 协议或 runtime 未配置时，普通对话仍使用旧 ai_agent 循环；未删除。",
    },
    {
        "key": "report-template-not-applied", "title": "上传报告模板未真正套用", "state": "仍未支持",
        "detail": "DOCX/PDF 上传模板只用于提示词章节结构参考，不套用字体、标题样式或页眉；页面明确标注未套用。",
    },
    {
        "key": "visible-reasoning", "title": "逐轮可见思考摘要", "state": "未提供",
        "detail": "当前 octop-harness 事件流不返回 reasoning；UI 只显示未提供，不伪造思维链。",
    },
    {
        "key": "r5-quality-sampling", "title": "R5 质量抽样 3/3", "state": "未通过",
        "detail": "主回归月报/周报/PPT 已成功，但额外同数据月报抽样 2 个停在 S4；需修正数字追溯/复核提示后再复测。",
    },
    {
        "key": "legacy-traces", "title": "旧运行无逐轮事件", "state": "旧记录",
        "detail": "部署 R6 前的旧任务没有 AiRunEvent；界面标记旧记录·无逐轮过程，不补造轮次。",
    },
]


def feature_registry() -> Dict[str, Any]:
    """Return a fresh, JSON-friendly copy for the overview response."""

    features = copy.deepcopy(FEATURES)
    gaps = copy.deepcopy(GAPS)
    counts: Dict[str, int] = {}
    for item in features:
        counts[str(item.get("state"))] = counts.get(str(item.get("state")), 0) + 1
    return {"features": features, "gaps": gaps, "stateCounts": counts}
