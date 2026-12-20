import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import covey
from server import engine


class WorkspaceOverlay(TestCase):
    def test_guides_are_local_and_bound_to_one_workspace(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, ENGINE_GUIDE_ROOT=tmp):
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config/workspace.json").write_text('{"workspace_id":"private"}')
            (root / "AGENTS.md").write_text("Guide")
            (root / "docs").mkdir()
            (root / "docs/secret.md").symlink_to(root / "config/workspace.json")
            self.assertEqual(json.loads(covey.read_guide()), ["AGENTS.md"])
            self.assertEqual(covey.read_guide("AGENTS.md"), "Guide")
            for path in ("docs/secret.md", "../AGENTS.md", "config/workspace.json"):
                with self.assertRaises(ValueError):
                    covey.read_guide(path)
            with patch.object(
                covey, "request", return_value={"workspace_id": "elsewhere"}
            ):
                with self.assertRaises(ValueError):
                    covey.verify_guide_root()

    def test_palette_does_not_export_unrelated_settings(self):
        with patch.dict(
            os.environ, COMMONS_APPEARANCE='{"accent":"#33ff77","other":"private"}'
        ):
            self.assertEqual(engine.overlay()["appearance"], {"accent": "#33ff77"})
