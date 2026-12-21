"""Synthetic fixtures only. No test may contact Modal."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from unittest import TestCase
from fastapi import HTTPException

import covey
from server import analyse, engine
from tests.test_engine import EngineDatabase

PREVIEW = dict(
    action="preview",
    key="topic-1",
    question="Did checkout fail?",
    project="Demo",
    role="user",
)
TEXT = [
    "Payment keeps spinning after I click Buy",
    "The checkout failed",
    "Checkout works again",
    "The transfer never finished",
]


class Native(TestCase):
    def test_workspace_rename(self):
        with patch.object(analyse, "one", return_value={"id": "owner"}), patch.object(
            analyse, "overlay", return_value={"workspace_id": "new"}
        ), patch.dict("os.environ", ENGINE_ANALYSE_NAMESPACE="original"):
            self.assertEqual(analyse.workspace(None), "owner:original")
            with patch.dict("os.environ", ENGINE_ANALYSE_NAMESPACE=""):
                self.assertEqual(analyse.workspace(None), "owner:new")

    def test_wire(self):
        def rpc(method, **params):
            return covey.rpc(json.dumps(dict(id=1, method=method, params=params)))[
                "result"
            ]

        names = [t["name"] for t in rpc("tools/list")["tools"]]
        self.assertEqual(names.count("analyse"), 1)
        with patch.object(covey, "request", return_value={"state": "preview"}) as req:
            result = rpc("tools/call", name="analyse", arguments=PREVIEW)
            req.assert_called_once_with(PREVIEW, "/analyse")
            self.assertEqual(
                json.loads(result["content"][0]["text"])["state"], "preview"
            )
            self.assertTrue(
                rpc(
                    "tools/call",
                    name="write_workspace",
                    arguments=dict(path="/analyse", data=PREVIEW, key="a"),
                )["isError"]
            )


class Judgements(EngineDatabase):
    def setUp(self):
        super().setUp()
        env = patch.dict(
            os.environ,
            ENGINE_ANALYSE_DIR=self.temp.name,
            ENGINE_ANALYSE_POLICY="{}",
            COVEY_H100_USD_SECOND="0.001",
        )
        env.start()
        self.addCleanup(env.stop)
        for name, ret in (("submit", "fake-id"), ("poll", ("running", None))):
            p = patch.object(analyse, name, return_value=ret)
            setattr(self, name, p.start())
            self.addCleanup(p.stop)
        self.keyid = self.client.get("/me").json()["credential_id"]
        for i, text in enumerate(TEXT + ["outside project"]):
            self.post(
                "/sync",
                dict(
                    agent="codex",
                    project="Demo" if i < 4 else "Other",
                    run_id=str(i),
                    spans=[
                        dict(role="user", content=text),
                        dict(role="assistant", content="Assistant only"),
                    ],
                ),
            )
        self.grant = dict(
            credential_id=self.keyid, project="Demo", role="user", max_rows=4
        )

    def auto(self, **options):
        os.environ["ENGINE_ANALYSE_POLICY"] = json.dumps(
            dict(mode="auto", allow=[self.grant]) | options
        )

    def preview(self, **kw):
        return self.post("/analyse", PREVIEW | kw)

    def act(self, j, action="run", **kw):
        return self.post("/analyse", {"action": action, "id": j["id"]} | kw)

    def owner(self, j, action="inspect", **args):
        with engine.connect() as c:
            return analyse.handle(
                c, None, dict(id=j["id"], action=action, **args), owner=True
            )

    def test_local_vs_repeated(self):
        exact = self.client.get("/search?q=checkout&kind=trace").json()
        self.assertEqual(len(exact), 2)
        j = self.preview()
        self.assertEqual(len(j["sample"]), 4)
        self.assertEqual({x["text"] for x in j["sample"]}, set(TEXT))
        self.assertEqual(j["preview"]["estimated_gpu_usd"], 0.66)
        self.assertIn("off", self.act(j)["reason"])
        self.submit.assert_not_called()
        # Repeated interpretation is simulated via a fixed answer key.
        self.auto()
        self.assertEqual(self.act(j)["state"], "running")
        meta, records = self.submit.call_args.args
        self.assertEqual(len(records), 4)
        matches = [
            {"id": i} for i, x in enumerate(records, 1) if x["content"] in TEXT[:2]
        ]
        self.poll.return_value = (
            "complete",
            dict(matches=matches, model=meta["model"], rows=4),
        )
        result = self.act(j, "status")
        self.assertEqual(result["matched_rows"], 2)
        for item in result["results"]:
            r = self.client.get(
                "/runs/" + item["trace_id"], params={"event_id": item["event_id"]}
            ).json()
            self.assertEqual(item["match"], r["events"][0]["content"] in TEXT[:2])
            self.assertIn(item["event_id"], item["link"])
        self.assertEqual(self.act(j), result)
        self.assertEqual(self.preview()["id"], j["id"])
        self.submit.assert_called_once()

    def test_scope(self):
        self.auto()
        for i, values in enumerate([dict(project="Other"), dict(role="assistant")]):
            j = self.preview(key=str(i), **values)
            self.assertIn("approval", self.act(j)["reason"])
        j = self.preview(limit=2)
        self.assertTrue(j["preview"]["more_available"])
        self.auto(allow=[self.grant | dict(max_rows=1)])
        self.assertIn("approval", self.act(j)["reason"])
        self.assertEqual(
            self.preview(key="none", contains="missing")["state"], "complete"
        )
        for values in [
            dict(limit=0),
            dict(role="tool_result"),
            dict(sql="test"),
            dict(approved=True),
            dict(question="use {0}"),
        ]:
            self.post("/analyse", PREVIEW | values, 422)
        self.post("/analyse", dict(action="approve", id=j["id"]), 422)
        self.post("/analyse", PREVIEW | dict(limit=1), 409)
        self.submit.assert_not_called()

    def test_manual_and_isolation(self):
        os.environ["ENGINE_ANALYSE_POLICY"] = '{"mode":"manual"}'
        j = self.preview()
        review = self.owner(j)
        self.assertNotIn("digest", j)
        user = self.post("/users", dict(name="other", kind="agent"))
        for scope in ("read", "capture"):
            token = self.post("/credentials", dict(user_id=user["id"], scope=scope))[
                "token"
            ]
            headers = {"Authorization": "Bearer " + token}
            self.post(
                "/analyse",
                dict(action="status", id=j["id"]),
                404 if scope == "read" else 403,
                headers,
            )
        with patch.object(analyse, "workspace", return_value="other"):
            self.post("/analyse", dict(action="cancel", id=j["id"]), 404)
        with self.assertRaises(HTTPException):
            self.owner(j, "approve", digest="wrong")
        self.assertEqual(self.act(j)["state"], "preview")
        self.submit.assert_not_called()
        self.assertEqual(
            self.owner(j, "approve", digest=review["digest"])["state"], "running"
        )
        self.owner(j, "approve", digest=review["digest"])
        self.submit.assert_called_once()
        self.poll.return_value = ("cancelled", None)
        self.assertEqual(self.act(j, "cancel")["state"], "cancelled")
        self.assertEqual(self.act(j)["state"], "cancelled")

    def test_drift_expiry_and_cancellation(self):
        self.auto()
        j = self.preview()
        self.post(
            "/sync",
            dict(
                agent="codex",
                run_id="more",
                project="Demo",
                spans=[dict(role="user", content="new")],
            ),
        )
        self.assertEqual(self.act(j)["state"], "stale")
        j = self.preview(key="b")
        self.assertEqual(self.act(j, "cancel")["state"], "cancelled")
        j = self.preview(key="c")
        with patch.object(analyse.time, "time", return_value=j["expires"] + 2):
            self.assertEqual(self.act(j)["state"], "expired")
        self.submit.assert_not_called()

    def test_atomic_when_concurrent_and_cumulative(self):
        self.auto(max_estimated_usd=1)
        a, b = self.preview(), self.preview(key="b")
        with ThreadPoolExecutor(4) as pool:
            replies = list(pool.map(self.act, [a, a, b, b]))
        self.submit.assert_called_once()
        winner = next(x for x in replies if x["state"] == "running")
        other = b if winner["id"] == a["id"] else a
        self.poll.return_value = ("failed", None)
        self.assertEqual(self.act(winner, "status")["state"], "failed")
        self.assertIn("estimate limit", self.act(other)["reason"])
        self.auto(max_jobs=1)
        self.assertIn("job limit", self.act(other)["reason"])
        self.submit.assert_called_once()

    def test_uncertain_failure(self):
        self.auto()
        self.submit.side_effect = RuntimeError("private failure")
        j = self.preview()
        self.assertEqual(self.act(j)["state"], "uncertain")
        self.assertNotIn("private failure", str(self.act(j)))
        self.assertIn("unresolved", self.act(self.preview(key="next"))["reason"])
        self.submit.assert_called_once()

    def test_bad_reply(self):
        self.auto()
        j = self.preview()
        self.act(j)
        self.poll.return_value = (
            "complete",
            dict(rows=4, model=j["preview"]["model"], matches=[{"id": 5}]),
        )
        self.assertEqual(self.act(j, "status")["state"], "failed")

    def test_assistant_filter_page_and_scoped_no_cap(self):
        # A literal token can describe a refusal or a completed action.
        messages = [
            "I cannot refund that order.",
            "Your refund was issued.",
            "Ask the retailer to send the money back.",
        ] * 4
        trace = self.post(
            "/sync",
            dict(
                project="Demo",
                agent="codex",
                run_id="refunds",
                spans=[dict(role="assistant", content=m) for m in messages],
            ),
        )["trace_id"]
        opts = dict(
            agent="codex",
            trace_ids=[trace],
            role="assistant",
            question="Did the agent decline to issue a refund?",
        )
        literal = self.preview(key="literal", contains="refund", **opts)
        self.assertEqual(literal["preview"]["rows"], 8)
        self.auto(allow=[self.grant | dict(role="assistant", max_rows=12)])
        j = self.preview(**opts)
        self.assertEqual(j["next_offset"], 10)
        self.assertEqual(len(self.act(j, "status", offset=10)["sample"]), 2)
        self.act(j)
        meta, records = self.submit.call_args.args
        matches = [
            {"id": i} for i, r in enumerate(records, 1) if "issued" not in r["content"]
        ]
        self.poll.return_value = (
            "complete",
            dict(matches=matches, model=meta["model"], rows=12),
        )
        page = self.act(j, "status")
        self.assertEqual(page["matched_rows"], 8)
        self.assertEqual(len(self.act(j, "status", offset=10)["results"]), 2)
        self.assertEqual(self.act(literal)["state"], "running")
        self.assertEqual(self.submit.call_count, 2)

    def test_revocation_and_bad_policy(self):
        self.auto()
        u = self.post("/users", dict(name="observer", kind="agent"))
        cred = self.post("/credentials", dict(user_id=u["id"], scope="read"))
        h = {"Authorization": "Bearer " + cred["token"]}
        j = self.post("/analyse", PREVIEW, headers=h)
        self.assertIn(
            "approval",
            self.post("/analyse", dict(action="run", id=j["id"]), headers=h)["reason"],
        )
        digest = self.owner(j)["digest"]
        self.post("/revoke", dict(id=cred["id"]))
        with self.assertRaises(HTTPException):
            self.owner(j, "approve", digest=digest)
        os.environ["ENGINE_ANALYSE_POLICY"] = '{"mode":"auto","allow":[{}]}'
        self.post("/analyse", PREVIEW, 422)
        self.submit.assert_not_called()

    def test_unresolved_call_needs_operator(self):
        self.auto()
        j = self.preview()
        self.act(j)
        self.poll.side_effect = TimeoutError
        self.assertEqual(self.act(j, "cancel")["state"], "cancelling")
        self.post("/analyse", dict(action="resolve", id=j["id"]), 422)
        with self.assertRaises(HTTPException):
            self.owner(j, "resolve")
        with patch.object(analyse.time, "time", return_value=j["expires"] + 60):
            self.assertEqual(self.owner(j, "resolve")["state"], "closed")
        self.assertEqual(self.act(j)["state"], "closed")
        self.submit.assert_called_once()

    def test_context(self):
        for args in [
            dict(context_messages=1),
            dict(context_roles=["assistant"]),
            dict(context_messages=True, context_roles=["user"]),
            dict(context_messages=5, context_roles=["user"]),
            dict(context_messages=1, context_roles=["tool_call"]),
            dict(context_messages=1, context_roles=["assistant", "assistant"]),
        ]:
            self.post("/analyse", PREVIEW | args, 422)
        spans = [
            ("assistant", "Should we ship today?"),
            ("user", "Yes"),
            ("assistant", "Delay until Friday?"),
            ("user", "Yes"),
            ("assistant", "Ship today or Friday?"),
            ("user", "Yes"),
            ("user", "private"),
            ("user", "Yes"),
            ("assistant", "following"),
        ]
        trace = self.post(
            "/sync",
            dict(
                project="Demo",
                agent="codex",
                run_id="approval",
                spans=[dict(role=k, content=v) for k, v in spans],
            ),
        )["trace_id"]
        opts = dict(
            question="Does the user approve shipping today?",
            trace_ids=[trace],
            contains="Yes",
            context_messages=2,
            context_roles=["assistant"],
        )
        self.auto()
        j = self.preview(**opts)
        self.assertEqual(j["preview"]["context_count"], 3)
        subset = self.preview(
            key="subset", event_ids=[j["sample"][1]["event_id"]], **opts
        )
        self.assertEqual(subset["sample"], [j["sample"][1]])
        self.assertEqual(self.act(j)["state"], "preview")
        self.auto(
            allow=[
                self.grant | dict(max_context_messages=1, context_roles=["assistant"]),
                self.grant | dict(max_context_messages=2, context_roles=["user"]),
            ]
        )
        self.assertEqual(self.act(j)["state"], "preview")
        self.submit.assert_not_called()
        self.auto(
            allow=[
                self.grant | dict(max_context_messages=2, context_roles=["assistant"])
            ]
        )
        self.assertEqual(self.act(j)["state"], "running")
        meta, records = self.submit.call_args.args
        self.assertEqual(
            [r["content"] for r in records], [r["text"] for r in j["sample"]]
        )
        for r, txt in zip(
            records, [None, spans[4][1], spans[2][1], spans[0][1]], strict=True
        ):
            self.assertEqual(
                json.loads(r["content"].removeprefix(meta["prompt"])),
                dict(
                    context=[dict(role="assistant", text=txt)] if txt else [],
                    target=dict(role="user", text="Yes"),
                ),
            )
            for ref in r["context"]:
                self.assertEqual(ref["trace_id"], trace)
                self.assertNotEqual(ref["event_id"], r["event_id"])
        matches = [
            {"s.id": i, "verdict": v}
            for i, v in enumerate(["yes", "yes", "no", "yes"], 1)
        ]
        self.poll.return_value = (
            "complete",
            dict(matches=matches, model=meta["model"], rows=4),
        )
        out = self.act(j, "status")
        self.assertEqual(
            [x["match"] for x in out["results"]], [None, None, False, True]
        )
        self.assertEqual(out["uncertain_rows"], 2)
        for bad in [matches[:-1], matches[:-1] + [dict(id=4, verdict="maybe")]]:
            with self.assertRaises(ValueError):
                analyse.join(
                    dict(refs=records, preview=meta),
                    dict(model=meta["model"], rows=4, matches=bad),
                )

    def test_context_barrier(self):
        for role in ["tool_call", "tool_result", "execution", "user"]:
            record = dict(trace_id="local", revision=1, content="Yes")
            analyse.contextualize(
                record,
                [
                    dict(role=r, event_id="secret", content="secret")
                    for r in (role, "assistant")
                ],
                dict(
                    context_messages=2,
                    context_roles=["assistant"],
                    question="Ship?",
                    role="user",
                ),
            )
            self.assertNotIn("secret", json.dumps(record))
