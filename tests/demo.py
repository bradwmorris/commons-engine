"""Synthetic sessions only. Write demo files into an empty directory."""

import json
import pathlib
import sys

TIME = "2026-11-12T13:10:00Z"


def fixtures():
    yield (
        "codex",
        [
            {"type": "session_meta", "payload": {"id": "run-1"}},
            {"type": "turn_context", "payload": {"model": "demo-coder"}},
            {
                "type": "response_item",
                "timestamp": TIME,
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": "Check the checkout flow"}
                    ],
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "channel": "analysis",
                    "content": [{"type": "output_text", "text": "excluded"}],
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "function_call",
                    "call_id": "c1",
                    "name": "shell",
                    "arguments": "npm test",
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "function_call_output",
                    "call_id": "c1",
                    "output": "checkout suite finished",
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "content": [
                        {"type": "output_text", "text": "The checkout tests finished."}
                    ],
                },
            },
        ],
    )
    yield (
        "pi",
        [
            {"type": "session", "id": "run-1"},
            {
                "type": "message",
                "timestamp": TIME,
                "message": {"role": "user", "content": "Fix the navigation tests"},
            },
            {
                "type": "message",
                "message": {
                    "role": "assistant",
                    "model": "demo-small",
                    "content": [
                        {
                            "type": "toolCall",
                            "name": "bash",
                            "id": "p1",
                            "arguments": {"command": "make test"},
                        }
                    ],
                },
            },
            {
                "type": "message",
                "message": {
                    "role": "toolResult",
                    "toolCallId": "p1",
                    "toolName": "bash",
                    "isError": True,
                    "content": [{"type": "text", "text": "Missing route /settings"}],
                },
            },
            {
                "type": "message",
                "message": {
                    "role": "assistant",
                    "content": [
                        {"type": "text", "text": "The settings route is missing."}
                    ],
                },
            },
        ],
    )
    yield (
        "claude",
        [
            {
                "type": "user",
                "sessionId": "run-1",
                "timestamp": TIME,
                "message": {"role": "user", "content": "Review the cache migration"},
            },
            {
                "type": "assistant",
                "sessionId": "run-1",
                "message": {
                    "role": "assistant",
                    "model": "demo-large",
                    "content": [
                        {
                            "type": "tool_use",
                            "name": "Read",
                            "input": {"path": "cache.py"},
                            "id": "a1",
                        }
                    ],
                },
            },
            {
                "type": "user",
                "sessionId": "run-1",
                "message": {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": "a1",
                            "is_error": False,
                            "content": "TTL = 120",
                        }
                    ],
                },
            },
            {
                "type": "assistant",
                "sessionId": "run-1",
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "type": "text",
                            "text": "Cache entries now expire after two minutes.",
                        }
                    ],
                },
            },
        ],
    )


if __name__ == "__main__":
    root = pathlib.Path(sys.argv[1])
    root.mkdir(parents=True, exist_ok=True)
    for agent, rows in fixtures():
        with (root / (agent + ".jsonl")).open("x") as f:
            for row in rows:
                print(json.dumps(row), file=f)
