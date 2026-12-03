"""Integration checks for the standalone evidence runner."""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[2] / "scripts/dev/run_logged.py"


class RunLoggedTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.cwd = self.base / "project with spaces"
        self.cwd.mkdir()
        (self.cwd / "src").mkdir()
        (self.cwd / "src/z.py").write_bytes(b"Z = 1\n")
        (self.cwd / "src/a.py").write_bytes(b"A = 1\n")
        self.record = self.base / "evidence/check.json"

    def invoke(self, argv, selections=("src",)):
        arguments = [sys.executable, str(RUNNER), "--record", str(self.record), "--cwd", str(self.cwd)]
        for selection in selections:
            arguments.extend(["--hash-path", selection])
        arguments.extend(["--", *argv])
        return subprocess.run(arguments, text=True, capture_output=True, check=False, cwd=self.base)

    def read_report(self):
        return json.loads(self.record.read_text(encoding="utf-8"))

    def test_success_records_actual_run_and_sorted_relative_source_hashes(self):
        for directory in ("src/.git", "src/__pycache__"):
            path = self.cwd / directory
            path.mkdir()
            (path / "ignored").write_bytes(b"Not source evidence")
        argv = [sys.executable, "-c", "import sys; print('stdout', flush=True); print('stderr', file=sys.stderr, flush=True)"]
        result = self.invoke(argv)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = self.read_report()
        self.assertEqual(report["argv"], argv)
        self.assertEqual(report["cwd"], str(self.cwd))
        self.assertEqual(report["returncode"], 0)
        self.assertEqual(report["runner_exit_code"], 0)
        self.assertTrue(report["command_started"])
        self.assertFalse(report["hash_changed"])
        self.assertTrue(report["started_at"])
        self.assertTrue(report["finished_at"])
        expected = [
            {"path": "src/a.py", "sha256": hashlib.sha256(b"A = 1\n").hexdigest()},
            {"path": "src/z.py", "sha256": hashlib.sha256(b"Z = 1\n").hexdigest()},
        ]
        self.assertEqual(report["source_manifest_before"], expected)
        self.assertEqual(report["source_manifest_after"], expected)
        self.assertEqual(self.record.with_suffix(".log").read_text(), "stdout\nstderr\n")
        self.assertEqual(result.stdout, "stdout\nstderr\n")
        self.assertNotIn("environment", report)
        self.assertNotIn("env", report)

    def test_failure_preserves_child_exit_code_and_log(self):
        result = self.invoke([sys.executable, "-c", "import sys; print('failed', flush=True); sys.exit(7)"])
        self.assertEqual(result.returncode, 7)
        report = self.read_report()
        self.assertEqual(report["returncode"], 7)
        self.assertEqual(report["runner_exit_code"], 7)
        self.assertIn("failed", self.record.with_suffix(".log").read_text())

    def test_source_change_is_recorded(self):
        result = self.invoke([sys.executable, "-c", "from pathlib import Path; Path('src/a.py').write_text('A = 2\\n')"])
        self.assertEqual(result.returncode, 0, result.stderr)
        report = self.read_report()
        self.assertTrue(report["hash_changed"])
        self.assertNotEqual(report["source_manifest_before"], report["source_manifest_after"])
        self.assertEqual(report["source_manifest_after"][0]["sha256"], hashlib.sha256(b"A = 2\n").hexdigest())

    def test_arguments_with_spaces_and_shell_syntax_are_passed_literally(self):
        literal = ["two words", "; touch injected", "$(echo expanded)", "$HOME", "*.py"]
        argv = [sys.executable, "-c", "import json, sys; print(json.dumps(sys.argv[1:]))", *literal]
        result = self.invoke(argv)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), literal)
        self.assertEqual(self.read_report()["argv"], argv)
        self.assertFalse((self.cwd / "injected").exists())

    def test_existing_record_is_preserved_and_command_does_not_run(self):
        self.record.parent.mkdir()
        original = b"Existing evidence must be preserved\n"
        self.record.write_bytes(original)
        result = self.invoke([sys.executable, "-c", "from pathlib import Path; Path('ran').touch()"])
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.record.read_bytes(), original)
        self.assertFalse(self.record.with_suffix(".log").exists())
        self.assertFalse((self.cwd / "ran").exists())

    def test_existing_log_is_preserved_and_no_report_is_created(self):
        self.record.parent.mkdir()
        log = self.record.with_suffix(".log")
        log.write_bytes(b"Existing log\n")
        result = self.invoke([sys.executable, "-c", "print('must not run')"])
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(log.read_bytes(), b"Existing log\n")
        self.assertFalse(self.record.exists())

    def test_spawn_oserror_is_reported_without_claiming_a_child_ran(self):
        result = self.invoke([str(self.cwd / "missing-executable")])
        self.assertNotEqual(result.returncode, 0)
        report = self.read_report()
        self.assertFalse(report["command_started"])
        self.assertIsNone(report["returncode"])
        self.assertEqual(report["runner_exit_code"], result.returncode)
        self.assertEqual(report["errors"][0]["type"], "FileNotFoundError")
        self.assertTrue(self.record.with_suffix(".log").exists())

    @unittest.skipIf(os.name == "nt", "POSIX signal exit semantics")
    def test_signal_exit_is_mapped_but_raw_returncode_is_retained(self):
        result = self.invoke([sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGTERM)"])
        self.assertEqual(result.returncode, 128 + signal.SIGTERM)
        report = self.read_report()
        self.assertEqual(report["returncode"], -signal.SIGTERM)
        self.assertEqual(report["runner_exit_code"], 128 + signal.SIGTERM)


if __name__ == "__main__":
    unittest.main()
