"""
业务模块数据模型（对应 工作记录.xlsx 的各 sheet）

  biz_daily     日常记录（sheet: 日常记录）
  biz_maintain  维护项目（sheet: 维护项目）
  biz_project   项目
  biz_plan      年度计划（sheet: 2026计划 / 2027计划 / 2026个人计划）
  biz_issue     问题 / Bug（sheet: 工作问题）
  biz_study     学习记录（sheet: Solidtime学习明细 等）
  sys_dict      项目配置 - 字典类型
  sys_dict_item 项目配置 - 字典项
"""

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    Integer,
    SmallInteger,
    String,
    Text,
)
from sqlalchemy import UniqueConstraint

from sqlalchemy.dialects.postgresql import JSONB

from app.models.base import Base


class BizDaily(Base):
    __tablename__ = "biz_daily"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, index=True, comment="填报人")
    user_name = Column(String(50), comment="填报人姓名")
    work_date = Column(Date, index=True, comment="日期")
    project = Column(String(150), index=True, comment="项目")
    content = Column(Text, comment="工作内容")
    start_time = Column(String(20), comment="起始时间")
    difficulty = Column(String(20), comment="难易程度")
    urgency = Column(String(20), comment="紧急程度")
    plan_hours = Column(Float, default=0, comment="预计工时")
    work_type = Column(String(30), index=True, comment="工作类型")
    actual_hours = Column(Float, default=0, comment="实际工时")
    diff_hours = Column(Float, default=0, comment="实际-预计")
    file_note = Column(Text, comment="文件备注")
    attachments = Column(Text, comment="附件（JSON 数组：图片/PDF）")
    blocker_note = Column(Text, comment="干扰因素/解决备注")
    rest_type = Column(String(30), comment="休息类型：双休/法定放假/请假半天…")
    rest_hours = Column(Float, default=0, comment="休息时间")
    remark = Column(Text)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class BizMaintain(Base):
    __tablename__ = "biz_maintain"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False, comment="维护项目名称")
    local_path = Column(String(255), comment="本地文件名称/路径")
    online_url = Column(String(255), comment="线上地址")
    svn_url = Column(String(255), comment="SVN 地址")
    nginx_conf = Column(String(255), comment="测试服务器 nginx 文件地址")
    node_version = Column(String(30), comment="Node 版本")
    status = Column(String(20), default="维护中")
    remark = Column(Text, comment="备注")
    attachment = Column(String(255), comment="附件")
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class BizProject(Base):
    __tablename__ = "biz_project"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False, unique=True, comment="项目名称")
    code = Column(String(50), comment="项目编码")
    owner = Column(String(50), comment="负责人（单人，兼容旧数据）")
    dept = Column(String(50), comment="所属部门（单人，兼容旧数据）")
    owner_ids = Column(Text, comment="负责人ID列表 JSON（多选）")
    dept_ids = Column(Text, comment="部门ID列表 JSON（多选）")
    sort_order = Column(Integer, default=0, comment="排序")
    status = Column(String(20), default="进行中", index=True)
    priority = Column(String(20), default="中")
    start_date = Column(Date, comment="开始日期")
    end_date = Column(Date, comment="结束日期")
    progress = Column(Integer, default=0, comment="进度 %")
    maintain_id = Column(Integer, comment="关联维护项目")
    # 维护信息（原「维护项目」表合并进来）
    local_path = Column(String(255), comment="本地路径")
    online_url = Column(String(255), comment="线上地址")
    svn_url = Column(String(255), comment="SVN 地址")
    nginx_conf = Column(String(255), comment="nginx 配置地址")
    node_version = Column(String(30), comment="Node 版本")
    tags = Column(String(200))
    description = Column(Text)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class BizPlan(Base):
    __tablename__ = "biz_plan"

    id = Column(Integer, primary_key=True, index=True)
    year = Column(Integer, index=True, comment="年份")
    month = Column(Integer, comment="月份 1-12")
    category = Column(String(30), default="学习计划", index=True)
    title = Column(String(200), nullable=False, comment="计划内容")
    node_estimate = Column(String(50), comment="时间节点估算")
    has_doc = Column(Boolean, default=False, comment="是否产出文档")
    goal = Column(Text, comment="实现目标")
    result = Column(String(20), default="未开始", index=True, comment="实现结果")
    finish_date = Column(Date, comment="实现日期")
    actual_hours = Column(Float, default=0, comment="实际用时")
    difficulty = Column(String(20), comment="难度")
    doc_url = Column(String(255), comment="文档地址")
    remark = Column(Text, comment="备注（资源/风险）")
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class BizIssue(Base):
    __tablename__ = "biz_issue"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(200), nullable=False, comment="问题/标题")
    category = Column(String(30), default="功能", comment="类别维度")
    severity = Column(String(20), default="一般", index=True)
    status = Column(String(20), default="待处理", index=True)
    project = Column(String(150), index=True)
    reporter = Column(String(50), comment="提出人")
    assignee = Column(String(50), comment="处理人")
    found_date = Column(Date, index=True)
    fix_date = Column(Date)
    root_cause = Column(Text, comment="根本原因")
    measure = Column(Text, comment="整改措施")
    effect = Column(Text, comment="整改效果")
    target = Column(Text, comment="量化目标")
    remark = Column(Text)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class BizStudy(Base):
    __tablename__ = "biz_study"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, index=True)
    study_date = Column(Date, index=True)
    title = Column(String(200), nullable=False, comment="学习内容")
    category = Column(String(50), comment="分类")
    source = Column(String(50), comment="来源：项目/文档/视频/课程")
    hours = Column(Float, default=0, comment="学习时长")
    progress = Column(Integer, default=0, comment="完成度 %")
    doc_url = Column(String(255), comment="文档地址")
    remark = Column(Text)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class SysDict(Base):
    """项目配置 - 字典类型"""

    __tablename__ = "sys_dict"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False, comment="字典名称")
    code = Column(String(50), nullable=False, unique=True, comment="字典编码")
    remark = Column(Text)
    status = Column(SmallInteger, default=1)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class SysDictItem(Base):
    """项目配置 - 字典项"""

    __tablename__ = "sys_dict_item"

    id = Column(Integer, primary_key=True, index=True)
    dict_code = Column(String(50), index=True, nullable=False)
    label = Column(String(100), nullable=False, comment="显示文本")
    value = Column(String(100), nullable=False, comment="值")
    sort = Column(Integer, default=0)
    status = Column(SmallInteger, default=1)
    remark = Column(Text)
    bg_color = Column(String(20), comment="填充色 #RRGGBB")
    fg_color = Column(String(20), comment="文字色 #RRGGBB")
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class BizLearn(Base):
    """学习资料（前端/后端/大数据/AI 等分类下的文档）"""

    __tablename__ = "biz_learn"

    id = Column(Integer, primary_key=True, index=True)
    category = Column(String(30), index=True, comment="分类：前端/后端/大数据/AI")
    title = Column(String(200), nullable=False, comment="标题")
    doc_url = Column(String(500), comment="文档链接")
    level = Column(String(20), default="入门", comment="难度")
    tags = Column(String(200), comment="标签，逗号分隔")
    summary = Column(Text, comment="摘要")
    content = Column(Text, comment="正文/Markdown")
    is_pinned = Column(Boolean, default=False, comment="置顶")
    sort_order = Column(Integer, default=100)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class BizPptTemplate(Base):
    """PPT 模板库"""

    __tablename__ = "biz_ppt_template"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    category = Column(String(30), default="通用")
    cover_url = Column(String(500), comment="封面图")
    file_url = Column(String(500), comment="模板文件地址")
    slides_json = Column(Text, comment="页面结构 JSON")
    desc = Column(Text, comment="模板说明")
    is_builtin = Column(Boolean, default=False)
    sort_order = Column(Integer, default=100)
    create_time = Column(DateTime, default=datetime.now)


class BizCalendarEvent(Base):
    """日历日程 / 提醒"""

    __tablename__ = "biz_calendar_event"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(200), nullable=False, comment="标题")
    event_date = Column(Date, index=True, nullable=False, comment="日期")
    start_time = Column(String(10), comment="开始时间 HH:mm")
    end_time = Column(String(10), comment="结束时间 HH:mm")
    color = Column(String(20), default="#3B82F6", comment="颜色")
    category = Column(String(30), default="日程", comment="类型：日程/提醒/会议/任务")
    desc = Column(Text, comment="备注")
    remind_at = Column(DateTime, comment="提醒时间")
    remind_done = Column(Boolean, default=False, comment="是否已提醒")
    remind_advance = Column(Integer, default=0, comment="提前分钟数")
    username = Column(String(50), comment="创建人")
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class BizMindmap(Base):
    """思维导图"""

    __tablename__ = "biz_mindmap"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(200), nullable=False, comment="名称")
    kind = Column(String(30), default="custom", comment="类型：project/month/year/custom")
    data = Column(Text, comment="导图数据 JSON")
    description = Column(Text, comment="说明")
    remind = Column(Boolean, default=False)
    username = Column(String(50))
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class BizBug(Base):
    """Bug 管理（发起 -> 修改 -> 回归）"""

    __tablename__ = "biz_bug"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(200), nullable=False, comment="Bug 标题")
    project_id = Column(Integer, index=True, comment="所属项目ID")
    project_name = Column(String(150), index=True, comment="项目名称")
    module = Column(String(100), comment="模块/页面")
    severity = Column(String(20), default="一般", index=True, comment="严重程度")
    priority = Column(String(20), default="中", comment="优先级")
    status = Column(String(20), default="新建", index=True, comment="状态：新建/修改中/待回归/已回归/关闭")
    reporter = Column(String(50), comment="提出人")
    assignee = Column(String(50), comment="处理人")
    verifier = Column(String(50), comment="回归人")
    found_date = Column(Date, index=True, comment="发现日期")
    fix_date = Column(Date, comment="修复日期")
    verify_date = Column(Date, comment="回归日期")
    desc = Column(Text, comment="Bug 描述")
    fix_note = Column(Text, comment="修复说明")
    verify_note = Column(Text, comment="回归结论")
    attachments = Column(Text, comment="附件 JSON 数组")
    images = Column(Text, comment="图片 JSON 数组")
    remark = Column(Text)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class BizPptDoc(Base):
    """我保存的 PPT（PPTist 幻灯片 JSON）"""

    __tablename__ = "biz_ppt_doc"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(200), nullable=False, comment="名称")
    slides = Column(Text, comment="幻灯片 JSON 数组")
    slide_count = Column(Integer, default=0)
    cover_color = Column(String(20), default="#3B82F6")
    template_id = Column(Integer, comment="来源模板ID")
    source = Column(String(20), default="blank", comment="blank/template/ai")
    file_url = Column(Text, comment="生成的 pptx 地址（AI 生成的有）")
    task_id = Column(String(40), comment="AI 任务 ID")
    doc_type = Column(String(16), default="pptx", comment="产物类型：pptx/docx/pdf/md/xlsx")
    content = Column(Text, comment="文本型产物内容（Markdown 等）")
    username = Column(String(50))
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class BizProjectInfo(Base):
    """项目信息知识库（1:1 项目）"""

    __tablename__ = "biz_project_info"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, index=True, unique=True, comment="项目ID")
    project_name = Column(String(150), index=True)
    local_file = Column(String(255), comment="本地文件名称")
    online_url = Column(String(255), comment="线上地址")
    svn_url = Column(String(255), comment="svn 地址")
    nginx_conf = Column(String(255), comment="测试服务器 nginx 文件地址")
    node_version = Column(String(50), comment="node 版本（旧字段，已合并到架构）")
    architecture = Column(Text, comment="项目架构 JSON 数组：[{label,value}]")
    remark = Column(Text, comment="备注")
    attachments = Column(Text, comment="附件 JSON 数组")
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class BizLedger(Base):
    """工作台账：记录项目缺失的功能 / 待补的技术债 / 已知问题"""

    __tablename__ = "biz_ledger"

    id = Column(Integer, primary_key=True, index=True)
    record_date = Column(Date, index=True, comment="记录日期")
    project = Column(String(150), index=True, comment="项目")
    title = Column(String(255), nullable=False, comment="缺失功能 / 待办事项")
    category = Column(String(30), default="缺失功能", comment="类型：缺失功能/功能优化/技术债/已知问题/风险")
    priority = Column(String(20), default="中", comment="紧急度：高/中/低")
    status = Column(String(20), default="待处理", index=True, comment="状态：待处理/进行中/已完成/已搁置")
    created_by = Column(Integer, comment="创建人ID")
    created_by_name = Column(String(50), comment="创建人")
    source = Column(String(30), comment="来源：自测/客户反馈/复盘/评审")
    owner = Column(String(50), comment="负责人（旧，单人）")
    owners = Column(Text, comment="负责人ID列表 JSON（多选）")
    owner_names = Column(String(255), comment="负责人姓名（多选，顿号分隔）")
    expect_date = Column(Date, comment="计划完成日期")
    detail = Column(Text, comment="详细说明")
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class BizProjLink(Base):
    """项目链接台账：只记链接地址，与项目信息不做关联"""

    __tablename__ = "biz_proj_link"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False, index=True, comment="项目名称")
    online_url = Column(String(500), comment="线上地址")
    test_url = Column(String(500), comment="测试地址")
    svn_url = Column(String(500), comment="svn 地址")
    remark = Column(Text, comment="备注")
    sort_order = Column(Integer, default=0)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class BizScreen(Base):
    """自定义大屏 / 报表：组件 + SQL 取数，可挂到菜单下"""

    __tablename__ = "biz_screen"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False, comment="名称")
    kind = Column(String(20), default="screen", index=True, comment="类型：screen-大屏，report-报表")
    conn_id = Column(Integer, index=True, comment="默认数据连接ID")
    spec = Column(JSONB, comment="画布与组件定义 JSON")
    width = Column(Integer, default=1920, comment="画布宽度")
    height = Column(Integer, default=1080, comment="画布高度")
    status = Column(SmallInteger, default=1, comment="状态：1-启用，0-停用")
    sort_order = Column(Integer, default=0, comment="排序")
    menu_id = Column(Integer, comment="挂载的菜单ID")
    remark = Column(Text, comment="备注")
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class BizPrompt(Base):
    """AI 提示词覆盖表：key 对应内置默认提示词，未记录则用默认"""

    __tablename__ = "biz_prompt"

    id = Column(Integer, primary_key=True, index=True)
    key = Column(String(50), unique=True, nullable=False, index=True, comment="提示词标识")
    name = Column(String(50), comment="显示名")
    content = Column(Text, comment="提示词内容")
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class BizLeaveQuota(Base):
    """假期额度：法定年假 / 公司福利假 / 调休（按人 + 年度）"""

    __tablename__ = "biz_leave_quota"

    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String(64), nullable=False, index=True, comment="所属账号")
    year = Column(Integer, nullable=False, index=True, comment="年度")
    annual_hours = Column(Float, default=40, comment="法定年假总额（小时）")
    welfare_hours = Column(Float, default=24, comment="公司福利假总额（小时）")
    comp_hours = Column(Float, default=0, comment="调休总额（小时）")
    remark = Column(String(200), comment="备注")
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class BizAiTask(Base):
    """AI 报告 / 企微周报 / PPT 生成任务的历史归档（进程内 AI_TASKS 只做热缓存）"""

    __tablename__ = "biz_ai_task"

    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(String(32), index=True, unique=True, comment="任务 ID")
    user_id = Column(Integer, index=True, comment="发起人")
    username = Column(String(64), comment="发起人登录名快照")
    mode = Column(String(16), index=True, comment="report / wecom / ppt")
    kind = Column(String(32), comment="weekly/monthly/yearly/述职 …")
    format = Column(String(8), comment="md/docx/pptx/pdf")
    status = Column(String(16), index=True, comment="running/done/error")
    period = Column(String(80), comment="统计区间")
    title = Column(String(240), comment="标题摘要（列表用）")
    content = Column(Text, comment="生成正文（列表不返回）")
    thinking = Column(Text, comment="模型思考（截断）")
    steps = Column(Text, comment="过程步骤 JSON")
    brief = Column(Text, comment="摘要 JSON")
    error = Column(Text, comment="错误信息")
    prompt_key = Column(String(32), comment="使用的提示词 key")
    prompt_source = Column(String(16), comment="db / default / custom")
    prompt_chars = Column(Integer, comment="提示词字数")
    ai_used = Column(Boolean, default=False, comment="是否 AI 生成")
    ai_provider = Column(String(64), comment="服务商")
    ai_model = Column(String(64), comment="模型")
    output_file_name = Column(String(200), comment="产出文件名")
    output_file_path = Column(String(400), comment="产出文件路径")
    page_count = Column(Integer, default=0, comment="页数")
    create_time = Column(DateTime, index=True, comment="创建时间")
    finish_time = Column(DateTime, comment="结束时间")
    duration_ms = Column(Integer, comment="耗时毫秒")



class BizSiteContent(Base):
    """站点动态内容：学习中心概览 / 关于页（AI 定时同步写入，也允许手工改）"""

    __tablename__ = "biz_site_content"

    id = Column(Integer, primary_key=True, autoincrement=True)
    key = Column(String(64), unique=True, index=True, nullable=False, comment="内容键：learn_overview / about")
    title = Column(String(200), comment="标题")
    content = Column(Text, comment="Markdown 正文")
    source = Column(String(64), comment="来源：ai / github / manual")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class BizScreenRevision(Base):
    """自定义大屏/报表版本快照：每次成功写入追加一条，不覆盖历史。"""

    __tablename__ = "biz_screen_revision"
    __table_args__ = (
        UniqueConstraint("screen_id", "version", name="uq_biz_screen_revision_version"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    screen_id = Column(Integer, nullable=False, index=True)
    version = Column(Integer, nullable=False, index=True)
    name = Column(String(100), comment="名称快照")
    kind = Column(String(20), default="screen")
    conn_id = Column(Integer)
    spec = Column(JSONB, comment="spec 完整快照")
    width = Column(Integer, default=1920)
    height = Column(Integer, default=1080)
    status = Column(SmallInteger, default=1)
    sort_order = Column(Integer, default=0)
    remark = Column(Text)
    source = Column(String(20), default="manual", comment="manual / ai / rollback")
    summary = Column(String(500), comment="本次修改说明")
    created_by = Column(Integer, index=True, comment="操作人；历史基线为空")
    create_time = Column(DateTime, default=datetime.now)


class AiScreenDraft(Base):
    """AI 生成、尚未应用的大屏/报表草案。绝不直接修改 biz_screen。"""

    __tablename__ = "ai_screen_draft"

    id = Column(Integer, primary_key=True, autoincrement=True)
    draft_id = Column(String(32), nullable=False, unique=True, index=True)
    screen_id = Column(Integer, nullable=False, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    base_version = Column(Integer, nullable=False, default=0)
    instruction = Column(Text, comment="用户调整要求原文")
    summary = Column(Text, comment="模型给出的修改摘要")
    provider_id = Column(Integer)
    provider_name = Column(String(100))
    model = Column(String(100))
    preview_id = Column(String(64))
    preview_hash = Column(String(64))
    base_spec_hash = Column(String(64))
    candidate_spec = Column(JSONB)
    candidate_name = Column(String(100))
    candidate_remark = Column(Text)
    diff = Column(JSONB, comment="组件级 diff")
    meta_diff = Column(JSONB, comment="页面名称/备注 diff")
    validation = Column(JSONB)
    preview_data = Column(JSONB, comment="候选配置试跑数据")
    status = Column(String(16), default="draft", index=True, comment="draft/applied/discarded")
    applied_version = Column(Integer)
    applied_by = Column(Integer)
    applied_time = Column(DateTime)
    expires_at = Column(DateTime, index=True)
    create_time = Column(DateTime, default=datetime.now)
