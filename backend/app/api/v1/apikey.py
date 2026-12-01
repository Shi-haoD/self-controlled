"""API Key 管理：公共 Key（管理员）/ 私有 Key（本人），加密存储 + 脱敏 + 测试 + 审计"""

import base64
import hashlib
import json
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.core.perms import require_perm
from app.models.ai import AiApiKey, AiKeyAudit
from app.models.user import User
from app.utils.response import fail_response, success_response

router = APIRouter()
logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------
# 简单可逆加密（基于 SECRET_KEY 的流式异或 + HMAC 校验）
# 目的：数据库里不出现明文；不引入额外依赖
# --------------------------------------------------------------------------
def _secret() -> bytes:
    import os

    raw = os.environ.get("SECRET_KEY") or os.environ.get("JWT_SECRET") or "self-controlled-default-secret"
    return hashlib.sha256(raw.encode("utf-8")).digest()


def encrypt_key(plain: str) -> str:
    key = _secret()
    data = plain.encode("utf-8")
    out = bytes(b ^ key[i % len(key)] for i, b in enumerate(data))
    mac = hashlib.sha256(key + data).hexdigest()[:16]
    return base64.urlsafe_b64encode(out).decode() + "." + mac


def decrypt_key(enc: str) -> str:
    try:
        body, mac = enc.split(".", 1)
        key = _secret()
        data = base64.urlsafe_b64decode(body.encode())
        plain = bytes(b ^ key[i % len(key)] for i, b in enumerate(data))
        if hashlib.sha256(key + plain).hexdigest()[:16] != mac:
            return ""
        return plain.decode("utf-8")
    except Exception:  # noqa: BLE001
        return ""


def mask_key(plain: str) -> str:
    if not plain:
        return ""
    if len(plain) <= 8:
        return plain[:2] + "****"
    return f"{plain[:4]}****{plain[-4:]}"


def _models(k: AiApiKey) -> list:
    try:
        data = json.loads(k.models_json or "[]")
        return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001
        return []


async def _upstream_models(provider: str, base_url: str | None, plain: str):
    """向上游要模型列表，返回 (ok, models, msg)"""
    import httpx

    base = (base_url or "https://api.openai.com").rstrip("/")
    # 用户可能把完整路径也贴进来，这里兼容一下
    for suffix in ("/chat/completions", "/v1/chat/completions", "/messages"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
    if base.endswith("/v1"):
        models_url = f"{base}/models"
    else:
        models_url = f"{base}/v1/models"

    headers = {"Authorization": f"Bearer {plain}"}
    if provider == "anthropic":
        headers = {"x-api-key": plain, "anthropic-version": "2023-06-01"}
        models_url = f"{base}/v1/models"

    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.get(models_url, headers=headers)
            if r.status_code >= 400:
                return False, [], f"HTTP {r.status_code}：{r.text[:120]}"
            data = r.json()
            items = data.get("data") or data.get("models") or []
            names = []
            for it in items:
                if isinstance(it, str):
                    names.append(it)
                elif isinstance(it, dict):
                    n = it.get("id") or it.get("name") or it.get("model")
                    if n:
                        names.append(str(n))
            names = sorted({n for n in names if n})
            return True, names, f"拉到 {len(names)} 个模型"
    except Exception as e:  # noqa: BLE001
        return False, [], str(e)[:180]


def _audit(db: Session, key: AiApiKey, action: str, user: User, detail: str = ""):
    db.add(
        AiKeyAudit(
            key_id=key.id,
            key_name=key.name,
            action=action,
            operator=getattr(user, "username", ""),
            detail=detail[:250],
        )
    )


def _row(k: AiApiKey, with_full: bool = False) -> Dict[str, Any]:
    return {
        "id": k.id,
        "name": k.name,
        "provider": k.provider,
        "baseUrl": k.base_url,
        "siteUrl": k.site_url,
        "modelCount": len(_models(k)),
        "mask": k.key_mask,
        "key": decrypt_key(k.key_encrypted) if with_full else None,
        "scope": k.scope,
        "ownerId": k.owner_id,
        "ownerName": k.owner_name,
        "enabled": k.enabled,
        "lastTestAt": k.last_test_at.isoformat() if k.last_test_at else None,
        "lastTestOk": k.last_test_ok,
        "lastTestMsg": k.last_test_msg,
        "remark": k.remark,
        "updateTime": k.update_time.isoformat() if k.update_time else None,
    }


def _is_admin(user: User) -> bool:
    return getattr(user, "username", "") == "admin"


@router.get("/keys", summary="Key 列表（管理员看公共，个人看私有）")
def list_keys(
    scope: str = "public",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(AiApiKey)
    if scope == "private":
        q = q.filter(AiApiKey.scope == "private", AiApiKey.owner_id == current_user.id)
    else:
        q = q.filter(AiApiKey.scope == "public")
    rows = q.order_by(AiApiKey.id.desc()).all()
    return success_response(data=[_row(k) for k in rows])


@router.post("/keys", summary="新增 Key", dependencies=[Depends(require_perm("ai.manage.update"))])
def create_key(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    plain = (body.get("key") or "").strip()
    if not body.get("name") or not plain:
        return fail_response(message="名称和 Key 不能为空", code=4000)
    scope = body.get("scope") or "public"
    if scope == "public" and not _is_admin(current_user):
        return fail_response(message="只有管理员能创建公共 Key", code=4003)
    if scope == "private":
        # 私有 key 任何登录用户都可以为自己创建
        pass
    row = AiApiKey(
        name=str(body["name"])[:100],
        provider=(body.get("provider") or "openai")[:50],
        base_url=(body.get("baseUrl") or "")[:255] or None,
        site_url=(body.get("siteUrl") or "")[:255] or None,
        key_encrypted=encrypt_key(plain),
        key_mask=mask_key(plain),
        scope=scope,
        owner_id=current_user.id if scope == "private" else None,
        owner_name=(current_user.real_name or current_user.username) if scope == "private" else None,
        enabled=1,
        remark=(body.get("remark") or "")[:255] or None,
    )
    db.add(row)
    db.flush()
    _audit(db, row, "create", current_user, f"scope={scope}")
    db.commit()
    logger.info("API Key created: name=%s by=%s", row.name, current_user.username)
    return success_response(data=_row(row), message="已创建")


@router.put("/keys/{kid}", summary="修改 / 启停")
def update_key(
    kid: int,
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(AiApiKey).filter(AiApiKey.id == kid).first()
    if not row:
        return fail_response(message="Key 不存在", code=4004)
    if row.scope == "public" and not _is_admin(current_user):
        return fail_response(message="只有管理员能修改公共 Key", code=4003)
    if row.scope == "private" and row.owner_id != current_user.id and not _is_admin(current_user):
        return fail_response(message="无权修改他人的私有 Key", code=4003)

    if "name" in body:
        row.name = str(body["name"])[:100]
    if "provider" in body:
        row.provider = str(body["provider"])[:50]
    if "baseUrl" in body:
        row.base_url = (body["baseUrl"] or "")[:255] or None
    if "siteUrl" in body:
        row.site_url = (body["siteUrl"] or "")[:255] or None
    if "remark" in body:
        row.remark = (body["remark"] or "")[:255] or None
    if "key" in body and body["key"]:
        plain = str(body["key"]).strip()
        row.key_encrypted = encrypt_key(plain)
        row.key_mask = mask_key(plain)
    if "enabled" in body:
        row.enabled = 1 if body["enabled"] else 0
        _audit(db, row, "toggle", current_user, f"enabled={row.enabled}")
    db.commit()
    return success_response(data=_row(row), message="已保存")


@router.delete("/keys/{kid}", summary="删除 Key", dependencies=[Depends(require_perm("ai.manage.update"))])
def delete_key(
    kid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(AiApiKey).filter(AiApiKey.id == kid).first()
    if not row:
        return fail_response(message="Key 不存在", code=4004)
    if row.scope == "public" and not _is_admin(current_user):
        return fail_response(message="只有管理员能删除公共 Key", code=4003)
    _audit(db, row, "delete", current_user, row.key_mask or "")
    db.delete(row)
    db.commit()
    return success_response(message="已删除")


@router.post("/keys/{kid}/test", summary="测试连通性")
async def test_key(
    kid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(AiApiKey).filter(AiApiKey.id == kid).first()
    if not row:
        return fail_response(message="Key 不存在", code=4004)
    if row.scope == "public" and not _is_admin(current_user):
        return fail_response(message="只有管理员能测试公共 Key", code=4003)

    plain = decrypt_key(row.key_encrypted)
    if not plain:
        return fail_response(message="Key 解密失败，请重新填写", code=5000)

    ok, msg = False, ""
    try:
        import httpx

        base = (row.base_url or "https://api.openai.com").rstrip("/")
        headers = {"Authorization": f"Bearer {plain}"}
        if row.provider == "anthropic":
            headers = {"x-api-key": plain, "anthropic-version": "2023-06-01"}
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(f"{base}/v1/models", headers=headers)
            ok = r.status_code < 400
            msg = f"HTTP {r.status_code}"
            if ok:
                try:
                    data = r.json()
                    n = len(data.get("data") or [])
                    msg = f"连通正常，{n} 个模型"
                except Exception:  # noqa: BLE001
                    msg = "连通正常"
    except Exception as e:  # noqa: BLE001
        ok, msg = False, str(e)[:200]

    row.last_test_at = datetime.now()
    row.last_test_ok = 1 if ok else 0
    row.last_test_msg = msg[:240]
    _audit(db, row, "test", current_user, f"{'OK' if ok else 'FAIL'}: {msg[:150]}")
    db.commit()
    logger.info("API Key test: id=%s ok=%s msg=%s", kid, ok, msg)
    return success_response(data={"ok": ok, "message": msg})


@router.post("/test-raw", summary="不落库，直接测一组连接参数")
async def test_raw(
    body: Dict[str, Any],
    current_user: User = Depends(get_current_user),
):
    plain = (body.get("key") or "").strip()
    if not plain:
        return fail_response(message="请填写 Key", code=4000)
    provider = body.get("provider") or "openai"
    ok, models, msg = await _upstream_models(provider, body.get("baseUrl"), plain)
    if ok:
        return success_response(
            data={"ok": True, "message": f"连通正常，{len(models)} 个模型", "models": models}
        )
    return success_response(data={"ok": False, "message": msg, "models": []})


@router.post("/keys/{kid}/models", summary="拉取该 Key 可用的模型")
async def key_models(
    kid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(AiApiKey).filter(AiApiKey.id == kid).first()
    if not row:
        return fail_response(message="Key 不存在", code=4004)
    if row.scope == "public" and not _is_admin(current_user):
        return fail_response(message="只有管理员能读取公共 Key 的模型", code=4003)
    if row.scope == "private" and row.owner_id != current_user.id and not _is_admin(current_user):
        return fail_response(message="无权读取他人的私有 Key", code=4003)

    plain = decrypt_key(row.key_encrypted)
    if not plain:
        return fail_response(message="Key 解密失败，请重新填写", code=5000)

    ok, models, msg = await _upstream_models(row.provider, row.base_url, plain)
    if ok:
        row.models_json = json.dumps(models, ensure_ascii=False)
        row.last_test_at = datetime.now()
        row.last_test_ok = 1
        row.last_test_msg = msg[:240]
        _audit(db, row, "models", current_user, msg[:150])
        db.commit()
    return success_response(data={"ok": ok, "message": msg, "models": models})


@router.get("/keys/audit", summary="Key 审计日志")
def key_audit(
    limit: int = 200,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = db.query(AiKeyAudit).order_by(AiKeyAudit.id.desc()).limit(min(limit, 500)).all()
    return success_response(
        data=[
            {
                "id": r.id,
                "keyId": r.key_id,
                "keyName": r.key_name,
                "action": r.action,
                "operator": r.operator,
                "detail": r.detail,
                "time": r.create_time.isoformat() if r.create_time else None,
            }
            for r in rows
        ]
    )
