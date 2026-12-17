# -*- coding: utf-8 -*-
"""每周同步 self-controlled 技能文档：本地生成 -> 传服务器 -> 同步 Octop 知识库。

用法（仓库根目录，需 PYTHONPATH 指向放置 paramiko 的目录）：
    python scripts/sync_skill_kb.py
    python scripts/sync_skill_kb.py --skip-gen
环境变量：SC_HOST / SC_USER / SC_KEY / SC_PORT（默认 49.232.185.105 / ubuntu / 桌面 yuancheng.pem / 22）
"""
import argparse
import os
import subprocess
import sys

import paramiko

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(ROOT, "skills", "self-controlled")
HOST = os.environ.get("SC_HOST", "49.232.185.105")
USER = os.environ.get("SC_USER", "ubuntu")
KEY = os.environ.get("SC_KEY", r"C:\Users\lsh99\Desktop\yuancheng.pem")
PORT = int(os.environ.get("SC_PORT", "22"))
REMOTE = "/tmp/sc_kb_sync"


def run(cli, cmd, check=True):
    _, stdout, stderr = cli.exec_command(cmd, timeout=300)
    out = stdout.read().decode("utf-8", "replace")
    err = stderr.read().decode("utf-8", "replace")
    code = stdout.channel.recv_exit_status()
    if out.strip():
        print(out.strip())
    if err.strip():
        print(err.strip(), file=sys.stderr)
    if check and code != 0:
        raise SystemExit("REMOTE_FAILED exit=%s cmd=%s" % (code, cmd))
    return code, out, err


def mkdirs(sftp, path):
    parts = path.strip("/").split("/")
    cur = ""
    for p in parts:
        cur = cur + "/" + p
        try:
            sftp.stat(cur)
        except IOError:
            sftp.mkdir(cur)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-gen", action="store_true")
    args = ap.parse_args()
    if not args.skip_gen:
        subprocess.call([sys.executable, os.path.join(ROOT, "scripts", "gen_skill_docs.py")], cwd=ROOT)
    files = {}
    if os.path.isfile(os.path.join(SKILLS, "SKILL.md")):
        files["SKILL.md"] = os.path.join(SKILLS, "SKILL.md")
    ref = os.path.join(SKILLS, "reference")
    if os.path.isdir(ref):
        for fn in sorted(os.listdir(ref)):
            if fn.endswith(".md"):
                files["reference/" + fn] = os.path.join(ref, fn)
    if not files:
        raise SystemExit("NO_SKILL_FILES " + SKILLS)
    cli = paramiko.SSHClient()
    cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    cli.connect(HOST, port=PORT, username=USER, key_filename=KEY, timeout=30)
    try:
        sftp = cli.open_sftp()
        mkdirs(sftp, REMOTE + "/skills/reference")
        for rel, src in files.items():
            sftp.put(src, REMOTE + "/skills/" + rel)
        sftp.put(os.path.join(ROOT, "scripts", "sync_octop_kb.py"), REMOTE + "/sync_octop_kb.py")
        sftp.close()
        rc, out, _ = run(cli, "sudo docker ps --format '{{.Names}}' | grep -x self_backend")
        if rc != 0:
            raise SystemExit("self_backend container not running")
        run(cli, (
            "sudo mkdir -p /opt/self-controlled/skills/self-controlled/reference && "
            "sudo cp -r %s/skills/. /opt/self-controlled/skills/self-controlled/ && "
            "sudo docker cp %s/sync_octop_kb.py self_backend:/tmp/sync_octop_kb.py && "
            "sudo docker exec self_backend python /tmp/sync_octop_kb.py"
        ) % (REMOTE, REMOTE))
        run(cli, "rm -rf " + REMOTE, check=False)
        print("SKILL_KB_SYNC_OK files=%d" % len(files))
    finally:
        cli.close()


if __name__ == "__main__":
    main()
