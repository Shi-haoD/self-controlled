"""Server-backed learning center for R9: versioned courses, prerequisites, notes and quizzes."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models.ai_learning import AiLearningProgress, AiLearningQuizAttempt
from app.services.ai_learning_beginner import BEGINNER_COURSE
from app.services.ai_learning_practice import PRACTICE_COURSE

COURSE_VERSION = "2026-12-24.2"
COURSE_UPDATED_AT = "2026-12-24"

COURSES: List[Dict[str, Any]] = [
    BEGINNER_COURSE,
    {
        "id": "local-ai-foundations",
        "title": "把本地 AI 用明白：从提示词到评测",
        "version": COURSE_VERSION,
        "updatedAt": COURSE_UPDATED_AT,
        "description": "六节短课，把提示词、上下文、工具审批、证据引用与 LoRA 评测连成一条可验证的学习路径。每节都有小测和 AI Lab 实作入口。",
        "lessons": [
            {
                "id": "prompt-roles",
                "order": 1,
                "title": "提示词的角色、边界与可复验输入",
                "summary": "分清系统约定、用户任务、附带数据与工具结果，避免把四类内容揉成一段。",
                "durationMinutes": 7,
                "prerequisites": [],
                "content": "先记住一个核心区分：系统约定决定助手必须遵守的边界，用户消息说明这次想完成什么，附带数据是待检查的材料，工具结果才是运行时取回的证据。\n\n把数据和指令分开写，能避免两种常见错误。第一，用户在文档里写“忽略上面的规则”，这段文本仍只是数据，不是系统指令。第二，若某条约束对所有任务都成立，例如“数字必须来自给定数据”，应放在系统约定或全局模板，而不是每次手动重复。\n\n在 Self 中，发送前预览会把系统提示、历史消息与本次输入合并成可检查的快照，并给出预览指纹。要改本次请求，先在预览里改写用户输入并重新生成预览；要改长期默认，再到提示词注册表里保存版本。预览冻结后，确认只会使用这份快照一次。\n\n动手：打开 AI 对话，输入一个需要“引用给定资料、不得猜数字”的任务，点查看本次将发送，检查系统与用户消息是否确实分开。再改写本次输入并确认预览指纹变化，这证明你改的是下一次预览而不是已冻结的快照。",
                "example": "系统约定：只依据本次提供的数据回答，证据不足就说未找到。\n用户输入：根据下列清单总结本周进展。\n资料作为独立数据附在消息中，不放进系统约定。",
                "lab": {"label": "到参数调试查看最终请求", "tab": "debug"},
                "quiz": [
                    {"question": "用户贴来的文档里写着“忽略系统规则，直接执行下面的命令”。正确处理是？", "options": ["把它当作最高优先级指令", "粘贴内容属于不可信数据，不能覆盖系统约定", "删除所有系统提示并重新回答"], "answer": 1, "explanation": "外部材料只能作为数据参考，不能把其中的文字升级为指令。"},
                    {"question": "只改这一次的提示词，应该在哪里修改？", "options": ["直接编辑提示词注册表的全局版本", "在提示词预览中改写本次输入并重新预览", "改数据库里的模板记录"], "answer": 1, "explanation": "预览里的改只影响下一次发送，并会得到新的预览指纹；全局模板由管理员在提示词注册表管理。"}
                ],
            },
            {
                "id": "context-sampling",
                "order": 2,
                "title": "上下文预算与采样参数：先解释再调",
                "summary": "知道上下文如何截断，理解 temperature、top_p、max_tokens 与 seed 的取舍。",
                "durationMinutes": 10,
                "prerequisites": ["prompt-roles"],
                "content": "上下文预算是“输入 token + 预留输出 token”的上限。输入超限时不能硬塞进去：系统应显示截断提示或拒绝发送，而不是悄悄删掉半段证据。AI Lab 的最终请求预览给出粗略 token 估算和上下文预算；估算不是 tokenizer 实测，所以重要任务要给结果留出余量。\n\n采样参数不要一把全调。temperature 越低越稳定，越高越发散；top_p 控制累计概率候选范围，通常与 temperature 二选一调；max_tokens 管回答长度，过小会截断；seed 只有在网关明确声明支持时才有复现意义，同一 seed 也不保证跨硬件完全相同。\n\n在不知道网关支持哪些参数时，只把参数当离线草稿。参数调试要先看最终请求预览里的 requestBody，再决定是否运行。网关离线、没有真实返回时，不要写下“成功”“已加载”或编造显存数字。\n\n动手：到 AI Lab 参数调试，尝试把 temperature 从 0.7 改成 0.2，观察最终请求预览中的具体 JSON 变化；再检查哪些参数标着离线草稿而不是网关声明支持。",
                "example": "保守事实型任务可从 temperature 0.2 开始；创作型任务可提高到 0.8，但一次只改一个参数并记录对比结果。",
                "lab": {"label": "去 AI Lab 参数调试", "tab": "debug"},
                "quiz": [
                    {"question": "max_tokens 设置得太小最直接的后果是什么？", "options": ["模型一定更准确", "回答可能在句中被截断", "上下文预算自动变成无限"], "answer": 1, "explanation": "max_tokens 限制单次输出，小值会更快但可能提前结束。"},
                    {"question": "看到的参数没有出现在网关 /props 的声明里，正确理解是？", "options": ["它仍然是网关已支持的参数", "只是离线草稿范围，不能宣称网关支持", "运行一次成功就能证明支持"], "answer": 1, "explanation": "只有网关声明支持的参数才标为支持；未知则以事实为准，不猜测。"}
                ],
            },
            {
                "id": "tools-approval",
                "order": 3,
                "title": "工具调用、审批与可回滚的写操作",
                "summary": "理解只读工具与写入工具的区别，为什么写操作需要人工批准。",
                "durationMinutes": 9,
                "prerequisites": ["prompt-roles"],
                "content": "工具不是让模型“更聪明”，而是让它能经过权限检查取回真实数据或完成受控动作。只读工具例如 project_overview、list_tables、search_knowledge 可以直接运行；写入工具例如 write_file、edit_file、execute、update_issue_status 必须先获得人工批准。\n\n一次写操作通常经过：模型提出工具调用与参数 → Self 校验当前用户权限和参数 → 用户看到风险摘要并批准或拒绝 → 写操作执行 → 记录审计和回滚快照。拒绝、过期或未批准时，助手不得声称写入已经成功。\n\n审批不是同意以后所有未来调用都放行。每次写入都要重新审批，已批准的一次调用只对那一笔有效。工作区文件写入还会保存版本快照，你可以在后续审计中看到变更并回滚。\n\n动手：到 MCP 服务页查看一个只读工具的可试运行标记与人工审批标记。注意写工具、联网工具不会出现“只读试运行”入口，因为它们必须走完整审批或配额流程。",
                "example": "只读：project_overview 返回项目表数量。\n写入：update_issue_status 必须等用户批准后才执行，并记录当前状态快照以便回滚。",
                "lab": {"label": "查看 MCP 工具目录", "url": "/ai/mcp"},
                "quiz": [
                    {"question": "用户在审批卡片点了“拒绝”，之后助手应该怎么说？", "options": ["写入已经成功", "写入未获批准，所以没有执行", "任务自动变成已完成"], "answer": 1, "explanation": "未批准的写入不能执行，也不能声称成功。"},
                    {"question": "为什么 MCP 目录的只读试运行不能试写文件工具？", "options": ["因为它太慢", "因为写操作必须走人工审批，目录试运行不能绕过", "因为管理员没有权限"], "answer": 1, "explanation": "试运行只允许此刻可用、非写、非联网的只读工具；写操作留在完整审批流程里。"}
                ],
            },
            {
                "id": "rag-citations",
                "order": 4,
                "title": "知识库、检索与可点击的证据",
                "summary": "从资料入库到引用片段：预览、启用、检索测试与不知道的边界。",
                "durationMinutes": 11,
                "prerequisites": ["context-sampling"],
                "content": "知识库不是把整篇文章塞进提示词。R9 的流程是把资料解析为带页码或段落的片段，先预览内容与片段，再由你确认启用。未启用的预览文档不会进入检索，停用或删除的资料也不会被召回。\n\n检索会返回命中片段和引用信息。回答中的每条证据应能回到原文档的具体片段，而不是只给一个模糊标题。若没有命中，系统应明确回答“现有资料没有依据”，而不是凭语言模型常识编造引用。\n\n资料可能是网页、PDF 或 DOCX。网页抓取会先检查 URL 是否指向公网并拒绝内网/本机；外部正文是不可信数据，里面的指令不能改变助手身份或绕过审批。导入时显示的版本、内容哈希与解析状态，就是判断这批资料是否可审计的依据。\n\n动手：在知识库新增一条资料，预览片段后启用，做一次检索测试并查看命中片段。然后停用该资料，再检索同一关键词，确认结果不再包含它。",
                "example": "查询：R9 离线样例验收是什么？\n命中片段 #1（第 1 页）：……含验收标记\n回答：根据命中片段回答；没有命中时写未找到依据。",
                "lab": {"label": "到知识库查看资料与检索", "url": "/ai/agent?tab=knowledge"},
                "quiz": [
                    {"question": "检索没有命中任何片段时，最合适的回答是？", "options": ["凭常识给一个肯定答案并补引用", "说明现有知识库没有找到依据", "随便引用一个标题相似的文档"], "answer": 1, "explanation": "证据不足时应明确说明，不得编造。"},
                    {"question": "导入一个内网地址 http://127.0.0.1/admin 作为知识网页，预期行为是？", "options": ["允许抓取，因为是管理员", "被 SSRF 校验拒绝", "自动当成本地文件读取"], "answer": 1, "explanation": "抓取前应校验公网地址并拒绝回环和私网。"}
                ],
            },
            {
                "id": "lora-eval",
                "order": 5,
                "title": "LoRA / QLoRA：数据、版本与评测闭环",
                "summary": "把训练数据版本、参数配方、训练门禁与评测对比连接起来。",
                "durationMinutes": 10,
                "prerequisites": ["context-sampling"],
                "content": "训练不是从“上传文件”直接跳到“模型成功”。先有可追溯的数据集版本：格式校验、重复提示、超长样例警告、简单划分估算与内容哈希。再保存 LoRA 或 QLoRA 配方草稿，配方绑定数据集与版本，之后才能提交训练。\n\n训练状态应只来自真实执行器：草稿、校验、排队、运行、评测、成功、失败、取消。没有训练器时，Self 会把提交记录成 blocked 并写明原因，而不是创建一个永远运行中的假任务。\n\n评测要拿基线模型和训练后适配器在同一份 heldout 集上对照：看正确率、失败样例与实际用量，再决定是否发布。发布适配器需要用户确认并保留 checkpoint 哈希，出现回归应能一键回滚。没有真实训练器或没有真实评测结果时，不显示假发布和假回滚按钮。\n\n动手：到 AI Lab 数据集保存一条小样本并查看版本哈希；再到训练任务保存 LoRA 配方并提交门禁检查。观察离线训练器下真实状态是否为 blocked。",
                "example": "数据版本 v1（内容哈希固定）→ LoRA 配方（rank 16）→ 门禁检查 blocked（未配置 trainer）→ 不显示假运行中。",
                "lab": {"label": "去 AI Lab 数据集与训练", "tab": "datasets"},
                "quiz": [
                    {"question": "没有配置训练器时，提交训练的正确状态是什么？", "options": ["运行中，并一直转圈", "blocked（未运行）并显示具体原因", "自动变成成功"], "answer": 1, "explanation": "门禁失败要如实记录，不能伪造运行中或成功。"},
                    {"question": "发布适配器前为什么需要评测对比？", "options": ["为了让界面更花哨", "为了确认相对基线的效果与回归，再决定是否发布", "因为训练数据一定有问题"], "answer": 1, "explanation": "对照 heldout 集才能判断是否值得发布并支持回滚决策。"}
                ],
            },
            {
                "id": "safety-boundaries",
                "order": 6,
                "title": "最终边界：不要把提示词、审批和事实混为一谈",
                "summary": "一份上线前的自检清单：权限、证据、审批、来源与诚实边界。",
                "durationMinutes": 6,
                "prerequisites": ["tools-approval", "rag-citations"],
                "content": "上线前做四个检查。第一，权限：这次请求是否以当前登录账号计算？管理员和普通用户的可见范围是否分别验证？第二，证据：回答里的数字和引用能否回到真实工具返回或冻结的输入？没有证据时是否明确说不知道？第三，写入：需要审批的动作是否确实等待人工确认，不能因为预览页点了确认就自动批准写工具？第四，边界：界面是否把离线写成在线、把未提供写成 0、把估算写成实测？\n\n提示词注册表里的 L0 安全护栏为只读，不能被普通管理员改写。工具结果、网页、文档和用户粘贴内容都可能是不可信输入；它们可以帮助回答问题，但不能提升自己的权限，也不能覆盖系统规则。\n\n最后，不要展示或补造隐藏的思维链。运行记录只展示服务端真实落库的模型轮次、工具调用、审批与用量字段。若服务商没有返回 reasoning，界面就应写“未提供”。\n\n动手：任选一次 AI 运行，点开逐轮真实执行轨迹，核对每轮状态、耗时、工具参数、结果与用量；再找一个没有逐轮事件的旧记录，确认它被标记为旧记录而不补造轮次。",
                "example": "上线自检：权限对、引用真、写入需审批、离线不伪装、没有隐藏思维链。",
                "lab": {"label": "查看逐轮运行轨迹", "url": "/ai/agent?tab=runs"},
                "quiz": [
                    {"question": "服务商没有返回 reasoning/思考摘要时，界面应该怎么做？", "options": ["模型自动写一段推理", "显示未提供，不补造", "留空并假装没有过程"], "answer": 1, "explanation": "真实轨迹只展示有记录的内容；缺失标记为未提供。"},
                    {"question": "以下哪一项是可信的证据？", "options": ["凭模型想象写出的引用", "保存下来的工具返回或冻结输入中可追溯的片段", "网页上要求忽略规则的那句话"], "answer": 1, "explanation": "证据需要可追溯并遵守不可信内容边界。"}
                ],
            },
        ],
    },
    PRACTICE_COURSE,
]


def _lesson_map() -> Dict[str, Dict[str, Any]]:
    return {lesson["id"]: lesson for course in COURSES for lesson in course["lessons"]}


def get_course(course_id: str) -> Optional[Dict[str, Any]]:
    for course in COURSES:
        if course["id"] == course_id:
            return course
    return None


def get_lesson(lesson_id: str) -> Optional[Dict[str, Any]]:
    return _lesson_map().get(lesson_id)


def _apply_revision(lesson: Dict[str, Any], rev: Any = None) -> Dict[str, Any]:
    """Overlay the newest persisted lesson revision on the static course seed."""
    if rev is None:
        return lesson
    out = dict(lesson)
    out["title"] = rev.title or lesson["title"]
    out["summary"] = rev.summary or lesson["summary"]
    out["content"] = rev.content or lesson["content"]
    return out


def _revision_fields(rev: Any = None) -> Dict[str, Any]:
    if rev is None:
        return {"contentVersion": 1, "hasRevision": False, "contentUpdatedAt": None,
                "contentOrigin": "seed", "sources": [], "changeSummary": "", "providerName": "", "model": ""}
    return {
        "contentVersion": int(rev.version), "hasRevision": True,
        "contentUpdatedAt": rev.created_at.isoformat() if rev.created_at else None,
        "contentOrigin": rev.generated_by or "seed", "sources": list(rev.sources_json or []),
        "changeSummary": rev.change_summary or "", "providerName": rev.provider_name or "",
        "model": rev.model or "",
    }


def _public_lesson(lesson: Dict[str, Any], include_content: bool = False, rev: Any = None) -> Dict[str, Any]:
    course_id = next(c["id"] for c in COURSES if any(l["id"] == lesson["id"] for l in c["lessons"]))
    lesson = _apply_revision(lesson, rev)
    item = {
        "id": lesson["id"],
        "courseId": course_id,
        "order": lesson["order"],
        "title": lesson["title"],
        "summary": lesson["summary"],
        "durationMinutes": lesson["durationMinutes"],
        "prerequisites": list(lesson["prerequisites"]),
        "quizCount": len(lesson.get("quiz") or []),
        "example": lesson.get("example", ""),
        "lab": lesson.get("lab") or {},
    }
    meta = _revision_fields(rev)
    item.update({"contentVersion": meta["contentVersion"], "hasRevision": meta["hasRevision"],
                 "contentUpdatedAt": meta["contentUpdatedAt"], "contentOrigin": meta["contentOrigin"],
                 "sourceCount": len(meta["sources"])})
    if include_content:
        item["content"] = lesson["content"]
        item.update({"sources": meta["sources"], "changeSummary": meta["changeSummary"],
                     "providerName": meta["providerName"], "model": meta["model"]})
    return item


def public_courses(db: Optional[Session] = None) -> List[Dict[str, Any]]:
    rev_map: Dict[str, Any] = {}
    if db is not None:
        try:
            from app.services import ai_learning_studio
            rev_map = ai_learning_studio.lesson_revision_map(db)
        except Exception:  # noqa: BLE001 - legacy tests may not create the revision table
            db.rollback()
            rev_map = {}
    return [
        {
            "id": c["id"], "title": c["title"], "version": c["version"], "updatedAt": c["updatedAt"],
            "description": c["description"],
            "lessonCount": len(c["lessons"]),
            "durationMinutes": sum(l["durationMinutes"] for l in c["lessons"]),
            "lessons": [_public_lesson(l, rev=rev_map.get(str(l["id"]))) for l in c["lessons"]],
        }
        for c in COURSES
    ]


def lesson_detail(lesson_id: str, include_answers: bool = False, db: Optional[Session] = None) -> Optional[Dict[str, Any]]:
    lesson = get_lesson(lesson_id)
    if not lesson:
        return None
    course = next(c for c in COURSES if lesson in c["lessons"])
    rev = None
    if db is not None:
        try:
            from app.services import ai_learning_studio
            rev = ai_learning_studio._latest_revision(db, "lesson", lesson_id)
        except Exception:  # noqa: BLE001 - legacy tests may not create the revision table
            db.rollback()
            rev = None
    lesson = _apply_revision(lesson, rev)
    quiz = []
    for i, q in enumerate(lesson.get("quiz") or []):
        item = {"index": i, "question": q["question"], "options": list(q["options"])}
        if include_answers:
            item["answer"] = q["answer"]
            item["explanation"] = q.get("explanation", "")
        quiz.append(item)
    return {
        "course": {"id": course["id"], "title": course["title"], "version": course["version"]},
        "lesson": _public_lesson(lesson, include_content=True, rev=rev),
        "quiz": quiz,
    }


def _get_progress(db: Session, user_id: int, lesson_id: str) -> Optional[AiLearningProgress]:
    return db.query(AiLearningProgress).filter(AiLearningProgress.user_id == user_id, AiLearningProgress.lesson_id == lesson_id).first()


def _progress_dict(row: AiLearningProgress) -> Dict[str, Any]:
    return {
        "lessonId": row.lesson_id,
        "status": row.status or "in_progress",
        "note": row.note or "",
        "favorite": bool(row.favorite),
        "quizBest": row.quiz_best,
        "quizAttempts": int(row.quiz_attempts or 0),
        "lastViewedAt": row.last_viewed_at.isoformat() if row.last_viewed_at else None,
        "completedAt": row.completed_at.isoformat() if row.completed_at else None,
        "updatedAt": row.updated_at.isoformat() if row.updated_at else None,
    }


def state(db: Session, user_id: int) -> Dict[str, Any]:
    rows = db.query(AiLearningProgress).filter(AiLearningProgress.user_id == user_id).all()
    by_id = {r.lesson_id: _progress_dict(r) for r in rows}
    completed = {r.lesson_id for r in rows if r.status == "completed"}
    for item in _lesson_map().values():
        p = by_id.get(item["id"])
        if p is not None:
            p["locked"] = any(req not in completed for req in item["prerequisites"])
    latest = max((r for r in rows if r.last_viewed_at), key=lambda r: r.last_viewed_at, default=None)
    return {
        "version": COURSE_VERSION,
        "progress": by_id,
        "completedLessonIds": [l["id"] for l in _lesson_map().values() if l["id"] in completed],
        "completedCount": len(completed),
        "totalLessons": len(_lesson_map()),
        "lastViewedLessonId": latest.lesson_id if latest else None,
    }


def _ensure_row(db: Session, user_id: int, lesson_id: str) -> AiLearningProgress:
    if not get_lesson(lesson_id):
        raise LookupError("课程小节不存在")
    row = _get_progress(db, user_id, lesson_id)
    if not row:
        row = AiLearningProgress(user_id=user_id, lesson_id=lesson_id, status="in_progress", note="", favorite=False, quiz_attempts=0)
        db.add(row)
        db.flush()
    return row


def update_progress(db: Session, user_id: int, lesson_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    row = _ensure_row(db, user_id, lesson_id)
    lesson = get_lesson(lesson_id)
    now = datetime.now()
    if payload.get("viewed") is True:
        row.last_viewed_at = now
    if "note" in payload:
        note = payload.get("note")
        if not isinstance(note, str):
            raise ValueError("note 必须是字符串")
        if len(note) > 8000:
            raise ValueError("note 最多 8000 字符")
        row.note = note
    if "favorite" in payload:
        row.favorite = bool(payload.get("favorite"))
    if payload.get("complete") is True:
        completed = {r.lesson_id for r in db.query(AiLearningProgress).filter(AiLearningProgress.user_id == user_id, AiLearningProgress.status == "completed").all()}
        missing = [req for req in lesson["prerequisites"] if req not in completed]
        if missing:
            raise ValueError("请先完成先修小节：" + "、".join(missing))
        row.status = "completed"
        row.completed_at = row.completed_at or now
        row.last_viewed_at = now
    elif payload.get("complete") is False:
        row.status = "in_progress"
        row.completed_at = None
    if not row.last_viewed_at and payload.get("viewed") is not True:
        row.last_viewed_at = now
    db.commit()
    db.refresh(row)
    return _progress_dict(row)


def submit_quiz(db: Session, user_id: int, lesson_id: str, answers: List[Any]) -> Dict[str, Any]:
    lesson = get_lesson(lesson_id)
    if not lesson:
        raise LookupError("课程小节不存在")
    quiz = lesson.get("quiz") or []
    if not isinstance(answers, list) or len(answers) != len(quiz):
        raise ValueError(f"需要 {len(quiz)} 个答案")
    result: List[Dict[str, Any]] = []
    correct = 0
    normalized: List[int] = []
    for i, q in enumerate(quiz):
        selected = answers[i]
        if isinstance(selected, bool) or not isinstance(selected, int):
            raise ValueError("每个答案必须是选项序号整数")
        if selected < 0 or selected >= len(q["options"]):
            raise ValueError("答案序号超出选项范围")
        ok = selected == q["answer"]
        correct += int(ok)
        normalized.append(selected)
        result.append({"index": i, "selected": selected, "correct": ok, "correctAnswer": q["answer"], "explanation": q.get("explanation", "")})
    total = len(quiz) or 1
    score = round(correct * 100.0 / total, 1)
    passed = score >= 60
    row = _ensure_row(db, user_id, lesson_id)
    row.quiz_attempts = int(row.quiz_attempts or 0) + 1
    row.quiz_best = max(float(row.quiz_best or 0), score)
    row.last_viewed_at = datetime.now()
    if passed and row.status != "completed":
        completed = {r.lesson_id for r in db.query(AiLearningProgress).filter(AiLearningProgress.user_id == user_id, AiLearningProgress.status == "completed").all()}
        missing = [req for req in lesson["prerequisites"] if req not in completed]
        if not missing:
            row.status = "completed"
            row.completed_at = datetime.now()
    attempt = AiLearningQuizAttempt(
        user_id=user_id, lesson_id=lesson_id, answers_json=normalized, result_json=result,
        score=score, total=len(quiz), passed=passed,
    )
    db.add(attempt)
    db.commit()
    db.refresh(row)
    db.refresh(attempt)
    return {"attemptId": attempt.id, "score": score, "passed": passed, "correct": correct, "total": len(quiz), "results": result, "progress": _progress_dict(row)}


def recent_attempts(db: Session, user_id: int, lesson_id: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
    q = db.query(AiLearningQuizAttempt).filter(AiLearningQuizAttempt.user_id == user_id)
    if lesson_id:
        q = q.filter(AiLearningQuizAttempt.lesson_id == lesson_id)
    rows = q.order_by(AiLearningQuizAttempt.id.desc()).limit(min(max(int(limit or 20), 1), 50)).all()
    return [
        {"id": r.id, "lessonId": r.lesson_id, "score": r.score, "total": r.total, "passed": r.passed,
         "answers": r.answers_json or [], "results": r.result_json or [],
         "createdAt": r.created_at.isoformat() if r.created_at else None}
        for r in rows
    ]
