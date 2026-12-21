"""Exercise the overlay through the same authenticated routes as the UI and MCP."""

import json
import os
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from server import engine
from tests.test_engine import EngineDatabase


class OverlayRuntime(EngineDatabase):
    # Share the disposable database fixture without repeating unrelated tests.
    def setUp(self):
        super().setUp()
        self.path = Path(self.temp.name) / "workspace.json"
        self.config = engine.overlay()
        self.config["types"]["experiment"] = {
            "question": "text",
            "sample_size": "number",
            "state": "text",
        }
        self.config["validation"] = {
            "experiment": {
                "question": {"required": True},
                "sample_size": {"min": 0, "max": 50},
                "state": {"choices": ["open", "closed"]},
            }
        }
        self.config["relations"].append("tests")
        self.config["ui"] = {"entry": "index.js", "styles": ["theme.css"]}
        self.path.write_text(json.dumps(self.config))
        p = patch.object(engine, "OVERLAY", self.path)
        p.start()
        self.addCleanup(p.stop)

    def test_overlay_writes(self):
        doc = {"kind": "experiment", "title": "Test"}
        self.post("/objects", doc, 422)
        for bad in [
            {"question": "  "},
            {"state": "other"},
            {"sample_size": -1},
            {"sample_size": 51},
            {"sample_size": True},
        ]:
            self.post("/objects", doc | {"fields": {"question": "When?"} | bad}, 422)
        item = self.post(
            "/objects", doc | {"fields": {"question": "When?", "sample_size": 1}}
        )
        self.post(
            "/objects/" + item["id"], {"fields": {"question": None}, "revision": 1}, 422
        )
        self.post(
            "/objects/" + item["id"],
            {"fields": {"sample_size": True}, "revision": 1},
            422,
        )
        item = self.post(
            "/objects/" + item["id"], {"fields": {"state": "open"}, "revision": 1}
        )
        self.assertEqual(item["fields"]["sample_size"], 1)
        self.post(
            "/objects/" + item["id"],
            {"fields": {"state": "closed"}, "revision": 1},
            409,
        )
        n = self.post("/objects", {"kind": "note", "title": "Summary"})
        link = {
            "from_ref": engine.ref("object", n["id"]),
            "to_ref": engine.ref("object", item["id"]),
        }
        self.post("/links", link | {"relation": "undefined"}, 422)
        self.post("/links", link | {"relation": "tests"})

    def test_ui_files(self):
        ui = self.path.parent / "ui"
        ui.mkdir()
        (ui / "theme.css").write_text("body {}")
        (ui / "index.js").write_text("export default {}")
        (ui / "other.js").write_text("private")
        with patch.dict(os.environ, ENGINE_BROWSER_PORT="8787"):
            client = TestClient(engine.app, base_url="http://localhost:8787")
            self.assertEqual(client.get("/ui/index.js").status_code, 403)
            client.headers.update({"Sec-Fetch-Site": "same-origin"})
            for name in ["index.js", "theme.css"]:
                self.assertEqual(client.get("/ui/" + name).status_code, 200)
            for name in ["other.js", "workspace.json", "%2e%2e%2fworkspace.json"]:
                self.assertEqual(client.get("/ui/" + name).status_code, 404)
            (ui / "index.js").unlink()
            (ui / "index.js").symlink_to(self.path)
            self.assertEqual(client.get("/ui/index.js").status_code, 404)
