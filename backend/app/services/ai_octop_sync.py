"""Self Controlled → Octop synchronization for MCP access and skill packages.

The Self database remains the source of truth. Octop is changed only through
its own HTTP API, and only resources recorded in ai_octop_link are ever
removed. Third-party Octop packages and unrelated agent bindings are kept.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import secrets
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import httpx
from sqlalchemy.orm import Session

from app.models.ai import AiExpert, AiSkill, AiSkillPackage, AiSkillPackageItem
from app.models.ai_octop import AiMcpIntegrationToken, AiOctopLink, AiOctopSyncState
from app.models.user import User
from app.services import ai_skill_bindings

logger = logging.getLogger(__name__)

TOKEN_NAME = "octop"
TOKEN_PREFIX = "scmcp_"
TOKEN_SCOPES = ["mcp.read"]
SLUG_PREFIX = "sc-"
MARKER_PREFIX = "[self-controlled-sync:"
CONNECTOR_NAME = "self_controlled"
PKG_KINDS = ("library", "package", "expert_package")
_SYNC_LOCK = threading.Lock()
_SCHED_LOCK = threading.Lock()
_SCHED_TIMER: Optional[threading.Timer] = None


class OctopSyncError(Exception):
    """A safe, user-facing synchronization error (never contains credentials)."""


# --------------------------------------------------------------------------
# Credential helpers
# --------------------------------------------------------------------------

def _fernet():
    from cryptography.fernet import Fernet
    from app.core.config import settings  # type: ignore

    key = (getattr(settings, "SECRET_KEY", "") or "self-controlled")[:32].ljust(32, "0").encode()
    return Fernet(base64.urlsafe_b64encode(key))


def _encrypt(raw: str) -> str:
    return _fernet().encrypt(raw.encode("utf-8")).decode("ascii")


def _decrypt(cipher: str) -> str:
    try:
        return _fernet().decrypt(cipher.encode("ascii")).decode("utf-8")
    except Exception:  # noqa: BLE001
        return ""


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def issue_token(db: Session, actor: Optional[User] = None) -> Tuple[str, AiMcpIntegrationToken]:
    """Create or rotate the one dedicated machine token; plaintext is returned once."""
    row = db.query(AiMcpIntegrationToken).filter(AiMcpIntegrationToken.name == TOKEN_NAME).first()
    if row is None:
        row = AiMcpIntegrationToken(name=TOKEN_NAME)
        db.add(row)
    raw = TOKEN_PREFIX + secrets.token_urlsafe(32)
    row.token_hash = _hash_token(raw)
    row.token_hint = raw[:10] + "…"
    row.token_cipher = _encrypt(raw)
    row.user_id = int(actor.id) if actor is not None else int(row.user_id or _first_admin_id(db) or 1)
    row.scopes = list(TOKEN_SCOPES)
    row.enabled = True
    row.revoked_at = None
    row.last_used_at = None
    row.created_by = int(actor.id) if actor is not None else row.user_id
    db.commit()
    db.refresh(row)
    return raw, row


def _first_admin_id(db: Session) -> Optional[int]:
    from app.core.perms import is_superuser

    for u in db.query(User).filter(User.status == 1).order_by(User.id).limit(80).all():
        if not getattr(u, "must_change_password", False) and is_superuser(u, db):
            return int(u.id)
    return None


def _admin_actor(db: Session, preferred: Optional[User] = None) -> Optional[User]:
    if preferred is not None and preferred.id:
        return preferred
    uid = _first_admin_id(db)
    return db.get(User, uid) if uid else None


def authenticate_mcp_token(db: Session, raw: str) -> Optional[User]:
    """Resolve a scoped integration token. This never grants general API access."""
    raw = (raw or "").strip()
    if not raw.startswith(TOKEN_PREFIX) or len(raw) > 200:
        return None
    row = (
        db.query(AiMcpIntegrationToken)
        .filter(AiMcpIntegrationToken.token_hash == _hash_token(raw), AiMcpIntegrationToken.name == TOKEN_NAME)
        .first()
    )
    if row is None or not row.enabled or row.revoked_at is not None:
        return None
    if "mcp.read" not in (row.scopes or []):
        return None
    user = db.get(User, int(row.user_id)) if row.user_id else None
    if user is None or int(getattr(user, "status", 0) or 0) != 1:
        return None
    if bool(getattr(user, "must_change_password", False)):
        return None
    now = datetime.now()
    if row.last_used_at is None or (now - row.last_used_at).total_seconds() > 60:
        row.last_used_at = now
        try:
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
    return user


def _configured() -> bool:
    return bool(os.environ.get("OCTOP_JWT_SECRET_B64", "").strip())


def _auto_enabled() -> bool:
    return _configured() and os.environ.get("SC_OCTOP_SYNC_AUTO", "1").lower() not in ("0", "false", "off", "no")


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def _slug(code: str) -> str:
    """Deterministic Octop skill slug. Only slugs with our prefix are ever removed."""
    cleaned = re.sub(r"[^a-z0-9]+", "-", str(code or "").lower()).strip("-")[:44] or "skill"
    return SLUG_PREFIX + cleaned + "-" + hashlib.sha1(str(code or "").encode("utf-8")).hexdigest()[:8]


def _dt_text(value: Optional[datetime]) -> Optional[str]:
    return value.strftime("%Y-%m-%d %H:%M:%S") if value else None


def _sha_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _skill_markdown(skill: AiSkill, slug: str) -> str:
    desc = (skill.description or skill.title or skill.code or "")[:800]
    title = skill.title or skill.code or "技能"
    body = (skill.instructions or "").strip()
    return (
        "---\n"
        f"name: {slug}\n"
        f"description: {json.dumps(desc, ensure_ascii=False)}\n"
        "---\n\n"
        f"# {title}\n\n"
        f"> 由 Self Controlled 自动同步 · {skill.code} · v{int(skill.version or 1)}\n\n"
        f"{body}\n"
    )


def _is_shared(skill: AiSkill) -> bool:
    return bool(skill.builtin) or skill.owner_id is None


def _package_hash(name: str, description: str, skills: List[Dict[str, Any]]) -> str:
    raw = json.dumps({
        "name": name, "description": description,
        "skills": [[s["slug"], s["content_hash"]] for s in skills],
    }, ensure_ascii=False, sort_keys=True)
    return _sha_text(raw)


def _skill_entry(skill: AiSkill) -> Dict[str, Any]:
    slug = _slug(skill.code or str(skill.id))
    content = _skill_markdown(skill, slug)
    return {
        "id": int(skill.id), "code": skill.code or "", "title": skill.title or skill.code or "",
        "slug": slug, "content": content, "content_hash": _sha_text(content), "version": int(skill.version or 1),
    }


def _desired_plan(db: Session, actor: Optional[User] = None) -> Dict[str, Any]:
    """Build the authoritative Octop-side plan without making any network calls."""
    actor = _admin_actor(db, actor)
    shared_rows = [
        s for s in db.query(AiSkill).filter(AiSkill.enabled.is_(True)).order_by(AiSkill.id).all()
        if _is_shared(s)
    ]
    shared = {int(s.id): _skill_entry(s) for s in shared_rows}
    package_rows = db.query(AiSkillPackage).filter(AiSkillPackage.enabled.is_(True)).order_by(AiSkillPackage.id).all()
    expert_rows = db.query(AiExpert).order_by(AiExpert.sort_order, AiExpert.id).all()

    definitions: List[Dict[str, Any]] = []

    def add(kind: str, key: str, name: str, description: str, entries: List[Dict[str, Any]]) -> None:
        if not entries:
            return
        seen: set = set()
        unique = []
        for e in entries:
            if e["slug"] in seen:
                continue
            seen.add(e["slug"])
            unique.append(e)
        definitions.append({
            "kind": kind, "local_key": key, "name": name[:180], "description": description,
            "skills": unique, "local_hash": _package_hash(name, description, unique),
        })

    add(
        "library", "all", "Self · 共享技能库",
        "由 Self Controlled 自动同步：当前启用中的共享技能，供 Octop 只读查阅。请勿在此手工修改，更新以 Self 为准。",
        list(shared.values()),
    )
    for pkg in package_rows:
        rows = (
            db.query(AiSkillPackageItem, AiSkill)
            .join(AiSkill, AiSkill.id == AiSkillPackageItem.skill_id)
            .filter(AiSkillPackageItem.package_id == pkg.id)
            .order_by(AiSkillPackageItem.sort_order, AiSkillPackageItem.id)
            .all()
        )
        entries = [shared[int(s.id)] for _, s in rows if int(s.id) in shared]
        add(
            "package", pkg.code or str(pkg.id), f"Self · {pkg.name or pkg.code}",
            (pkg.description or "Self Controlled 技能包自动同步")[:1500], entries,
        )
    expert_payload: Dict[str, List[Dict[str, Any]]] = {}
    for expert in expert_rows:
        entries = []
        try:
            plan = ai_skill_bindings.resolve_expert_skill_plan(db, expert, actor) if actor is not None else {}
            for brief in plan.get("effectiveSkills") or []:
                try:
                    sid = int(brief.get("id"))
                except Exception:  # noqa: BLE001
                    continue
                if sid in shared:
                    entries.append(shared[sid])
        except Exception as exc:  # noqa: BLE001
            logger.warning("octop sync: 无法解析专家 %s 的技能: %s", getattr(expert, "code", "?"), str(exc)[:160])
        expert_payload[expert.code or str(expert.id)] = entries
        if expert.enabled:
            add(
                "expert_package", expert.code or str(expert.id), f"Self · {expert.name} · 专家技能",
                "由 Self Controlled 自动同步：该专家当前有效、已启用的共享技能。", entries,
            )

    return {
        "packages": definitions,
        "experts": [{"code": e.code or str(e.id), "name": e.name, "enabled": bool(e.enabled), "skills": expert_payload.get(e.code or str(e.id), [])} for e in expert_rows],
        "sharedSkills": len(shared), "enabledPackages": len(package_rows),
        "enabledExperts": sum(1 for e in expert_rows if e.enabled),
        "allSkills": int(db.query(AiSkill).count()),
    }


# --------------------------------------------------------------------------
# Octop HTTP transport and connector verification
# --------------------------------------------------------------------------

class OctopTransport:
    """Authenticated Octop admin transport used only for server-to-server sync."""

    def __init__(self):
        from app.api.v1.octop_ppt import OCTOP_URL
        self.base_url = str(OCTOP_URL).rstrip("/")
        self._client = httpx.Client(base_url=self.base_url, timeout=httpx.Timeout(120.0, connect=10.0))

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:  # noqa: BLE001
            pass

    def request(self, method: str, path: str, json_body: Any = None) -> Any:
        from app.api.v1.octop_ppt import mint_token

        headers = {"Authorization": "Bearer " + mint_token(1800)}
        try:
            resp = self._client.request(method, path, headers=headers, json=json_body)
        except httpx.HTTPError as exc:
            raise OctopSyncError(f"无法连接 Octop：{type(exc).__name__}") from exc
        if resp.status_code >= 400:
            detail = ""
            try:
                body = resp.json()
                detail = body.get("detail") or body.get("message") or body.get("error") or ""
            except Exception:  # noqa: BLE001
                detail = (resp.text or "")[:200]
            if not isinstance(detail, str):
                detail = json.dumps(detail, ensure_ascii=False)[:300]
            raise OctopSyncError(f"Octop API {method} {path.split('?')[0]} 返回 {resp.status_code}：{str(detail)[:300]}")
        if resp.status_code == 204 or not resp.content:
            return None
        try:
            return resp.json()
        except Exception as exc:  # noqa: BLE001
            raise OctopSyncError("Octop 返回了无法解析的响应") from exc


def _ensure_token_raw(db: Session, actor: Optional[User], rotate: bool = False) -> Tuple[str, AiMcpIntegrationToken]:
    row = db.query(AiMcpIntegrationToken).filter(AiMcpIntegrationToken.name == TOKEN_NAME).first()
    raw = ""
    if row is not None and not rotate and row.enabled and row.revoked_at is None:
        raw = _decrypt(row.token_cipher or "")
    if not raw:
        raw, row = issue_token(db, actor)
    return raw, row


def _connector_summary(servers: Dict[str, Any]) -> Dict[str, Any]:
    entry = servers.get(CONNECTOR_NAME) if isinstance(servers, dict) else None
    if not isinstance(entry, dict):
        return {"found": False}
    headers = entry.get("headers") if isinstance(entry.get("headers"), dict) else {}
    return {
        "found": True, "enabled": bool(entry.get("enabled")), "transport": entry.get("transport") or "",
        "url": entry.get("url") or "", "headerNames": sorted(str(k) for k in headers.keys()),
        "hasAuthorization": any(k.lower() == "authorization" for k in headers.keys()),
    }


def _verify_connector(db: Session, transport: OctopTransport, actor: Optional[User]) -> Dict[str, Any]:
    servers_resp = transport.request("GET", "/api/connectors/custom-mcp") or {}
    servers = servers_resp.get("servers") if isinstance(servers_resp, dict) else servers_resp
    if not isinstance(servers, dict):
        servers = {}
    before = _connector_summary(servers)
    if not before["found"]:
        raise OctopSyncError("Octop 中未找到 self_controlled 自定义 MCP 连接器，请先创建后再同步")
    for attempt in range(2):
        raw, row = _ensure_token_raw(db, actor, rotate=attempt == 1)
        body = {
            "enabled": True,
            "headers": {"Authorization": "Bearer " + raw, "X-MCP-Key": None},
        }
        transport.request("PATCH", f"/api/connectors/custom-mcp/servers/{CONNECTOR_NAME}", body)
        test = transport.request("POST", "/api/connectors/custom-mcp/test", {"name": CONNECTOR_NAME}) or {}
        if isinstance(test, dict) and test.get("ok"):
            tools = test.get("tools") if isinstance(test.get("tools"), list) else []
            after = before
            try:
                saved = transport.request("GET", "/api/connectors/custom-mcp") or {}
                saved_servers = saved.get("servers") if isinstance(saved, dict) else saved
                if isinstance(saved_servers, dict):
                    after = _connector_summary(saved_servers)
            except OctopSyncError:
                # The successful protocol probe is authoritative when the post-save read is unavailable.
                pass
            return {
                "ok": True, "statusCode": test.get("status_code") or test.get("statusCode"),
                "toolCount": test.get("tool_count") if isinstance(test.get("tool_count"), int) else len(tools),
                "tokenHint": row.token_hint or "", "rotated": attempt == 1,
                "connector": after, "connectorBefore": before,
            }
        if attempt == 0:
            logger.info("octop sync: connector verification failed, rotating scoped token once")
            continue
        msg = ""
        if isinstance(test, dict):
            msg = str(test.get("error") or test.get("message") or "")[:300]
        raise OctopSyncError("Octop MCP 连接验证失败：" + (msg or "认证未通过"))
    raise OctopSyncError("Octop MCP 连接验证失败")


# --------------------------------------------------------------------------
# Desired resources → Octop
# --------------------------------------------------------------------------

def _find_link(db: Session, kind: str, local_key: str) -> Optional[AiOctopLink]:
    return (
        db.query(AiOctopLink)
        .filter(AiOctopLink.kind == kind, AiOctopLink.local_key == local_key)
        .first()
    )


def _package_description(kind: str, key: str, description: str) -> str:
    return f"{MARKER_PREFIX}{kind}:{key}] {description}"[:1900]


def _remote_skill_slugs(detail: Any) -> List[str]:
    if not isinstance(detail, dict):
        return []
    skills = detail.get("skills") or []
    out: List[str] = []
    for item in skills:
        if not isinstance(item, dict):
            continue
        slug = str(item.get("slug") or item.get("name") or "").strip()
        if slug and ("/" not in slug) and (".." not in slug):
            out.append(slug)
    return out


def _upsert_package(db: Session, transport: OctopTransport, desired: Dict[str, Any], actor: Optional[User]) -> AiOctopLink:
    kind, key = desired["kind"], desired["local_key"]
    link = _find_link(db, kind, key)
    remote_id = link.remote_id if link is not None and link.status != "retired" else None
    desc = _package_description(kind, key, desired.get("description") or "Self Controlled 自动同步")
    body = {
        "name": desired["name"], "description": desc, "shared": True, "visibility": "all",
        "copy_policy": "snapshot", "allow_download": True,
    }
    if remote_id:
        try:
            transport.request("PATCH", f"/api/skill-packages/{remote_id}", {
                "name": desired["name"], "description": desc, "shared": True, "visibility": "all",
            })
        except OctopSyncError as exc:
            if " 404" not in str(exc):
                raise
            remote_id = None
    if not remote_id:
        created = transport.request("POST", "/api/skill-packages", body) or {}
        remote_id = str(created.get("skill_package_id") or created.get("id") or "")
        if not remote_id:
            raise OctopSyncError("Octop 创建技能包后未返回 ID")
    if link is None:
        link = AiOctopLink(kind=kind, local_key=key)
        db.add(link)
    link.remote_id = remote_id
    link.remote_name = desired["name"]
    link.status = "pending"
    link.error = None
    db.commit()

    detail = transport.request("GET", f"/api/skill-packages/{remote_id}") or {}
    remote_slugs = _remote_skill_slugs(detail)
    wanted = {s["slug"]: s for s in desired["skills"]}
    for slug in remote_slugs:
        if slug.startswith(SLUG_PREFIX) and slug not in wanted:
            transport.request("DELETE", f"/api/skill-packages/{remote_id}/skills/{slug}")
    for slug, skill in wanted.items():
        if slug in remote_slugs:
            transport.request("PUT", f"/api/skill-packages/{remote_id}/skills/{slug}", {"content": skill["content"]})
        else:
            transport.request("POST", f"/api/skill-packages/{remote_id}/skills", {
                "name": slug, "content": skill["content"], "overwrite": True,
            })
    link.local_hash = desired["local_hash"]
    link.status = "synced"
    link.error = None
    link.last_synced_at = datetime.now()
    link.details = {"skillCount": len(desired["skills"]), "kind": kind}
    db.commit()
    return link


def _retire_link(db: Session, transport: OctopTransport, link: AiOctopLink) -> None:
    remote_id = link.remote_id
    if remote_id:
        try:
            transport.request("DELETE", f"/api/skill-packages/{remote_id}")
        except OctopSyncError as exc:
            if " 404" not in str(exc):
                raise
    link.status = "retired"
    link.remote_id = None
    link.local_hash = None
    link.error = None
    link.last_synced_at = datetime.now()
    link.details = {"retired": True}
    db.commit()


def _agent_list(transport: OctopTransport) -> List[Dict[str, Any]]:
    data = transport.request("GET", "/api/agents")
    if isinstance(data, dict):
        data = data.get("agents") or data.get("items") or []
    return [a for a in (data or []) if isinstance(a, dict)]


def _agent_expert_code(agent: Dict[str, Any]) -> str:
    config = agent.get("config") if isinstance(agent.get("config"), dict) else {}
    src = config.get("expert_source") if isinstance(config.get("expert_source"), dict) else {}
    return str(src.get("slug") or agent.get("template_name") or "").strip()


def _sync_agents(db: Session, transport: OctopTransport, plan: Dict[str, Any], managed_ids: set) -> Dict[str, Any]:
    """Ensure matched Octop agents consume exactly our latest per-expert package + MCP."""
    agents = _agent_list(transport)
    by_code: Dict[str, List[Dict[str, Any]]] = {}
    for a in agents:
        code = _agent_expert_code(a)
        if code:
            by_code.setdefault(code, []).append(a)
    for ex in plan["experts"]:
        code = ex["code"]
        matched = by_code.get(code) or []
        link = _find_link(db, "expert_package", code)
        desired_pkg_id = link.remote_id if (ex["enabled"] and link is not None and link.status == "synced") else None
        if not matched:
            continue
        for a in matched:
            aid = str(a.get("agent_id") or a.get("id") or "")
            if not aid:
                continue
            old_ids = [str(x) for x in (a.get("skill_package_ids") or [])]
            old_mcp = [str(x) for x in (a.get("mcp_servers") or [])]
            new_ids = [x for x in old_ids if x not in managed_ids]
            if desired_pkg_id and desired_pkg_id not in new_ids:
                new_ids.append(desired_pkg_id)
            new_mcp = list(old_mcp)
            if ex["enabled"] and CONNECTOR_NAME not in new_mcp:
                new_mcp.append(CONNECTOR_NAME)
            if new_ids != old_ids or new_mcp != old_mcp:
                transport.request("PATCH", f"/api/agents/{aid}", {
                    "skill_package_ids": new_ids, "mcp_servers": new_mcp,
                })
            agent_link = _find_link(db, "agent", code)
            if agent_link is None:
                agent_link = AiOctopLink(kind="agent", local_key=code)
                db.add(agent_link)
            agent_link.remote_id = aid
            agent_link.remote_name = a.get("name") or code
            agent_link.status = "synced"
            agent_link.error = None
            agent_link.last_synced_at = datetime.now()
            agent_link.details = {"expertPackageId": desired_pkg_id, "enabled": ex["enabled"]}
            db.commit()
    return {"matchedAgents": sum(1 for ex in plan["experts"] if by_code.get(ex["code"])),
            "expertCount": len(plan["experts"])}


# --------------------------------------------------------------------------
# Sync state and orchestration
# --------------------------------------------------------------------------

def _get_state(db: Session) -> AiOctopSyncState:
    state = db.get(AiOctopSyncState, 1)
    if state is None:
        state = AiOctopSyncState(id=1, status="never", message="尚未同步")
        db.add(state)
        db.commit()
        db.refresh(state)
    return state


def _links_public(db: Session) -> List[Dict[str, Any]]:
    rows = db.query(AiOctopLink).order_by(AiOctopLink.kind, AiOctopLink.local_key).all()
    return [{
        "id": r.id, "kind": r.kind, "localKey": r.local_key, "remoteId": r.remote_id,
        "remoteName": r.remote_name, "localHash": r.local_hash, "status": r.status, "error": r.error,
        "lastSyncedAt": _dt_text(r.last_synced_at), "details": r.details or {},
    } for r in rows]


def sync_status(db: Session, actor: Optional[User] = None) -> Dict[str, Any]:
    state = _get_state(db)
    token = db.query(AiMcpIntegrationToken).filter(AiMcpIntegrationToken.name == TOKEN_NAME).first()
    plan = _desired_plan(db, actor)
    links = db.query(AiOctopLink).all()
    link_map = {(l.kind, l.local_key): l for l in links}
    pending: List[str] = []
    for d in plan["packages"]:
        l = link_map.get((d["kind"], d["local_key"]))
        if l is None or l.status != "synced" or l.remote_id is None or l.local_hash != d["local_hash"]:
            pending.append(f"{d['kind']}:{d['local_key']}")
    desired_keys = {(d["kind"], d["local_key"]) for d in plan["packages"]}
    for l in links:
        if l.kind in PKG_KINDS and l.status != "retired" and (l.kind, l.local_key) not in desired_keys:
            pending.append(f"{l.kind}:{l.local_key}")
    for ex in plan["experts"]:
        al = link_map.get(("agent", ex["code"]))
        if ex["enabled"] and (al is None or al.status != "synced" or al.remote_id is None):
            pending.append("agent:" + ex["code"])
    return {
        "configured": _configured(), "autoSync": _auto_enabled(),
        "status": state.status, "message": state.message or "",
        "lastAttemptAt": _dt_text(state.last_attempt_at), "lastSuccessAt": _dt_text(state.last_success_at),
        "summary": state.summary or {}, "connectorVerification": state.connector_verification or {},
        "token": ({
            "exists": True, "hint": token.token_hint, "enabled": bool(token.enabled), "scopes": token.scopes or [],
            "createdAt": _dt_text(token.create_time), "lastUsedAt": _dt_text(token.last_used_at),
            "revoked": token.revoked_at is not None,
        } if token is not None else {"exists": False}),
        "links": _links_public(db),
        "local": {
            "totalSkills": plan["allSkills"], "sharedEnabledSkills": plan["sharedSkills"],
            "enabledPackages": plan["enabledPackages"], "experts": len(plan["experts"]),
            "enabledExperts": plan["enabledExperts"], "desiredPackages": len(plan["packages"]),
        },
        "pending": len(pending), "pendingItems": pending,
    }


def run_sync(db: Session, actor: Optional[User] = None) -> Dict[str, Any]:
    """Push the current Self plan to Octop. Idempotent; raises OctopSyncError on failure."""
    actor = _admin_actor(db, actor)
    if actor is None:
        raise OctopSyncError("找不到可用的管理员账号")
    if not _configured():
        raise OctopSyncError("尚未配置 Octop 同步密钥（OCTOP_JWT_SECRET_B64）")
    with _SYNC_LOCK:
        state = _get_state(db)
        state.status = "syncing"
        state.message = "正在同步技能、技能包与 MCP 连接…"
        state.last_attempt_at = datetime.now()
        db.commit()
        transport: Optional[OctopTransport] = None
        try:
            transport = OctopTransport()
            verification = _verify_connector(db, transport, actor)
            plan = _desired_plan(db, actor)
            managed_ids = {l.remote_id for l in db.query(AiOctopLink).filter(AiOctopLink.kind.in_(PKG_KINDS)).all() if l.remote_id}
            synced_packages = 0
            for desired in plan["packages"]:
                _upsert_package(db, transport, desired, actor)
                synced_packages += 1
            after_links = db.query(AiOctopLink).filter(AiOctopLink.kind.in_(PKG_KINDS)).all()
            managed_ids |= {l.remote_id for l in after_links if l.remote_id}
            agents = _sync_agents(db, transport, plan, managed_ids)
            desired_keys = {(d["kind"], d["local_key"]) for d in plan["packages"]}
            retired = 0
            for link in db.query(AiOctopLink).filter(AiOctopLink.kind.in_(PKG_KINDS)).all():
                if (link.kind, link.local_key) not in desired_keys and link.status != "retired":
                    _retire_link(db, transport, link)
                    retired += 1
            summary = {
                "librarySkills": plan["sharedSkills"], "desiredPackages": synced_packages,
                "enabledPackages": plan["enabledPackages"], "experts": len(plan["experts"]),
                "enabledExperts": plan["enabledExperts"], "matchedAgents": agents["matchedAgents"],
                "retiredPackages": retired, "rotatedToken": bool(verification.get("rotated")),
                "mcpToolCount": verification.get("toolCount") or 0,
            }
            state = _get_state(db)
            state.status = "success"
            state.message = f"已同步 {synced_packages} 个受管技能包、{agents['matchedAgents']} 个专家智能体并恢复 MCP 连接"
            state.last_success_at = datetime.now()
            state.summary = summary
            state.connector_verification = verification
            db.commit()
            return sync_status(db, actor)
        except OctopSyncError as exc:
            db.rollback()
            state = _get_state(db)
            state.status = "error"
            state.message = str(exc)[:1000]
            state.last_attempt_at = state.last_attempt_at or datetime.now()
            db.commit()
            logger.warning("octop sync failed: %s", str(exc)[:300])
            raise
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            state = _get_state(db)
            state.status = "error"
            state.message = "同步失败：" + type(exc).__name__
            db.commit()
            logger.exception("octop sync failed unexpectedly")
            raise OctopSyncError("同步失败，请稍后重试或查看服务日志") from exc
        finally:
            if transport is not None:
                transport.close()


def schedule_octop_sync() -> bool:
    """Debounced background sync after Self-side skill/package mutations."""
    global _SCHED_TIMER
    if not _auto_enabled():
        return False
    with _SCHED_LOCK:
        if _SCHED_TIMER is not None and _SCHED_TIMER.is_alive():
            return True
        timer = threading.Timer(1.2, _background_sync)
        timer.daemon = True
        _SCHED_TIMER = timer
        timer.start()
    return True


def _background_sync() -> None:
    global _SCHED_TIMER
    from app.core.database import SessionLocal

    db = SessionLocal()
    try:
        actor = _admin_actor(db)
        if actor is not None:
            run_sync(db, actor)
    except OctopSyncError as exc:
        logger.warning("octop auto sync: %s", str(exc)[:300])
    except Exception:  # noqa: BLE001
        logger.exception("octop auto sync failed")
    finally:
        db.close()
        with _SCHED_LOCK:
            _SCHED_TIMER = None
