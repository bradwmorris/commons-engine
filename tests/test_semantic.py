import tempfile
import unittest
from unittest.mock import patch

from server import semantic


class SemanticTests(unittest.TestCase):
    def test_disabled_or_unavailable(self):
        with patch.dict("os.environ", {"ENGINE_OLLAMA_URL": ""}):
            self.assertEqual(semantic.search(None, "x", 2), [])
        with (
            patch.dict("os.environ", {"ENGINE_OLLAMA_URL": "https://example.org"}),
            self.assertRaises(ValueError),
        ):
            list(semantic._embed(["synthetic"]))

    def test_atomic_refresh_and_stale_filter(self):
        from contextlib import nullcontext
        from unittest.mock import Mock

        c = Mock()
        c.transaction.return_value = nullcontext()
        c.execute.return_value = [
            {"id": "1", "revision": 3},
            {"id": "2", "revision": 1},
        ]
        documents = [
            ("1", 2, 0, "changed", ""),
            ("2", 1, 0, "ok", ""),
            ("3", 1, 0, "gone", ""),
        ]

        def vectors(inputs):
            return [(1.0,) + (0.0,) * 767 for _ in inputs]

        with (
            tempfile.TemporaryDirectory() as root,
            patch.dict(
                "os.environ",
                {"ENGINE_FILES": root, "ENGINE_OLLAMA_URL": "http://127.0.0.1:11434"},
            ),
            patch.object(semantic, "_documents", side_effect=lambda _: iter(documents)),
            patch.object(semantic, "_embed", side_effect=vectors),
        ):
            self.assertEqual(semantic.rebuild(c), 3)
            with (
                patch.object(semantic, "_embed", side_effect=ValueError),
                self.assertRaises(ValueError),
            ):
                semantic.rebuild(c)
            self.assertEqual([r["id"] for r in semantic.search(c, "test", 3)], ["2"])
