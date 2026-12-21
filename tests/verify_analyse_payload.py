"""Optional offline check. Use the analytics environment, never a real provider."""

from unittest.mock import patch
import modal
import pyarrow as pa
from server import analyse
from server.analytics_sql import split, parse


def main():
    question = "Did the user's request fail?"
    meta = {
        "app": "example",
        "model": "qwen3-4b-fp8",
        "selection": {"question": question},
    }
    records = [
        dict(trace_id="keep-local", event_id="private", content="The test failed.")
    ]
    with patch.object(modal.Cls, "from_name") as lookup:
        worker = lookup.return_value.return_value
        worker.run.spawn.return_value.object_id = "fictional"
        assert analyse.submit(meta, records) == "fictional"
        lookup.assert_called_once_with("example", "Engine")
        payload, sql, plan = worker.run.spawn.call_args.args
        assert not plan and b"keep-local" not in payload and b"private" not in payload
        assert pa.ipc.open_stream(payload).read_all().to_pylist() == [
            {"id": 1, "content": "The test failed."}
        ]
        prompt = analyse.prompt(question).replace("'", "''")
        assert (
            sql
            == split(
                parse(
                    f"SELECT trace_id FROM messages WHERE AI.IF(PROMPT('{prompt}', content))"
                )
            )[2]
        )
        selection = dict(
            question=question,
            role="user",
            context_messages=1,
            context_roles=["assistant"],
        )
        meta["selection"] = selection
        row = dict(
            trace_id="local-only", revision=3, event_id="target-local", content="Yes"
        )
        analyse.contextualize(
            row,
            [dict(role="assistant", event_id="prior-local", content="Did it fail?")],
            selection,
        )
        preview = analyse.public(dict(preview=dict(rows=1)), records=[row])
        assert analyse.submit(meta, [row]) == "fictional"
        payload, sql, plan = worker.run.spawn.call_args.args
        assert not plan and "AI.CLASSIFY" in sql
        assert pa.ipc.open_stream(payload).read_all().to_pylist() == [
            {"id": 1, "content": preview["sample"][0]["text"]}
        ]
        assert all(
            v not in payload for v in (b"local-only", b"target-local", b"prior-local")
        )
    with patch.object(modal.FunctionCall, "from_id") as call:
        call.return_value.get.side_effect = TimeoutError
        assert analyse.poll("fictional", False) == ("running", None)
        assert analyse.poll("fictional", True) == ("cancelled", None)
        call.return_value.cancel.assert_called_once_with()
    print(
        "Offline Arrow payload, Quail expression, spawn, poll and cancel contract passed (Modal mocked)."
    )


if __name__ == "__main__":
    main()
