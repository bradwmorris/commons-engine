"""Create or validate a standalone Commons Engine overlay. No installation writes."""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
from server.overlay import validate_overlay  # noqa: E402

STARTER = ENGINE / "overlay"
# Only distribute these guides, even when the checkout contains local additions.
TEMPLATES = (
    "AGENTS.md",
    "skills/trace-review/SKILL.md",
    "workflows/evidence.md",
    "examples/task-page/index.js",
)


def initialize(root):
    if root.is_symlink() or ENGINE in root.resolve().parents:
        raise ValueError("Choose a separate overlay directory outside Engine")
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise ValueError("Choose a new or empty directory")
    starter = json.loads((STARTER / "workspace.json").read_text(encoding="utf-8"))
    starter["workspace_id"] = str(uuid4())
    starter["workspace"] = starter["name"]
    files = {name: (STARTER / name).read_text(encoding="utf-8") for name in TEMPLATES}
    files["config/workspace.json"] = json.dumps(starter, indent=2) + "\n"
    files[".gitignore"] = (
        ".env*\ncodex-titles.json\n*.dump\n*.sqlite*\n.DS_Store\n__pycache__/\n"
    )
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, content in files.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("x", encoding="utf-8") as out:
            out.write(content)


def check(root):
    config = root / "config" / "workspace.json"
    if config.parent.is_symlink() or config.is_symlink() or not config.is_file():
        raise ValueError("Expected config/workspace.json inside the overlay directory")
    data = validate_overlay(config)
    # Check syntax as an ES module regardless of package.json, without running it.
    ui = data.get("ui", {})
    modules = [
        name
        for name in [ui.get("entry"), *ui.get("assets", [])]
        if name and name.endswith(".js")
    ]
    if modules:
        node = shutil.which("node")
        if not node:
            print("Node unavailable. Skipped JavaScript syntax check.", file=sys.stderr)
            return
        for module in modules:
            result = subprocess.run(
                [node, "--input-type=module", "--check"],
                check=False,
                input=(config.parent / "ui" / module).read_bytes(),
                env={},
            )
            if result.returncode:
                raise ValueError(f"{module} failed JavaScript syntax check")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("init", "check"))
    parser.add_argument("path", type=Path, help="overlay root containing config/")
    args = parser.parse_args()
    root = args.path.expanduser()
    try:
        if args.command == "init":
            initialize(root)
        check(root)
    except (ValueError, OSError) as error:
        parser.exit(1, f"Overlay error: {error}\n")
    print(f"Valid overlay at {root.resolve()}")
    if args.command == "init":
        print(
            "Read AGENTS.md to customize and preview. Your installation is unchanged."
        )


if __name__ == "__main__":
    main()
