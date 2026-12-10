# -*- coding: utf-8 -*-
"""扫描本仓库，生成 skill 参考文档（API 路由 / 数据模型 / 前端页面）。

用法（仓库根目录）：
    python scripts/gen_skill_docs.py

输出到 skills/self-controlled/reference/*.md
"""
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "skills", "self-controlled", "reference")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _abs(path):
    return path if os.path.isabs(path) else os.path.join(ROOT, path)


def read(path):
    with io.open(_abs(path), "r", encoding="utf-8", errors="ignore") as f:
        return f.read()


def write(path, text):
    path = path if os.path.isabs(path) else os.path.join(OUT_DIR, path)
    d = os.path.dirname(path)
    if not os.path.isdir(d):
        os.makedirs(d)
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


# ---------------------------------------------------------------- API 路由
def parse_includes():
    """从 app/main.py 解析 include_router 的 prefix + 模块名"""
    src = read(os.path.join(ROOT, "backend", "app", "main.py"))
    out = []
    for m in re.finditer(
        r"app\.include_router\(\s*(\w+)(?:_api)?\.router,\s*prefix=\"([^\"]+)\"", src
    ):
        out.append((m.group(1), m.group(2)))
    return out


def parse_routes(module):
    """解析单个 router 文件里的 @router.get/post/..."""

    path = os.path.join(ROOT, "backend", "app", "api", "v1", module + ".py")
    if not os.path.isfile(path):
        return []
    src = read(path)
    routes = []
    for m in re.finditer(
        r"@router\.(get|post|put|delete|patch)\(\s*[\"']([^\"']*)[\"']", src
    ):
        routes.append((m.group(1).upper(), m.group(2)))
    return routes


def gen_api():
    lines = [
        "# API 路由清单",
        "",
        "> 由 `scripts/gen_skill_docs.py` 自动生成，改动后端后请重新运行。",
        "",
        "所有接口统一返回 `{code, message, data}`；成功 `code=0`。",
        "鉴权：`Authorization: Bearer <accessToken>`；权限校验见 `backend/app/core/perms.py`。",
        "",
    ]
    total = 0
    for module, prefix in parse_includes():
        routes = parse_routes(module) or parse_routes(module + "_task")
        if not routes:
            continue
        lines.append("## `%s`（`%s.py`）" % (prefix, module))
        lines.append("")
        lines.append("| 方法 | 路径 |")
        lines.append("| --- | --- |")
        for method, p in routes:
            full = (prefix + p).replace("//", "/")
            lines.append("| %s | `%s` |" % (method, full))
            total += 1
        lines.append("")
    write(os.path.join(OUT_DIR, "api.md"), "\n".join(lines))
    return total


# ---------------------------------------------------------------- 数据模型
def parse_models():
    """解析 models/*.py 里 class X(Base) 的 __tablename__ 与字段名"""
    models_dir = os.path.join(ROOT, "backend", "app", "models")
    tables = []
    for name in sorted(os.listdir(models_dir)):
        if not name.endswith(".py") or name in ("__init__.py", "base.py"):
            continue
        src = read(os.path.join(models_dir, name))
        for m in re.finditer(r"class (\w+)\(Base\):(.*?)(?=\nclass |\Z)", src, re.S):
            cls, body = m.group(1), m.group(2)
            t = re.search(r"__tablename__\s*=\s*[\"'](\w+)[\"']", body)
            cols = re.findall(r"^\s{4}(\w+)\s*=\s*Column\(", body, re.M)
            tables.append(
                {
                    "class": cls,
                    "table": t.group(1) if t else cls.lower(),
                    "columns": cols,
                    "file": "backend/app/models/" + name,
                }
            )
    return tables


def gen_db():
    tables = parse_models()
    lines = [
        "# 数据模型",
        "",
        "> 自动生成。主键统一 `id`（自增）；时间字段多为 `create_time/update_time`。",
        "",
        "共 %d 张表。" % len(tables),
        "",
    ]
    for t in tables:
        cols = "、".join("`%s`" % c for c in t["columns"][:14])
        if len(t["columns"]) > 14:
            cols += " …（共 %d 列）" % len(t["columns"])
        lines.append("## `%s` — %s" % (t["table"], t["class"]))
        lines.append("")
        lines.append("- 定义：`%s`" % t["file"])
        lines.append("- 字段：%s" % (cols or "（未解析到）"))
        lines.append("")
    write(os.path.join(OUT_DIR, "db.md"), "\n".join(lines))
    return [t["table"] for t in tables]


# ---------------------------------------------------------------- 前端页面
def parse_frontend_routes():
    mod_dir = os.path.join(
        ROOT, "frontend", "playground", "src", "router", "routes", "modules"
    )
    pages = []
    if not os.path.isdir(mod_dir):
        return pages
    for name in sorted(os.listdir(mod_dir)):
        if not name.endswith(".ts"):
            continue
        src = read(os.path.join(mod_dir, name))
        for m in re.finditer(
            r"path:\s*'([^']+)',\s*\n\s*name:\s*'(\w+)',\s*\n\s*meta:\s*\{([^}]*)\},\s*\n\s*component:\s*\(\)\s*=>\s*import\('([^']+)'\)",
            src,
        ):
            path, rname, meta, comp = m.group(1), m.group(2), m.group(3), m.group(4)
            title = re.search(r"title:\s*'([^']+)'", meta)
            hidden = "hideInMenu" in meta
            pages.append(
                {
                    "module": name.replace(".ts", ""),
                    "path": path,
                    "name": rname,
                    "title": title.group(1) if title else "",
                    "comp": comp,
                    "hidden": hidden,
                }
            )
    return pages


def gen_frontend():
    pages = parse_frontend_routes()
    lines = [
        "# 前端路由与页面",
        "",
        "> 自动生成。菜单由**静态路由**驱动（`accessMode = frontend`），不是后端 `sys_menu`。",
        "> `hideInMenu: true` 的页面只能通过链接/跳转访问。",
        "",
        "共 %d 个页面。" % len(pages),
        "",
        "| 模块 | 路径 | 菜单名 | 组件 | 隐藏 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for p in pages:
        lines.append(
            "| %s | `%s` | %s | `%s` | %s |"
            % (
                p["module"],
                p["path"],
                p["title"],
                p["comp"].replace("#/views/", ""),
                "是" if p["hidden"] else "",
            )
        )
    write(os.path.join(OUT_DIR, "frontend.md"), "\n".join(lines))
    return len(pages)


# ---------------------------------------------------------------- 数据集 / 权限 / MCP
def parse_datasets():
    """从 backend/app/api/v1/dataset.py 的 DATASETS 提取 code/name/desc/fields/range"""
    src = read("backend/app/api/v1/dataset.py")
    out = []
    for m in re.finditer(r'^    "([a-z_]+)": \{(.*?)^    \},', src, re.S | re.M):
        code, body = m.group(1), m.group(2)
        def g(key):
            mm = re.search(r'"%s":\s*"?([^"\n]+)"?' % key, body)
            return (mm.group(1).strip() if mm else "")
        fields = re.search(r'"fields":\s*\[(.*?)\]', body, re.S)
        fl = []
        if fields:
            fl = [x.strip().strip('"') for x in fields.group(1).split(",") if x.strip()]
        out.append({
            "code": code,
            "name": g("name"),
            "desc": g("desc"),
            "fields": fl,
            "range": "range" in body,
        })
    return out


def gen_datasets():
    rows = parse_datasets()
    lines = [
        "# 内置数据集（口径以 `backend/app/api/v1/dataset.py` 的 DATASETS 为准）",
        "",
        "AI 报告、企微周报、PPT 生成、MCP `preview_dataset` 都从这里取数；不要在别处重写 SQL。",
        "",
        "| code | 名称 | 说明 | 字段 | 时间范围参数 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        lines.append("| `%s` | %s | %s | %s | %s |" % (
            r["code"], r["name"], r["desc"].replace("|", "/"),
            "、".join(r["fields"]) or "-", "是" if r["range"] else "否",
        ))
    lines += [
        "",
        "调用方式：",
        "",
        "```bash",
        "GET  /api/v1/dataset/list                      # 元数据",
        "POST /api/v1/dataset/preview                   # {\"code\":\"daily_by_project\",\"start\":\"2026-12-01\",\"end\":\"2026-12-31\",\"limit\":200}",
        "```",
        "",
        "权限：`report.ai.view`；数据域由后端 `_scope()` 决定（当前按 `username == 'admin'` 判定管理员）。",
        "",
    ]
    write("datasets.md", "\n".join(lines))
    return len(rows)


def parse_perms():
    src = read("backend/app/core/perms.py")
    out = []
    for m in re.finditer(r'\{"code":\s*"([a-z_.0-9]+)",\s*"name":\s*"([^"]+)",\s*"actions":\s*\[([^\]]*)\]\}', src, re.S):
        acts = re.findall(r'"([a-z_]+)"', m.group(3))
        out.append({"module": m.group(1), "name": m.group(2), "actions": acts})
    return out


def gen_perms():
    mods = parse_perms()
    lines = [
        "# 权限码（来自 `backend/app/core/perms.py` 的 PERMISSION_TREE）",
        "",
        "后端用 `require_perm(\"模块.动作\")` 校验；前端菜单/按钮按同一套 code 控制。",
        "",
        "| 模块 | 名称 | 动作 | 权限码示例 |",
        "| --- | --- | --- | --- |",
    ]
    for m in mods:
        codes = ["`%s.%s`" % (m["module"], a) for a in m["actions"]]
        lines.append("| `%s` | %s | %s | %s |" % (
            m["module"], m["name"], "、".join(m["actions"]) or "-", " ".join(codes) or "-",
        ))
    lines.append("")
    write("perms.md", "\n".join(lines))
    return len(mods)


def parse_mcp_tools():
    src = read("tools/mcp-self-controlled/server.py")
    out = []
    for m in re.finditer(r'"name":\s*"([a-z_]+)",\s*\n\s*"description":\s*"([^"]*)"', src):
        out.append({"name": m.group(1), "desc": m.group(2)})
    return out


def gen_mcp_tools():
    tools = parse_mcp_tools()
    lines = [
        "# MCP 工具（来自 `tools/mcp-self-controlled/server.py` 的 TOOLS）",
        "",
        "stdio 传输默认 **JSONL**（每行一条 JSON-RPC 消息），不要用 `Content-Length` 分帧；",
        "需要旧脚本兼容时设 `SC_TRANSPORT=frame`。",
        "",
        "| 工具 | 说明 |",
        "| --- | --- |",
    ]
    for t in tools:
        lines.append("| `%s` | %s |" % (t["name"], t["desc"]))
    lines += [
        "",
        "安全默认值：",
        "",
        "- 业务数据只走 `list_datasets` / `preview_dataset` / `report_history`（应用 API，后端负责鉴权与数据域）。",
        "- `query_readonly` 默认关闭，需 `SC_ALLOW_QUERY=1` 且配只读库角色 `mcp_ro`；单语句 + 关键字黑名单 + 敏感表拒绝 + 行数封顶。",
        "- `tail_logs` 默认关闭（`SC_ALLOW_LOGS=1`），开启后仍做密钥脱敏。",
        "- 敏感表/列（`ai_provider`、`ai_api_key`、`sys_user`、`biz_conn` 等）在 `list_tables` / `describe_table` / `query_readonly` 中一律拒绝。",
        "- 每次调用写 JSONL 审计到 `~/.sc-mcp/audit.jsonl`。",
        "",
    ]
    write("mcp-tools.md", "\n".join(lines))
    return len(tools)


def check_mode():
    """--check：重新生成到内存，与磁盘比对；不一致 exit 2"""
    import io as _io
    problems = []
    for name, fn in (
        ("api.md", gen_api), ("db.md", gen_db), ("frontend.md", gen_frontend),
        ("datasets.md", gen_datasets), ("perms.md", gen_perms), ("mcp-tools.md", gen_mcp_tools),
    ):
        path = os.path.join(OUT_DIR, name)
        before = "__missing__"
        if os.path.isfile(path):
            before = _io.open(path, encoding="utf-8").read()
        fn()
        after = _io.open(path, encoding="utf-8").read()
        if before != after:
            problems.append(name)
    if problems:
        print(json.dumps({"stale": problems}, ensure_ascii=False))
        return 2
    print(json.dumps({"stale": []}, ensure_ascii=False))
    return 0


def main():
    if "--check" in sys.argv:
        return check_mode()
    n_api = gen_api()
    tables = gen_db()
    n_pages = gen_frontend()
    n_ds = gen_datasets()
    n_perm = gen_perms()
    n_tools = gen_mcp_tools()
    print(json.dumps(
        {"api_routes": n_api, "tables": len(tables), "pages": n_pages,
         "datasets": n_ds, "perm_modules": n_perm, "mcp_tools": n_tools},
        ensure_ascii=False,
    ))


if __name__ == "__main__":
    sys.exit(main())
