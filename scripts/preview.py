"""Run one disposable Compose project per overlay. Never read installation settings."""

import argparse
import hashlib
import ipaddress
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("overlay", type=Path)
    parser.add_argument(
        "--subnet",
        type=ipaddress.IPv4Network,
        help="Unused private preview network when Docker has exhausted address pools",
    )
    parser.add_argument("--port", type=int, default=8788)
    parser.add_argument(
        "--stop",
        action="store_true",
        help="Remove this preview and its disposable data",
    )
    args = parser.parse_args()
    path = args.overlay.resolve()
    name = "commons-preview-" + hashlib.sha256(str(path).encode()).hexdigest()[:16]
    settings = ROOT / (".env." + name)
    if settings.is_symlink():
        parser.error("Preview settings must be a regular file")
    if not args.stop:
        if not 1024 <= args.port <= 65535:
            parser.error("Choose a port between 1024 and 65535")
        subprocess.run(
            [sys.executable, str(ROOT / "scripts/overlay.py"), "check", str(path)],
            check=True,
        )
        if not settings.exists():
            with open(
                settings, "x", opener=lambda p, flags: os.open(p, flags, 0o600)
            ) as f:
                f.write(
                    f"POSTGRES_PASSWORD={secrets.token_hex(32)}\nCFQ_KEYS=team:owner:write:{secrets.token_hex(32)}\n"
                )
    elif not settings.exists():
        parser.error("No preview settings for this overlay")
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("COMPOSE_", "ENGINE_", "CFQ_", "POSTGRES_", "PG"))
    }
    env.update(
        CFQ_PORT=str(args.port),
        CFQ_EXAMPLES="1",
        ENGINE_OVERLAY_DIR=str(path / "config"),
    )
    cmd = [
        "docker",
        "compose",
        "--env-file",
        str(settings),
        "-f",
        str(ROOT / "compose.yaml"),
        "-p",
        name,
    ]
    network = None
    if args.subnet:
        if not args.subnet.is_private:
            parser.error("Use a private subnet")
        cmd.extend(["-f", "-"])
        network = json.dumps(
            {
                "networks": {
                    "default": {"ipam": {"config": [{"subnet": str(args.subnet)}]}}
                }
            }
        ).encode()
    if args.stop:
        subprocess.run(
            cmd + ["down", "--volumes"], cwd=ROOT, env=env, input=network, check=True
        )
        settings.unlink()
    else:
        subprocess.run(
            cmd + ["up", "--build", "-d", "--wait"],
            cwd=ROOT,
            env=env,
            input=network,
            check=True,
        )
        print(f"Preview at http://127.0.0.1:{args.port}/")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)
