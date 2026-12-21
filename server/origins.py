"""Codex tool evidence. No database or installation dependencies."""

import json
from uuid import UUID


def result_pairs(events, start):
    """Only pairs touched by this append, including a previously running call."""

    def key(event):
        return event.get("turn_id"), event.get("call_id")

    pairs = {key(x): [] for x in events[start:] if x.get("call_id")}
    if not pairs:
        return
    for event in events:
        if key(event) in pairs:
            pairs[key(event)].append(event)
    for pair in pairs.values():
        if len(pair) != 2:
            continue
        call, result = sorted(pair, key=lambda event: event["role"])
        if (call["role"], result["role"]) != ("tool_call", "tool_result"):
            continue
        if result.get("error") or result.get("status") not in (None, "completed"):
            continue
        if call.get("tool") and call["tool"] == result.get("tool"):
            yield call, result


def save_results(call, result):
    """Require a structured first-save response. Never search free text for IDs."""
    raw = result.get("content")
    if not isinstance(raw, str) or "creation_receipt" not in raw:
        return
    try:
        tool = call["tool"].split("__")[-1]
        if tool in ("write_workspace", "McpToolCall"):
            payload = json.loads(raw)
            args = json.loads(call["content"])
            if tool == "McpToolCall":
                if args.get("tool") != "write_workspace":
                    return
                args = args["arguments"]
            if args.get("path") != "/objects" or not args.get("key"):
                return
            if isinstance(payload, dict) and "result" in payload:
                payload = payload["result"]
            if isinstance(payload, dict) and "content" in payload:
                if payload.get("isError"):
                    return
                payload = payload["content"]
            if isinstance(payload, list):
                payload = json.loads(payload[0]["text"])
            candidates = [payload]
        elif tool in ("CommandExecution", "exec_command", "shell", "shell_command"):
            # JSONL providers use both plain stdout and structured command output.
            output = raw
            try:
                envelope = json.loads(raw)
            except ValueError:
                envelope = None
            if isinstance(envelope, dict):
                output = envelope.get("aggregated_output", envelope.get("output", raw))
            candidates = []
            for line in output.splitlines():
                if "creation_receipt" in line:
                    try:
                        candidates.append(json.loads(line))
                    except ValueError:
                        continue
        else:
            return
        for saved in candidates:
            if (
                isinstance(saved, dict)
                and saved.get("revision") == 1
                and not saved.get("replay")
                and saved.get("creation_receipt")
                and str(UUID(saved["id"])) == saved["id"]
            ):
                yield saved
    except (
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
        IndexError,
        RecursionError,
    ):
        return
