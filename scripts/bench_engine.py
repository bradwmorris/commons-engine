"""Measure disposable fixtures in an empty Engine database. Always rolls back."""

import json
import time

import psycopg


def benchmark(c):
    results = {}

    def timed(key, sql):
        start = time.perf_counter()
        val = c.execute(sql).fetchone()[0]
        results[key] = {
            "value": val, "ms": round((time.perf_counter() - start) * 1000, 1)
        }
        return val

    if c.execute("select exists(select from objects)").fetchone()[0]:
        raise SystemExit("Benchmark requires a separate empty Engine database")
    c.execute("""INSERT INTO objects(id,kind,title,description)
      SELECT md5('bench'||n)::uuid,CASE WHEN n<=4531 THEN 'trace' ELSE 'note' END,
      'Fixture '||n, 'Field '||n FROM generate_series(1,6882) n""")
    c.execute("""INSERT INTO runs(trace_id,contributor,agent,run_id,events)
      SELECT md5('bench'||n)::uuid,'example','codex',n::text,
      (SELECT jsonb_agg(jsonb_build_object('event_id',j::text,
       'role',CASE WHEN j%2=0 THEN 'user' ELSE 'assistant' END,
       'content','Orchard '||n||' revision '||j) ORDER BY j)
       FROM generate_series(1,CASE WHEN n=1 THEN 14837 ELSE 72 END) j)
      FROM generate_series(1,4531) n""")
    c.execute("set constraints all immediate")
    c.execute("""INSERT INTO links(from_ref,relation,to_ref)
      SELECT jsonb_build_object('id',md5('bench'||(1+(n%4531)))::uuid,'kind','object'),
      'about',jsonb_build_object('id',md5('bench'||(4532+(n%2351)))::uuid,'kind','object')
      FROM generate_series(1,36547) n""")
    c.execute("ANALYZE objects")
    c.execute("ANALYZE runs")
    c.execute("ANALYZE links")
    assert timed("conversations", "select count(*) from conversation_runs") == 4531
    assert timed("spans", "select count(*) from spans") == 340997
    assert timed("links", "select count(*) from links") == 36547
    assert (
        timed(
            "exact",
            """select count(*) from spans where trace_id=md5('bench1')::uuid
              and event_id='14837' """,
        )
        == 1
    )
    assert (
        timed(
            "global_text",
            """select count(*) from spans where content like '%Orchard 3807 revision 21%'""",
        )
        == 1
    )
    assert (
        timed(
            "append",
            """update runs set events=events||'[{"event_id":"14838","role":"user","content":"next"}]'
       where trace_id=md5('bench1')::uuid returning jsonb_array_length(events)""",
        )
        == 14838
    )
    print(json.dumps(results))


if __name__ == "__main__":
    with psycopg.connect() as db, db.transaction(force_rollback=True):
        benchmark(db)
