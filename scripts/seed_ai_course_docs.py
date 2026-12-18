#!/usr/bin/env python3
"""Seed the Octop / DeerFlow course docs into the learning center (admin API only).

Safe by default: a dry-run reads the local manifests and the current API rows and
prints a plan without creating or updating anything. Pass --apply to write.

What this script manages (and nothing else):
  * the two legacy overview docs (category 'AI 开源项目学习') are migrated in
    place: category -> new course, doc_url -> sc-course://<course>/00-overview,
    sort_order -> 10. Their title/content are intentionally left untouched.
  * 8 chapters per course from docs/learning/<course>/manifest.json, with
    doc_url = sc-course://<course>/<chapter slug> and sort_order = sortOrder.

Existing rows are matched by doc_url first, then by old category + title.
No DELETE request is ever made, and unrelated docs are never modified.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BASE = "http://127.0.0.1:8000/api"
DEFAULT_USER = "admin"
DEFAULT_PASSWORD = "admin123"
LEGACY_CATEGORY = "AI 开源项目学习"
LEGACY_MANIFEST_REL = Path("docs/learning/ai-open-source/manifest.json")
OVERVIEW_SLUG = "00-overview"
OVERVIEW_SORT_ORDER = 10
CHAPTER_SORT_MIN = 20
CHAPTER_SORT_MAX = 90
TAGS_MAX_LEN = 200
PAGE_SIZE = 5000
MAX_PAGES = 100

# (manifest category, top-level slug / doc_url course segment, docs/learning folder)
COURSES = (
    ("Octop", "octop", "octop-course"),
    ("DeerFlow", "deerflow", "deerflow-course"),
)

# Fields written for chapter docs (same payload used for create and diffing).
CHAPTER_FIELDS = (
    "category",
    "title",
    "doc_url",
    "level",
    "tags",
    "summary",
    "content",
    "is_pinned",
    "sort_order",
)
# Existing overview rows are only migrated on these fields; title/content stay put.
OVERVIEW_MIGRATION_FIELDS = ("category", "doc_url", "sort_order")


class SeedError(RuntimeError):
    """A validation, API or response-shape problem worth showing to the operator."""


@dataclass
class Target:
    course: str
    course_slug: str
    kind: str  # "overview" | "chapter"
    title: str
    doc_url: str
    sort_order: int
    payload: dict[str, Any]


# --------------------------------------------------------------------------- #
# HTTP (stdlib only, same login convention as scripts/seed_ai_learning_docs.py)
# --------------------------------------------------------------------------- #


def api(
    method: str,
    url: str,
    body: Any | None = None,
    token: str | None = None,
    timeout: float = 60.0,
) -> Any:
    """Call the admin API and return its data (response shape: {code: 0, data: ...})."""
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(url, data=data, headers=headers, method=method)
    path = urlsplit(url).path
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise SeedError(f"{method} {path} -> HTTP {exc.code}: {detail[:500]}") from None
    except URLError as exc:
        raise SeedError(f"{method} {path} -> {exc.reason}") from None

    try:
        result = json.loads(raw)
    except json.JSONDecodeError:
        raise SeedError(f"{method} {path} -> response is not JSON: {raw[:200]!r}") from None
    if not isinstance(result, dict):
        raise SeedError(f"{method} {path} -> unexpected response: {raw[:200]!r}")
    if result.get("code") != 0:
        message = result.get("message") or result.get("msg") or result.get("detail") or ""
        raise SeedError(f"{method} {path} -> API code {result.get('code')!r}: {message}")
    return result.get("data")


def login(base: str, timeout: float) -> str:
    username = os.environ.get("SELF_ADMIN_USER", DEFAULT_USER)
    password = os.environ.get("SELF_ADMIN_PASSWORD", DEFAULT_PASSWORD)
    data = api(
        "POST",
        f"{base}/v1/auth/login",
        {"username": username, "password": password},
        timeout=timeout,
    )
    token = data.get("accessToken") if isinstance(data, dict) else None
    if not token:
        raise SeedError("登录响应 data.accessToken 缺失；请检查账号密码或 API 版本")
    return str(token)


def fetch_learns(base: str, token: str, timeout: float) -> list[dict[str, Any]]:
    """Read every /api/v1/biz/learns row (list is sort_order DESC by default)."""
    rows: list[dict[str, Any]] = []
    seen_ids: set[Any] = set()
    page = 1
    total: int | None = None
    while True:
        url = f"{base}/v1/biz/learns?page={page}&pageSize={PAGE_SIZE}"
        data = api("GET", url, token=token, timeout=timeout)
        if not isinstance(data, dict):
            raise SeedError("GET /v1/biz/learns 的 data 不是对象，无法读取 items")
        items = data.get("items")
        if not isinstance(items, list):
            raise SeedError("GET /v1/biz/learns 的 data.items 不是数组")
        raw_total = data.get("total")
        if raw_total is not None:
            try:
                total = int(raw_total)
            except (TypeError, ValueError):
                total = None
        for item in items:
            if not isinstance(item, dict):
                continue
            item_id = item.get("id")
            if item_id is not None and item_id in seen_ids:
                continue
            if item_id is not None:
                seen_ids.add(item_id)
            rows.append(item)
        if not items:
            break
        if total is not None and len(rows) >= total:
            break
        if total is None and len(items) < PAGE_SIZE:
            break
        page += 1
        if page > MAX_PAGES:
            raise SeedError(f"分页超过 {MAX_PAGES} 页，终止以避免漏读/重复创建")
    return rows


# --------------------------------------------------------------------------- #
# Manifest parsing / validation
# --------------------------------------------------------------------------- #


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise SeedError(f"manifest 不存在: {path}") from None
    except json.JSONDecodeError as exc:
        raise SeedError(f"manifest 不是合法 JSON: {path}: {exc}") from None


def require_text(obj: Any, key: str, where: str) -> str:
    value = obj.get(key) if isinstance(obj, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise SeedError(f"{where}: 缺少非空字符串字段 {key!r}")
    return value.strip()


def parse_sort_order(value: Any, where: str) -> int:
    if isinstance(value, bool):
        raise SeedError(f"{where}: sortOrder 必须是 {CHAPTER_SORT_MIN}..{CHAPTER_SORT_MAX} 的整数")
    if isinstance(value, int):
        order = value
    elif isinstance(value, float) and value.is_integer():
        order = int(value)
    elif isinstance(value, str) and re.fullmatch(r"\d+", value.strip()):
        order = int(value.strip())
    else:
        raise SeedError(f"{where}: sortOrder 必须是 {CHAPTER_SORT_MIN}..{CHAPTER_SORT_MAX} 的整数，实际 {value!r}")
    if not CHAPTER_SORT_MIN <= order <= CHAPTER_SORT_MAX:
        raise SeedError(
            f"{where}: sortOrder={order} 超出 {CHAPTER_SORT_MIN}..{CHAPTER_SORT_MAX}（10 保留给旧导读）"
        )
    return order


def normalize_tags(value: Any, where: str) -> str:
    """API stores tags as one comma-separated string (max 200 chars)."""
    if value is None:
        return ""
    if isinstance(value, str):
        parts = value.split(",")
    elif isinstance(value, (list, tuple)):
        parts = []
        for entry in value:
            if not isinstance(entry, str):
                raise SeedError(f"{where}: tags 必须是字符串或字符串数组")
            parts.extend(entry.split(","))
    else:
        raise SeedError(f"{where}: tags 必须是字符串或字符串数组")
    return ",".join(part.strip() for part in parts if part.strip())[:TAGS_MAX_LEN]


def resolve_file(root: Path, manifest_dir: Path, raw: str) -> Path:
    candidate = Path(raw)
    choices = [candidate] if candidate.is_absolute() else [
        manifest_dir / candidate,
        root / candidate,
        manifest_dir.parent / candidate,
        manifest_dir.parent.parent / candidate,
    ]
    for path in choices:
        try:
            if path.is_file():
                return path
        except OSError:
            continue
    raise SeedError(f"找不到 Markdown 文件 {raw!r}（已查找: {', '.join(str(c) for c in choices)}）")


def first_h1(markdown: str) -> str | None:
    """Return the first ATX level-1 heading outside fenced code blocks."""
    in_fence = False
    fence_char = ""
    fence_marker = chr(96) * 3
    for line in markdown.splitlines():
        stripped = line.lstrip()
        if stripped.startswith(fence_marker) or stripped.startswith("~~~"):
            marker = stripped[:3]
            if not in_fence:
                in_fence, fence_char = True, marker[0]
            elif marker[0] == fence_char:
                in_fence = False
            continue
        if in_fence:
            continue
        match = re.match(r"^ {0,3}#\s+(.+?)\s*$", line)
        if match:
            title = re.sub(r"\s+#+\s*$", "", match.group(1)).strip()
            if title:
                return title
    return None


def load_targets(root: Path) -> list[Target]:
    legacy_manifest = read_json(root / LEGACY_MANIFEST_REL)
    legacy_items = legacy_manifest.get("items") if isinstance(legacy_manifest, dict) else None
    if not isinstance(legacy_items, list):
        raise SeedError(f"{root / LEGACY_MANIFEST_REL}: 缺少 items 数组")
    legacy_by_slug = {
        str(item.get("slug")): item for item in legacy_items if isinstance(item, dict)
    }

    targets: list[Target] = []
    seen_urls: dict[str, str] = {}
    for course, course_slug, folder in COURSES:
        manifest_path = root / "docs" / "learning" / folder / "manifest.json"
        manifest = read_json(manifest_path)
        where = str(manifest_path)
        if not isinstance(manifest, dict):
            raise SeedError(f"{where}: 顶层必须是对象")
        if manifest.get("category") != course:
            raise SeedError(
                f"{where}: category 必须精确为 {course!r}，实际 {manifest.get('category')!r}"
            )
        if manifest.get("slug") != course_slug:
            raise SeedError(
                f"{where}: 顶层 slug 必须为 {course_slug!r}，实际 {manifest.get('slug')!r}"
            )
        chapters = manifest.get("chapters")
        if not isinstance(chapters, list) or not chapters:
            raise SeedError(f"{where}: chapters 必须是非空数组")

        # -- legacy overview (not part of manifest.chapters) ------------------ #
        legacy_item = legacy_by_slug.get(course_slug)
        if not isinstance(legacy_item, dict):
            raise SeedError(
                f"{root / LEGACY_MANIFEST_REL}: 找不到 slug={course_slug!r} 的旧导读条目"
            )
        legacy_where = f"legacy manifest items[slug={course_slug}]"
        overview_title = require_text(legacy_item, "title", legacy_where)
        md_ref = legacy_item.get("markdownPath")
        if isinstance(md_ref, str) and md_ref.strip():
            overview_path = resolve_file(root, (root / LEGACY_MANIFEST_REL).parent, md_ref.strip())
        else:
            overview_path = (root / LEGACY_MANIFEST_REL).parent / f"{course_slug}.md"
            if not overview_path.is_file():
                raise SeedError(f"{legacy_where}: 缺 markdownPath 且找不到 {overview_path}")
        overview_raw = overview_path.read_text(encoding="utf-8-sig")
        overview_url = f"sc-course://{course_slug}/{OVERVIEW_SLUG}"
        overview_level = legacy_item.get("level")
        if not isinstance(overview_level, str) or not overview_level.strip():
            overview_level = "高级"
        overview_summary = legacy_item.get("summary")
        if not isinstance(overview_summary, str):
            overview_summary = ""
        overview_payload = {
            "category": course,
            "title": overview_title,
            "doc_url": overview_url,
            "level": overview_level.strip(),
            "tags": normalize_tags(legacy_item.get("tags"), legacy_where),
            "summary": overview_summary.strip(),
            "content": overview_raw.strip() + "\n",
            "is_pinned": False,
            "sort_order": OVERVIEW_SORT_ORDER,
        }
        if overview_url in seen_urls:
            raise SeedError(f"doc_url 重复: {overview_url}")
        seen_urls[overview_url] = f"overview/{course}"
        targets.append(
            Target(
                course=course,
                course_slug=course_slug,
                kind="overview",
                title=overview_title,
                doc_url=overview_url,
                sort_order=OVERVIEW_SORT_ORDER,
                payload=overview_payload,
            )
        )

        # -- 8 new chapters ---------------------------------------------------- #
        chapter_targets: list[Target] = []
        used_slugs: set[str] = set()
        used_orders: set[int] = set()
        for index, chapter in enumerate(chapters):
            chapter_where = f"{manifest_path} chapters[{index}]"
            if not isinstance(chapter, dict):
                raise SeedError(f"{chapter_where}: 必须是对象")
            chapter_slug = require_text(chapter, "slug", chapter_where)
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", chapter_slug):
                raise SeedError(f"{chapter_where}: 非法 slug {chapter_slug!r}")
            if chapter_slug == OVERVIEW_SLUG:
                raise SeedError(f"{chapter_where}: slug {OVERVIEW_SLUG!r} 保留给旧导读")
            if chapter_slug in used_slugs:
                raise SeedError(f"{chapter_where}: slug 重复 {chapter_slug!r}")
            used_slugs.add(chapter_slug)

            order = parse_sort_order(chapter.get("sortOrder"), chapter_where)
            if order in used_orders:
                raise SeedError(f"{chapter_where}: sortOrder 重复 {order}")
            used_orders.add(order)

            title = require_text(chapter, "title", chapter_where)
            if "\n" in title or "\r" in title:
                raise SeedError(f"{chapter_where}: title 不能包含换行")
            markdown_path = resolve_file(
                root, manifest_path.parent, require_text(chapter, "file", chapter_where)
            )
            markdown_raw = markdown_path.read_text(encoding="utf-8-sig")
            heading = first_h1(markdown_raw)
            if heading != title:
                raise SeedError(
                    f"{chapter_where}: {markdown_path.name} 的 H1 {heading!r} 与 title {title!r} 不一致"
                )

            summary = chapter.get("summary", "")
            if summary is None:
                summary = ""
            if not isinstance(summary, str):
                raise SeedError(f"{chapter_where}: summary 必须是字符串")
            level = chapter.get("level", "入门")
            if not isinstance(level, str) or not level.strip():
                raise SeedError(f"{chapter_where}: level 必须是非空字符串")
            doc_url = f"sc-course://{course_slug}/{chapter_slug}"
            if doc_url in seen_urls:
                raise SeedError(f"doc_url 重复: {doc_url}")
            seen_urls[doc_url] = f"chapter/{course}/{chapter_slug}"
            payload = {
                "category": course,
                "title": title,
                "doc_url": doc_url,
                "level": level.strip(),
                "tags": normalize_tags(chapter.get("tags"), chapter_where),
                "summary": summary.strip(),
                "content": markdown_raw.strip() + "\n",
                "is_pinned": False,
                "sort_order": order,
            }
            chapter_targets.append(
                Target(
                    course=course,
                    course_slug=course_slug,
                    kind="chapter",
                    title=title,
                    doc_url=doc_url,
                    sort_order=order,
                    payload=payload,
                )
            )
        chapter_targets.sort(key=lambda target: target.sort_order)
        targets.extend(chapter_targets)
    return targets


# --------------------------------------------------------------------------- #
# Matching / diffing
# --------------------------------------------------------------------------- #


def _id_sort_key(row: dict[str, Any]) -> tuple[int, Any]:
    raw_id = row.get("id")
    try:
        return (0, int(raw_id))
    except (TypeError, ValueError):
        return (1, str(raw_id))


def pick_candidate(
    candidates: list[dict[str, Any]], label: str, value: str, warnings: list[str]
) -> dict[str, Any]:
    ordered = sorted(candidates, key=_id_sort_key)
    chosen = ordered[0]
    if len(ordered) > 1:
        others = ", ".join(str(row.get("id")) for row in ordered[1:])
        warnings.append(
            f"{label} {value!r} 命中多行；使用 id={chosen.get('id')}，忽略 id=[{others}]（不删除多余行）"
        )
    return chosen


def find_match(
    target: Target,
    rows: list[dict[str, Any]],
    claimed: set[Any],
    warnings: list[str],
) -> tuple[dict[str, Any] | None, str | None]:
    """doc_url is the idempotency key; if absent fall back to legacy/new category + title."""
    available = [row for row in rows if row.get("id") not in claimed]
    by_url = [
        row
        for row in available
        if isinstance(row.get("doc_url"), str) and row["doc_url"].strip() == target.doc_url
    ]
    if by_url:
        return pick_candidate(by_url, "doc_url", target.doc_url, warnings), "doc_url"

    for category, source in (
        (LEGACY_CATEGORY, "legacy_category_title"),
        (target.course, "category_title"),
    ):
        by_title = [
            row
            for row in available
            if row.get("category") == category
            and isinstance(row.get("title"), str)
            and row["title"].strip() == target.title
        ]
        if by_title:
            return (
                pick_candidate(by_title, f"{category} / title", target.title, warnings),
                source,
            )
    return None, None


def _same_value(field: str, actual: Any, desired: Any) -> bool:
    if field == "is_pinned":
        return bool(actual) == bool(desired)
    if field == "sort_order":
        try:
            return int(actual) == int(desired)
        except (TypeError, ValueError):
            return False
    return actual == desired


def diff_fields(
    row: dict[str, Any], payload: dict[str, Any], fields: tuple[str, ...]
) -> dict[str, Any]:
    return {
        field: payload[field]
        for field in fields
        if not _same_value(field, row.get(field), payload[field])
    }


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Seed the Octop / DeerFlow learning-center courses through the admin API. "
            "The default is a dry-run; pass --apply to POST/PUT."
        ),
        epilog=(
            "Examples:\n"
            "  python scripts/seed_ai_course_docs.py                      # dry-run (default)\n"
            "  python scripts/seed_ai_course_docs.py --apply              # create/update\n"
            "  SELF_API_BASE=http://127.0.0.1:8000/api SELF_ADMIN_USER=admin "
            "SELF_ADMIN_PASSWORD=... python scripts/seed_ai_course_docs.py --apply"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "base",
        nargs="?",
        default=None,
        help=f"API base URL (default: $SELF_API_BASE or {DEFAULT_BASE})",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--apply",
        action="store_true",
        help="actually create/update docs (default is a read-only dry-run)",
    )
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="read-only plan (the default; kept explicit for clarity)",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=ROOT,
        help="repository root containing docs/learning (default: parent of scripts/)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=60.0,
        help="per-request HTTP timeout in seconds (default: 60)",
    )
    return parser


def run(args: argparse.Namespace) -> int:
    apply = bool(args.apply)
    root = args.root.resolve()
    base = (args.base or os.environ.get("SELF_API_BASE") or DEFAULT_BASE).rstrip("/")
    targets = load_targets(root)
    if not base:
        raise SeedError("API base URL 为空")

    token = login(base, args.timeout)
    rows = fetch_learns(base, token, args.timeout)

    warnings: list[str] = []
    claimed: set[Any] = set()
    plan: list[dict[str, Any]] = []
    planned = {"create": 0, "update": 0, "unchanged": 0}

    for target in targets:
        row, source = find_match(target, rows, claimed, warnings)
        if row is None:
            changes = dict(target.payload)
            action = "create"
            matched_id = None
        else:
            matched_id = row.get("id")
            if matched_id is None:
                raise SeedError(f"匹配到缺少 id 的文档行: {target.title!r}")
            claimed.add(matched_id)
            fields = (
                OVERVIEW_MIGRATION_FIELDS if target.kind == "overview" else CHAPTER_FIELDS
            )
            changes = diff_fields(row, target.payload, fields)
            action = "update" if changes else "unchanged"
        planned[action] += 1
        plan.append(
            {
                "target": target,
                "action": action,
                "id": matched_id,
                "match": source,
                "changes": changes,
            }
        )

    mode_label = "apply" if apply else "dry-run"
    created = 0
    updated = 0
    unchanged = planned["unchanged"]

    for entry in plan:
        target = entry["target"]
        action = entry["action"]
        label = {
            "create": "created" if apply else "would create",
            "update": "updated" if apply else "would update",
            "unchanged": "unchanged",
        }[action]
        field_note = ""
        if action == "update":
            field_note = f" fields={','.join(sorted(entry['changes']))}"
        print(
            f"[{mode_label}] {label} id={entry['id']} {target.course}/{target.kind} "
            f"sort={target.sort_order} {target.doc_url}{field_note}",
            file=sys.stderr,
        )

        if not apply or action == "unchanged":
            continue
        if action == "create":
            data = api(
                "POST", f"{base}/v1/biz/learns", body=entry["changes"], token=token,
                timeout=args.timeout,
            )
            created += 1
            if isinstance(data, dict) and data.get("id") is not None:
                entry["id"] = data["id"]
                claimed.add(data["id"])
        elif action == "update":
            api(
                "PUT",
                f"{base}/v1/biz/learns/{entry['id']}",
                body=entry["changes"],
                token=token,
                timeout=args.timeout,
            )
            updated += 1

    report_items = []
    for entry in plan:
        target = entry["target"]
        report_items.append(
            {
                "course": target.course,
                "kind": target.kind,
                "title": target.title,
                "doc_url": target.doc_url,
                "sort_order": target.sort_order,
                "action": entry["action"],
                "id": entry["id"],
                "match": entry["match"],
                "fields": sorted(entry["changes"].keys()),
            }
        )

    report = {
        "mode": mode_label,
        "base": base,
        "root": str(root),
        "total_targets": len(targets),
        "planned": planned,
        "created": created,
        "updated": updated,
        "unchanged": unchanged,
        "warnings": warnings,
        "items": report_items,
    }
    print(
        f"[{mode_label}] planned create={planned['create']} update={planned['update']} "
        f"unchanged={planned['unchanged']} | created={created} updated={updated} "
        f"unchanged={unchanged}",
        file=sys.stderr,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run(args)
    except SeedError as exc:
        print(f"[seed_ai_course_docs] ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
