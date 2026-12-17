# -*- coding: utf-8 -*-
"""把 self-controlled 的 skills 文档同步到 Octop 知识库（在 self_backend 容器内运行）。

用法：
    docker exec self_backend python /tmp/sync_octop_kb.py
环境变量：
    OCTOP_SELF_KB_ID  目标知识库 ID，默认 D1G6HF
    OCTOP_SKILLS_DIR  skills 根目录，默认 /app/skills/self-controlled
"""
import json
import os
import sys

import httpx

from app.api.v1 import octop_ppt as op

KB_ID = os.getenv("OCTOP_SELF_KB_ID", "D1G6HF")
SKILLS_DIR = os.getenv("OCTOP_SKILLS_DIR", "/app/skills/self-controlled")
BASE = op.OCTOP_URL + "/api/knowledge-bases/"
HEADERS = op._headers()


def collect_files():
    out = {}
    for name in ("SKILL.md",):
        p = os.path.join(SKILLS_DIR, name)
        if os.path.isfile(p):
            out[name] = open(p, encoding="utf-8").read()
    ref = os.path.join(SKILLS_DIR, "reference")
    if os.path.isdir(ref):
        for fn in sorted(os.listdir(ref)):
            if fn.endswith(".md"):
                out[fn] = open(os.path.join(ref, fn), encoding="utf-8").read()
    return out


def raw_content(client, doc_id):
    r = client.get("%s%s/documents/%s/content" % (BASE, KB_ID, doc_id), headers=HEADERS)
    if r.status_code != 200:
        return None
    try:
        j = r.json()
    except Exception:
        return r.text
    if isinstance(j, dict):
        for key in ("text", "content"):
            if isinstance(j.get(key), str):
                return j[key]
        data = j.get("data")
        if isinstance(data, dict):
            for key in ("text", "content"):
                if isinstance(data.get(key), str):
                    return data[key]
    return None


def main():
    files = collect_files()
    if not files:
        print("NO_SKILL_FILES " + SKILLS_DIR)
        return 1
    with httpx.Client(timeout=60) as c:
        r = c.get("%s%s/documents" % (BASE, KB_ID), headers=HEADERS)
        if r.status_code != 200:
            print("LIST_FAILED", r.status_code, r.text[:300])
            return 1
        docs = r.json()
        if isinstance(docs, dict):
            docs = docs.get("data") or docs.get("items") or []
        by_name = {}
        for d in docs:
            nm = d.get("filename") or os.path.basename(str(d.get("path") or ""))
            if nm:
                by_name[nm] = d
        updated = created = skipped = 0
        failed = []
        for name, content in files.items():
            doc = by_name.get(name)
            if doc:
                cur = raw_content(c, doc["id"])
                if cur == content:
                    skipped += 1
                    continue
                r = c.put(
                    "%s%s/documents/%s/content" % (BASE, KB_ID, doc["id"]),
                    headers=HEADERS,
                    json={"content": content},
                )
                if r.status_code in (200, 201):
                    updated += 1
                else:
                    failed.append({"name": name, "action": "update", "status": r.status_code, "body": r.text[:200]})
            else:
                r = c.post(
                    "%s%s/documents/text" % (BASE, KB_ID),
                    headers=HEADERS,
                    json={"name": name, "format": "md", "content": content},
                )
                if r.status_code in (200, 201):
                    created += 1
                else:
                    failed.append({"name": name, "action": "create", "status": r.status_code, "body": r.text[:200]})
        # 回读校验
        verify = {}
        r = c.get("%s%s/documents" % (BASE, KB_ID), headers=HEADERS)
        if r.status_code == 200:
            docs2 = r.json()
            if isinstance(docs2, dict):
                docs2 = docs2.get("data") or docs2.get("items") or []
            by_name2 = {}
            for d in docs2:
                nm = d.get("filename") or os.path.basename(str(d.get("path") or ""))
                if nm:
                    by_name2[nm] = d
            for name, content in files.items():
                d = by_name2.get(name)
                got = raw_content(c, d["id"]) if d else None
                verify[name] = "ok" if got == content else "mismatch"
        print(json.dumps({
            "kb": KB_ID,
            "total": len(files),
            "updated": updated,
            "created": created,
            "skipped": skipped,
            "failed": failed,
            "verify": verify,
        }, ensure_ascii=False))
        return 1 if failed or any(v != "ok" for v in verify.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
