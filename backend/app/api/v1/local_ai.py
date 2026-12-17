"""本地 AI 模型（gateway）管理员嵌入页与反向代理。"""

import json
import logging
import os
from pathlib import Path
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.models.user import Role, User

logger = logging.getLogger(__name__)
router = APIRouter()

_APP_DIR = Path(__file__).resolve().parents[2]
_UI_FILE = _APP_DIR / "templates" / "local_ai" / "app.html"
_UI_PLACEHOLDER = "__LOCAL_AI_BASE_JSON__"

_HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
}
_SKIP_REQUEST_HEADERS = _HOP_BY_HOP | {
    "host",
    "authorization",
    "cookie",
    "x-embed-token",
    "x-gateway-authorization",
    "content-length",
    "accept-encoding",
}
_SKIP_RESPONSE_HEADERS = _HOP_BY_HOP | {
    "content-length",
    "content-encoding",
    "content-type",
    "set-cookie",
}


def _gateway_base() -> str:
    return (os.environ.get("LOCAL_AI_GATEWAY_URL") or "").strip().rstrip("/")


def _public_base() -> str:
    return (os.environ.get("LOCAL_AI_PUBLIC_BASE") or _gateway_base()).strip().rstrip("/")


def _embed_token() -> str:
    return (os.environ.get("LOCAL_AI_EMBED_TOKEN") or "").strip()


def require_local_ai_admin(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    """仅管理员可使用本地 AI 模型页面与网关代理。"""
    role_code = ""
    if current_user.role_id:
        role = db.query(Role).filter(Role.id == current_user.role_id).first()
        role_code = ((role.role_code if role else "") or "").strip().lower()
    if (current_user.username or "").strip().lower() == "admin" or role_code == "admin":
        return current_user
    raise HTTPException(status_code=403, detail="仅管理员可使用本地 AI 模型")


@router.get("/ui")
def local_ai_ui():
    if not _UI_FILE.is_file():
        raise HTTPException(status_code=404, detail="本地 AI 页面文件不存在")
    html = _UI_FILE.read_text(encoding="utf-8")
    base_json = json.dumps(_public_base(), ensure_ascii=False).replace("</", "<\\/")
    html = html.replace(_UI_PLACEHOLDER, base_json)
    return HTMLResponse(
        content=html,
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


@router.api_route(
    "/gateway/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
)
async def local_ai_gateway(
    path: str,
    request: Request,
    _: User = Depends(require_local_ai_admin),
):
    """将浏览器请求代理到用户侧本地 AI 网关。

    浏览器只携带 self 的登录 Token；转发前剥离该 Token 并由服务端注入
    gateway 的嵌入令牌，避免把管理员密钥暴露给前端。
    """
    base = _gateway_base()
    embed_token = _embed_token()
    if not base or not embed_token:
        return JSONResponse(
            status_code=503,
            content={
                "error": {
                    "message": "本地 AI 网关未配置，请联系管理员",
                    "type": "server_error",
                }
            },
        )

    target = f"{base}/{quote(path, safe='/')}"
    if request.url.query:
        target = f"{target}?{request.url.query}"

    headers = {}
    for key, value in request.headers.items():
        if key.lower() in _SKIP_REQUEST_HEADERS:
            continue
        headers[key] = value
    # API 测试页可携带用户自有的 gateway API Key：浏览器侧把它放在
    # X-Gateway-Authorization，代理校验 self 登录态后再还原为 Authorization。
    gateway_authorization = (
        request.headers.get("x-gateway-authorization") or ""
    ).strip()
    if gateway_authorization and len(gateway_authorization) <= 4096:
        headers["Authorization"] = gateway_authorization
    headers["X-Embed-Token"] = embed_token
    headers["Accept-Encoding"] = "identity"

    body = await request.body()
    timeout = httpx.Timeout(connect=10.0, read=None, write=60.0, pool=10.0)
    client = httpx.AsyncClient(timeout=timeout)
    try:
        upstream_req = client.build_request(
            request.method, target, headers=headers, content=body
        )
        upstream = await client.send(upstream_req, stream=True)
    except Exception as exc:  # noqa: BLE001
        await client.aclose()
        logger.warning(
            "local AI gateway request failed: %s", exc.__class__.__name__
        )
        return JSONResponse(
            status_code=502,
            content={
                "error": {
                    "message": "本地 AI 网关暂时不可用",
                    "type": "bad_gateway",
                }
            },
        )

    response_headers = {}
    for key, value in upstream.headers.items():
        if key.lower() in _SKIP_RESPONSE_HEADERS:
            continue
        response_headers[key] = value
    response_headers["X-Accel-Buffering"] = "no"
    content_type = upstream.headers.get("content-type")
    if content_type and "text/event-stream" in content_type.lower():
        response_headers["Cache-Control"] = "no-cache"

    async def _relay():
        try:
            async for chunk in upstream.aiter_bytes():
                if chunk:
                    yield chunk
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "local AI gateway stream interrupted: %s",
                exc.__class__.__name__,
            )
        finally:
            try:
                await upstream.aclose()
            except Exception:  # noqa: BLE001
                pass
            try:
                await client.aclose()
            except Exception:  # noqa: BLE001
                pass

    return StreamingResponse(
        _relay(),
        status_code=upstream.status_code,
        headers=response_headers,
        media_type=content_type,
    )
