"""Optional, disposable local EmbeddingGemma index. No external fallback."""

import hashlib
import http.client
import json
import math
import os
import re
import sqlite3
import struct
import sys
import tempfile
from contextlib import closing
from itertools import islice
from pathlib import Path

MODEL = "embeddinggemma-2:270m-q8_0-text"
SPACE = MODEL + "/768/characters-1200/v2"
VECTOR = struct.Struct("<768f")


def _path():
    return Path(os.environ.get("ENGINE_FILES", ".engine-files")) / "search.sqlite"


def _embed(inputs):
    url = os.environ.get("ENGINE_OLLAMA_URL", "").rstrip("/")
    if url not in (
        "http://127.0.0.1:11434",
        "http://127.0.0.1:21434",
        "http://ollama:11434",
    ):
        raise ValueError("Configure the local Ollama service before indexing")
    # HTTPConnection does not consult proxy variables or follow redirects.
    with closing(http.client.HTTPConnection(url[7:], timeout=60)) as client:
        data = json.dumps({"model": MODEL, "input": inputs, "truncate": False})
        client.request("POST", "/api/embed", data, {"Content-Type": "application/json"})
        response = client.getresponse()
        if response.status != 200:
            raise ValueError(f"Local model unavailable ({response.status})")
        vectors = json.loads(response.read())["embeddings"]
    if len(vectors) != len(inputs):
        raise ValueError("Incomplete embedding batch")
    for vector in vectors:
        norm = math.hypot(*vector)
        if len(vector) != 768 or not math.isfinite(norm) or norm == 0:
            raise ValueError("Invalid embedding")
        yield tuple(x / norm for x in vector)


def _documents(conn):
    with conn.cursor(name="engine_index") as rows:
        rows.itersize = 50
        rows.execute("""SELECT o.id, o.revision, o.title, o.description, o.body,
             (SELECT string_agg(e->>'content', E'\\n' ORDER BY n)
                FROM jsonb_array_elements(r.events) WITH ORDINALITY x(e,n)
                WHERE e->>'role' IN ('user','assistant')) AS messages
             FROM visible o LEFT JOIN conversation_runs r ON o.id=r.trace_id
             WHERE coalesce(o.fields->>'trace_type','') <> 'background'""")
        for row in rows:
            body = row["description"] + "\n" + (row["body"] or row["messages"] or "")
            for offset in range(0, len(body), 1200):
                text = f"title: {row['title'][:200]} | text: {body[offset : offset + 1200]}"
                yield (str(row["id"]), row["revision"], offset, text, "")
    with conn.cursor(name="engine_evidence") as rows:
        rows.itersize = 50
        rows.execute("""SELECT o.id,o.revision,o.title,a.id artifact_id,a.digest
             FROM visible o JOIN artifacts a ON a.object_id=o.id
             WHERE a.state='complete' AND a.metadata->>'media_type' LIKE 'text/%'
             AND coalesce(o.fields->>'trace_type','') <> 'background'
             AND NOT EXISTS (SELECT FROM artifacts replacement WHERE replacement.supersedes_id=a.id)""")
        for row in rows:
            digest = row["digest"]
            if not re.fullmatch(r"[a-f0-9]{64}", digest or ""):
                raise ValueError("Invalid artifact digest")
            file = _path().parent / digest
            if file.is_symlink():
                raise ValueError("Artifact must be a regular file")
            raw = file.read_bytes()
            if hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError("Artifact digest mismatch")
            try:
                body = raw.decode("utf8")
            except UnicodeDecodeError:
                continue
            for offset in range(0, len(body), 1200):
                text = f"title: {row['title'][:200]} | text: {body[offset : offset + 1200]}"
                yield (
                    str(row["id"]),
                    row["revision"],
                    offset,
                    text,
                    str(row["artifact_id"]),
                )


def rebuild(conn):
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent)
    os.close(fd)
    count = 0
    try:
        with closing(sqlite3.connect(name)) as cache, conn.transaction():
            cache.execute("""CREATE TABLE vectors
                (id TEXT, revision INTEGER, position INTEGER, space TEXT, fingerprint TEXT, data BLOB, artifact TEXT,
                 PRIMARY KEY(id, artifact, position))""")
            source = _documents(conn)
            while True:
                batch = list(islice(source, 16))
                if not batch:
                    break
                inputs = [entry[3] for entry in batch]
                for (key, rev, pos, text, artifact), vec in zip(
                    batch, _embed(inputs), strict=True
                ):
                    fingerprint = hashlib.sha256(text.encode()).hexdigest()
                    cache.execute(
                        "INSERT INTO vectors VALUES(?,?,?,?,?,?,?)",
                        (
                            key,
                            rev,
                            pos,
                            SPACE,
                            fingerprint,
                            VECTOR.pack(*vec),
                            artifact,
                        ),
                    )
                    count += 1
            cache.commit()
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
    return count


def search(conn, q, limit):
    """Return only current, visible object revisions. Lexical search remains independent."""
    path = _path()
    if (
        not os.getenv("ENGINE_OLLAMA_URL")
        or not path.is_file()
        or not q.strip()
        or limit <= 0
    ):
        return []
    try:
        (query,) = _embed(["task: search result | query: " + q[:1200]])
        scores = {}
        with closing(
            sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        ) as cache:
            for key, rev, raw, artifact in cache.execute(
                "SELECT id,revision,data,artifact FROM vectors WHERE space=?", (SPACE,)
            ):
                score = math.sumprod(query, VECTOR.unpack(raw))
                scores[key, rev, artifact] = max(
                    scores.get((key, rev, artifact), -1), score
                )
    except (
        OSError,
        http.client.HTTPException,
        sqlite3.Error,
        ValueError,
        KeyError,
        TypeError,
        struct.error,
    ):
        return []
    hits = []
    seen = set()
    ranked = sorted(scores, key=scores.get, reverse=True)
    for start in range(0, len(ranked), 100):
        part = ranked[start : start + 100]
        rows = conn.execute(
            """SELECT id,kind,title,description,revision FROM visible
                               WHERE id = ANY(%s::uuid[])""",
            ([x[0] for x in part],),
        )
        current = {(str(r["id"]), r["revision"]): r for r in rows}
        evidence = [x[2] for x in part if x[2]]
        available = (
            {
                (str(x["id"]), str(x["object_id"]))
                for x in conn.execute(
                    """SELECT id,object_id FROM artifacts a WHERE id=ANY(%s::uuid[]) AND state='complete'
              AND NOT EXISTS (SELECT FROM artifacts newer WHERE newer.supersedes_id=a.id)""",
                    (evidence,),
                )
            }
            if evidence
            else set()
        )
        for pair in part:
            key, rev, artifact = pair
            if key in seen or (artifact and (artifact, key) not in available):
                continue
            if (key, rev) in current:
                hit = dict(current[key, rev], score=scores[pair])
                if artifact:
                    hit["artifact_id"] = artifact
                hits.append(hit)
                seen.add(key)
                if len(hits) >= limit:
                    return hits
    return hits


if __name__ == "__main__":
    if sys.argv[1:] != ["rebuild"]:
        raise SystemExit("Usage: python -m server.semantic rebuild")
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(row_factory=dict_row) as db:
        print(f"Indexed {rebuild(db)} chunks")
