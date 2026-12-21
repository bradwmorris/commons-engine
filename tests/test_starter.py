"""Offline contract for the overlay starter. No live connection required."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

CLI = Path(__file__).resolve().parents[1] / "scripts" / "overlay.py"


class OverlayStarter(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "my overlay"
        self.config = self.root / "config" / "workspace.json"
        self.entry = self.config.parent / "ui" / "index.js"

    def cli(self, command, root=None, *, valid=True, path=None):
        result = subprocess.run(
            [sys.executable, "-IB", str(CLI), command, root or self.root],
            check=False,
            cwd=self.base,
            env=os.environ if path is None else {"PATH": path},
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0 if valid else 1, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result.stderr

    def update(self, **changes):
        data = json.loads(self.config.read_text())
        data.update(changes)
        self.config.write_text(json.dumps(data))

    def test_independent_starters_and_no_installation_edits(self):
        self.cli("init")
        self.assertFalse((self.base / ".env").exists())
        self.assertFalse((self.root / ".env").exists())
        data = json.loads(self.config.read_text())
        self.assertTrue(data["workspace_id"])
        self.assertNotIn("ui", data)
        self.assertFalse(self.entry.exists())
        for name in (
            "AGENTS.md",
            "skills/trace-review/SKILL.md",
            "workflows/evidence.md",
            "examples/task-page/index.js",
        ):
            path = self.root / name
            self.assertTrue(path.read_text().strip())
            self.assertFalse(path.is_symlink())
        other = self.base / "second"
        other.mkdir()
        self.cli("init", other)
        fresh = json.loads((other / "config/workspace.json").read_text())
        self.assertNotEqual(data["workspace_id"], fresh["workspace_id"])
        self.update(name="Test")
        self.cli("init", valid=False)
        self.cli("check")
        self.assertEqual(json.loads(self.config.read_text())["name"], "Test")

    def test_reject_symlinks_and_existing_content(self):
        self.root.mkdir()
        link = self.base / "link"
        link.symlink_to(self.root)
        self.cli("init", link, valid=False)
        self.assertFalse(list(self.root.iterdir()))
        (self.root / "note.md").touch()
        self.cli("init", valid=False)
        self.assertFalse(self.config.exists())

    def test_check_rejects_missing_or_invalid_workspace(self):
        self.cli("check", valid=False)
        self.cli("init")
        self.update(validation={"task": {"missing": {"required": True}}})
        self.cli("check", valid=False)
        self.config.write_text("{")
        self.cli("check", valid=False)

    def test_enable_optional_ui_without_requiring_node(self):
        self.cli("init")
        self.update(ui={"entry": "index.js"})
        self.cli("check", valid=False)
        self.entry.parent.mkdir()
        shutil.copyfile(self.root / "examples/task-page/index.js", self.entry)
        self.cli("check")
        self.assertIn("Skipped", self.cli("check", path=""))
        self.update(ui={"entry": "../index.js"})
        self.cli("check", valid=False)

    @skipUnless(shutil.which("node"), "Node not installed")
    def test_syntax_check_does_not_execute_scripts(self):
        self.cli("init")
        self.update(ui={"entry": "index.js"})
        self.entry.parent.mkdir()
        self.entry.write_text('throw new Error("Do not execute"); export default {};')
        self.cli("check")
        self.entry.write_text("export default {")
        self.cli("check", valid=False)
