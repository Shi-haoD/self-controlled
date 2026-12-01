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


def read(path):
    with io.open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()


def write(path, text):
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


def main():
    n_api = gen_api()
    tables = gen_db()
    n_pages = gen_frontend()
    print(json.dumps(
        {"api_routes": n_api, "tables": len(tables), "pages": n_pages},
        ensure_ascii=False,
    ))


if __name__ == "__main__":
    sys.exit(main())
