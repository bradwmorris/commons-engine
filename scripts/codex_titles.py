"""Refresh names for an explicit allowlist of Codex threads on the Engine host."""

import argparse
import json
import os
import tempfile
import time
from pathlib import Path


def selected_names(index, allowlist):
    ids = set(allowlist.read_text().splitlines())
    result = {}
    with index.open(encoding="utf8") as rows:
        for line in rows:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(row, dict):
                continue
            key, name = row.get("id"), row.get("thread_name")
            if isinstance(key, str) and key in ids:
                if isinstance(name, str) and name.strip():
                    result[key] = name.strip()
                else:
                    result.pop(key, None)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "allowlist", type=Path, help="One approved Codex thread ID per line"
    )
    parser.add_argument(
        "--index",
        type=Path,
        default=Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
        / "session_index.jsonl",
    )
    parser.add_argument(
        "--overlay",
        type=Path,
        default=Path(os.environ.get("ENGINE_OVERLAY_DIR", "overlay")),
    )
    parser.add_argument("--watch", action="store_true")
    args = parser.parse_args()
    while True:
        names = selected_names(args.index, args.allowlist)
        with tempfile.NamedTemporaryFile("w", dir=args.overlay, delete=False) as output:
            json.dump(names, output)
        os.replace(output.name, args.overlay / "codex-titles.json")
        print(f"{len(names)} approved Codex titles", flush=True)
        if not args.watch:
            break
        time.sleep(60)


if __name__ == "__main__":
    main()
