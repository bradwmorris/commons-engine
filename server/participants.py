"""Resolve saved user references for a visible UI page in batches."""

from collections import OrderedDict, defaultdict
from threading import Lock

# Keep only speaker IDs, never transcripts. A changed run gets a new cache key.
_speakers = OrderedDict()
_lock = Lock()


def trace_people(c, ids):
    runs = c.execute(
        """SELECT trace_id::text id, contributor, agent, current_database() db,
                  r.tableoid, r.xmin::text version, synced_at
           FROM runs r JOIN visible o ON o.id=r.trace_id
           WHERE trace_id=ANY(%s::uuid[])""",
        (ids,),
    ).fetchall()
    keys = {
        r["id"]: (r["db"], r["tableoid"], r["id"], r["version"], r["synced_at"])
        for r in runs
    }
    with _lock:
        known = {i: _speakers[k] for i, k in keys.items() if k in _speakers}
    missing = list(keys.keys() - known.keys())
    if missing:
        for row in c.execute(
            """SELECT trace_id::text id, xmin::text version,
                      ARRAY(SELECT DISTINCT s FROM jsonb_array_elements_text(
                        jsonb_path_query_array(events, '$[*].speaker_id')) s
                        WHERE s IS NOT NULL ORDER BY s) speakers
               FROM runs WHERE trace_id=ANY(%s::uuid[])""",
            (missing,),
        ):
            key = keys[row["id"]]
            known[row["id"]] = row["speakers"]
            if key[3] == row["version"]:
                with _lock:
                    _speakers[key] = row["speakers"]
                    if len(_speakers) > 4096:
                        _speakers.popitem(last=False)
    for r in runs:
        yield r["id"], r["contributor"], r["agent"], known.get(r["id"], [])


def decorate(c, path, data):
    """Attach references, never profile images, to the already authorized result."""
    objects = defaultdict(list)
    links = []

    def register(record, key):
        if record and key:
            objects[str(key)].append(record)

    if path in ("objects", "search"):
        for obj in data:
            register(obj, obj.get("id"))
    elif path.startswith("objects/"):
        register(data, data["id"])
        links = data["links"]
        for file in data["artifacts"]:
            register(file, file["id"])
    elif path == "links":
        links = data
    else:
        return data
    for link in links:
        for side in ("from", "to"):
            register(link.get(side + "_label"), link[side + "_ref"]["id"])
    if not objects:
        return data

    ids = list(objects)
    people = defaultdict(dict)
    origins = defaultdict(set)

    def add(key, value, role):
        if isinstance(value, str) and value:
            people[key].setdefault(value, role)

    for link in c.execute(
        """SELECT from_ref a, relation, to_ref b FROM visible_links
           WHERE (to_ref->>'id'=ANY(%s) AND
                  (from_ref->>'kind'='user' OR relation IN ('created','updated')))
              OR (from_ref->>'id'=ANY(%s) AND to_ref->>'kind'='user')""",
        (ids, ids),
    ):
        a, b = link["a"], link["b"]
        if a["kind"] == "user":
            add(b["id"], a["id"], "linked")
        elif b["kind"] == "user":
            add(a["id"], b["id"], "linked")
        elif a["kind"] in ("object", "span"):
            origins[b["id"]].add(a["id"])

    trace_refs = defaultdict(dict)
    for key, contributor, agent, speakers in trace_people(
        c, list(set(ids).union(*origins.values()))
    ):
        for speaker in speakers:
            add(key, speaker, "speaker")
        add(key, contributor, "contributor")
        add(key, agent, "agent")
        trace_refs[key] = people[key].copy()

    # Historical imports retain the original author and on-behalf-of metadata.
    for row in c.execute(
        """SELECT DISTINCT target_ref->>'id' id, actor_id::text actor,
               CASE WHEN action='source_metadata' THEN ARRAY[
                 details#>>'{metadata,created_by}',details#>>'{metadata,updated_by}',
                 details#>>'{metadata,on_behalf_of}',details#>>'{metadata,last_action_on_behalf_of}']
               WHEN action IN ('history','trace','correction') THEN ARRAY[
                 details#>>'{payload,attribution,user_id}',details#>>'{payload,attribution,on_behalf_of}']
               END refs
           FROM changes WHERE target_ref->>'id'=ANY(%s)
           AND action NOT IN ('audit','import','migration_original','before','codex_title')
           ORDER BY 1,2,3""",
        (ids,),
    ):
        add(row["id"], row["actor"], "contributor")
        for uid in row["refs"] or []:
            add(row["id"], uid, "contributor")

    # Link labels do not carry the linked object's fields.
    if links:
        for row in c.execute(
            """SELECT id::text id, fields->>'owner_object_id' owner
               FROM visible WHERE id=ANY(%s::uuid[]) AND fields ? 'owner_object_id'""",
            (ids,),
        ):
            add(row["id"], row["owner"], "owner")

    for row in c.execute(
        """SELECT id::text id, metadata->>'created_by' author,
                  metadata#>>'{metadata,attribution,on_behalf_of}' human
           FROM artifacts WHERE id=ANY(%s::uuid[])""",
        (ids,),
    ):
        add(row["id"], row["author"], "contributor")
        add(row["id"], row["human"], "contributor")
    for key, records in objects.items():
        for origin in sorted(origins[key]):
            for uid, role in trace_refs[origin].items():
                if role != "linked":
                    add(key, uid, role)
        for record in records:
            record["participants"] = [
                {"ref": uid, "role": role} for uid, role in people[key].items()
            ]
    return data
