"""Run with ENGINE_TEST_DATABASE set to a disposable database named engine_test*."""

import gzip
import json
import os
import secrets
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from psycopg import sql
from server import engine
from tests.demo import fixtures
from adapters import normalize
from capture import scan


class Capture(unittest.TestCase):
    def test_approved_names(self):
        from scripts.codex_titles import selected_names

        with tempfile.TemporaryDirectory() as tmp:
            index, approved = Path(tmp) / "index", Path(tmp) / "approved"
            approved.write_text("one\n")
            index.write_text(
                '{"id":"one","thread_name":"Old"}\n{"id":"two","thread_name":"Private"}\n{"id":"one","thread_name":"New"}\n{'
            )
            self.assertEqual(selected_names(index, approved), {"one": "New"})
            approved.write_text("")
            self.assertEqual(selected_names(index, approved), {})

    def test_files(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("capture.request", return_value={"added": 1}) as send,
        ):
            for agent, raw in fixtures():
                root = Path(tmp).resolve() / agent
                root.mkdir(exist_ok=True)
                with gzip.open(root / "one.jsonl.gz", "wt") as out:
                    for message in raw:
                        print(json.dumps(message), file=out)
                seen = {}
                self.assertFalse(scan(agent, root, True, seen))
                self.assertFalse(scan(agent, root, True, seen))
                self.assertEqual(
                    send.call_args.args[0], normalize(agent, map(json.dumps, raw))
                )
            self.assertEqual(send.call_count, 3)


@unittest.skipUnless(
    os.getenv("ENGINE_TEST_DATABASE", "").startswith("engine_test"),
    "Disposable test database required",
)
class EngineDatabase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.key = secrets.token_hex(32)
        self.schema = "tmp_" + secrets.token_hex(8)
        e = patch.dict(
            os.environ,
            PGDATABASE=os.environ["ENGINE_TEST_DATABASE"],
            CFQ_KEYS="team:owner:write:" + self.key,
            CFQ_EXAMPLES="0",
        )
        e.start()
        self.addCleanup(e.stop)
        engine.FILES = Path(self.temp.name)
        self.raw = engine.connect
        with self.raw() as c:
            c.execute(sql.SQL("create schema {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.drop)

        def db():
            c = self.raw()
            c.execute(
                sql.SQL("set search_path to {}").format(sql.Identifier(self.schema))
            )
            return c

        p = patch.object(engine, "connect", db)
        p.start()
        self.addCleanup(p.stop)
        with db() as c:
            engine.init(c)
        self.client = TestClient(
            engine.app, headers={"Authorization": "Bearer " + self.key}
        )

    def drop(self):
        with self.raw() as c:
            c.execute(
                sql.SQL("drop schema {} cascade").format(sql.Identifier(self.schema))
            )

    def post(self, path, doc, status=200, headers=None):
        res = self.client.post(path, json=doc, headers=headers or {})
        self.assertEqual(res.status_code, status, res.text)
        return res.json()


class Workflow(EngineDatabase):
    def test_direct_browser(self):
        with patch.dict(
            os.environ,
            ENGINE_BROWSER_PORT="8787",
            ENGINE_TAILSCALE_HOST="mini.example:9443",
            ENGINE_TAILSCALE_LOGIN="owner@example.org",
        ):
            client = TestClient(engine.app, base_url="http://localhost:8787")
            h = {"X-Engine-UI": "1", "Sec-Fetch-Site": "same-origin"}
            self.assertNotIn('type="password"', client.get("/").text)
            self.assertEqual(client.get("/me").status_code, 401)
            self.assertEqual(client.get("/me", headers=h).json()["role"], "owner")
            self.assertEqual(
                client.get(
                    "/me", headers=h | {"Authorization": "Bearer invalid"}
                ).status_code,
                401,
            )
            self.assertEqual(
                client.get(
                    "/me", headers=h | {"Origin": "https://other.example"}
                ).status_code,
                403,
            )
            self.assertEqual(
                client.get(
                    "/me", headers=h | {"X-Forwarded-For": "192.0.2.1"}
                ).status_code,
                403,
            )
            remote = "https://mini.example:9443/me"
            self.assertEqual(client.get(remote, headers=h).status_code, 403)
            self.assertEqual(
                client.get(
                    remote, headers=h | {"Tailscale-User-Login": "other@example.org"}
                ).status_code,
                403,
            )
            self.assertEqual(
                client.get(
                    remote, headers=h | {"Tailscale-User-Login": "owner@example.org"}
                ).status_code,
                200,
            )

    def test_participants(self):
        human = self.client.get("/me").json()["id"]
        agent = self.post("/users", {"name": "helper", "kind": "agent"})["id"]
        doc = dict(
            agent="helper",
            run_id="session",
            spans=[
                dict(role="user", content="Review", speaker_id=human),
                dict(role="assistant", content="Done", speaker_id=agent),
            ],
        )
        tid = self.post("/sync", doc)["trace_id"]
        note = self.post("/objects", dict(kind="note", title="Decision"))["id"]
        self.post(
            "/links",
            dict(
                from_ref=dict(kind="span", id=tid, event_id="event-2"),
                relation="created",
                to_ref=engine.ref("object", note),
            ),
        )

        def refs(row):
            return {p["ref"] for p in row["participants"]}

        def get(path):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()

        self.assertNotIn("participants", get("/objects/" + note))
        expected = {human, agent, "helper", "owner"}
        for obj in get("/objects?participants=1"):
            self.assertEqual(refs(obj), expected)
        self.assertEqual(refs(get("/search?q=Decision&participants=1")[0]), expected)
        detail = get("/objects/" + note + "?labels=1&participants=1")
        self.assertEqual(refs(detail), expected)
        self.assertEqual(refs(detail["links"][0]["from_label"]), expected)
        extra = self.post("/users", {"name": "guest", "kind": "human"})["id"]
        doc["spans"].append(dict(role="user", speaker_id=extra, content="Thanks"))
        self.post("/sync", doc)
        self.assertIn(extra, refs(get("/objects/" + note + "?participants=1")))
        other = self.post("/objects", dict(kind="note", title="Unrelated"))["id"]
        self.assertNotIn(agent, refs(get("/objects/" + other + "?participants=1")))
        self.post(
            "/links",
            dict(
                from_ref=engine.ref("object", other),
                relation="involves",
                to_ref=engine.ref("user", extra),
            ),
        )
        self.assertIn(extra, refs(get("/objects/" + other + "?participants=1")))

    def test_thread_names(self):
        doc = dict(
            agent="codex", run_id="one", spans=[dict(role="user", content="Hello")]
        )
        tid = self.post("/sync", doc)["trace_id"]
        self.post("/sync", doc | dict(agent="pi"))
        path = Path(self.temp.name) / "names.json"
        with patch.dict(os.environ, ENGINE_CODEX_TITLES=str(path)):

            def get(route):
                response = self.client.get("/" + route)
                self.assertEqual(response.status_code, 200)
                return response.json()

            self.assertNotIn("source_title", get("objects/" + tid))
            for name in ["Payment review", "Payment retry"]:
                path.write_text(json.dumps({"one": name}))
                matches = get("search?q=payment")
                self.assertEqual([r["id"] for r in matches], [tid])
                for r in [matches[0], get("objects/" + tid), get("runs/" + tid)]:
                    self.assertEqual(r["source_title"], name)
                    self.assertEqual(r["title"], "Hello")
                    self.assertNotIn("_codex_id", r)
            os.utime(path, (1, 1))
            self.assertEqual(get("search?q=payment"), [])

    def test_newest_first(self):
        def ids(path):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 200, r.text)
            return [v["id"] for v in r.json()]

        a, b, z = [
            self.post("/objects", dict(kind="note", title=name))["id"]
            for name in ("Alpha", "Beta", "Zulu")
        ]
        self.post("/objects/" + a, {"revision": 1, "body": "edited"})
        self.assertEqual(ids("/objects?kind=note"), [z, b, a])
        self.assertEqual(ids("/objects?limit=1&offset=1"), [b])
        self.assertEqual(ids("/search?q=a"), [b, a])
        doc = dict(
            agent="codex", run_id="first", spans=[dict(role="user", content="one")]
        )
        first = self.post("/sync", doc)["trace_id"]
        second = self.post("/sync", dict(doc, run_id="second"))["trace_id"]
        doc["spans"].append(dict(role="assistant", content="two"))
        self.post("/sync", doc)
        self.assertEqual(ids("/objects?kind=trace"), [first, second])
        self.assertEqual(ids("/objects?kind=trace&offset=1&limit=1"), [second])
        # Replaying the older run or enriching its tokens is not a conversation.
        replay = dict(doc, run_id="second", spans=doc["spans"][:1], total_tokens=30)
        self.assertEqual(self.post("/sync", replay)["added"], 0)
        self.assertEqual(ids("/objects?kind=trace"), [first, second])
        links = [
            self.post(
                "/links",
                dict(
                    from_ref=engine.ref("object", a),
                    relation="derived_from",
                    to_ref=engine.ref("object", target),
                ),
            )["id"]
            for target in (b, z)
        ]
        self.assertEqual(ids("/links"), links[::-1])
        self.assertEqual(
            [v["id"] for v in self.client.get("/objects/" + a).json()["links"]],
            links[::-1],
        )
        people = [
            self.post("/users", dict(kind="human", name=name))["id"]
            for name in ("Amy", "Zoe")
        ]
        self.assertEqual(ids("/users")[:2], people[::-1])

    def test_inbox_activity(self):
        def inbox(query=""):
            result = self.client.get("/objects?inbox=1" + query)
            self.assertEqual(result.status_code, 200)
            return [o["id"] for o in result.json()]

        doc = dict(
            agent="codex", run_id="chat", spans=[dict(role="user", content="one")]
        )
        trace = self.post("/sync", doc)["trace_id"]
        notes = [
            self.post(
                "/objects",
                dict(kind="note", title=state, fields={"review_state": state}),
            )["id"]
            for state in ("inbox", "processed")
        ]
        self.assertEqual(inbox(), [notes[1], notes[0], trace])
        doc["spans"].append(dict(role="assistant", content="two"))
        self.assertEqual(self.post("/sync", doc)["trace_id"], trace)
        self.assertEqual(inbox(), [trace, notes[1], notes[0]])
        self.assertEqual(inbox("&limit=1&offset=1"), [notes[1]])
        self.post("/objects/" + notes[0], dict(revision=1, body="updated"))
        self.assertEqual(inbox(), [notes[0], trace, notes[1]])

    def test_history(self):
        doc = {
            "agent": "codex",
            "run_id": "one",
            "spans": [{"role": "tool_call", "call_id": "a"}]
            + [{"role": "assistant", "content": "output"}] * 50
            + [{"role": "tool_result", "call_id": "a"}],
        }
        tid = self.post("/sync", doc)["trace_id"]
        self.assertEqual(self.post("/sync", doc)["added"], 0)
        doc["total_tokens"] = 123
        self.post("/sync", doc)
        r = self.client.get("/runs/" + tid).json()
        self.assertEqual(r["total_tokens"], 123)
        self.assertEqual(r["events"][0]["pair_event_id"], "event-52")
        self.assertEqual(
            self.client.get("/runs/" + tid + "?event_id=event-52").json()["offset"], 50
        )
        tail = self.client.get("/runs/" + tid + "?tail=1").json()
        self.assertEqual(tail["offset"], 2)
        self.assertEqual(tail["events"][-1]["event_id"], "event-52")
        self.assertEqual(
            self.client.get("/runs/" + tid + "?tail=1&event_id=event-1").json()[
                "offset"
            ],
            0,
        )
        poll = f"/runs/{tid}?offset=52&if_revision={tail['revision']}"
        self.assertTrue(self.client.get(poll).json()["unchanged"])
        doc["spans"].append(dict(role="assistant", content="Just arrived"))
        self.assertEqual(self.post("/sync", doc)["trace_id"], tid)
        update = self.client.get(poll).json()
        self.assertEqual([x["content"] for x in update["events"]], ["Just arrived"])
        doc["spans"][0]["call_id"] = "b"
        self.post("/sync", doc, 409)
        key = {"Idempotency-Key": "note-1"}
        create = {"kind": "note", "title": "Alpha"}

        def send(_):
            return self.post("/objects", create, headers=key)["id"]

        with ThreadPoolExecutor(2) as pool:
            first, second = pool.map(send, range(2))
        self.assertEqual(first, second)
        self.post("/objects", dict(create, title="Other"), 409, key)
        self.post("/objects/" + first, {"revision": 1, "body": "beta"})
        self.post("/objects/" + first, {"revision": 1, "body": "gamma"}, 409)
        self.assertEqual(len(self.client.get("/history/" + first).json()), 2)
        self.assertEqual(self.client.get("/search?q=beta").json()[0]["id"], first)
        link = dict(
            from_ref=engine.ref("object", first),
            relation="derived_from",
            to_ref=dict(kind="span", id=tid, event_id="event-1"),
        )
        self.post("/links", link)
        edge = self.client.get("/objects/" + tid + "?labels=1").json()["links"][0]
        self.assertEqual(edge["from_label"], {"kind": "note", "title": "Alpha"})
        self.assertEqual(edge["to_label"]["kind"], "trace")
        self.assertEqual(
            self.client.get("/search?q=" + first[:8]).json()[0]["id"], first
        )
        link["to_ref"]["event_id"] = "unknown"
        self.post("/links", link, 422)
        artifact = self.post(
            "/artifacts", dict(object_id=first, kind="text", content_base64="aGk=")
        )
        self.assertEqual(
            self.client.get("/artifacts/" + artifact["id"]).json()["content_base64"],
            "aGk=",
        )
        self.assertEqual(len(self.client.get("/objects/" + tid).json()["links"]), 1)

    def test_migration_read_only(self):
        with patch.dict(os.environ, ENGINE_READ_ONLY="1"):
            self.assertEqual(self.client.get("/me").json()["scope"], "read")
            self.post("/objects", dict(kind="note", title="held"), 403)

    def test_scopes(self):
        u = self.post("/users", dict(kind="agent", name="agent"))
        for scope in ("capture", "read", "write"):
            k = self.post("/credentials", dict(user_id=u["id"], scope=scope))
            auth = {"Authorization": "Bearer " + k["token"]}
            self.post("/users", dict(kind="human", name="x"), 403, auth)
            self.post(
                "/objects",
                dict(kind="note", title="example"),
                200 if scope == "write" else 403,
                auth,
            )
            self.assertEqual(
                self.client.get("/objects", headers=auth).status_code,
                403 if scope == "capture" else 200,
            )
            self.post("/revoke", dict(id=k["id"]))
            self.assertEqual(self.client.get("/objects", headers=auth).status_code, 401)

    def test_profile_import(self):
        self.post(
            "/users",
            {"name": "test", "kind": "agent", "profile": {"imported_files": []}},
            422,
        )
        fid = engine.uid()
        with engine.connect() as c:
            key = engine.blob({"content_base64": "aGk="})
            file = dict(id=fid, digest=key, content_ref=key, metadata={})
            user = engine.add(
                c,
                "users",
                dict(
                    name="reader",
                    kind="human",
                    profile={"read_only": True, "imported_files": [file]},
                ),
            )
        path = "/artifacts/" + fid
        self.assertEqual(self.client.get(path).json()["content_base64"], "aGk=")
        self.post("/credentials", dict(user_id=str(user["id"]), scope="write"), 403)
        cred = self.post("/credentials", dict(user_id=str(user["id"]), scope="read"))
        self.assertEqual(
            self.client.get(
                path, headers={"Authorization": "Bearer " + cred["token"]}
            ).status_code,
            404,
        )
        with patch.object(
            engine,
            "overlay",
            return_value={"types": {"note": {"source_locator": "json"}}},
        ):
            self.post(
                "/objects",
                dict(kind="note", title="test", fields={"source_locator": {"line": 3}}),
            )
            self.post(
                "/objects",
                dict(kind="note", title="test", fields={"source_locator": "invalid"}),
                422,
            )

    def test_legacy_replay(self):
        span = {"role": "user", "content": "first"}
        doc = {"agent": "codex", "run_id": "old", "spans": [span]}
        tid = self.post("/sync", doc)["trace_id"]
        span.update(source_item_id="msg_123", turn_id="source-turn")
        self.post("/sync", doc)
        path = "/runs/" + tid
        event = self.client.get(path).json()["events"][0]
        self.assertEqual(event["event_id"], "event-1")
        self.assertEqual(event["source_item_id"], "msg_123")
        doc["total_tokens"] = 0
        self.post("/sync", doc)
        self.assertEqual(self.client.get(path).json()["total_tokens"], 0)
        doc["spans"].append(
            {"role": "assistant", "source_item_id": "msg_456", "content": "ok"}
        )
        for added in [1, 0, 0]:
            self.assertEqual(self.post("/sync", doc)["added"], added)
        self.assertEqual(len(self.client.get("/history/" + tid).json()), 4)
        note = self.post(
            "/objects",
            dict(
                kind="note",
                title="test",
                evidence=dict(kind="span", id=tid, event_id="event-1"),
            ),
        )
        self.assertEqual(
            self.client.get("/objects/" + note["id"]).json()["links"][0]["to_ref"][
                "event_id"
            ],
            "event-1",
        )
