"""Commons Engine. One private installation per database and immutable file store."""

import base64
import copy
import hashlib
import json
import os
import secrets
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

from server.overlay import ASSET, checked_rules

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.encoders import jsonable_encoder

ROOT = Path(__file__).resolve().parents[1]
FILES = Path(os.getenv("ENGINE_FILES", ".engine-files"))
OVERLAY = Path(os.getenv("ENGINE_OVERLAY", "overlay/workspace.json"))
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


def connect():
    return psycopg.connect(row_factory=dict_row, options="-c statement_timeout=30000")


def check(ok, msg="Invalid input", code=422):
    if not ok:
        raise HTTPException(code, msg)


def overlay_path():
    return OVERLAY if OVERLAY.exists() else ROOT / "overlay/workspace.json"


def overlay():
    path = overlay_path()
    data = json.loads(path.read_text())
    check("trace" in data["types"] and "note" in data["types"])
    if palette := os.environ.get("COMMONS_APPEARANCE"):
        settings = json.loads(palette)
        check(isinstance(settings, dict), "Invalid workspace palette")
        allowed = "background surface raised hover selected border foreground secondary muted accent font"
        data["appearance"] = subset(settings, allowed)
    return data


def one(c, sql, args=()):
    return c.execute(sql, args).fetchone()


def rows(c, sql, args=()):
    return c.execute(sql, args).fetchall()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def utc():
    return datetime.now(timezone.utc).isoformat()


def uid():
    return str(uuid4())


def ref(kind, id):
    return dict(kind=kind, id=str(id))


def add(c, table, record):
    # Table and column names are internal constants only.
    from psycopg import sql

    stmt = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING *").format(
        sql.Identifier(table),
        sql.SQL(",").join(map(sql.Identifier, record)),
        sql.SQL(",").join(sql.Placeholder() for _ in record),
    )
    return one(
        c,
        stmt,
        [Jsonb(v) if isinstance(v, (dict, list)) else v for v in record.values()],
    )


def change(c, actor, target, action, rev=1, **details):
    add(
        c,
        "changes",
        dict(
            target_ref=target,
            revision=rev,
            actor_id=actor.get("id"),
            action=action,
            details=jsonable_encoder(
                dict(details, credential_id=actor.get("credential_id"))
            ),
        ),
    )


def validate_ref(c, r, historical=False):
    key = str(UUID(r["id"]))
    kind = r["kind"]
    check(key == r["id"])
    if kind == "user":
        ok = one(c, "SELECT id FROM users WHERE id=%s", (key,))
    else:
        table = "objects" if historical else "visible"
        if kind == "span":
            ok = one(
                c,
                f"""SELECT 1 FROM runs JOIN {table} o ON trace_id=o.id
                WHERE trace_id=%s AND events @> %s""",
                (key, Jsonb([dict(event_id=r["event_id"])])),
            )
        elif kind == "object":
            ok = one(c, f"SELECT 1 FROM {table} WHERE id=%s", (key,))
        elif kind == "artifact":
            ok = one(
                c,
                f"SELECT 1 FROM artifacts a JOIN {table} o ON o.id=a.object_id WHERE a.id=%s",
                (key,),
            )
        else:
            ok = False
    check(ok, "Unresolved reference")


def events(seq):
    seen = set()
    source_counts = {}
    check(isinstance(seq, list))
    for n, e in enumerate(seq):
        check(
            isinstance(e, dict)
            and e["role"]
            in ("user", "assistant", "tool_call", "tool_result", "execution", "system")
        )
        source = str(e.get("source_item_id") or f"event-{n + 1}")
        source_counts[source] = source_counts.get(source, 0) + 1
        eid = e.setdefault(
            "event_id",
            source
            if source_counts[source] == 1
            else source + "-" + str(source_counts[source]),
        )
        check(
            isinstance(eid, str) and eid and eid not in seen,
            "Duplicate or invalid event ID",
        )
        seen.add(eid)
        for k in ("content", "timestamp", "tool", "call_id"):
            check(e.get(k) is None or isinstance(e[k], str))
        check(e.get("error") is None or isinstance(e["error"], bool))
    return seq


def blob(doc):
    data = doc.get("content_base64")
    if data is None:
        check(doc.get("state") in ("unavailable", "incomplete"))
        return None
    raw = base64.b64decode(data, validate=True)
    key = digest(raw)
    check(doc.get("digest", key) == key, "Digest mismatch")
    FILES.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=FILES, delete=False) as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, FILES / key)
    return key


def subset(record, names):
    return {k: record[k] for k in names.split() if k in record}


def import_bundle(c, source):
    """Replay a whole, closed bundle atomically. New IDs must not collide."""
    d = copy.deepcopy(source)
    fingerprint = digest(json.dumps(d, sort_keys=True).encode())
    marker = {"kind": "import", "id": fingerprint}
    c.execute("SELECT pg_advisory_xact_lock(948127)")
    done = one(
        c,
        "SELECT details FROM changes WHERE target_ref=%s AND action='imported'",
        (Jsonb(marker),),
    )
    if done:
        return dict(replay=True, **done["details"])
    for u in d.get("users", []):
        add(c, "users", subset(u, "id name kind active profile") | dict(role="member"))
    runs = {x["trace_id"]: x for x in d.get("runs", [])}
    check(len(runs) == len(d.get("runs", [])))
    objects = d.setdefault("objects", [])
    mapping = {}
    index = {
        k: {e["event_id"]: e for e in events(v["events"])} for k, v in runs.items()
    }
    for execution in d.get("executions", []):
        key = execution["id"]
        check(key not in mapping)
        tid = execution.get("thread_id")
        eid = execution.get("event_id")
        if tid:
            check(tid in runs)
            if eid:
                check(eid in index[tid], "Missing execution target")
                index[tid][eid].setdefault("executions", []).append(execution)
            else:
                eid = "execution-" + key
                runs[tid]["events"].append(
                    dict(role="execution", event_id=eid, execution=execution)
                )
            mapping[key] = dict(ref("span", tid), event_id=eid)
        else:
            tid = str(UUID(key))
            objects.append(
                dict(
                    id=tid,
                    kind="trace",
                    title=execution.get("kind") or "Background job",
                    fields=dict(trace_type="background"),
                )
            )
            runs[tid] = dict(
                trace_id=tid,
                contributor="background",
                agent="job",
                run_id=key,
                events=[dict(role="execution", event_id=key, execution=execution)],
            )
            mapping[key] = ref("object", tid)
    for o in objects:
        if o["kind"] == "thread":
            o["kind"] = "trace"
        add(c, "objects", subset(o, "id kind title description body fields revision"))
    for r in runs.values():
        events(r["events"])
        add(
            c,
            "runs",
            subset(
                r,
                "trace_id contributor agent run_id events model total_tokens synced_at",
            ),
        )
    for a in d.get("artifacts", []):
        key = blob(a)
        add(
            c,
            "artifacts",
            subset(a, "id object_id kind state supersedes_id metadata")
            | dict(digest=key, content_ref=key),
        )

    def mapped(r):
        if r["kind"] == "execution":
            return mapping[r["id"]]
        return r

    for link in d.get("links", []):
        for k in ("from_ref", "to_ref"):
            link[k] = mapped(link[k])
            validate_ref(c, link[k], True)
        add(
            c, "links", subset(link, "id from_ref relation to_ref explanation revision")
        )
    for x in d.get("changes", []):
        x["target_ref"] = mapped(x["target_ref"])
        add(
            c,
            "changes",
            subset(x, "id target_ref revision actor_id action occurred_at details"),
        )
    counts = dict(
        objects=len(objects),
        runs=len(runs),
        links=len(d.get("links", [])),
        executions=len(mapping),
    )
    add(
        c,
        "changes",
        dict(target_ref=marker, revision=1, action="imported", details=counts),
    )
    return counts


def legacy(c):
    """Upgrade a disposable restored copy, transactionally."""
    if not one(
        c,
        "SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='runs' AND column_name='workspace'",
    ):
        return
    check(
        not one(c, "SELECT 1 FROM runs WHERE workspace <> 'team'"),
        "Split workspaces before upgrade",
    )
    c.execute("""DROP VIEW IF EXISTS traces,spans;
        DROP FUNCTION IF EXISTS sync_run(text,text,jsonb),review_trace(text,jsonb);
        ALTER TABLE runs RENAME TO legacy_runs;
        ALTER INDEX runs_pkey RENAME TO legacy_runs_pkey;
        ALTER TABLE notes RENAME TO legacy_notes""")
    return True


def migrate(c):
    source = c.cursor(name="upgrade_sessions")
    source.itersize = 10
    source.execute(
        "SELECT r.*,n.body,n.updated_at FROM legacy_runs r LEFT JOIN legacy_notes n USING(trace_id)"
    )
    for old in source:
        tid = old["trace_id"]
        fields = jsonable_encoder(subset(old, "project stage pinned_at"))
        add(
            c,
            "objects",
            dict(
                id=tid,
                kind="trace",
                title=title(old["events"]),
                fields=fields,
                revision=old.get("revision", 0),
            ),
        )
        add(
            c,
            "runs",
            subset(
                old, "trace_id contributor agent run_id model synced_at total_tokens"
            )
            | dict(events=events(old["events"])),
        )
        change(
            c,
            {},
            ref("object", tid),
            "migrated",
            old.get("revision", 0),
            source_time=old["synced_at"],
        )
        if old["body"] is not None:
            note = add(
                c,
                "objects",
                dict(
                    kind="note",
                    title="Review",
                    body=old["body"],
                    fields=dict(
                        legacy_trace_id=str(tid),
                        updated_at=old["updated_at"].isoformat(),
                    ),
                ),
            )
            change(
                c,
                {},
                ref("object", note["id"]),
                "migrated",
                source_time=old["updated_at"],
            )
            add(
                c,
                "links",
                dict(
                    from_ref=ref("object", note["id"]),
                    to_ref=ref("object", tid),
                    relation="derived_from",
                ),
            )
    source.close()
    c.execute("DROP TABLE legacy_notes,legacy_runs")


def title(seq):
    return next(
        (e["content"][:120] for e in seq if e["role"] == "user" and e.get("content")),
        "Session",
    )


def init(c):
    c.execute("SELECT pg_advisory_xact_lock(948127)")
    upgrading = legacy(c)
    c.execute((ROOT / "server/engine.sql").read_text())
    if upgrading:
        migrate(c)
    if not one(c, "SELECT id FROM users LIMIT 1"):
        for n, row in enumerate(os.environ["CFQ_KEYS"].split(",")):
            workspace, name, scope, key = row.split(":")
            check(workspace == "team" and len(key) >= 32 and scope == "write")
            user = add(
                c,
                "users",
                dict(kind="human", name=name, role="member" if n else "owner"),
            )
            add(
                c,
                "credentials",
                dict(user_id=user["id"], secret_hash=digest(key.encode()), scope=scope),
            )
        if os.getenv("CFQ_EXAMPLES") == "1" and not upgrading:
            for line in (ROOT / "src/examples.sql").read_text().splitlines()[1:-1]:
                name, raw = line.split("','")[1:3]
                sync(c, user, json.loads(raw.split("'::jsonb")[0]), name)


def codex_identity(c, actor, *, saving):
    """Default to the same identity. Allow one explicitly paired collector."""
    cfg = json.loads(os.getenv("ENGINE_CAPTURE_BINDING") or "{}")
    owner = cfg.get("owner_id")
    writer = cfg.get("writer_id", owner)
    current = str(actor["id"])
    if not owner or current not in (owner, writer):
        return (current, actor["name"]) if actor["kind"] == "agent" else None
    if (
        not cfg.get("store")
        or cfg["store"] != overlay().get("workspace_id")
        or current != (writer if saving else owner)
    ):
        return None
    pair = one(
        c,
        """SELECT collector.name FROM users collector, users writer
                  WHERE collector.id=%s AND writer.id=%s AND collector.active
                  AND writer.active AND writer.kind='agent'""",
        (owner, writer),
    )
    return (writer, pair["name"]) if pair else None


def origin_key(writer, run_id):
    # Longer than public idempotency keys. One indexed queue per actor and run.
    return "codex:" + digest(json.dumps([writer, run_id]).encode()) * 4


def creation_link(c, actor, writer, trace_id, run_id, target, event=None, receipt=None):
    trace = str(trace_id)
    row = one(
        c,
        """SELECT details FROM changes JOIN visible ON visible.id=%s
                 WHERE target_ref->>'id'=%s AND actor_id=%s AND action='created'
                 AND visible.kind<>'trace' FOR UPDATE OF changes""",
        (target, target, writer),
    )
    if not row:
        return
    details = row["details"]
    if details.get("codex_thread") not in (None, run_id):
        return
    if event:
        if details.get("creation_digest") != receipt:
            return
    elif details.get("codex_thread") != run_id:
        return
    prior = rows(
        c,
        """SELECT * FROM links WHERE relation='created'
                  AND to_ref->>'id'=%s AND to_ref->>'kind'='object' FOR UPDATE""",
        (target,),
    )
    source = ref("object", trace)
    if event:
        source.update(kind="span", event_id=event)
    explanation = "Verified creation receipt" if event else "Originating Codex thread"
    if not prior:
        write(
            c,
            actor,
            "links",
            dict(
                from_ref=source,
                relation="created",
                to_ref=ref("object", target),
                explanation=explanation,
            ),
        )
    elif (
        event
        and len(prior) == 1
        and prior[0]["from_ref"] == ref("object", trace)
        and prior[0]["explanation"] == "Originating Codex thread"
    ):
        old = prior[0]
        c.execute(
            "UPDATE links SET from_ref=%s,explanation=%s,revision=revision+1 WHERE id=%s",
            (Jsonb(source), explanation, old["id"]),
        )
        change(
            c,
            actor,
            ref("link", old["id"]),
            "update_connection",
            old["revision"] + 1,
            previous=old,
        )


def save_origin(c, actor, headers, result):
    # The random value appears only on the first POST response, never on a
    # read or retry. A later tool result must match that entire response.
    target = str(result["id"])
    run_id = headers.get("x-commons-codex-thread")
    identity = codex_identity(c, actor, saving=True)
    if not identity:
        check(not run_id, code=403)
        return
    writer, contributor = identity
    details = {}
    if run_id:
        store = overlay().get("workspace_id")
        check(store and headers.get("x-commons-codex-store") == store, code=403)
        try:
            check(str(UUID(run_id)) == run_id)
        except ValueError:
            check(False)
        details["codex_thread"] = run_id
        lock = json.dumps((contributor, "codex", run_id))
        c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (lock,))
    result["creation_receipt"] = secrets.token_hex(24)
    details["creation_digest"] = digest(
        json.dumps(jsonable_encoder(result), sort_keys=True).encode()
    )
    c.execute(
        """UPDATE changes SET details=details||%s WHERE target_ref->>'id'=%s
                 AND action='created' AND actor_id=%s""",
        (Jsonb(details), target, actor["id"]),
    )
    if not run_id:
        return
    run = one(
        c,
        """SELECT trace_id FROM runs JOIN visible ON id=trace_id
              WHERE contributor=%s AND agent='codex' AND run_id=%s""",
        (contributor, run_id),
    )
    if run:
        creation_link(c, actor, writer, run["trace_id"], run_id, target)
    else:
        c.execute(
            """INSERT INTO request_receipts(actor_id,request_key,request_hash,result_ref)
                     VALUES (%s,%s,%s,%s) ON CONFLICT(actor_id,request_key) DO UPDATE
                     SET result_ref=request_receipts.result_ref||excluded.result_ref""",
            (writer, origin_key(writer, run_id), "pending", Jsonb([target])),
        )


def resolve_origins(c, actor, trace_id, run_id, seq, start, *, drain=True):
    from server.origins import result_pairs, save_results

    identity = codex_identity(c, actor, saving=False)
    if not identity:
        return
    writer, _ = identity
    for call, result in result_pairs(seq, start):
        for saved in save_results(call, result):
            receipt = digest(json.dumps(saved, sort_keys=True).encode())
            creation_link(
                c,
                actor,
                writer,
                trace_id,
                run_id,
                saved["id"],
                result["event_id"],
                receipt,
            )
    if drain and start == 0:
        pending = one(
            c,
            """DELETE FROM request_receipts WHERE actor_id=%s AND request_key=%s
                      AND request_hash='pending' RETURNING result_ref""",
            (writer, origin_key(writer, run_id)),
        )
        for target in pending["result_ref"] if pending else []:
            creation_link(c, actor, writer, trace_id, run_id, target)


def sync(c, actor, d, who=None):
    who = who or actor["name"]
    agent, rid = d["agent"], d["run_id"]
    check(all(isinstance(x, str) and 0 < len(x) <= 512 for x in (rid, agent)))
    seq = events(d["spans"])
    check(seq)
    tokens = d.get("total_tokens")
    check(tokens is None or type(tokens) == int and 0 <= tokens <= 9007199254740991)
    key = (who, agent, rid)
    c.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(key),)
    )
    prev = one(
        c,
        "SELECT * FROM runs WHERE contributor=%s AND agent=%s AND run_id=%s FOR UPDATE",
        key,
    )
    if not prev:
        obj = add(
            c,
            "objects",
            dict(
                kind="trace",
                title=title(seq),
                fields=dict(project=d.get("project") or "Unassigned"),
            ),
        )
        tid = obj["id"]
        add(
            c,
            "runs",
            dict(
                trace_id=tid,
                agent=agent,
                run_id=rid,
                contributor=who,
                events=seq,
                model=d.get("model"),
                total_tokens=tokens,
            ),
        )
        added = len(seq)
    else:
        tid = prev["trace_id"]
        old = prev["events"]
        for a, b in zip(old, seq):
            # Enrich prior positional events without breaking existing evidence links.
            existing = a.copy()
            for metadata in ("turn_id", "source_item_id"):
                if metadata in b:
                    existing.setdefault(metadata, b[metadata])
                elif metadata in a:
                    b[metadata] = a[metadata]
            if existing.get("source_item_id") and existing["event_id"].startswith(
                "event-"
            ):
                b["event_id"] = a["event_id"]
            if (
                existing.get("role") == "tool_call"
                and existing.get("running")
                and not b.get("running")
            ):
                existing.pop("running")
                b.pop("running", None)
            check(existing == b, "Source history changed", 409)
        events(seq)
        added = max(len(seq) - len(old), 0)
        if len(seq) < len(old) or (
            seq == old
            and (
                tokens is None
                or prev["total_tokens"] is not None
                and tokens <= prev["total_tokens"]
            )
            and (prev["model"] or not d.get("model"))
        ):
            # Another collector may have persisted this exact prefix first.
            # Resolve receipts from the stored events without changing the run.
            if (
                agent == "codex"
                and who == actor["name"]
                and "created" in overlay()["relations"]
                and any(
                    x["role"] == "tool_result"
                    and "creation_receipt" in (x.get("content") or "")
                    for x in old[: len(seq)]
                )
            ):
                resolve_origins(c, actor, tid, rid, old[: len(seq)], 0, drain=False)
            return dict(trace_id=tid, added=0)
        c.execute(
            """UPDATE runs SET events=%s,total_tokens=greatest(total_tokens,%s),
          model=coalesce(model,%s),synced_at=CASE WHEN %s THEN now() ELSE synced_at END WHERE trace_id=%s""",
            (Jsonb(seq), tokens, d.get("model"), bool(added), tid),
        )
        obj = one(
            c,
            "UPDATE objects SET revision=revision+1 WHERE id=%s RETURNING revision",
            (tid,),
        )
    change(
        c,
        actor,
        ref("object", tid),
        "capture",
        obj["revision"],
        event_ids=[e["event_id"] for e in seq[len(seq) - added :]],
        total_tokens=tokens,
    )
    if (
        added
        and agent == "codex"
        and who == actor["name"]
        and "created" in overlay()["relations"]
    ):
        resolve_origins(c, actor, tid, rid, seq, len(seq) - added)
    return dict(trace_id=tid, added=added)


def browser_owner(c, request):
    # Browser access is delegated to the private host or an explicitly trusted
    # Serve identity. The UI marker prevents cross-origin form submissions.
    h = request.headers
    host = h.get("host", "").lower()
    remote = os.getenv("ENGINE_TAILSCALE_HOST", "").lower()
    login = os.getenv("ENGINE_TAILSCALE_LOGIN", "")
    if remote and host == remote:
        allowed = bool(login) and h.getlist("tailscale-user-login") == [login]
        origin = "https://" + host
    else:
        port = os.getenv("ENGINE_BROWSER_PORT") or os.getenv("ENGINE_PORT", "8787")
        allowed = (
            host in {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
            and not any(
                k.startswith(("forwarded", "x-forwarded-", "tailscale-")) for k in h
            )
            and (
                os.getenv("ENGINE_BROWSER_PORT")
                or request.client.host in {"127.0.0.1", "::1"}
            )
        )
        origin = "http://" + host
    check(
        allowed
        and h.get("origin", origin) == origin
        and h.get("sec-fetch-site") == "same-origin",
        "Workspace unavailable on this connection",
        403,
    )
    owners = rows(
        c,
        """SELECT *, 'write' AS scope, NULL::uuid AS credential_id
                       FROM users WHERE active AND kind='human' AND role='owner' LIMIT 2""",
    )
    check(len(owners) == 1, "Expected one active workspace owner", 403)
    return owners[0]


def authenticated(c, request):
    if (
        "authorization" not in request.headers
        and request.headers.get("x-engine-ui") == "1"
    ):
        return browser_owner(c, request)
    bearer = request.headers.get("authorization", "")
    check(bearer.startswith("Bearer "), "API key required", 401)
    user = one(
        c,
        """SELECT u.*,k.scope,k.id credential_id FROM credentials k JOIN users u ON k.user_id=u.id
        WHERE active AND revoked_at IS NULL AND (expires_at IS NULL OR expires_at>now()) AND secret_hash=%s""",
        (digest(bearer[7:].encode()),),
    )
    check(user, "Invalid or expired key", 401)
    if user["profile"].get("read_only"):
        check(user["scope"] == "read", "Read-only account", 403)
    return user


def label_links(c, links):
    """Resolve one page in bulk, without fetching file contents or trace events."""
    if not links:
        return
    ids = list({link[side]["id"] for link in links for side in ("from_ref", "to_ref")})
    records = rows(
        c,
        """SELECT o.id, 'object' AS family, o.kind, o.title, r.run_id AS _codex_id FROM visible o LEFT JOIN runs r ON r.trace_id=o.id AND r.agent='codex' WHERE o.id=ANY(%s::uuid[])
        UNION ALL SELECT id, 'user', 'user', coalesce(profile->>'display_name', name), NULL
            FROM users WHERE id=ANY(%s::uuid[])
        UNION ALL SELECT a.id, 'artifact', 'artifact', coalesce(a.metadata->>'title', a.kind), NULL
            FROM artifacts a JOIN visible o ON o.id=a.object_id WHERE a.id=ANY(%s::uuid[])""",
        (ids,) * 3,
    )
    names = codex_titles()
    labels = {
        (r["family"], str(r["id"])): dict(
            kind=r["kind"], title=names.get(r["_codex_id"], r["title"])
        )
        for r in records
    }
    for link in links:
        for side in ("from", "to"):
            ref = link[side + "_ref"]
            family = "object" if ref["kind"] == "span" else ref["kind"]
            link[side + "_label"] = labels.get((family, ref["id"]))


def codex_titles():
    """Optional workspace-scoped display names. Never persist a private index."""
    path = os.getenv("ENGINE_CODEX_TITLES")
    if not path:
        return {}
    try:
        file = Path(path)
        if not 0 <= datetime.now().timestamp() - file.stat().st_mtime < 3600:
            return {}
        values = json.loads(file.read_text())
        if isinstance(values, dict):
            return {
                k: v.strip()
                for k, v in values.items()
                if isinstance(v, str) and v.strip() and len(v) <= 512
            }
    except (OSError, ValueError):
        pass
    return {}


def display_title(record, names):
    rid = record.pop("_codex_id", None)
    if rid in names:
        record["source_title"] = names[rid]
    return record


# Use the first revision, as in object_history. Sort before paging and keep
# records with no creation evidence last. An edit or re-sync is not an addition.
FIRST_CHANGE = """(SELECT ch.occurred_at FROM changes ch
    WHERE ch.target_ref->>'id'=item.id::text
    ORDER BY ch.revision,ch.occurred_at LIMIT 1)"""
NEWEST_FIRST = f" ORDER BY {FIRST_CHANGE} DESC NULLS LAST,item.id"
NEWEST_PAGE = NEWEST_FIRST + " LIMIT %s OFFSET %s"


# Imported members and attachments can have metadata but no change log.
def imported_order(date_sql):
    return f""" ORDER BY coalesce({FIRST_CHANGE},
        CASE WHEN pg_input_is_valid({date_sql}, 'timestamptz')
        THEN ({date_sql})::timestamptz END) DESC NULLS LAST,item.id"""


def read(c, actor, path, q):
    limit = max(1, min(int(q.get("limit", "50")), 200))
    offset = max(0, int(q.get("offset", "0")))
    search = q.get("q", "").strip()
    kind = q.get("kind")
    if path == "me":
        return actor
    if path == "overlay":
        return overlay()
    if path == "users":
        return rows(
            c,
            "SELECT * FROM users item"
            + imported_order("profile#>>'{source,metadata,created_at}'"),
        )
    if path == "credentials":
        check(actor["role"] == "owner", code=403)
        return rows(c, "SELECT id,user_id,scope,expires_at,revoked_at FROM credentials")
    if path == "schema":
        return json.loads(one(c, (ROOT / "src/catalog.sql").read_text())["json_agg"])
    if path == "snapshot":
        # Each page has a consistent read. Refuse mixing different revisions.
        version = one(
            c,
            """SELECT md5(coalesce(string_agg(id::text||':'||revision::text,',' ORDER BY id),'')) v
                          FROM visible WHERE kind IN ('trace','note')""",
        )["v"]
        check(
            q.get("version", version) == version,
            "Data changed during query. Retry.",
            409,
        )
        ids = [
            r["trace_id"]
            for r in rows(
                c,
                """SELECT trace_id FROM conversation_runs
              ORDER BY trace_id LIMIT %s OFFSET %s""",
                (limit + 1, offset),
            )
        ]
        after = offset + limit if len(ids) > limit else None
        args = (ids[:limit],)
        spans = []
        if q.get("spans", "1") == "1":
            text = "content" if q.get("content", "1") == "1" else "NULL::text content"
            spans = rows(
                c,
                f"""SELECT trace_id,turn,event_id,role,{text},timestamp,tool,call_id,error
                   FROM spans WHERE trace_id=ANY(%s::uuid[]) ORDER BY trace_id,turn""",
                args,
            )
        transcript = (
            "transcript" if q.get("transcript", "1") == "1" else "NULL::text transcript"
        )
        notes = "notes" if q.get("notes", "1") == "1" else "NULL::text notes"
        traces = rows(
            c,
            f"""SELECT trace_id,contributor,agent,run_id,model,synced_at,n_turns,
                     {transcript},project,stage,{notes},total_tokens FROM traces
                     WHERE trace_id=ANY(%s::uuid[]) ORDER BY trace_id""",
            args,
        )
        return dict(
            viewer="team",
            projects=overlay().get("projects", []),
            traces=traces,
            spans=spans,
            version=version,
            next_offset=after,
        )
    if path == "search" and q.get("semantic") == "1" and os.getenv("ENGINE_OLLAMA_URL"):
        from .semantic import search as rank

        result = rank(c, search, limit)
        if result:
            return result
    if path in ("objects", "search"):
        names = codex_titles() if kind in (None, "trace") else {}
        params = [kind, kind]
        sql = f"""SELECT item.id,item.kind,item.title,item.description,item.fields,item.revision,
          CASE WHEN agent='codex' THEN r.run_id END AS _codex_id,
          {FIRST_CHANGE} AS created_at,contributor,agent,model,total_tokens,synced_at FROM visible item LEFT JOIN runs r ON r.trace_id=item.id
          WHERE (%s::text IS NULL OR kind=%s)"""
        if search:
            sql += """ AND ((agent='codex' AND r.run_id=ANY(%s::text[])) OR starts_with(item.id::text,lower(%s)) OR to_tsvector('simple',title||' '||description||' '||coalesce(body,'')) @@
                plainto_tsquery('simple',%s) OR strpos(lower(title),lower(%s))>0 OR EXISTS(
                SELECT 1 FROM jsonb_array_elements(r.events) e WHERE e->>'role'<>'execution'
                AND strpos(lower(e->>'content'),lower(%s))>0))"""
            params.extend(
                [
                    [k for k, v in names.items() if search.casefold() in v.casefold()],
                    search if len(search) >= 5 else None,
                    search,
                    search,
                    search,
                ]
            )
        if kind == "trace" and q.get("background") != "all":
            sql += (
                " AND coalesce(item.fields->>'trace_type','') "
                + ("=" if q.get("background") == "1" else "<>")
                + " 'background'"
            )
        if q.get("project"):
            sql += " AND item.fields->>'project'=%s"
            params.append(q["project"])
        # An append changes the trace position. Renaming and replay do not.
        order = "r.synced_at" if kind == "trace" else "created_at"
        if q.get("inbox") == "1":
            # All visible objects, independent of review state. A trace name
            # change must not displace the most recent conversation.
            order = """coalesce(r.synced_at, (SELECT ch.occurred_at FROM changes ch
                WHERE ch.target_ref->>'id'=item.id::text
                ORDER BY ch.revision DESC, ch.occurred_at DESC LIMIT 1))"""
        records = rows(
            c,
            sql + f" ORDER BY {order} DESC NULLS LAST,item.id LIMIT %s OFFSET %s",
            params + [limit, offset],
        )
        return [display_title(r, names) for r in records]
    if path == "links":
        links = rows(
            c,
            "SELECT * FROM visible_links item" + NEWEST_PAGE,
            (limit, offset),
        )
        if q.get("labels") == "1":
            label_links(c, links)
        return links
    route, _, key = path.partition("/")
    check(
        key and route in ("history", "objects", "runs", "artifacts"),
        "Unknown endpoint",
        404,
    )
    key = str(UUID(key))
    if route == "artifacts":
        a = one(
            c,
            "SELECT a.* FROM artifacts a JOIN visible o ON o.id=a.object_id WHERE a.id=%s",
            (key,),
        )
        if not a and actor.get("role") == "owner":
            # Imported profile files have no parent object. Only the offline
            # importer can register these descriptors, never a member request.
            doc = one(
                c,
                """SELECT f FROM users u, jsonb_array_elements(
                    u.profile->'imported_files') f WHERE f->>'id'=%s LIMIT 1""",
                (key,),
            )
            a = doc["f"] if doc else None
        check(a, "Unknown file", 404)
        if a["content_ref"]:
            check(
                len(a["digest"]) == 64
                and all(ch in "0123456789abcdef" for ch in a["digest"])
            )
            data = (FILES / a["digest"]).read_bytes()
            check(digest(data) == a["digest"], "File integrity failure", 409)
            a["content_base64"] = base64.b64encode(data).decode()
        return a
    if route == "history":
        check(
            one(
                c,
                """SELECT id FROM visible WHERE id=%s UNION ALL
            SELECT id FROM visible_links WHERE id=%s UNION ALL SELECT id FROM users WHERE id=%s
            UNION ALL SELECT a.id FROM artifacts a JOIN visible o ON o.id=a.object_id WHERE a.id=%s""",
                (key,) * 4,
            ),
            "Unavailable",
            404,
        )
        return rows(
            c,
            "SELECT * FROM changes WHERE target_ref->>'id'=%s ORDER BY occurred_at DESC,id LIMIT %s OFFSET %s",
            (key, limit, offset),
        )
    if route == "objects":
        o = one(
            c,
            "SELECT h.*, r.run_id AS _codex_id FROM object_history h JOIN visible v USING(id) LEFT JOIN runs r ON r.trace_id=h.id AND r.agent='codex' WHERE h.id=%s",
            (key,),
        )
        check(o, "Unknown object", 404)
        o["links"] = rows(
            c,
            "SELECT * FROM visible_links item WHERE from_ref->>'id'=%s OR to_ref->>'id'=%s"
            + NEWEST_PAGE,
            (key, key, limit, offset),
        )
        if q.get("labels") == "1":
            label_links(c, o["links"])
        o["artifacts"] = rows(
            c,
            "SELECT * FROM artifacts item WHERE object_id=%s"
            + imported_order("metadata->>'created_at'"),
            (key,),
        )
        return display_title(o, codex_titles() if o["_codex_id"] else {})
    run = one(
        c,
        """SELECT r.trace_id,r.contributor,r.agent,r.run_id,r.model,r.total_tokens,r.synced_at,
        o.title,o.revision,o.fields->>'trace_type' trace_type FROM runs r JOIN visible o ON o.id=r.trace_id WHERE trace_id=%s""",
        (key,),
    )
    check(run, "Unknown trace", 404)
    if run["agent"] == "codex":
        run["_codex_id"] = run["run_id"]
        display_title(run, codex_titles())
    event_id = q.get("event_id")
    # Reader polls can skip walking large event arrays when nothing changed.
    if not event_id and q.get("if_revision") == str(run["revision"]):
        return {"unchanged": True}
    # Conversation totals ignore telemetry. A citation to a specific execution
    # still resolves even when that event is hidden from the ordinary reader.
    selection = """ FROM runs, jsonb_array_elements(events) WITH ORDINALITY t(e,n)
                   WHERE trace_id=%s AND (%s OR e->>'role'<>'execution')"""
    args = (key, run["trace_type"] == "background" or q.get("telemetry") == "1")
    run["event_count"] = one(c, "SELECT count(*) n" + selection, args)["n"]
    if event_id:
        p = one(
            c,
            "SELECT pos FROM (SELECT row_number() OVER(ORDER BY n)-1 pos,e"
            + selection
            + ") sub WHERE e->>'event_id'=%s",
            args + (event_id,),
        )
        if not p:
            event = one(
                c,
                "SELECT e FROM runs,jsonb_array_elements(events) e WHERE trace_id=%s AND e->>'event_id'=%s",
                (key, event_id),
            )
            check(event, "Unknown event", 404)
            return run | dict(events=[event["e"]], offset=0, evidence_only=True)
        offset = p["pos"] // limit * limit
    elif q.get("tail") == "1":
        offset = max(0, run["event_count"] - limit)
    run["offset"] = offset
    run["events"] = [
        a["e"]
        for a in rows(
            c,
            "SELECT e" + selection + " ORDER BY n LIMIT %s OFFSET %s",
            args + (limit, offset),
        )
    ]
    calls = [x["call_id"] for x in run["events"] if x.get("call_id")]
    if calls:
        pairs = rows(
            c,
            """SELECT e->>'event_id' id,e->>'call_id' call,e->>'role' role
            FROM runs,jsonb_array_elements(events) e WHERE trace_id=%s AND e->>'call_id'=ANY(%s)""",
            (key, calls),
        )
        for event in run["events"]:
            matches = [
                p["id"]
                for p in pairs
                if p["call"] == event.get("call_id") and p["role"] != event["role"]
            ]
            if len(matches) == 1:
                event["pair_event_id"] = matches[0]
    return run


def validate_fields(c, kind, fields, prior=None):
    config = overlay()
    definitions = config["types"]
    check(kind in definitions, "Unknown object kind")
    check(isinstance(fields, dict))
    rules = checked_rules(config, kind)
    for name, rule in rules.items():
        label = kind + "." + name
        value = fields.get(name)
        # Preserve untouched historical values when an overlay tightens its rules.
        if (
            prior is not None
            and type(prior.get(name)) is type(value)
            and prior.get(name) == value
        ):
            continue
        if rule.get("required"):
            check(
                value is not None and (not isinstance(value, str) or value.strip()),
                label + " is required",
            )
        if value is None:
            continue
        if "choices" in rule:
            check(
                value in rule["choices"],
                "Invalid choice for " + label,
            )
        for bound in ("min", "max"):
            if bound in rule:
                limit = rule[bound]
                check(
                    type(value) in (int, float)
                    and (value >= limit if bound == "min" else value <= limit),
                    f"{label} requires {bound} {limit}",
                )
    for name, value in fields.items():
        if (
            prior is not None
            and name in prior
            and type(prior[name]) is type(value)
            and prior[name] == value
        ):
            continue
        check(not name.startswith("_") and name != "legacy_trace_id", "Reserved field")
        datatype = definitions[kind].get(name)
        if name == "review_state":
            datatype = "text"
        check(
            datatype in ("text", "user", "number", "boolean", "json"),
            "Undeclared field " + name,
        )
        if value is None:
            continue
        if datatype == "user":
            validate_ref(c, ref("user", value))
        elif datatype == "text":
            check(isinstance(value, str))
        elif datatype == "json":
            check(isinstance(value, (dict, list)))
        elif datatype == "number":
            check(type(value) in (float, int))
        else:
            check(isinstance(value, bool))


def write(c, actor, path, d):
    if path == "sync":
        return sync(c, actor, d)
    if path in ("users", "credentials", "revoke", "deactivate"):
        check(actor["role"] == "owner", "Owner required", 403)
        if path == "users":
            profile = d.get("profile", {})
            check(isinstance(profile, dict) and "imported_files" not in profile)
            u = add(c, "users", subset(d, "kind name profile"))
            change(c, actor, ref("user", u["id"]), "created")
            return u
        if path == "credentials":
            member = one(
                c, "SELECT profile FROM users WHERE id=%s AND active", (d["user_id"],)
            )
            check(
                member
                and (not member["profile"].get("read_only") or d["scope"] == "read"),
                "Account unavailable for this scope",
                403,
            )
            secret = secrets.token_hex(32)
            row = add(
                c,
                "credentials",
                subset(d, "user_id scope expires_at")
                | dict(secret_hash=digest(secret.encode())),
            )
            change(c, actor, ref("user", row["user_id"]), "issued", key_id=row["id"])
            return dict(id=row["id"], token=secret)
        if path == "revoke":
            target = one(
                c,
                "UPDATE credentials SET revoked_at=now() WHERE id=%s AND id<>%s RETURNING user_id",
                (d["id"], actor["credential_id"]),
            )
        else:
            target = one(
                c,
                "UPDATE users SET active=false WHERE id=%s AND id<>%s RETURNING id user_id",
                (d["id"], actor["id"]),
            )
        check(target, "Invalid target")
        change(c, actor, ref("user", target["user_id"]), path, target_id=d["id"])
        return dict(id=d["id"])
    if path == "objects":
        check(d["kind"] != "trace" and d["title"].strip())
        validate_fields(c, d["kind"], d.get("fields", {}))
        o = add(c, "objects", subset(d, "kind title body description fields"))
        change(c, actor, ref("object", o["id"]), "created", values=d)
        if d.get("evidence"):
            write(
                c,
                actor,
                "links",
                dict(
                    from_ref=ref("object", o["id"]),
                    relation="derived_from",
                    to_ref=d["evidence"],
                ),
            )
        return o
    if path.startswith("objects/"):
        key = str(UUID(path.split("/")[1]))
        old = one(c, "SELECT * FROM visible WHERE id=%s FOR UPDATE", (key,))
        check(old, "Unknown object", 404)
        check(d["revision"] == old["revision"], "Refresh before editing", 409)
        values = old | subset(d, "title description body")
        fields = old["fields"] | d.get("fields", {})
        validate_fields(c, old["kind"], fields, old["fields"])
        check(values["title"].strip())
        o = one(
            c,
            """UPDATE objects SET title=%s,description=%s,body=%s,fields=%s,revision=revision+1
             WHERE id=%s RETURNING *""",
            (
                values["title"],
                values["description"],
                values["body"],
                Jsonb(fields),
                key,
            ),
        )
        change(c, actor, ref("object", key), "updated", o["revision"], values=d)
        return o
    if path == "artifacts":
        validate_ref(c, ref("object", d["object_id"]))
        if d.get("supersedes_id"):
            check(
                one(
                    c,
                    "SELECT 1 FROM artifacts WHERE id=%s AND object_id=%s",
                    (d["supersedes_id"], d["object_id"]),
                )
            )
        key = blob(d)
        a = add(
            c,
            "artifacts",
            subset(d, "object_id kind supersedes_id metadata")
            | dict(digest=key, content_ref=key, state=d.get("state", "complete")),
        )
        change(c, actor, ref("artifact", a["id"]), "saved", digest=key)
        rev = one(
            c,
            "UPDATE objects SET revision=revision+1 WHERE id=%s RETURNING revision",
            (d["object_id"],),
        )
        change(
            c,
            actor,
            ref("object", d["object_id"]),
            "attached",
            rev["revision"],
            artifact_id=a["id"],
        )
        return a
    if path == "links":
        check(d["relation"] in overlay()["relations"], "Unknown relation")
        for k in ("from_ref", "to_ref"):
            validate_ref(c, d[k])
        link = add(c, "links", subset(d, "from_ref relation to_ref explanation"))
        change(c, actor, ref("link", link["id"]), "linked", values=d)
        return link
    raise HTTPException(404, "Unknown endpoint")


def ui_asset(request, filename):
    # Module and stylesheet requests have no custom API header.
    with connect() as c:
        browser_owner(c, request)
    ui = overlay().get("ui")
    if not isinstance(ui, dict) or not ASSET.fullmatch(filename):
        raise HTTPException(404)
    listed = [ui.get("entry")]
    for key in ("styles", "assets"):
        if isinstance(ui.get(key), list):
            listed.extend(ui[key])
    directory = overlay_path().parent / "ui"
    file = directory / filename
    if (
        filename not in listed
        or directory.is_symlink()
        or file.is_symlink()
        or not file.is_file()
    ):
        raise HTTPException(404)
    return FileResponse(file)


def dispatch(request, path, doc):
    with connect() as c:
        if path == "snapshot" and request.method == "GET":
            c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        actor = authenticated(c, request)
        if os.getenv("ENGINE_READ_ONLY") == "1":
            check(request.method == "GET", "Workspace is read-only", 403)
            if actor["scope"] == "write":
                actor["scope"] = "read"
        if path == "analyse":
            import sqlite3
            from server.analyse import handle

            check(
                request.method == "POST"
                and actor["credential_id"]
                and actor["scope"] in ("read", "write"),
                "Use an agent read or write key",
                403,
            )
            try:
                return handle(c, actor, doc)
            except sqlite3.Error as exc:
                raise HTTPException(
                    503,
                    "Analysis ledger unavailable. Retry the same key or check the existing ID.",
                ) from exc
            except psycopg.errors.QueryCanceled as exc:
                raise HTTPException(
                    422, "Selection timed out. Narrow the filters."
                ) from exc
        if request.method == "GET":
            check(actor["scope"] != "capture", code=403)
            result = read(c, actor, path, request.query_params)
            if request.query_params.get("participants") == "1":
                from server.participants import decorate

                return decorate(c, path, result)
            return result
        check(
            actor["scope"] == "write"
            or (actor["scope"] == "capture" and path == "sync"),
            code=403,
        )
        key = request.headers.get("Idempotency-Key")
        check(isinstance(doc, dict))
        if key:
            check(0 < len(key) < 256 and path != "credentials")
            fp = digest(json.dumps([path, doc], sort_keys=True).encode())
            c.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                (str(actor["id"]) + key,),
            )
            prev = one(
                c,
                "SELECT * FROM request_receipts WHERE actor_id=%s AND request_key=%s",
                (actor["id"], key),
            )
            if prev:
                check(
                    fp == prev["request_hash"], "Key reused with different request", 409
                )
                return prev["result_ref"] | {"replay": True}
        result = write(c, actor, path, doc)
        if (
            path == "objects"
            and actor["kind"] == "agent"
            and "created" in overlay()["relations"]
        ):
            save_origin(c, actor, request.headers, result)
        if key:
            add(
                c,
                "request_receipts",
                dict(
                    actor_id=actor["id"],
                    request_key=key,
                    request_hash=fp,
                    result_ref=jsonable_encoder(subset(result, "id revision trace_id")),
                ),
            )
        return result


@app.middleware("http")
async def protect(request: Request, call_next):
    if request.url.path != "/" and request.headers.get(
        "sec-fetch-site", "none"
    ) not in ("same-origin", "none"):
        return JSONResponse({"error": "Origin rejected"}, 403)
    res = await call_next(request)
    res.headers["Cache-Control"] = "no-store"
    res.headers["Content-Security-Policy"] = (
        "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; style-src 'self' 'unsafe-inline'"
    )
    res.headers["X-Content-Type-Options"] = "nosniff"
    return res


@app.api_route("/{path:path}", methods=["GET", "POST", "PATCH"])
async def api(request: Request, path: str):
    from starlette.concurrency import run_in_threadpool

    if request.method == "GET":
        if path in ("", "engine.css", "engine.js"):
            return FileResponse(ROOT / "src" / (path or "engine.html"))
        if path == "favicon.ico":
            return Response(status_code=204)
        if path.startswith("ui/"):
            return await run_in_threadpool(ui_asset, request, path[3:])
        if path == "health":
            return {"ok": True}
    try:
        doc = None
        if request.method != "GET":
            data = bytearray()
            async for block in request.stream():
                check(
                    len(data) + len(block) <= 32 * 1024 * 1024, "Request too large", 413
                )
                data.extend(block)
            doc = json.loads(data)
        return await run_in_threadpool(dispatch, request, path, doc)
    except (KeyError, ValueError, TypeError, AttributeError, psycopg.DataError):
        raise HTTPException(422, "Invalid input")
    except psycopg.IntegrityError:
        raise HTTPException(409, "Conflict or missing reference")


def main():
    import uvicorn

    if sys.argv[1] == "serve":
        uvicorn.run(
            app,
            host=os.getenv("ENGINE_BIND", "127.0.0.1"),
            port=int(os.getenv("ENGINE_PORT", "8787")),
            access_log=False,
        )
        return
    with connect() as c:
        if sys.argv[1] == "init":
            init(c)
        elif sys.argv[1] == "import":
            print(
                json.dumps(import_bundle(c, json.loads(Path(sys.argv[2]).read_text())))
            )
        else:
            raise SystemExit("Expected init, serve or import FILE")


if __name__ == "__main__":
    main()
