"""Stdlib tests for the isolated execution service (run on Linux/container)."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from app import executor


class ExecutorUnitTests(unittest.TestCase):
    def test_clean_rel_rejects_escape(self):
        self.assertEqual(executor._clean_rel("reports/a.csv"), "reports/a.csv")
        for bad in ("../x", "/abs", "a:b", "a\x00b", ""):
            with self.assertRaises(executor.SandboxInputError):
                executor._clean_rel(bad)

    def test_build_bwrap_command_is_minimal_and_unshared(self):
        cmd = executor._build_bwrap_command(Path("/tmp/job-test"))
        self.assertIn("--unshare-all", cmd)
        self.assertIn("--clearenv", cmd)
        self.assertIn("--die-with-parent", cmd)
        import sys
        sep = cmd.index("--")
        self.assertEqual(cmd[sep + 1:], [sys.executable, "-I", "-B", "/workspace/" + executor._SCRIPT_NAME])
        self.assertIn("/tmp/job-test", cmd)
        self.assertEqual(cmd[cmd.index("--ro-bind") + 1:cmd.index("--ro-bind") + 3], ["/", "/"])
        self.assertEqual(cmd[cmd.index("--bind") + 1:cmd.index("--bind") + 3], ["/tmp/job-test", "/workspace"])
        for masked in ("/data", "/app", "/opt", "/srv", "/tmp"):
            self.assertTrue(any(cmd[i:i + 2] == ["--tmpfs", masked] for i in range(0, len(cmd) - 1)))

    def test_collect_outputs_only_new_or_changed_regular_files(self):
        with tempfile.TemporaryDirectory() as td:
            job = Path(td)
            (job / "in.txt").write_text("same", encoding="utf-8")
            before = {"in.txt": executor._sha256_file(job / "in.txt")}
            (job / "out.csv").write_text("a,b\n1,2\n", encoding="utf-8")
            (job / "changed.txt").write_text("changed", encoding="utf-8")
            (job / executor._SCRIPT_NAME).write_text("print(1)", encoding="utf-8")
            outs, skipped, total = executor._collect_outputs(job, before)
            names = {item["name"] for item in outs}
            self.assertEqual(names, {"out.csv", "changed.txt"})
            self.assertTrue(all(not item["path"].startswith("..") for item in outs))
            self.assertTrue(all(item["dataBase64"] for item in outs))
            self.assertGreater(total, 0)
            self.assertEqual(skipped, [])

    def test_copy_workspace_skips_versions_and_symlinks(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "src"
            job = Path(td) / "job"
            (src / "notes").mkdir(parents=True)
            job.mkdir()
            (src / "notes" / "a.md").write_text("hello", encoding="utf-8")
            (src / ".versions").mkdir()
            (src / ".versions" / "old.md").write_text("secret old", encoding="utf-8")
            (src / ".git").mkdir()
            (src / ".git" / "config").write_text("x", encoding="utf-8")
            try:
                os.symlink(src / "notes" / "a.md", src / "link.md")
            except (OSError, NotImplementedError):
                pass
            before, names, total, _ = executor._copy_workspace(src, job)
            self.assertEqual(names, ["notes/a.md"])
            self.assertEqual(total, 5)
            self.assertEqual(set(before), {"notes/a.md"})
            self.assertFalse((job / "link.md").exists())
            self.assertFalse((job / ".versions").exists())

    def test_run_job_isolated_execution_and_artifacts(self):
        if not os.path.isfile(executor.BWRAP):
            self.skipTest("bubblewrap is only installed in the Linux service image")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "u1"
            src.mkdir()
            (src / "in.csv").write_text("x,y\n1,2\n", encoding="utf-8")
            code = (
                "import socket, pandas as pd\n"
                "df = pd.read_csv('in.csv')\n"
                "print('SANDBOX_OK', int(df.x.sum()))\n"
                "df.assign(z=df.x + df.y).to_csv('out.csv', index=False)\n"
                "try:\n"
                "    socket.create_connection(('1.1.1.1', 80), timeout=1)\n"
                "    print('NETWORK_AVAILABLE')\n"
                "except OSError:\n"
                "    print('NETWORK_DENIED')\n"
            )
            res = executor.run_job(
                workspace_source=src, user_id=1, run_id=1, code=code,
                timeout_seconds=10, run_root=root / "runs",
            )
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["exitCode"], 0)
            self.assertIn("SANDBOX_OK 1", res["stdout"])
            self.assertIn("NETWORK_DENIED", res["stdout"])
            self.assertNotIn("NETWORK_AVAILABLE", res["stdout"])
            self.assertEqual(res["inputs"], ["in.csv"])
            self.assertEqual([o["path"] for o in res["outputs"]], ["out.csv"])
            self.assertEqual(len(res["outputs"][0]["dataBase64"]) > 0, True)

    def test_run_job_timeout_kills_job(self):
        if not os.path.isfile(executor.BWRAP):
            self.skipTest("bubblewrap is only installed in the Linux service image")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            res = executor.run_job(
                workspace_source=root / "missing", user_id=1, run_id=2,
                code="import time\ntime.sleep(30)\n", timeout_seconds=1,
                run_root=root / "runs",
            )
            self.assertTrue(res["timedOut"], res)
            self.assertFalse(res["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
