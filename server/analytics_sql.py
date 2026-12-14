"""Split a single-relation AI query at the text column, then aggregate locally."""

import re

import pyarrow as pa
import sqlglot
from sqlglot import exp

from server import analytics_db as db


def parse(sql):
    stmts = sqlglot.parse(sql)
    if len(stmts) != 1 or not isinstance(stmts[0], exp.Select):
        raise ValueError("Use one read-only SELECT")
    tree = stmts[0]
    db.sources(tree)
    if any(
        isinstance(n, (exp.Into, exp.Lock, exp.Command, exp.DML, exp.DDL))
        for n in tree.walk()
    ):
        raise ValueError("Read only")
    return tree


def calls(node):
    return [d for d in node.find_all(exp.Dot) if is_ai(d)]


def string(n):
    if (
        not isinstance(n, exp.Literal)
        or not n.is_string
        or "\\" in n.this
        or any(ord(c) < 32 for c in n.this)
    ):
        raise ValueError("Expected a single-line string literal")
    return "'" + n.this.replace("'", "''") + "'"


def function(dot, alias):
    fn = dot.expression
    if not isinstance(fn, exp.Anonymous):
        raise TypeError("Invalid AI function")
    args = fn.expressions
    kind = fn.name.upper()
    if (
        kind in ("IF", "SCORE")
        and len(args) == 1
        and isinstance(args[0], exp.Anonymous)
        and args[0].name.upper() == "PROMPT"
        and len(args[0].expressions) == 2
    ):
        prompt, col = args[0].expressions
        if string(prompt).count("{0}") != 1:
            raise ValueError("Use one {0} placeholder")
        text = f"AI.{kind}(PROMPT({string(prompt)}, s.content))"
    elif (
        kind == "CLASSIFY"
        and len(args) == 2
        and isinstance(args[1], exp.Array)
        and 2 <= len(args[1].expressions) <= 32
    ):
        col = args[0]
        text = (
            "AI.CLASSIFY(s.content, ["
            + ", ".join(map(string, args[1].expressions))
            + "])"
        )
    elif (
        kind == "MAP"
        and len(args) == 3
        and isinstance(args[2], exp.Literal)
        and args[2].is_int
        and 1 <= int(args[2].this) <= 128
    ):
        col = args[0]
        text = f"AI.MAP(s.content, {string(args[1])}, {args[2].this})"
    elif (
        kind == "EXTRACT"
        and len(args) == 2
        and isinstance(args[1], exp.Struct)
        and 1 <= len(args[1].expressions) <= 8
    ):
        col = args[0]
        fields = []
        for item in args[1].expressions:
            if not isinstance(item, exp.PropertyEQ) or not re.fullmatch(
                "[a-z][a-z0-9_]*", item.this.name
            ):
                raise ValueError("Invalid question name")
            fields.append("'" + item.this.name + "': " + string(item.expression))
        text = "AI.EXTRACT(s.content, {" + ", ".join(fields) + "})"
    else:
        raise ValueError(
            "Use AI.IF, SCORE, CLASSIFY, EXTRACT or MAP with a supported signature"
        )
    if (
        not isinstance(col, exp.Column)
        or col.name not in {"turn_text", "content", "transcript", "body", "notes"}
        or col.table not in ("", alias)
        or col.db
    ):
        raise ValueError("Use one text column from the selected relation")
    return col.name, text


def is_ai(node, name=None):
    return (
        isinstance(node, exp.Dot)
        and isinstance(node.this, exp.Identifier)
        and node.this.name.upper() == "AI"
        and (
            name is None
            or (
                isinstance(node.expression, exp.Anonymous)
                and node.expression.name.upper() == name
            )
        )
    )


def guarded_map(case, alias):
    """Rebuild one searched CASE entirely from validated Quail operands."""
    branches = case.args.get("ifs", [])
    default = case.args.get("default")
    if (
        case.this is not None
        or len(branches) != 1
        or (default is not None and not isinstance(default, exp.Null))
        or not isinstance(branches[0].this, exp.EQ)
    ):
        raise ValueError(
            "Use one CASE WHEN AI.CLASSIFY(...) = 'label' THEN AI.MAP(...) END"
        )
    condition = branches[0].this
    classifier = condition.this
    mapper = branches[0].args.get("true")
    if not is_ai(classifier, "CLASSIFY") or not is_ai(mapper, "MAP"):
        raise ValueError("Only AI.CLASSIFY equality can guard AI.MAP")
    col, classification = function(classifier, alias)
    map_col, generation = function(mapper, alias)
    label = string(condition.expression)
    choices = classifier.expression.expressions[1].expressions
    if map_col != col or label not in {string(choice) for choice in choices}:
        raise ValueError("Use the same input and a label from AI.CLASSIFY")
    return col, f"CASE WHEN {classification} = {label} THEN {generation} END"


def split(tree):
    final = tree.copy()
    tables = list(final.find_all(exp.Table))
    if (
        len(tables) != 1
        or len(list(final.find_all(exp.Select))) != 1
        or final.args.get("joins")
        or final.args.get("with_")
        or final.args.get("laterals")
    ):
        raise ValueError("AI queries use one Covey view. Use local SQL for joins.")
    source = tables[0]
    alias = source.alias_or_name
    if not re.fullmatch("[a-zA-Z_]\\w*", alias) or source.args.keys() - {
        "this",
        "alias",
        "db",
        "catalog",
    }:
        raise ValueError("Use a simple table alias")
    name = source.name.lower()
    cols = db.COLUMNS[name].split()
    needed = {"trace_id", "link", "project", "agent"}
    if "turn" in cols:
        needed.add("turn")
    if any(not isinstance(s.parent, exp.Count) for s in final.find_all(exp.Star)):
        raise ValueError("List output columns for AI queries")
    needed.update(
        c.name.lower() for c in final.find_all(exp.Column) if c.name.lower() in cols
    )
    filters = []
    remote_filters = []
    remote_fields = {}
    inputs = set()
    where = final.args.get("where")
    if where:
        for cond in (
            where.this.flatten() if isinstance(where.this, exp.And) else [where.this]
        ):
            if not calls(cond):
                filters.append(cond.copy())
            elif is_ai(cond, "IF"):
                col, expr = function(cond, alias)
                inputs.add(col)
                remote_filters.append(expr)
            else:
                raise ValueError(
                    "Combine AI.IF filters with AND. Project other judgments in SELECT."
                )
        final.set("where", None)

    # Replace the entire guard before visiting its children. Hoisting MAP alone
    # would run generation on every filtered row, even for a false branch.
    def projected(node):
        item = node.parent if isinstance(node.parent, exp.Alias) else node
        return item.parent is final and item.arg_key == "expressions"

    operations = len(remote_filters)
    for node in list(final.walk(prune=lambda n: isinstance(n, exp.Case))):
        if isinstance(node, exp.Case) and calls(node):
            if not projected(node):
                raise ValueError("Project guarded AI.MAP directly in SELECT")
            col, expr = guarded_map(node, alias)
            arity = 2
        elif is_ai(node):
            if is_ai(node, "MAP") and not projected(node):
                raise ValueError(
                    "Use a direct AI.MAP projection or a supported CASE guard"
                )
            col, expr = function(node, alias)
            arity = 1
        else:
            continue
        inputs.add(col)
        if expr not in remote_fields:
            remote_fields[expr] = "judgment" + str(len(remote_fields))
            operations += arity
        node.replace(exp.column(remote_fields[expr], table=alias))
    if calls(final) or len(inputs) != 1 or operations > 8:
        raise ValueError("Use one text input and up to eight AI calls")
    col = inputs.pop()
    if col not in cols:
        raise ValueError("Text column unavailable")
    local = exp.select(
        *[exp.column(c, table=alias) for c in cols if c in needed]
    ).from_(source.copy())
    for cond in filters:
        local = local.where(cond)
    local = local.where(exp.column(col, table=alias).is_(exp.Null()).not_())
    local = local.order_by(
        *[exp.column(c, table=alias) for c in ("trace_id", "turn") if c in cols]
    )
    remote = (
        "SELECT s.id AS id"
        + "".join(", " + e + " AS " + n for e, n in remote_fields.items())
        + " FROM sample s"
    )
    if remote_filters:
        remote += " WHERE " + " AND ".join(remote_filters)
    return local, col, remote, final, list(remote_fields.values())


def finish(table, final, labels, matches):
    seen = set()
    idx = []
    normalized = []
    for record in matches:
        row = {
            k.removeprefix("s.").removeprefix("sample.").lower(): v
            for k, v in record.items()
        }
        if len(row) != len(record):
            raise ValueError("Duplicate worker fields")
        normalized.append(row)
        i = row.get("id")
        if (
            type(i) != int
            or i in seen
            or not 1 <= i <= len(table)
            or set(row) != {"id", *labels}
        ):
            raise ValueError("Invalid response from worker")
        seen.add(i)
        idx.append(i - 1)
    selected = table.take(pa.array(idx, type=pa.int64()))
    for label in labels:
        selected = selected.append_column(
            label, pa.array([r[label] for r in normalized])
        )
    ctx = db.context()
    ctx.from_arrow(selected, name=final.find(exp.Table).name.lower())
    answer = db.collect(ctx, final).to_pylist()
    evidence = (
        selected.slice(0, 20)
        .select(
            [
                k
                for k in ("trace_id", "link", "turn", "agent", *labels)
                if k in selected.column_names
            ]
        )
        .to_pylist()
    )
    return {"rows": answer, "matched_rows": len(matches), "evidence": evidence}
