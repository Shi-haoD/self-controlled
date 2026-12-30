"""Project document intake service.

All external writes go through a project-scoped connection key and create a
pending inbox entry. Nothing is applied to project documents or project info
until an authenticated Self Controlled user explicitly accepts it.
"""

import base64
import binascii
import hashlib
import json
import mimetypes
import os
import re
import secrets
import shutil
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.biz import BizProject, BizProjectInfo
from app.models.project_intake import (
    ProjectDeliveryLink,
    ProjectDocSetting,
    ProjectDocument,
    ProjectDocumentVersion,
    ProjectInfoRevision,
    ProjectIntake,
)


class IntakeError(Exception):
    """Business error shown to a caller without exposing internals."""

    def __init__(self, message: str, code: int = 4000):
        super().__init__(message)
        self.message = message
        self.code = code


SAFE_EXTENSIONS = (
    "md", "txt", "pdf", "docx", "xlsx", "pptx", "csv", "json",
    "doc", "xls", "ppt", "png", "jpg", "jpeg", "webp", "zip",
)
DEFAULT_ALLOWED_EXTENSIONS = [
    "md", "txt", "pdf", "docx", "xlsx", "pptx", "csv", "json", "png", "jpg", "jpeg",
]
TEXT_EXTENSIONS = {"md", "txt", "csv", "json"}
DEFAULT_REQUIRED_DOC_TYPES = ["项目说明", "架构说明", "部署说明", "测试报告"]
DEFAULT_REQUIRED_INFO_FIELDS = ["project.description", "info.architecture", "info.online_url"]
MIN_FILE_BYTES = 1024
HARD_MAX_FILE_BYTES = 20 * 1024 * 1024
PREVIEW_MAX_CHARS = 20000
TOKEN_PREFIX = "scprj_"
MAX_LINKS_PER_PROJECT = 20

INFO_FIELDS = [
    {"key": "project.description", "label": "项目简介", "group": "项目", "type": "text", "maxLength": 20000},
    {"key": "info.architecture", "label": "项目架构", "group": "项目信息", "type": "architecture"},
    {"key": "info.online_url", "label": "线上地址", "group": "项目信息", "type": "text", "maxLength": 255},
    {"key": "info.svn_url", "label": "SVN 地址", "group": "项目信息", "type": "text", "maxLength": 255},
    {"key": "info.local_file", "label": "本地路径", "group": "项目信息", "type": "text", "maxLength": 255},
    {"key": "info.nginx_conf", "label": "Nginx 配置地址", "group": "项目信息", "type": "text", "maxLength": 255},
    {"key": "info.remark", "label": "项目备注", "group": "项目信息", "type": "text", "maxLength": 10000},
]
INFO_BY_KEY = {item["key"]: item for item in INFO_FIELDS}
INFO_KEYS = [item["key"] for item in INFO_FIELDS]

_FIELD_ATTRS = {
    "project.description": ("project", "description"),
    "info.architecture": ("info", "architecture"),
    "info.online_url": ("info", "online_url"),
    "info.svn_url": ("info", "svn_url"),
    "info.local_file": ("info", "local_file"),
    "info.nginx_conf": ("info", "nginx_conf"),
    "info.remark": ("info", "remark"),
}


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat(timespec="seconds") if value else None


def _int_list(v: Any) -> List[int]:
    return sorted({int(x) for x in (v or []) if isinstance(x, int) and not isinstance(x, bool)})


def _setting_defaults() -> Dict[str, Any]:
    return {
        "allowedExtensions": list(DEFAULT_ALLOWED_EXTENSIONS),
        "requiredDocTypes": list(DEFAULT_REQUIRED_DOC_TYPES),
        "requiredInfoFields": list(DEFAULT_REQUIRED_INFO_FIELDS),
        "maxFileBytes": 8 * 1024 * 1024,
    }


def _setting_dict(row: Optional[ProjectDocSetting], project_id: int) -> Dict[str, Any]:
    d = _setting_defaults()
    if row is not None:
        if isinstance(row.allowed_extensions, list):
            d["allowedExtensions"] = [str(x) for x in row.allowed_extensions]
        if isinstance(row.required_doc_types, list):
            d["requiredDocTypes"] = [str(x) for x in row.required_doc_types]
        if isinstance(row.required_info_fields, list):
            d["requiredInfoFields"] = [str(x) for x in row.required_info_fields]
        if row.max_file_bytes:
            d["maxFileBytes"] = int(row.max_file_bytes)
    d["projectId"] = project_id
    d["availableExtensions"] = list(SAFE_EXTENSIONS)
    d["fieldOptions"] = [{k: v for k, v in item.items() if k != "maxLength"} for item in INFO_FIELDS]
    d["updatedAt"] = _iso(row.update_time) if row is not None else None
    return d


def get_setting_row(db: Session, project_id: int) -> Optional[ProjectDocSetting]:
    return db.query(ProjectDocSetting).filter(ProjectDocSetting.project_id == project_id).first()


def _project(db: Session, project_id: int, for_update: bool = False) -> BizProject:
    q = db.query(BizProject).filter(BizProject.id == project_id)
    if for_update:
        q = q.with_for_update()
    p = q.first()
    if not p:
        raise IntakeError("项目不存在", 4004)
    return p


def _info(db: Session, project_id: int) -> Optional[BizProjectInfo]:
    return db.query(BizProjectInfo).filter(BizProjectInfo.project_id == project_id).first()


def _clean_arch(value: Any, strict: bool = False) -> List[Dict[str, str]]:
    if value is None or value == "":
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except Exception:  # noqa: BLE001
            if strict:
                raise IntakeError("项目架构须为 JSON 数组")
            return []
    if not isinstance(value, list):
        if strict:
            raise IntakeError("项目架构须为数组，每一项包含 label 与 value")
        return []
    if len(value) > 80:
        raise IntakeError("项目架构最多 80 项")
    out: List[Dict[str, str]] = []
    for idx, item in enumerate(value, 1):
        if not isinstance(item, dict):
            if strict:
                raise IntakeError("项目架构第 %d 项须为对象" % idx)
            continue
        label = str(item.get("label") if item.get("label") is not None else "").strip()
        val = str(item.get("value") if item.get("value") is not None else "").strip()
        if not label and not val:
            continue
        if strict and (not label or not val):
            raise IntakeError("项目架构第 %d 项需同时填写 label 和 value" % idx)
        if len(label) > 80 or len(val) > 4000:
            raise IntakeError("项目架构第 %d 项过长" % idx)
        out.append({"label": label[:80], "value": val[:4000]})
    return out


def _raw_value(key: str, project: BizProject, info: Optional[BizProjectInfo]) -> Any:
    side, attr = _FIELD_ATTRS[key]
    obj = project if side == "project" else info
    value = getattr(obj, attr, None) if obj is not None else None
    if key == "info.architecture":
        return _clean_arch(value)
    return value


def _effective_value(key: str, project: BizProject, info: Optional[BizProjectInfo]) -> Any:
    raw = _raw_value(key, project, info)
    if key == "info.online_url":
        return raw or project.online_url or ""
    if key == "info.svn_url":
        return raw or project.svn_url or ""
    if key == "info.local_file":
        return raw or project.local_path or ""
    if key == "info.nginx_conf":
        return raw or project.nginx_conf or ""
    if key == "info.architecture":
        return raw
    return raw or ""


def _normalize_new_value(key: str, value: Any) -> Any:
    if key == "info.architecture":
        if value is None:
            return []
        return _clean_arch(value, strict=True)
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        raise IntakeError("%s 须为文本" % INFO_BY_KEY[key]["label"])
    text = str(value).strip()
    if text == "":
        return None
    limit = int(INFO_BY_KEY[key].get("maxLength") or 255)
    if len(text) > limit:
        raise IntakeError("%s 超过最大长度 %d" % (INFO_BY_KEY[key]["label"], limit))
    return text


def _value_for_compare(key: str, value: Any) -> Any:
    """Canonical value used by proposal and rollback conflict checks."""
    if key == "info.architecture":
        return _clean_arch(value)
    if value is None:
        return None
    text = str(value)
    return text if text != "" else None


def _has_value(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return bool(value)
    return bool(value)


def project_gaps(db: Session, project: BizProject) -> Dict[str, Any]:
    setting = _setting_dict(get_setting_row(db, project.id), project.id)
    info = _info(db, project.id)
    docs = db.query(ProjectDocument).filter(ProjectDocument.project_id == project.id).all()
    present_types = {str(d.doc_type).strip() for d in docs if str(d.doc_type or "").strip()}
    required_docs = list(setting["requiredDocTypes"])
    missing_docs = [t for t in required_docs if t not in present_types]
    required_fields = [k for k in setting["requiredInfoFields"] if k in INFO_BY_KEY]
    missing_fields = []
    for key in required_fields:
        if not _has_value(_effective_value(key, project, info)):
            item = INFO_BY_KEY[key]
            missing_fields.append({"key": key, "label": item["label"], "type": item["type"]})
    docs_done = len(required_docs) - len(missing_docs)
    fields_done = len(required_fields) - len(missing_fields)
    return {
        "projectId": project.id,
        "complete": not missing_docs and not missing_fields,
        "missingDocTypes": missing_docs,
        "missingInfoFields": missing_fields,
        "expectedDocTypes": required_docs,
        "expectedInfoFields": [
            {"key": k, "label": INFO_BY_KEY[k]["label"], "type": INFO_BY_KEY[k]["type"]}
            for k in required_fields
        ],
        "docTypeProgress": {"done": docs_done, "total": len(required_docs)},
        "infoFieldProgress": {"done": fields_done, "total": len(required_fields)},
        "allowedExtensions": list(setting["allowedExtensions"]),
        "maxFileBytes": int(setting["maxFileBytes"]),
    }


def _project_brief(project: BizProject) -> Dict[str, Any]:
    return {
        "id": project.id,
        "name": project.name,
        "code": project.code or "",
        "status": project.status or "",
        "description": project.description or "",
    }


def list_projects(db: Session) -> List[Dict[str, Any]]:
    projects = db.query(BizProject).order_by(BizProject.id.asc()).all()
    pids = [p.id for p in projects]
    pending_counts: Dict[int, int] = {}
    doc_counts: Dict[int, int] = {}
    link_counts: Dict[int, int] = {}
    if pids:
        for pid, count in db.query(ProjectIntake.project_id, func.count(ProjectIntake.id)).filter(
            ProjectIntake.project_id.in_(pids), ProjectIntake.status == "pending"
        ).group_by(ProjectIntake.project_id).all():
            pending_counts[int(pid)] = int(count)
        for pid, count in db.query(ProjectDocument.project_id, func.count(ProjectDocument.id)).filter(
            ProjectDocument.project_id.in_(pids)
        ).group_by(ProjectDocument.project_id).all():
            doc_counts[int(pid)] = int(count)
        for pid, count in db.query(ProjectDeliveryLink.project_id, func.count(ProjectDeliveryLink.id)).filter(
            ProjectDeliveryLink.project_id.in_(pids), ProjectDeliveryLink.enabled.is_(True)
        ).group_by(ProjectDeliveryLink.project_id).all():
            link_counts[int(pid)] = int(count)
    out = []
    for p in projects:
        g = project_gaps(db, p)
        out.append({
            **_project_brief(p),
            "pendingCount": pending_counts.get(p.id, 0),
            "documentCount": doc_counts.get(p.id, 0),
            "activeLinkCount": link_counts.get(p.id, 0),
            "gapCount": len(g["missingDocTypes"]) + len(g["missingInfoFields"]),
        })
    return out


def update_settings(db: Session, project_id: int, body: Dict[str, Any], user_id: Optional[int]) -> Dict[str, Any]:
    project = _project(db, project_id)
    row = get_setting_row(db, project_id)
    if row is None:
        defaults = _setting_defaults()
        row = ProjectDocSetting(
            project_id=project_id,
            allowed_extensions=defaults["allowedExtensions"],
            required_doc_types=defaults["requiredDocTypes"],
            required_info_fields=defaults["requiredInfoFields"],
            max_file_bytes=defaults["maxFileBytes"],
        )
        db.add(row)
    if "allowedExtensions" in body:
        raw = body.get("allowedExtensions")
        if isinstance(raw, str):
            raw = raw.split(",")
        if not isinstance(raw, list):
            raise IntakeError("允许的扩展名须为数组")
        exts: List[str] = []
        for item in raw:
            ext = str(item or "").strip().lower().lstrip(".")
            if not ext:
                continue
            if ext not in SAFE_EXTENSIONS:
                raise IntakeError("不支持配置扩展名：%s" % ext[:20])
            if ext not in exts:
                exts.append(ext)
        if not exts:
            raise IntakeError("至少保留一种允许的扩展名")
        row.allowed_extensions = exts
    if "requiredDocTypes" in body:
        raw = body.get("requiredDocTypes")
        if isinstance(raw, str):
            raw = re.split(r"[\n,，]+", raw)
        if not isinstance(raw, list):
            raise IntakeError("必备文档类型须为数组")
        values: List[str] = []
        for item in raw:
            text = str(item or "").strip()
            if not text:
                continue
            if len(text) > 80:
                raise IntakeError("必备文档类型名称过长")
            if text not in values:
                values.append(text)
        if len(values) > 40:
            raise IntakeError("必备文档类型最多 40 个")
        row.required_doc_types = values
    if "requiredInfoFields" in body:
        raw = body.get("requiredInfoFields")
        if not isinstance(raw, list):
            raise IntakeError("必备项目信息字段须为数组")
        fields: List[str] = []
        for item in raw:
            key = str(item or "").strip()
            if not key:
                continue
            if key not in INFO_BY_KEY:
                raise IntakeError("未知的项目信息字段：%s" % key[:80])
            if key not in fields:
                fields.append(key)
        row.required_info_fields = fields
    if "maxFileBytes" in body:
        raw = body.get("maxFileBytes")
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise IntakeError("单个文件大小上限须为整数（字节）")
        if raw < MIN_FILE_BYTES or raw > HARD_MAX_FILE_BYTES:
            raise IntakeError("单个文件大小上限须在 1KB 到 20MB 之间")
        row.max_file_bytes = raw
    row.updated_by = user_id
    db.commit()
    db.refresh(row)
    return _setting_dict(row, project.id)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _new_token() -> Tuple[str, str]:
    raw = TOKEN_PREFIX + secrets.token_urlsafe(32)
    return raw, _token_hash(raw)


def _hint(token: str) -> str:
    return token[:11] + "…" + token[-4:]


def serialize_link(link: ProjectDeliveryLink) -> Dict[str, Any]:
    return {
        "id": link.id,
        "projectId": link.project_id,
        "name": link.name,
        "tokenHint": link.token_hint,
        "enabled": bool(link.enabled),
        "createdAt": _iso(link.create_time),
        "lastUsedAt": _iso(link.last_used_at),
        "revokedAt": _iso(link.revoked_at),
        "createdByName": link.created_by_name or "",
    }


def _name_of(user) -> str:
    if user is None:
        return ""
    return str(getattr(user, "full_name", None) or getattr(user, "nickname", None) or getattr(user, "username", None) or "")[:80]


def create_link(db: Session, project_id: int, name: str, user) -> Tuple[Dict[str, Any], str]:
    project = _project(db, project_id)
    clean = str(name or "").strip()[:120]
    if not clean:
        raise IntakeError("请填写连接名称")
    active = db.query(ProjectDeliveryLink).filter(
        ProjectDeliveryLink.project_id == project.id, ProjectDeliveryLink.enabled.is_(True)
    ).count()
    if active >= MAX_LINKS_PER_PROJECT:
        raise IntakeError("每个项目最多保留 %d 个启用连接，请先停用不用的连接" % MAX_LINKS_PER_PROJECT)
    exists = db.query(ProjectDeliveryLink).filter(
        ProjectDeliveryLink.project_id == project.id, ProjectDeliveryLink.name == clean
    ).first()
    if exists:
        raise IntakeError("连接名称已存在，请换一个名称")
    raw, digest = _new_token()
    link = ProjectDeliveryLink(
        project_id=project.id, name=clean, token_hash=digest, token_hint=_hint(raw),
        enabled=True, created_by=int(getattr(user, "id", 0) or 0), created_by_name=_name_of(user),
    )
    db.add(link)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise IntakeError("连接名称已存在，请换一个名称")
    db.refresh(link)
    return serialize_link(link), raw


def _link(db: Session, link_id: int) -> ProjectDeliveryLink:
    link = db.query(ProjectDeliveryLink).filter(ProjectDeliveryLink.id == link_id).first()
    if not link:
        raise IntakeError("连接不存在", 4004)
    return link


def rotate_link(db: Session, link_id: int) -> Tuple[Dict[str, Any], str]:
    link = _link(db, link_id)
    raw, digest = _new_token()
    link.token_hash = digest
    link.token_hint = _hint(raw)
    link.enabled = True
    link.revoked_at = None
    db.commit()
    db.refresh(link)
    return serialize_link(link), raw


def update_link(db: Session, link_id: int, body: Dict[str, Any]) -> Dict[str, Any]:
    link = _link(db, link_id)
    if "name" in body:
        clean = str(body.get("name") or "").strip()[:120]
        if not clean:
            raise IntakeError("连接名称不能为空")
        clash = db.query(ProjectDeliveryLink).filter(
            ProjectDeliveryLink.project_id == link.project_id,
            ProjectDeliveryLink.name == clean,
            ProjectDeliveryLink.id != link.id,
        ).first()
        if clash:
            raise IntakeError("连接名称已存在，请换一个名称")
        link.name = clean
    if "enabled" in body:
        enabled = bool(body.get("enabled"))
        link.enabled = enabled
        if enabled:
            link.revoked_at = None
        elif not link.revoked_at:
            link.revoked_at = datetime.now()
    db.commit()
    db.refresh(link)
    return serialize_link(link)


def authenticate_project_token(db: Session, raw_token: Optional[str]) -> Optional[Tuple[ProjectDeliveryLink, BizProject]]:
    if not raw_token or not raw_token.startswith(TOKEN_PREFIX) or len(raw_token) > 200:
        return None
    link = db.query(ProjectDeliveryLink).filter(
        ProjectDeliveryLink.token_hash == _token_hash(raw_token),
        ProjectDeliveryLink.enabled.is_(True),
        ProjectDeliveryLink.revoked_at.is_(None),
    ).first()
    if not link:
        return None
    project = db.query(BizProject).filter(BizProject.id == link.project_id).first()
    if not project:
        return None
    link.last_used_at = datetime.now()
    db.commit()
    return link, project


def _data_root() -> str:
    return os.environ.get("PROJECT_INTAKE_DATA_DIR") or "/app/project-intake-data"


def _staging_dir() -> str:
    path = os.path.join(_data_root(), "staging")
    os.makedirs(path, exist_ok=True)
    return path


def _versions_dir() -> str:
    path = os.path.join(_data_root(), "versions")
    os.makedirs(path, exist_ok=True)
    return path


def _safe_filename(filename: Any) -> str:
    raw = str(filename or "").replace("\\", "/").split("/")[-1]
    raw = "".join(ch for ch in raw if ch >= " " and ch not in "\x7f").strip()
    if not raw:
        raw = "document"
    if len(raw) > 220:
        stem, ext = os.path.splitext(raw)
        raw = stem[: 220 - len(ext)] + ext
    return raw


def _ext(filename: str) -> str:
    return os.path.splitext(filename)[1].lower().lstrip(".")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: str) -> Tuple[str, int]:
    h = hashlib.sha256()
    total = 0
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            h.update(chunk)
    return h.hexdigest(), total


def _clean_client_request_id(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if len(text) > 160:
        raise IntakeError("clientRequestId 最长 160 个字符")
    return text


def _existing_request(db: Session, link_id: int, client_request_id: Optional[str]) -> Optional[ProjectIntake]:
    if not client_request_id:
        return None
    return db.query(ProjectIntake).filter(
        ProjectIntake.link_id == link_id, ProjectIntake.client_request_id == client_request_id
    ).first()


def _summary_text(value: Any, label: str, limit: int) -> str:
    text = str(value or "").strip()
    if len(text) > limit:
        raise IntakeError("%s 最长 %d 个字符" % (label, limit))
    return text


def serialize_version(v: ProjectDocumentVersion) -> Dict[str, Any]:
    return {
        "id": v.id,
        "documentId": v.document_id,
        "versionNo": v.version_no,
        "filename": v.filename,
        "sizeBytes": int(v.size_bytes or 0),
        "sha256": v.sha256,
        "mime": v.mime or "application/octet-stream",
        "changeNote": v.change_note or "",
        "sourceLinkId": v.source_link_id,
        "intakeId": v.intake_id,
        "createdAt": _iso(v.create_time),
        "downloadUrl": "/api/v1/project-intake/doc-versions/%s/download" % v.id,
        "hasPreview": bool(v.content_text),
    }


def serialize_document(db: Session, doc: ProjectDocument) -> Dict[str, Any]:
    versions = db.query(ProjectDocumentVersion).filter(
        ProjectDocumentVersion.document_id == doc.id
    ).order_by(ProjectDocumentVersion.version_no.desc()).all()
    latest = versions[0] if versions else None
    return {
        "id": doc.id,
        "projectId": doc.project_id,
        "title": doc.title,
        "docType": doc.doc_type,
        "currentVersion": int(doc.current_version or 0),
        "createdAt": _iso(doc.create_time),
        "updatedAt": _iso(doc.update_time),
        "latestVersion": serialize_version(latest) if latest else None,
        "versions": [serialize_version(v) for v in versions],
    }


def serialize_revision(db: Session, rev: ProjectInfoRevision, with_values: bool = False) -> Dict[str, Any]:
    out = {
        "id": rev.id,
        "projectId": rev.project_id,
        "intakeId": rev.intake_id,
        "status": rev.status,
        "changes": rev.changes if isinstance(rev.changes, list) else [],
        "createdAt": _iso(rev.create_time),
        "rolledBackAt": _iso(rev.rolled_back_at),
    }
    if with_values:
        out["before"] = rev.before
        out["after"] = rev.after
    return out


def _requirement_labels(rows: List[Dict[str, str]]) -> List[Dict[str, str]]:
    out = []
    for f in rows:
        if f.get("key") in INFO_BY_KEY:
            out.append({"key": f["key"], "label": INFO_BY_KEY[f["key"]]["label"]})
    return out


def project_workspace(db: Session, project_id: int) -> Dict[str, Any]:
    project = _project(db, project_id)
    info = _info(db, project_id)
    settings = _setting_dict(get_setting_row(db, project_id), project_id)
    links = db.query(ProjectDeliveryLink).filter(
        ProjectDeliveryLink.project_id == project_id
    ).order_by(ProjectDeliveryLink.id.desc()).all()
    docs = db.query(ProjectDocument).filter(ProjectDocument.project_id == project_id).order_by(
        ProjectDocument.update_time.desc(), ProjectDocument.id.desc()
    ).all()
    docs_out = []
    for d in docs:
        versions = db.query(ProjectDocumentVersion).filter(
            ProjectDocumentVersion.document_id == d.id
        ).order_by(ProjectDocumentVersion.version_no.desc()).all()
        latest = versions[0] if versions else None
        docs_out.append({
            "id": d.id, "projectId": d.project_id, "title": d.title, "docType": d.doc_type,
            "currentVersion": int(d.current_version or 0),
            "createdAt": _iso(d.create_time), "updatedAt": _iso(d.update_time),
            "latestVersion": serialize_version(latest) if latest else None,
            "versions": [serialize_version(v) for v in versions],
        })
    revisions = db.query(ProjectInfoRevision).filter(
        ProjectInfoRevision.project_id == project_id
    ).order_by(ProjectInfoRevision.id.desc()).limit(50).all()
    pending = db.query(ProjectIntake).filter(
        ProjectIntake.project_id == project_id, ProjectIntake.status == "pending"
    ).count()
    return {
        "project": _project_brief(project),
        "currentInfo": {k: _effective_value(k, project, info) for k in INFO_KEYS},
        "settings": settings,
        "links": [serialize_link(x) for x in links],
        "documents": docs_out,
        "revisions": [serialize_revision(db, r) for r in revisions],
        "gaps": project_gaps(db, project),
        "pendingCount": int(pending),
    }


def _intake_get(db: Session, intake_id: int) -> ProjectIntake:
    row = db.query(ProjectIntake).filter(ProjectIntake.id == intake_id).first()
    if not row:
        raise IntakeError("收件箱条目不存在", 4004)
    return row


def serialize_intake(db: Session, row: ProjectIntake, full: bool = True) -> Dict[str, Any]:
    project = db.query(BizProject).filter(BizProject.id == row.project_id).first()
    link = db.query(ProjectDeliveryLink).filter(ProjectDeliveryLink.id == row.link_id).first()
    payload = row.payload if isinstance(row.payload, dict) else {}
    out: Dict[str, Any] = {
        "id": row.id,
        "projectId": row.project_id,
        "projectName": project.name if project else "",
        "linkId": row.link_id,
        "linkName": link.name if link else "",
        "kind": row.kind,
        "status": row.status,
        "title": row.title,
        "summary": row.summary or "",
        "clientRequestId": row.client_request_id or "",
        "createdAt": _iso(row.create_time),
        "decidedAt": _iso(row.decided_at),
        "decisionNote": row.decision_note or "",
        "resultDocumentId": row.result_document_id,
        "resultVersionId": row.result_version_id,
        "resultRevisionId": row.result_revision_id,
    }
    if full:
        if row.kind == "document":
            out["detail"] = {
                "filename": payload.get("filename") or "",
                "docType": payload.get("docType") or "",
                "ext": payload.get("ext") or "",
                "mime": payload.get("mime") or "application/octet-stream",
                "sizeBytes": int(payload.get("sizeBytes") or 0),
                "sha256": payload.get("sha256") or "",
                "changeNote": payload.get("changeNote") or "",
                "summary": payload.get("summary") or "",
                "previewText": payload.get("previewText") or "",
                "fileUrl": "/api/v1/project-intake/inbox/%s/file" % row.id,
            }
        else:
            out["detail"] = {"changes": payload.get("changes") or []}
    return out


def list_inbox(db: Session, project_id: Optional[int] = None, status: Optional[str] = None, limit: int = 100) -> Dict[str, Any]:
    q = db.query(ProjectIntake)
    if project_id is not None:
        q = q.filter(ProjectIntake.project_id == project_id)
    if status:
        allowed = {"pending", "accepted", "rejected"}
        if status not in allowed:
            raise IntakeError("未知的收件箱状态")
        q = q.filter(ProjectIntake.status == status)
    total = q.count()
    rows = q.order_by(ProjectIntake.id.desc()).limit(max(1, min(int(limit or 100), 200))).all()
    return {"items": [serialize_intake(db, r) for r in rows], "total": int(total)}


def submit_document(
    db: Session,
    link: ProjectDeliveryLink,
    project: BizProject,
    *,
    title: Any,
    doc_type: Any,
    filename: Any,
    content_text: Optional[str] = None,
    content_base64: Optional[str] = None,
    summary: Any = None,
    change_note: Any = None,
    client_request_id: Any = None,
) -> Dict[str, Any]:
    cid = _clean_client_request_id(client_request_id)
    existing = _existing_request(db, link.id, cid)
    if existing is not None:
        return serialize_intake(db, existing)
    title_s = str(title or "").strip()
    if not title_s:
        raise IntakeError("请填写文档标题")
    if len(title_s) > 240:
        raise IntakeError("文档标题最长 240 个字符")
    doc_type_s = str(doc_type or "").strip()
    if not doc_type_s:
        raise IntakeError("请填写文档类型，例如 项目说明 / 架构说明 / 部署说明 / 测试报告")
    if len(doc_type_s) > 80:
        raise IntakeError("文档类型最长 80 个字符")
    disp = _safe_filename(filename)
    if not disp:
        raise IntakeError("请填写文件名")
    ext = _ext(disp)
    if not ext:
        raise IntakeError("文件名需带扩展名")
    setting = _setting_dict(get_setting_row(db, link.project_id), link.project_id)
    if ext not in setting["allowedExtensions"]:
        raise IntakeError("该文件类型未在此项目允许：.%s" % ext[:20])
    if content_text is not None and content_base64 is not None:
        raise IntakeError("contentText 与 contentBase64 只能提供一个")
    if content_text is None and content_base64 is None:
        raise IntakeError("请提供 contentText（文本）或 contentBase64（二进制 base64）")
    if content_text is not None:
        if not isinstance(content_text, str):
            raise IntakeError("contentText 须为文本")
        data = content_text.encode("utf-8")
    else:
        if not isinstance(content_base64, str):
            raise IntakeError("contentBase64 须为字符串")
        compact = re.sub(r"\s+", "", content_base64)
        if len(compact) > (HARD_MAX_FILE_BYTES * 2):
            raise IntakeError("文件超过最大允许大小")
        try:
            data = base64.b64decode(compact, validate=True)
        except (binascii.Error, ValueError):
            raise IntakeError("contentBase64 不是有效的 base64 数据")
    if not data:
        raise IntakeError("文档内容不能为空")
    size = len(data)
    if size > int(setting["maxFileBytes"]):
        raise IntakeError("文件大小 %d 字节，超过项目上限 %.1f MB" % (size, setting["maxFileBytes"] / 1024 / 1024))
    digest = _sha256(data)
    # Validate every field before writing anything: a rejected oversized summary
    # must not leave an orphaned staging file behind for repeated submissions.
    summary_s = _summary_text(summary, "摘要", 2000)
    note_s = _summary_text(change_note, "变更说明", 1000)
    stored = uuid.uuid4().hex + "." + ext
    stage_path = os.path.join(_staging_dir(), stored)
    try:
        with open(stage_path, "xb") as fh:
            fh.write(data)
    except Exception:  # noqa: BLE001
        raise IntakeError("暂存文档失败，请稍后重试", 5000)
    preview = None
    if ext in TEXT_EXTENSIONS:
        preview = data.decode("utf-8", errors="replace")[:PREVIEW_MAX_CHARS]
    mime = mimetypes.guess_type(disp)[0] or ("text/plain" if ext in TEXT_EXTENSIONS else "application/octet-stream")
    payload = {
        "filename": disp, "ext": ext, "mime": mime, "stagedName": stored,
        "sizeBytes": size, "sha256": digest, "docType": doc_type_s,
        "summary": summary_s, "changeNote": note_s, "previewText": preview,
    }
    row = ProjectIntake(
        project_id=link.project_id, link_id=link.id, kind="document", status="pending",
        title=title_s, summary=summary_s, client_request_id=cid, payload=payload,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        try:
            os.remove(stage_path)
        except OSError:
            pass
        again = _existing_request(db, link.id, cid)
        if again is not None:
            return serialize_intake(db, again)
        raise IntakeError("提交发生冲突，请重试", 4009)
    except Exception:
        db.rollback()
        try:
            os.remove(stage_path)
        except OSError:
            pass
        raise
    db.refresh(row)
    return serialize_intake(db, row)


def propose_info_update(
    db: Session,
    link: ProjectDeliveryLink,
    project: BizProject,
    *,
    changes: Any,
    summary: Any = None,
    client_request_id: Any = None,
) -> Dict[str, Any]:
    cid = _clean_client_request_id(client_request_id)
    existing = _existing_request(db, link.id, cid)
    if existing is not None:
        return serialize_intake(db, existing)
    if not isinstance(changes, list) or not changes:
        raise IntakeError("changes 须为非空数组，每项包含 field / value / reason")
    if len(changes) > 20:
        raise IntakeError("一次最多提交 20 项项目信息修改建议")
    info = _info(db, project.id)
    before: Dict[str, Any] = {}
    before_effective: Dict[str, Any] = {}
    after: Dict[str, Any] = {}
    log: List[Dict[str, Any]] = []
    seen = set()
    for item in changes:
        if not isinstance(item, dict):
            raise IntakeError("changes 的每一项须为对象")
        field = str(item.get("field") or "").strip()
        if not field:
            raise IntakeError("修改建议缺少 field")
        if field not in INFO_BY_KEY:
            raise IntakeError("不允许修改的项目信息字段：%s" % field[:80])
        if field in seen:
            raise IntakeError("同一字段请只提交一次：%s" % field)
        seen.add(field)
        old_raw = _raw_value(field, project, info)
        old_effective = _effective_value(field, project, info)
        new_raw = _normalize_new_value(field, item.get("value"))
        if _value_for_compare(field, old_effective) == _value_for_compare(field, new_raw):
            continue
        reason = _summary_text(item.get("reason"), "修改依据", 500)
        before[field] = old_raw
        before_effective[field] = old_effective
        after[field] = new_raw
        log.append({
            "field": field, "label": INFO_BY_KEY[field]["label"],
            "oldValue": old_effective, "newValue": new_raw,
            "reason": reason,
        })
    if not log:
        raise IntakeError("没有实际的信息变更（新值与当前值相同）")
    summary_s = _summary_text(summary, "摘要", 2000)
    payload = {"changes": log, "before": before, "beforeEffective": before_effective, "after": after}
    title = "项目信息修改建议 · %d 项" % len(log)
    row = ProjectIntake(
        project_id=link.project_id, link_id=link.id, kind="info", status="pending",
        title=title, summary=summary_s, client_request_id=cid, payload=payload,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        again = _existing_request(db, link.id, cid)
        if again is not None:
            return serialize_intake(db, again)
        raise IntakeError("提交发生冲突，请重试", 4009)
    db.refresh(row)
    return serialize_intake(db, row)


def submission_status(db: Session, link: ProjectDeliveryLink, *, intake_id: Any = None, client_request_id: Any = None) -> Dict[str, Any]:
    cid = _clean_client_request_id(client_request_id)
    if intake_id is None and not cid:
        raise IntakeError("请提供 intakeId 或 clientRequestId")
    query = db.query(ProjectIntake).filter(ProjectIntake.link_id == link.id)
    if intake_id is not None:
        try:
            iid = int(intake_id)
        except (TypeError, ValueError):
            raise IntakeError("intakeId 须为整数")
        row = query.filter(ProjectIntake.id == iid).first()
    else:
        row = query.filter(ProjectIntake.client_request_id == cid).first()
    if not row:
        raise IntakeError("未找到该连接提交的记录", 4004)
    return serialize_intake(db, row)


def _set_field(key: str, project: BizProject, info: BizProjectInfo, value: Any) -> None:
    if key == "project.description":
        project.description = value
    elif key == "info.architecture":
        info.architecture = json.dumps(_clean_arch(value), ensure_ascii=False)
    else:
        setattr(info, _FIELD_ATTRS[key][1], value)


def _ensure_info(db: Session, project: BizProject) -> BizProjectInfo:
    info = _info(db, project.id)
    if not info:
        info = BizProjectInfo(project_id=project.id, project_name=project.name)
        db.add(info)
        db.flush()
    info.project_name = project.name
    return info


def accept_intake(db: Session, intake_id: int, user) -> Dict[str, Any]:
    row = _intake_get(db, intake_id)
    if row.status != "pending":
        raise IntakeError("该条已处理（%s），请刷新列表" % row.status, 4009)
    actor_id = int(getattr(user, "id", 0) or 0) or None
    project = _project(db, row.project_id, for_update=True)
    # The project lock serialises accepts/rejects for a project. Re-read the
    # intake after taking it: another transaction may have committed meanwhile.
    db.refresh(row)
    if row.status != "pending":
        raise IntakeError("该条已处理（%s），请刷新列表" % row.status, 4009)
    payload = row.payload if isinstance(row.payload, dict) else {}
    if row.kind == "document":
        stored = str(payload.get("stagedName") or "")
        ext = str(payload.get("ext") or "")
        if not stored or "/" in stored or "\\" in stored or ext not in SAFE_EXTENSIONS:
            raise IntakeError("提交的文档信息不完整", 4009)
        stage_path = os.path.join(_staging_dir(), stored)
        if not os.path.isfile(stage_path):
            raise IntakeError("暂存文件不存在，可能已过期处理", 4004)
        try:
            sha, size = _sha256_file(stage_path)
        except OSError:
            raise IntakeError("暂存文件读取失败", 5000)
        if sha != payload.get("sha256") or size != int(payload.get("sizeBytes") or -1):
            raise IntakeError("暂存文件校验失败，请重新提交", 4009)
        doc = db.query(ProjectDocument).filter(
            ProjectDocument.project_id == project.id,
            ProjectDocument.title == row.title,
            ProjectDocument.doc_type == str(payload.get("docType") or ""),
        ).first()
        if doc is None:
            doc = ProjectDocument(project_id=project.id, title=row.title,
                                  doc_type=str(payload.get("docType") or ""), current_version=0,
                                  created_by=actor_id, updated_by=actor_id)
            db.add(doc)
            try:
                db.flush()
            except IntegrityError:
                db.rollback()
                raise IntakeError("创建文档目录发生冲突，请重试", 4009)
        max_no = db.query(func.max(ProjectDocumentVersion.version_no)).filter(
            ProjectDocumentVersion.document_id == doc.id
        ).scalar() or 0
        version_no = int(max_no) + 1
        dest_name = uuid.uuid4().hex + "." + ext
        dest_path = os.path.join(_versions_dir(), dest_name)
        try:
            shutil.copy2(stage_path, dest_path)
        except OSError:
            raise IntakeError("保存正式文档失败，请稍后重试", 5000)
        version = ProjectDocumentVersion(
            document_id=doc.id, version_no=version_no,
            filename=str(payload.get("filename") or ("document." + ext))[:255],
            stored_name=dest_name, size_bytes=size, sha256=sha,
            mime=str(payload.get("mime") or "application/octet-stream")[:160],
            content_text=payload.get("previewText"), change_note=str(payload.get("changeNote") or "")[:1000] or None,
            source_link_id=row.link_id, intake_id=row.id, created_by=actor_id,
        )
        db.add(version)
        try:
            db.flush()
            doc.current_version = version_no
            doc.updated_by = actor_id
            row.status = "accepted"
            row.decided_by = actor_id
            row.decided_at = datetime.now()
            row.result_document_id = doc.id
            row.result_version_id = version.id
            db.commit()
        except IntegrityError:
            db.rollback()
            try:
                os.remove(dest_path)
            except OSError:
                pass
            raise IntakeError("该条已处理或版本冲突，请刷新后重试", 4009)
        except Exception:  # noqa: BLE001
            db.rollback()
            try:
                os.remove(dest_path)
            except OSError:
                pass
            raise
        try:
            os.remove(stage_path)
        except OSError:
            pass
        db.refresh(row)
        return {"intake": serialize_intake(db, row), "document": serialize_document(db, doc), "version": serialize_version(version)}

    if row.kind == "info":
        info = _info(db, project.id)
        before = payload.get("before") if isinstance(payload.get("before"), dict) else {}
        before_effective = payload.get("beforeEffective") if isinstance(payload.get("beforeEffective"), dict) else {}
        after = payload.get("after") if isinstance(payload.get("after"), dict) else {}
        for key, expected in before_effective.items():
            if key not in INFO_BY_KEY:
                raise IntakeError("修改建议包含未知字段", 4009)
            current = _effective_value(key, project, info)
            if _value_for_compare(key, current) != _value_for_compare(key, expected):
                raise IntakeError("项目信息已被其他人修改（%s），请重新读取后提交" % INFO_BY_KEY[key]["label"], 4009)
        if not after:
            raise IntakeError("修改建议为空", 4009)
        info = _ensure_info(db, project)
        for key, value in after.items():
            _set_field(key, project, info, value)
        after_effective = {key: _effective_value(key, project, info) for key in after}
        revision = ProjectInfoRevision(
            project_id=project.id, intake_id=row.id, changes=payload.get("changes") or [],
            before=before, after=after, before_effective=before_effective,
            after_effective=after_effective, status="applied", created_by=actor_id,
        )
        db.add(revision)
        try:
            db.flush()
            row.status = "accepted"
            row.decided_by = actor_id
            row.decided_at = datetime.now()
            row.result_revision_id = revision.id
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
            raise
        db.refresh(row)
        db.refresh(revision)
        return {"intake": serialize_intake(db, row), "revision": serialize_revision(db, revision, with_values=True)}
    raise IntakeError("未知的收件类型", 4009)


def reject_intake(db: Session, intake_id: int, user, note: Any = None) -> Dict[str, Any]:
    row = _intake_get(db, intake_id)
    if row.status != "pending":
        raise IntakeError("该条已处理（%s），请刷新列表" % row.status, 4009)
    _project(db, row.project_id, for_update=True)
    db.refresh(row)
    if row.status != "pending":
        raise IntakeError("该条已处理（%s），请刷新列表" % row.status, 4009)
    note_s = _summary_text(note, "拒绝说明", 1000)
    row.status = "rejected"
    row.decision_note = note_s or None
    row.decided_by = int(getattr(user, "id", 0) or 0) or None
    row.decided_at = datetime.now()
    payload = row.payload if isinstance(row.payload, dict) else {}
    stage = str(payload.get("stagedName") or "") if row.kind == "document" else ""
    db.commit()
    db.refresh(row)
    if stage and "/" not in stage and "\\" not in stage:
        try:
            os.remove(os.path.join(_staging_dir(), stage))
        except OSError:
            pass
    return serialize_intake(db, row)


def staged_file_for_intake(db: Session, intake_id: int) -> Tuple[str, str, str]:
    row = _intake_get(db, intake_id)
    if row.kind != "document":
        raise IntakeError("该条不是文档", 4004)
    payload = row.payload if isinstance(row.payload, dict) else {}
    stored = str(payload.get("stagedName") or "")
    if not stored or "/" in stored or "\\" in stored:
        raise IntakeError("提交的文档信息不完整", 4009)
    path = os.path.join(_staging_dir(), stored)
    if not os.path.isfile(path):
        raise IntakeError("暂存文件不存在", 4004)
    return path, str(payload.get("filename") or "document"), str(payload.get("mime") or "application/octet-stream")


def version_file(db: Session, version_id: int) -> Tuple[ProjectDocumentVersion, str]:
    v = db.query(ProjectDocumentVersion).filter(ProjectDocumentVersion.id == version_id).first()
    if not v:
        raise IntakeError("文档版本不存在", 4004)
    name = os.path.basename(v.stored_name)
    if not name or "/" in v.stored_name or "\\" in v.stored_name:
        raise IntakeError("文档版本存储异常", 5000)
    path = os.path.join(_versions_dir(), name)
    if not os.path.isfile(path):
        raise IntakeError("文档文件不存在", 4004)
    return v, path


def rollback_revision(db: Session, revision_id: int, user) -> Dict[str, Any]:
    rev = db.query(ProjectInfoRevision).filter(ProjectInfoRevision.id == revision_id).first()
    if not rev:
        raise IntakeError("项目信息修订不存在", 4004)
    if rev.status != "applied":
        raise IntakeError("该修订已回滚，不能重复操作", 4009)
    project = _project(db, rev.project_id, for_update=True)
    db.refresh(rev)
    if rev.status != "applied":
        raise IntakeError("该修订已回滚，不能重复操作", 4009)
    info = _info(db, project.id)
    after = rev.after if isinstance(rev.after, dict) else {}
    before = rev.before if isinstance(rev.before, dict) else {}
    after_effective = rev.after_effective if isinstance(rev.after_effective, dict) else {}
    for key, expected in after.items():
        if key not in INFO_BY_KEY:
            raise IntakeError("修订包含未知字段", 4009)
        current = _raw_value(key, project, info)
        if _value_for_compare(key, current) != _value_for_compare(key, expected):
            raise IntakeError("项目信息已被后续修改（%s），请通过新的修改建议覆盖，不能直接回滚" % INFO_BY_KEY[key]["label"], 4009)
        current_visible = _effective_value(key, project, info)
        expected_visible = after_effective.get(key, expected)
        if _value_for_compare(key, current_visible) != _value_for_compare(key, expected_visible):
            raise IntakeError("项目信息已被后续修改（%s），请通过新的修改建议覆盖，不能直接回滚" % INFO_BY_KEY[key]["label"], 4009)
    info = _ensure_info(db, project)
    for key, value in before.items():
        if key in INFO_BY_KEY and key in after:
            _set_field(key, project, info, value)
    rev.status = "rolled_back"
    rev.rolled_back_by = int(getattr(user, "id", 0) or 0) or None
    rev.rolled_back_at = datetime.now()
    db.commit()
    db.refresh(rev)
    return serialize_revision(db, rev, with_values=True)


# ---------------------------------------------------------------------------
# MCP tool contract (project-scoped, no admin or user-JWT operations)
# ---------------------------------------------------------------------------

MCP_INPUT_SCHEMAS = {
    "get_project_gaps": {"type": "object", "properties": {}, "additionalProperties": False},
    "submit_project_document": {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "项目内文档标题；相同标题+文档类型再次投递会生成新版本"},
            "docType": {"type": "string", "description": "文档类型，如 项目说明 / 架构说明 / 部署说明 / 测试报告"},
            "filename": {"type": "string", "description": "带扩展名的原文件名，扩展名必须在项目允许列表中"},
            "contentText": {"type": "string", "description": "文本内容（md/txt/csv/json 等）；与 contentBase64 二选一"},
            "contentBase64": {"type": "string", "description": "二进制文件内容的 base64；与 contentText 二选一"},
            "summary": {"type": "string", "description": "提交摘要，可选"},
            "changeNote": {"type": "string", "description": "版本变更说明，可选"},
            "clientRequestId": {"type": "string", "description": "幂等键，可选；同一连接重复提交返回原记录"},
        },
        "required": ["title", "docType", "filename"],
    },
    "propose_project_info_update": {
        "type": "object",
        "properties": {
            "summary": {"type": "string", "description": "建议摘要，可选"},
            "changes": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "field": {"type": "string", "enum": INFO_KEYS},
                        "value": {"type": ["string", "array", "null"]},
                        "reason": {"type": "string"},
                    },
                    "required": ["field", "value"],
                },
            },
            "clientRequestId": {"type": "string"},
        },
        "required": ["changes"],
    },
    "get_submission_status": {
        "type": "object",
        "properties": {
            "intakeId": {"type": "integer", "description": "投递后返回的 intakeId"},
            "clientRequestId": {"type": "string"},
        },
    },
}

MCP_TOOL_DESCRIPTIONS = {
    "get_project_gaps": "读取当前绑定项目的资料缺口：缺哪些必备文档类型、缺哪些项目信息字段以及现有文档清单。",
    "submit_project_document": "向当前绑定项目投递文档（先进入待确认收件箱）。上传文档不会立即生效，需项目负责人在 Self Controlled 确认。",
    "propose_project_info_update": "提交项目信息修改建议（带依据），仅生成待确认建议，不直接修改项目信息。",
    "get_submission_status": "查看本连接提交的文档或信息建议是否已确认、已拒绝及处理结果。",
}


def mcp_tools() -> List[Dict[str, Any]]:
    return [{"name": name, "description": MCP_TOOL_DESCRIPTIONS[name], "inputSchema": MCP_INPUT_SCHEMAS[name]} for name in (
        "get_project_gaps", "submit_project_document", "propose_project_info_update", "get_submission_status"
    )]


def mcp_call_tool(db: Session, link: ProjectDeliveryLink, project: BizProject, name: str, args: Any) -> Dict[str, Any]:
    if not isinstance(args, dict):
        raise IntakeError("工具参数须为对象")
    if name == "get_project_gaps":
        if args:
            raise IntakeError("未知参数：%s" % ", ".join(sorted(str(x) for x in args))[:200])
        gaps = project_gaps(db, project)
        info = _info(db, project.id)
        docs = db.query(ProjectDocument).filter(ProjectDocument.project_id == project.id).order_by(
            ProjectDocument.update_time.desc(), ProjectDocument.id.desc()
        ).all()
        return {
            "project": _project_brief(project),
            "requirements": {
                "allowedExtensions": gaps["allowedExtensions"], "maxFileBytes": gaps["maxFileBytes"],
                "requiredDocTypes": gaps["expectedDocTypes"],
                "requiredInfoFields": gaps["expectedInfoFields"],
            },
            "gaps": gaps,
            "currentInfo": {k: _effective_value(k, project, info) for k in INFO_KEYS},
            "documents": [{
                "id": d.id, "title": d.title, "docType": d.doc_type,
                "currentVersion": int(d.current_version or 0), "updatedAt": _iso(d.update_time),
            } for d in docs],
            "howToSubmit": "调用 submit_project_document 提交新文档或新版本；调用 propose_project_info_update 提交信息修改建议。提交后均进入 Self Controlled 待确认收件箱。",
        }
    if name == "submit_project_document":
        allowed = {"title", "docType", "filename", "contentText", "contentBase64", "summary", "changeNote", "clientRequestId"}
        unknown = set(args) - allowed
        if unknown:
            raise IntakeError("未知参数：%s" % ", ".join(sorted(str(x) for x in unknown))[:200])
        return submit_document(
            db, link, project, title=args.get("title"), doc_type=args.get("docType"),
            filename=args.get("filename"), content_text=args.get("contentText"),
            content_base64=args.get("contentBase64"), summary=args.get("summary"),
            change_note=args.get("changeNote"), client_request_id=args.get("clientRequestId"),
        )
    if name == "propose_project_info_update":
        allowed = {"changes", "summary", "clientRequestId"}
        unknown = set(args) - allowed
        if unknown:
            raise IntakeError("未知参数：%s" % ", ".join(sorted(str(x) for x in unknown))[:200])
        return propose_info_update(
            db, link, project, changes=args.get("changes"), summary=args.get("summary"),
            client_request_id=args.get("clientRequestId"),
        )
    if name == "get_submission_status":
        allowed = {"intakeId", "clientRequestId"}
        unknown = set(args) - allowed
        if unknown:
            raise IntakeError("未知参数：%s" % ", ".join(sorted(str(x) for x in unknown))[:200])
        return submission_status(db, link, intake_id=args.get("intakeId"), client_request_id=args.get("clientRequestId"))
    raise IntakeError("未知工具：%s" % str(name)[:100], 4004)
