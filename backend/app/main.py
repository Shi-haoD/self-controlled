
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import logging
import sys
from app.core.database import init_db, engine
from app.models.base import Base as ModelBase
from app.api.v1 import ai, ai_c4, ai_control, ai_lab, ai_learning, ai_learning_studio, ai_knowledge, ai_octop, ai_platform, ai_prompts, ai_runtime_gateway, ai_task, ai_tools, ai_web, ai_workspace, ai_view, hosts, local_ai, monitor, octop_ppt, apikey, auth, automation, biz, bug, calendar, connmeta, custom, dataset, export, menu, mindmap, plan, ppt, project_info, project_intake, projlink, prompt as prompt_api, report, screen, system, timezone, user, worklog
from app.utils.response import fail_response

# 上传文件（PPT 模板 / 封面）走静态目录
import os as _os
from fastapi.staticfiles import StaticFiles as _StaticFiles

_UPLOAD_DIR = _os.environ.get("UPLOAD_DIR", "/app/uploads")
try:
    _os.makedirs(_UPLOAD_DIR, exist_ok=True)
except Exception:  # noqa: BLE001
    pass

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger(__name__)

# 初始化数据库表结构
# init_db()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """启动时补齐缺失的数据表（幂等，不影响已有表）"""
    try:
        ModelBase.metadata.create_all(bind=engine)
        logger.info("数据表检查/创建完成")
        try:
            import asyncio as _asyncio

            from app.api.v1.automation import scheduler_loop, seed_rest_days
            from app.api.v1.monitor import sampler_loop
            from app.core.database import SessionLocal

            _asyncio.create_task(scheduler_loop(SessionLocal))
            logger.info("自动化调度已启动（每分钟检查）")
            _asyncio.create_task(sampler_loop())
            logger.info("服务器监控采样已启动")
            from app.services.ai_scheduler import scheduler_loop as ai_scheduler_loop

            _asyncio.create_task(ai_scheduler_loop(SessionLocal))
            logger.info("AI 定时任务调度已启动")
            # 内置的法定节假日 / 补班日：启动时幂等同步进 biz_rest_day
            try:
                _db = SessionLocal()
                try:
                    _res = seed_rest_days(_db)
                    logger.info(
                        f"法定节假日同步完成：新增 {_res['created']} 条，已存在 {_res['skipped']} 条"
                    )
                finally:
                    _db.close()
            except Exception as _se:  # noqa: BLE001
                logger.error(f"法定节假日同步失败: {_se}")
        except Exception as _e:  # noqa: BLE001
            logger.error(f"自动化调度启动失败: {_e}")
    except Exception as e:  # noqa: BLE001
        logger.error(f"建表失败: {e}")
    yield


# 初始化应用，关闭调试模式（生产环境必填）
app = FastAPI(
    title="Self Controlled Backend",
    version="0.1.0",
    # 默认关闭；只有显式设置 DEBUG=true 时才开启，避免把异常堆栈暴露给前端
    debug=_os.environ.get("DEBUG", "false").lower() in ("1", "true", "yes", "on"),
    lifespan=lifespan,
)
# 允许的前端域名列表【在这里添加所有前端】
# 上传文件静态目录（在 app 创建之后挂载）
if _os.path.isdir(_UPLOAD_DIR):
    app.mount("/uploads", _StaticFiles(directory=_UPLOAD_DIR), name="uploads")

# 本地 AI 模型（gateway）嵌入页所需的静态资源：仅 vendor 与 docs；
# 页面壳由 /api/v1/local-ai/ui 提供，所有数据接口仍要求 self 管理员登录
_LOCAL_AI_STATIC_DIR = _os.path.join(_os.path.dirname(__file__), "static", "local_ai")
if _os.path.isdir(_LOCAL_AI_STATIC_DIR):
    app.mount("/api/v1/local-ai/static", _StaticFiles(directory=_LOCAL_AI_STATIC_DIR), name="local_ai_static")

# 允许的前端域名列表：通过环境变量 CORS_ORIGINS 配置（逗号分隔）
# 例：CORS_ORIGINS=https://self.example.com,https://admin.example.com
_DEFAULT_ORIGINS = "http://localhost:8080,http://127.0.0.1:8080,http://localhost:3000,http://localhost:5173"
ALLOWED_ORIGINS = [
    o.strip() for o in _os.environ.get("CORS_ORIGINS", _DEFAULT_ORIGINS).split(",") if o.strip()
]
# 跨域配置
app.add_middleware(
    CORSMiddleware,
    # allow_origins=["*"],
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# -------------------------- 全局异常处理器 --------------------------
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """统一拦截所有未捕获的异常，返回标准化响应"""
    logger.error(f"全局异常捕获: {str(exc)}", exc_info=True)
    # 返回规范格式，不暴露底层堆栈
    return JSONResponse(
        status_code=200,  # 接口层返回200，业务码标识错误
        content=fail_response(message="服务器异常，请稍后重试", code=5000)
    )

@app.exception_handler(ValueError)
async def value_error_handler(request: Request, exc: ValueError):
    """拦截参数校验类异常"""
    logger.warning(f"参数异常: {str(exc)}")
    return JSONResponse(
        status_code=200,
        content=fail_response(message=str(exc), code=4000)
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    """权限不足等 HTTP 异常，统一成业务响应格式"""
    return JSONResponse(
        status_code=exc.status_code,
        content=fail_response(message=str(exc.detail), code=4003),
    )

# 注册路由
app.include_router(auth.router, prefix="/api/v1/auth", tags=["Auth"])
# 如果user路由未实现，注释下一行即可
app.include_router(user.router, prefix="/api/v1/user", tags=["User"])
# 新增路由
app.include_router(menu.router, prefix="/api/v1/menu", tags=["Menu"])
app.include_router(timezone.router, prefix="/api/v1/timezone", tags=["Timezone"])
app.include_router(worklog.router, prefix="/api/v1/worklog", tags=["Worklog"])
app.include_router(system.router, prefix="/api/v1/system", tags=["System"])
# AI 能力（对话 / 配置 / Key 管理 / 用量）
app.include_router(ai.router, prefix="/api/v1/ai", tags=["AI"])
app.include_router(ai_platform.router, prefix="/api/v1/ai", tags=["AI Platform"])
app.include_router(ai_control.router, prefix="/api/v1/ai", tags=["AI Approvals"])
app.include_router(ai_workspace.router, prefix="/api/v1/ai", tags=["AI Workspace"])
app.include_router(ai_view.router, prefix="/api/v1/ai", tags=["AI View Preferences"])
app.include_router(ai_octop.router, prefix="/api/v1/ai", tags=["AI Octop Sync"])
app.include_router(ai_web.router, prefix="/api/v1/ai", tags=["AI Web"])
app.include_router(ai_c4.router, prefix="/api/v1/ai", tags=["AI Memory"])
app.include_router(ai_prompts.router, prefix="/api/v1/ai", tags=["AI Prompts"])
# AI Lab（管理员本地 AI 实验台：参数调试、对照、数据集与训练门禁）
app.include_router(ai_lab.router, prefix="/api/v1/ai-lab", tags=["AI Lab"])

app.include_router(ai_learning.router, prefix="/api/v1/ai-learning", tags=["AI Learning"])
app.include_router(ai_learning_studio.router, prefix="/api/v1/ai-learning", tags=["AI Learning Studio"])
app.include_router(ai_knowledge.router, prefix="/api/v1/ai-knowledge", tags=["AI Knowledge R9"])# AI Runtime 内部网关（runToken 鉴权，供 ai-runtime 服务的模型/工具回调）
app.include_router(ai_runtime_gateway.router, prefix="/api/v1/ai", tags=["AI Runtime Gateway"])
# 业务模块（日常记录 / 维护项目 / 项目 / 计划 / 问题 / 学习 / 配置）+ 系统管理
app.include_router(biz.router, prefix="/api/v1", tags=["Biz"])
# 汇报中心（看板数据 / 思维导图 / AI 报告 / CSV 导出）
# 注意：export.router 必须先于 report.router 注册，否则 report.py 的
# GET /export/{entity} 会抢先匹配 GET /export/templates（返回 4040 未知实体）。
# 报告导出（Word / PDF / PPT）
app.include_router(export.router, prefix="/api/v1/report", tags=["ReportExport"])
app.include_router(report.router, prefix="/api/v1/report", tags=["Report"])
app.include_router(ai_task.router, prefix="/api/v1", tags=["ReportTask"])
# PPT 模板库
app.include_router(ppt.router, prefix="/api/v1/ppt", tags=["PPT"])
# 日历 / 全局提醒
app.include_router(calendar.router, prefix="/api/v1/calendar", tags=["Calendar"])
# 思维导图
app.include_router(mindmap.router, prefix="/api/v1/mindmap", tags=["Mindmap"])
# Bug 管理 + 项目看板
app.include_router(bug.router, prefix="/api/v1/bug", tags=["Bug"])
# 年度计划：按年拆分导出 + AI 建议
app.include_router(plan.router, prefix="/api/v1/plan", tags=["Plan"])
# 自定义页面（数据连接等）
app.include_router(custom.router, prefix="/api/v1", tags=["Custom"])
# 数据连接：表浏览 / 表预览 / SQL 执行
app.include_router(connmeta.router, prefix="/api/v1", tags=["ConnMeta"])
# AI 助手 · 自动化（定时任务）
app.include_router(automation.router, prefix="/api/v1", tags=["Automation"])
# 项目链接台账
app.include_router(projlink.router, prefix="/api/v1/project", tags=["ProjectLink"])
# API Key 管理
app.include_router(apikey.router, prefix="/api/v1/apikey", tags=["ApiKey"])
# 项目信息知识库
app.include_router(project_info.router, prefix="/api/v1/project", tags=["ProjectInfo"])
app.include_router(project_intake.router, prefix="/api/v1/project-intake", tags=["ProjectIntake"])
app.include_router(screen.router, prefix="/api/v1", tags=["Screen"])
app.include_router(dataset.router, prefix="/api/v1/dataset", tags=["Dataset"])
app.include_router(ai_tools.router, prefix="/api/v1/report", tags=["AiTools"])
app.include_router(octop_ppt.router, prefix="/api/v1/report", tags=["OctopPpt"])
app.include_router(prompt_api.router, prefix="/api/v1/prompt", tags=["Prompt"])
# 本地 AI 模型（gateway 嵌入与管理员代理）
app.include_router(local_ai.router, prefix="/api/v1/local-ai", tags=["LocalAI"])
# 服务器监控
app.include_router(monitor.router, prefix="/api/v1/monitor", tags=["Monitor"])
app.include_router(hosts.router, prefix="/api/v1/hosts", tags=["Hosts"])
