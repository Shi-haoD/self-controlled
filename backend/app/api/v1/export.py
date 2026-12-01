# -*- coding: utf-8 -*-
"""报告导出接口：Markdown -> Word / PDF / PPT"""

import io
from datetime import datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.core.exporter import EXPORTERS, MIME, TEMPLATES
from app.core.perms import require_perm
from app.utils.response import success_response
from app.models.user import User

router = APIRouter()


class ExportBody(BaseModel):
    format: str = "docx"
    template: str = "simple"
    title: str = "工作报告"
    markdown: str = ""


@router.get(
    "/export/templates",
    summary="导出模板列表",
    dependencies=[Depends(require_perm("report.ai.view"))],
)
async def list_templates(current_user: User = Depends(get_current_user)):
    return success_response(
        data={
            "templates": [
                {"value": k, "label": v["name"], "cover": v["cover"], "accent": v["accent"]}
                for k, v in TEMPLATES.items()
            ],
            "formats": [
                {"value": "docx", "label": "Word (.docx)"},
                {"value": "pptx", "label": "PPT (.pptx)"},
                {"value": "pdf", "label": "PDF (.pdf)"},
            ],
        }
    )


@router.post(
    "/export",
    summary="导出报告文件（Word / PDF / PPT）",
    dependencies=[Depends(require_perm("report.ai.view"))],
)
async def export_report(
    body: ExportBody,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    fmt = (body.format or "docx").lower()
    if fmt not in EXPORTERS:
        fmt = "docx"
    data = EXPORTERS[fmt](body.title or "工作报告", body.markdown or "", body.template)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    filename = f"{body.title or '工作报告'}-{stamp}.{fmt}"
    headers = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
        "Content-Length": str(len(data)),
        "Access-Control-Expose-Headers": "Content-Disposition",
    }
    return StreamingResponse(io.BytesIO(data), media_type=MIME[fmt], headers=headers)
