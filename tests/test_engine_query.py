"""Check query projection and the stable links returned to an agent."""

import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import covey


class WorkspaceQueries(unittest.TestCase):
    def setUp(self):
        self.pages = []

    def page(self, *, path):
        params = parse_qs(urlsplit(path).query)
        self.pages.append(params)
        number = int(params["offset"][0])
        key = f"sample-{number}"
        trace = {
            "trace_id": key,
            "contributor": "demo",
            "agent": "codex",
            "run_id": key,
            "model": None,
            "synced_at": None,
            "n_turns": 1,
            "transcript": None,
            "project": None,
            "stage": None,
            "total_tokens": 4,
            "notes": "Research" if params["notes"] == ["1"] else None,
        }
        event = {
            "trace_id": key,
            "turn": 1,
            "event_id": "event/1",
            "role": "user",
            "timestamp": None,
            "tool": None,
            "call_id": None,
            "error": None,
            "content": "read me" if params["content"] == ["1"] else None,
        }
        return {
            "traces": [trace],
            "spans": [event] if params["spans"] == ["1"] else [],
            "next_offset": 1 if not number else None,
            "version": "v1",
        }

    def test_projection(self):
        with patch.object(covey, "request", self.page):
            self.assertEqual(
                covey.query("SELECT sum(total_tokens) AS n FROM traces"), [{"n": 8}]
            )
            self.assertEqual(self.pages[1]["version"], ["v1"])
            for key in ("transcript", "spans", "notes", "content"):
                self.assertEqual(self.pages[0][key], ["0"])
            self.assertEqual(covey.query("SELECT count(*) AS n FROM spans"), [{"n": 2}])
            self.assertEqual(self.pages[-1]["content"], ["0"])
            self.assertEqual(
                covey.query("SELECT body FROM notes LIMIT 1"), [{"body": "Research"}]
            )
            result = covey.query(
                "SELECT span_link FROM spans WHERE content='read me' ORDER BY trace_id"
            )
            self.assertEqual(len(result), 2)
            self.assertTrue(result[0]["span_link"].endswith("/#sample-0/event%2F1"))
