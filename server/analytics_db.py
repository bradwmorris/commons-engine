"""Read scoped relations from Postgres. User SQL only runs in local DataFusion."""

import os
import re
from contextlib import contextmanager
from pathlib import Path

import psycopg
import pyarrow as pa
from datafusion import RuntimeEnvBuilder, SessionConfig, SessionContext, SQLOptions
from dotenv import dotenv_values
from sqlglot import exp

BASE = "trace_id contributor agent project model stage synced_at link"
SPAN = BASE + " turn role content timestamp tool call_id error event_id"
COLUMNS = {
    "traces": BASE + " run_id n_turns transcript notes total_tokens",
    "notes": BASE + " body",
    "spans": SPAN,
    "messages": SPAN,
    "tool_calls": SPAN,
    "tool_results": SPAN,
    "agent_replies": SPAN + " turn_text",
    "user_turns": SPAN + " turn_text",
    "user_replies": SPAN + " turn_text",
    "last_replies": SPAN + " turn_text",
}
TYPES = {"total_tokens": pa.int64(), "turn": pa.int64(), "n_turns": pa.int64(), "error": pa.int64()}
SCHEMA = "\n".join(
    "CREATE TABLE "
    + t
    + "("
    + ", ".join(c + (" BIGINT" if c in TYPES else " TEXT") for c in cols.split())
    + ");"
    for t, cols in COLUMNS.items()
)
OPTIONS = (
    SQLOptions()
    .with_allow_ddl(False)
    .with_allow_dml(False)
    .with_allow_statements(False)
)
FILTER = {
    "messages": "role IN ('user','assistant')",
    "tool_calls": "role='tool_call'",
    "tool_results": "role='tool_result'",
    "user_turns": "role='user'",
    "user_replies": "role='user' AND prev_role='assistant'",
    "agent_replies": "role='assistant' AND prev_role='user'",
    "last_replies": "role='assistant' AND turn=last_assistant",
    "notes": "body IS NOT NULL",
}


def relation(name, cols):
    # No user expressions enter this statement. Names come from the fixed schema.
    if name not in COLUMNS or not set(cols) <= set(COLUMNS[name].split()):
        raise ValueError("Unknown columns")
    source = "traces" if "transcript" in cols else "conversation_runs"
    extra = (
        ",r.transcript,r.n_turns"
        if source == "traces"
        else ",(SELECT count(*) FROM jsonb_array_elements(r.events) e WHERE e->>'role'<>'execution') n_turns"
    )
    sql = f"""WITH chosen AS (
    SELECT r.trace_id::text trace_id,r.contributor,r.agent,r.project,r.model,r.stage,
      r.synced_at::text synced_at, %s || r.trace_id::text link, r.run_id, r.total_tokens, n.body, n.body notes
      {extra} FROM {source} r LEFT JOIN notes n ON r.trace_id=n.trace_id
      WHERE r.workspace=%s AND (%s::text IS NULL OR r.project=%s))"""
    table = "chosen"
    if name not in ("traces", "notes"):
        msg = (
            "WHERE e->>'role' IN ('user','assistant')"
            if name
            in (
                "messages",
                "user_turns",
                "user_replies",
                "agent_replies",
                "last_replies",
            )
            else "WHERE e->>'role'<>'execution'"
        )
        sql += f""", events AS (
        SELECT c.*, i turn,e->>'event_id' event_id,e->>'role' role,e->>'content' content,e->>'timestamp' AS "timestamp",
        e->>'tool' tool,e->>'call_id' call_id,(e->>'error')::boolean::int error
        FROM chosen c JOIN runs r ON r.trace_id=c.trace_id::uuid
        CROSS JOIN LATERAL jsonb_array_elements(r.events) WITH ORDINALITY AS x(e,i) {msg})"""
        table = "events"
        if name == "user_turns" and "turn_text" in cols:
            # Each assistant starts a group that includes all following users
            # until the next assistant. Group zero has no previous assistant.
            sql += """, groups_by_reply AS (
            SELECT *,count(*) FILTER (WHERE role='assistant')
                OVER (PARTITION BY trace_id ORDER BY turn) AS reply_no FROM events),
            contexts AS (SELECT *,CASE WHEN reply_no>0 THEN first_value(content)
                OVER (PARTITION BY trace_id,reply_no ORDER BY turn) END AS turn_text
                FROM groups_by_reply)"""
            table = "contexts"
        if name.endswith("_replies"):
            sql += """, pairs AS (
            SELECT *,lag(role) OVER w prev_role,lag(content) OVER w prev_content,
            max(turn) FILTER (WHERE role='assistant') OVER (PARTITION BY trace_id) last_assistant
            FROM events WINDOW w AS (PARTITION BY trace_id ORDER BY turn)),
            contexts AS (SELECT *,concat(prev_role,': ',prev_content,chr(10),role,': ',content) turn_text FROM pairs)"""
            table = "contexts"
    return (
        sql
        + " SELECT "
        + ",".join('"' + c + '"' for c in cols)
        + (', "content"' if name == "user_turns" and "turn_text" in cols else "")
        + " FROM "
        + table
        + " WHERE "
        + FILTER.get(name, "true")
    )


@contextmanager
def database():
    env = (
        os.environ
        if os.getenv("COVEY_DB_HOST")
        else dotenv_values(
            Path(os.environ.get("COVEY_DB_ENV", ".env")), interpolate=False
        )
    )
    password_file = os.environ.get("COVEY_DB_PASSWORD_FILE")
    password = (
        Path(password_file).read_text().strip()
        if password_file
        else env.get("POSTGRES_PASSWORD")
    )
    if not password:
        raise ValueError("Set COVEY_DB_ENV to the private Covey env file")
    with psycopg.connect(
        host=os.getenv("COVEY_DB_HOST", "127.0.0.1"),
        dbname=os.getenv("COVEY_DB_NAME","covey"),
        user=os.getenv("COVEY_DB_USER", "postgres"),
        port=int(os.getenv("COVEY_DB_PORT", env.get("CFQ_DB_PORT", "15432"))),
        password=password,
        connect_timeout=5,
        options="-c default_transaction_read_only=on -c statement_timeout=20000",
    ) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        yield db, "team"


def current_input(text):
    """Unwrap only an unambiguous voice envelope, preserving the input verbatim."""
    if not text or not text.lstrip().startswith("<realtime_delegation>"):
        return text or ""
    for tag in ("realtime_delegation", "input", "transcript_delta"):
        if text.count(f"<{tag}>") != 1 or text.count(f"</{tag}>") != 1:
            return text
    delta = r"<transcript_delta>.*?</transcript_delta>"
    prompt = r"<input>(.*?)</input>"
    for body in (prompt + r"\s*" + delta, delta + r"\s*" + prompt):
        match = re.fullmatch(
            r"\s*<realtime_delegation>\s*" + body + r"\s*</realtime_delegation>\s*",
            text,
            re.DOTALL,
        )
        if match and match[1].strip():
            return match[1]
    return text


def user_context(row, index):
    # The final helper column is raw content, even when SQL only asks for turn_text.
    previous = row[index]
    prefix = f"assistant: {previous}\n" if previous else ""
    value = prefix + "user: " + current_input(row[-1])
    return (*row[:index], value, *row[index + 1 : -1])


def fetch(connection, name, cols, project):
    db, workspace = connection
    url = os.getenv("COVEY_URL", "http://127.0.0.1:8787").rstrip("/") + "/#"
    schema = pa.schema([(c, TYPES.get(c, pa.string())) for c in cols])
    batches = []
    contextual = name == "user_turns" and "turn_text" in cols
    with db.cursor(name="covey_rows") as cur:
        cur.execute(relation(name, cols), (url, workspace, project, project))
        while rows := cur.fetchmany(1024):
            if contextual:
                index = cols.index("turn_text")
                rows = [user_context(row, index) for row in rows]
            batch = pa.RecordBatch.from_arrays(
                [pa.array(v, type=f.type) for v, f in zip(zip(*rows), schema)],
                schema=schema,
            )
            batches.append(batch)
    return pa.Table.from_batches(batches, schema=schema)


def context():
    return SessionContext(
        SessionConfig().with_target_partitions(2),
        RuntimeEnvBuilder().with_disk_manager_disabled(),
    )


def sources(tree):
    aliases = {a.alias.lower() for a in tree.find_all(exp.CTE)}
    names = set()
    for t in tree.find_all(exp.Table):
        if not isinstance(t.this, exp.Identifier) or t.db or t.catalog:
            raise ValueError("Use only Covey tables")
        name = t.name.lower()
        if name in COLUMNS:
            names.add(name)
        elif name not in aliases:
            raise ValueError("Unknown relation " + name)
    if not names:
        raise ValueError("Select from a Covey table")
    return names


def local(tree, project, load=fetch):
    ctx = context()
    used = {c.name.lower() for c in tree.find_all(exp.Column)}
    all_cols = any(not isinstance(s.parent, exp.Count) for s in tree.find_all(exp.Star))
    with database() as conn:
        for name in sources(tree):
            cols = [
                c
                for c in COLUMNS[name].split()
                if all_cols or c in used or c == "trace_id"
            ]
            ctx.from_arrow(load(conn, name, cols, project), name=name)
    return collect(ctx, tree)


def collect(ctx, tree):
    df = ctx.sql(tree.sql(dialect="postgres", comments=False), options=OPTIONS)
    return df.to_arrow_table()
