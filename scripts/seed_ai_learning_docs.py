#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把 docs/learning/ai-open-source 的两篇来源文档幂等发布到学习中心。

用法（仓库根目录）::

    python scripts/seed_ai_learning_docs.py http://127.0.0.1:8000/api
    python scripts/seed_ai_learning_docs.py http://self.liushihao.top/api --dry-run
    python scripts/seed_ai_learning_docs.py http://self.liushihao.top/api --force

幂等键是「分类 + 标题」：只匹配 AI 开源项目学习 分类，不碰用户已有笔记。
默认相同则跳过；--force 用仓库文件覆盖这两篇；--dry-run 只报告。
凭据可用环境变量 SELF_ADMIN_USER / SELF_ADMIN_PASSWORD 覆盖（默认 admin/admin123，
与本项目既有 seed_learn_docs.py 相同）。脚本只用标准库，不打印 token。
"""
import argparse
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs" / "learning" / "ai-open-source" / "manifest.json"
CATEGORY = "AI 开源项目学习"


def api(method, url, body=None, token=None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:500]
        raise RuntimeError(f"{method} {urllib.parse.urlsplit(url).path} -> HTTP {exc.code}: {detail}")
    except urllib.error.URLError as exc:
        raise RuntimeError(f"请求失败 {url}: {exc.reason}")
    try:
        result = json.loads(raw)
    except ValueError as exc:
        raise RuntimeError(f"响应不是 JSON（{url}）: {exc}")
    if result.get("code") != 0:
        raise RuntimeError(f"{method} {urllib.parse.urlsplit(url).path} -> code={result.get('code')} {result.get('message')}")
    return result.get("data")


def load_payloads():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    items = manifest.get("items") or []
    if len(items) != 2:
        raise RuntimeError(f"expected 2 docs in manifest, got {len(items)}")
    payloads = []
    for idx, item in enumerate(items):
        category = item.get("category") or CATEGORY
        title = str(item.get("title") or "").strip()
        if category != CATEGORY or not title:
            raise RuntimeError(f"invalid manifest item #{idx}: category/title")
        md_path = (ROOT / item["markdownPath"]).resolve()
        if not md_path.is_file():
            raise RuntimeError(f"missing markdown file: {md_path}")
        content = md_path.read_text(encoding="utf-8").strip() + "\n"
        if len(content) < 1000:
            raise RuntimeError(f"markdown file too short: {md_path}")
        tags = item.get("tags") or []
        payload = {
            "category": category,
            "title": title,
            "level": item.get("level") or "高级",
            "tags": ",".join(str(t).strip() for t in tags if str(t).strip())[:200],
            "summary": item.get("summary") or "",
            "content": content,
            "is_pinned": False,
            "sort_order": 10 + idx * 10,
        }
        payloads.append(payload)
    return payloads


def main():
    parser = argparse.ArgumentParser(description="seed AI open-source learning docs (idempotent)")
    parser.add_argument("base", nargs="?", default=os.environ.get("SELF_API_BASE", "http://127.0.0.1:8000/api"))
    parser.add_argument("--force", action="store_true", help="覆盖同分类同标题的文档")
    parser.add_argument("--dry-run", action="store_true", help="只检查，不写入")
    args = parser.parse_args()
    base = args.base.rstrip("/")
    payloads = load_payloads()

    username = os.environ.get("SELF_ADMIN_USER", "admin")
    password = os.environ.get("SELF_ADMIN_PASSWORD", "admin123")
    login = api("POST", base + "/v1/auth/login", {"username": username, "password": password})
    token = (login or {}).get("accessToken")
    if not token:
        raise RuntimeError("login returned no accessToken")
    listing = api("GET", base + "/v1/biz/learns?page=1&pageSize=5000", token=token) or {}
    items = listing.get("items") or []

    report = {"created": 0, "updated": 0, "unchanged": 0, "would_create": 0, "would_update": 0}
    for payload in payloads:
        matches = [x for x in items if x.get("category") == payload["category"] and x.get("title") == payload["title"]]
        if not matches:
            if args.dry_run:
                report["would_create"] += 1
            else:
                api("POST", base + "/v1/biz/learns", payload, token=token)
                report["created"] += 1
            print(("WOULD CREATE " if args.dry_run else "CREATED ") + payload["title"])
            continue
        row = matches[0]
        same = all(str(row.get(k) if row.get(k) is not None else "") == str(payload.get(k)) for k in payload)
        if same:
            report["unchanged"] += 1
            print("UNCHANGED " + payload["title"])
            continue
        if args.dry_run:
            report["would_update"] += 1
            print("WOULD UPDATE " + payload["title"])
        elif args.force:
            api("PUT", base + f"/v1/biz/learns/{row['id']}", payload, token=token)
            report["updated"] += 1
            print("UPDATED " + payload["title"])
        else:
            report["unchanged"] += 1
            print("EXISTS (use --force to update) " + payload["title"])
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
