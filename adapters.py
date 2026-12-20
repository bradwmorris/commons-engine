"""Translate one selected JSONL session in file order."""

import json
from datetime import UTC, datetime


def normalize(agent, lines):
    ids, spans, calls = set(), [], {}
    model = None
    total_tokens = None
    incomplete_usage = False
    turn_id = None

    def add(role, content, call=None, tool=None, error=None):
        if call and tool:
            calls[call] = tool
        if content is not None and not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False)
        spans.append(
            {
                "role": role,
                "content": content,
                "timestamp": when,
                "call_id": call,
                "tool": tool or calls.get(call),
                "error": error,
            }
        )

        if agent == "codex":
            if turn_id:
                spans[-1]["turn_id"] = turn_id
            if msg.get("id"):
                spans[-1]["source_item_id"] = msg["id"]
        if role != "user" and agent == "claude" and isinstance(row.get("agentId"), str):
            spans[-1]["instance"] = row["agentId"]

    for line in lines:
        if not line.strip():
            continue
        row = json.loads(line)
        kind = row.get("type")
        if agent == "codex":
            msg = row.get("payload", {})
            if kind == "session_meta":
                ids.add(msg["id"])
            # Codex repeats cumulative counters, including on rate-limit updates.
            if kind == "event_msg" and msg.get("type") == "token_count":
                info = msg.get("info") or {}
                count = (info.get("total_token_usage") or {}).get("total_tokens")
                if type(count) is int and count >= 0:
                    total_tokens = count
            if kind == "turn_context":
                model = model or msg.get("model")
                turn_id = msg.get("turn_id")
            if kind != "response_item" or msg.get("channel") == "analysis":
                continue
        else:
            if agent == "pi" and kind == "session":
                ids.add(row["id"])
            if kind not in (("message",) if agent == "pi" else ("assistant", "user")):
                continue
            if agent == "claude":
                ids.add(row["sessionId"])
                if row.get("isMeta"):
                    continue
            msg = row["message"]
        when = row.get("timestamp") or msg.get("timestamp")
        if isinstance(when, (float, int)):
            when = datetime.fromtimestamp(when / 1000, UTC).isoformat()
        role = msg.get("role")
        if role is None and msg.get("type") in ("web_search_call", "local_shell_call"):
            add("tool_call", msg.get("action"), msg.get("id"), msg["type"])
            if msg.get("status"):
                add(
                    "tool_result",
                    msg["status"],
                    msg.get("id"),
                    error=msg["status"] == "failed",
                )
            continue
        model = model or msg.get("model")
        if agent == "pi" and role == "assistant":
            # Pi's totalTokens already includes cache reads and writes.
            count = (msg.get("usage") or {}).get("totalTokens")
            if type(count) is int and count >= 0:
                total_tokens = (total_tokens or 0) + count
            else:
                incomplete_usage = True
        if role == "toolResult":
            blocks = msg.get("content", [])
            result = [b["text"] for b in blocks if b.get("type") == "text"]
            add(
                "tool_result",
                "\n".join(result) if result else None,
                msg.get("toolCallId"),
                msg.get("toolName"),
                msg.get("isError"),
            )
        elif msg.get("type") in ("function_call", "custom_tool_call"):
            add(
                "tool_call",
                msg.get("arguments", msg.get("input")),
                msg.get("call_id"),
                msg.get("name"),
            )
        elif msg.get("type") in ("function_call_output", "custom_tool_call_output"):
            add(
                "tool_result",
                msg.get("output"),
                msg.get("call_id"),
                error=msg.get("is_error"),
            )
        elif role in ("user", "assistant"):
            content = msg.get("content", [])
            if isinstance(content, str):
                content = [{"type": "text", "text": content}]
            for b in content:
                if b.get("hidden"):
                    continue
                t = b.get("type")
                if t in ("text", "input_text", "output_text"):
                    text = b.get("text", "")
                    if not text.lstrip().startswith(
                        (
                            "<environment_context>",
                            "<permissions instructions>",
                            "<system-reminder>",
                            "# AGENTS.md instructions",
                        )
                    ):
                        add(role, text)
                elif t in ("tool_use", "toolCall"):
                    add(
                        "tool_call",
                        b.get("input", b.get("arguments")),
                        b.get("id"),
                        b.get("name"),
                    )
                elif t == "tool_result":
                    result = b.get("content")
                    if isinstance(result, list):
                        result = (
                            "\n".join(
                                x["text"] for x in result if x.get("type") == "text"
                            )
                            or None
                        )
                    add(
                        "tool_result",
                        result,
                        b.get("tool_use_id"),
                        error=b.get("is_error"),
                    )
    if len(ids) != 1 or not spans:
        raise ValueError("Expected one session ID and at least one supported span")
    doc = {"agent": agent, "run_id": ids.pop(), "spans": spans, "model": model}
    if total_tokens is not None and not incomplete_usage:
        doc["total_tokens"] = total_tokens
    return doc
