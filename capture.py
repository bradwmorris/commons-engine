"""Opt-in folder connector for the existing Covey session adapters."""

import argparse
import gzip
import json
import sys
import time
from pathlib import Path

from adapters import normalize
from covey import request


def scan(agent, root, send=False, seen=None):
    if seen is None:
        seen = {}
    failed = False
    for path in sorted(root.rglob("*")):
        if not path.name.endswith((".jsonl", ".jsonl.gz")) or path.is_symlink():
            continue
        try:
            if not path.resolve().is_relative_to(root) or not path.is_file():
                continue
            stat = path.stat()
            stamp = (stat.st_size, stat.st_mtime_ns)
            if seen.get(path) == stamp:
                continue
            opener = gzip.open if path.suffix == ".gz" else open
            with opener(path, "rt", encoding="utf8") as f:
                data = normalize(agent, f)
            result = request(data) if send else {"selected": len(data["spans"])}
            print(json.dumps({"file": path.name, **result}), flush=True)
            seen[path] = stamp
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            EOFError,
            AttributeError,
        ) as error:
            failed = True
            print(
                json.dumps(
                    {
                        "file": path.name,
                        "skipped": type(error).__name__,
                        "status": getattr(error, "code", None),
                    }
                ),
                file=sys.stderr,
            )
    return failed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("agent", choices=["codex", "pi", "claude"])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--send", action="store_true")
    parser.add_argument("--watch", type=int, metavar="SECONDS")
    args = parser.parse_args()
    if not args.folder.is_dir() or (args.watch is not None and args.watch < 5):
        parser.error("Select a directory and an interval of at least five seconds")
    seen = {}
    while True:
        failed = scan(args.agent, args.folder.resolve(), args.send, seen)
        if not args.watch:
            return int(failed)
        time.sleep(args.watch)


if __name__ == "__main__":
    raise SystemExit(main())
