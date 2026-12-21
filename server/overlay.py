"""Overlay preflight. Keep this independent of the API and database."""

import json
import re
from pathlib import Path

ASSET = re.compile(
    r"[a-zA-Z0-9_-]+(?:[.-][a-zA-Z0-9_-]+)*\.(?:js|css|svg|png|webp|woff2)"
)
FIELD_TYPES = ("text", "number", "boolean", "user", "json")
RESERVED = {
    "background",
    "inbox",
    "links",
    "users",
    "overlay",
    "schema",
    "search",
    "constructor",
    "prototype",
    "__proto__",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def identifier(key):
    return isinstance(key, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]*", key)


def checked_rules(config, kind):
    fields = config["types"][kind]
    rules = config.get("validation", {}).get(kind, {})
    require(isinstance(rules, dict), f"Invalid rules for {kind}")
    for name, rule in rules.items():
        label = f"{kind}.{name}"
        require(
            name in fields
            and isinstance(rule, dict)
            and rule.keys() <= {"required", "choices", "min", "max"}
            and isinstance(rule.get("required", False), bool),
            f"Invalid rule for {label}",
        )
        if "choices" in rule:
            require(
                fields[name] == "text"
                and isinstance(rule["choices"], list)
                and rule["choices"]
                and all(isinstance(x, str) for x in rule["choices"]),
                f"{label} needs a list of text choices",
            )
        for key in ("min", "max"):
            if key in rule:
                require(
                    fields[name] == "number" and type(rule[key]) in (float, int),
                    f"Invalid {key} for {label}",
                )
        require(
            rule.get("min", float("-inf")) <= rule.get("max", float("inf")),
            f"Reversed limits for {label}",
        )
    return rules


def validate_overlay(path):
    path = Path(path)
    require(
        path.is_file() and not path.is_symlink(), "Expected a regular workspace.json"
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    require(
        isinstance(data, dict) and isinstance(data.get("types"), dict),
        "Expected a types object",
    )
    types = data["types"]
    require({"note", "trace"} <= types.keys(), "Keep trace and note types")
    require(
        isinstance(data.get("name"), str) and data["name"].strip(),
        "Set a workspace name",
    )
    require(
        isinstance(data.get("validation", {}), dict)
        and data.get("validation", {}).keys() <= types.keys(),
        "Unknown type in validation",
    )
    for kind, fields in types.items():
        require(
            identifier(kind) and kind not in RESERVED and isinstance(fields, dict),
            f"Invalid type {kind}",
        )
        for name, t in fields.items():
            require(
                identifier(name) and name != "legacy_trace_id" and t in FIELD_TYPES,
                f"Invalid field {kind}.{name}",
            )
        checked_rules(data, kind)
    relations = data.get("relations")
    require(
        isinstance(relations, list)
        and "derived_from" in relations
        and all(identifier(x) for x in relations),
        "Keep derived_from and use named relations",
    )
    ui = data.get("ui", {})
    require(
        isinstance(ui, dict) and ui.keys() <= {"entry", "styles", "assets"},
        "Invalid ui settings",
    )
    for key in ui:
        files = [ui[key]] if key == "entry" else ui[key]
        require(isinstance(files, list), f"Expected a list in ui.{key}")
        for name in files:
            require(
                isinstance(name, str) and ASSET.fullmatch(name),
                f"Invalid UI filename {name}",
            )
            if key != "assets":
                require(
                    name.endswith(".js" if key == "entry" else ".css"),
                    f"Wrong file type for {name}",
                )
            f = path.parent / "ui" / name
            require(
                not f.parent.is_symlink() and not f.is_symlink() and f.is_file(),
                f"Missing or unsafe UI file {name}",
            )
    return data
