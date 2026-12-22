"""The single availability contract for Self's AI providers and models.

Only an enabled, fully configured OpenAI/Anthropic provider may be offered to
users or selected by a runtime path.  Callers must not re-implement their own
fallback chains: an explicitly bound provider that is disabled has to surface
an actionable error instead of silently calling another vendor.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.ai import AiProvider


class ProviderUnavailableError(ValueError):
    """The provider bound to this call cannot be used right now."""


def _model_names(raw: Any) -> list[str]:
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        try:
            data = json.loads(text)
        except (TypeError, ValueError):
            data = text.split(",")
    elif isinstance(raw, (list, tuple)):
        data = raw
    else:
        return []
    if not isinstance(data, (list, tuple)):
        return []
    out: list[str] = []
    for item in data:
        if isinstance(item, dict):
            value = item.get("id") or item.get("name") or item.get("model")
        else:
            value = item
        if value is None:
            continue
        name = str(value).strip()
        if name and name not in out:
            out.append(name)
    return out


def provider_preset_names(provider: AiProvider) -> list[str]:
    return _model_names(provider.models_preset)


def provider_model_names(provider: AiProvider) -> list[str]:
    """Saved models win.  A preset is a whitelist; the primary model is always usable."""
    preset = _model_names(provider.models_preset)
    saved = _model_names(provider.models_json)
    names = list(preset or saved)
    primary = str(provider.model or "").strip()
    if primary:
        names = [primary] + [name for name in names if name != primary]
    return names


def provider_model_items(provider: AiProvider) -> list[dict[str, Any]]:
    return [
        {"id": name, "name": name, "context": None, "tags": []}
        for name in provider_model_names(provider)
    ]


def provider_availability(provider: AiProvider) -> tuple[bool, str]:
    if int(provider.enabled or 0) != 1:
        return False, "该服务商已停用，请选择可用模型"
    protocol = str(provider.protocol or "openai").strip().lower() or "openai"
    if protocol not in ("openai", "anthropic"):
        return False, "该服务商协议不受支持，请选择可用服务商"
    if not str(provider.base_url or "").strip():
        return False, "该服务商配置不完整（缺少 Base URL），请选择可用服务商"
    if not str(provider.model or "").strip():
        return False, "该服务商配置不完整（缺少默认模型），请选择可用服务商"
    return True, ""


def available_providers(db: Session) -> list[AiProvider]:
    rows = (
        db.query(AiProvider)
        .order_by(AiProvider.is_default.desc(), AiProvider.id.asc())
        .all()
    )
    return [row for row in rows if provider_availability(row)[0]]


def catalog_version(db: Session) -> str:
    """Fingerprint every field that can change the usable catalog; never include secrets."""
    rows = db.query(AiProvider).order_by(AiProvider.id.asc()).all()
    snapshot = [
        {
            "id": row.id,
            "name": row.name,
            "baseUrl": row.base_url,
            "protocol": row.protocol,
            "model": row.model,
            "enabled": int(row.enabled or 0),
            "isDefault": int(row.is_default or 0),
            "models": row.models_json,
            "preset": row.models_preset,
            "hasKey": bool(row.api_key),
            "updated": str(row.update_time or row.create_time or ""),
        }
        for row in rows
    ]
    raw = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def available_catalog(db: Session) -> dict[str, Any]:
    rows = available_providers(db)
    providers = [
        {
            "id": row.id,
            "name": row.name,
            "protocol": row.protocol or "openai",
            "model": row.model,
            "isDefault": bool(row.is_default),
            "models": provider_model_items(row),
        }
        for row in rows
    ]
    default = rows[0] if rows else None
    return {
        "catalogVersion": catalog_version(db),
        "providers": providers,
        "defaultProviderId": default.id if default else None,
        "defaultModel": default.model if default else "",
    }


def resolve_provider(
    db: Session, provider_id: Optional[int] = None
) -> Optional[AiProvider]:
    """Explicit id wins and must be available; otherwise default then first available."""
    if provider_id not in (None, "", 0, "0"):
        try:
            pid = int(provider_id)
        except (TypeError, ValueError):
            raise ProviderUnavailableError("所选 AI 服务商无效，请选择可用服务商") from None
        row = db.get(AiProvider, pid)
        if row is None:
            raise ProviderUnavailableError("所选 AI 服务商不存在，请刷新后重新选择")
        ok, reason = provider_availability(row)
        if not ok:
            raise ProviderUnavailableError(reason)
        return row
    rows = available_providers(db)
    return rows[0] if rows else None
