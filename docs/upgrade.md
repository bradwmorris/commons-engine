# Schema, upgrades and recovery

The eight [PostgreSQL tables](../server/engine.sql) are objects, runs, links, artifacts, users, credentials, changes and request_receipts. Every trace has one object and one run sharing a UUID. Events have stable IDs. The traces and spans views provide analytics, excluding background jobs and separate telemetry. The legacy notes view represents imported review notes.

## Native installation

Use Python 3.12+, a **fresh** PostgreSQL 16+ database dedicated to this workspace, a private role with schema creation rights and an empty writable directory. Set PGHOST, PGPORT, PGUSER, PGDATABASE and authentication for that instance. Set ENGINE_FILES to the absolute private file directory and keep it unchanged. For first start only, provide CFQ_KEYS as team:owner:write: followed by a random 32-byte hex token. Use a password manager. Set CFQ_EXAMPLES=1 for four fictional sessions. ENGINE_PORT defaults to 8787.

```sh
python -m venv .venv
.venv/bin/python -m pip install -r server/engine-requirements.txt
.venv/bin/python -m server.engine init
.venv/bin/python -m server.engine serve
```

Re-running init checks the schema. It never resets existing keys. Use the same PG variables and file directory for service, CLI and backups.

## Migrate a Covey copy

1. Retain the original checkout, .env, database and backup. Stop writes. Use pg_dump -Fc for the source database. Restore into an empty, separately named **copy** using pg_restore --no-owner --exit-on-error. Never run the migration against the only source copy.
2. Check contributor names, workspace labels and attribution. This release handles a single team workspace. Split other workspaces separately. Review the mapping from old names to the new accounts. Use fresh keys. Historical contributor text grants no access.
3. Point the native commands at the restored copy. The init command recognises the old runs.workspace layout, moves reviews into fields and linked notes, preserves IDs and usage, and replaces the old tables and SQL functions transactionally. Keep the previous viewer offline for this database.
4. Reconcile IDs, event order, note text, timestamps, project filters, pins, usage and your saved queries. Validate active and inactive identities. The local browser opens as the owner. Keep the host private. Turn on capture only after checks pass. To roll back stop Engine and restart the previous version with its original volumes. Reconcile any intervening writes separately.

## Import a closed data bundle

Use `python -m server.engine import /private/sample.json` on an initialised isolated installation. This is a CLI for a trusted operator. Verify and sanitise data before use. Exclude secrets, private text and raw files from public fixtures. JSON arrays use the column names in engine.sql. Supply UUID strings and ISO timestamps. Include users (imported as members), objects, runs, links, artifacts and changes. Omit credentials and receipts. For each artifact provide content_base64 instead of a path or mark unavailable. Include exact historical versions. A run's events carry role, event_id, content and any original time, call_id, turn_id and tool metadata. Put historical and deleted markers in fields._historical and fields._deleted only when applicable. Preserve inactive owners.

An optional executions array uses id, thread_id and an exact event_id if known. Without an event_id, work within a conversation becomes a separate telemetry span. Independent jobs without thread_id become background traces. Reference those source IDs as kind execution in links. Validate ambiguous parentage before creating the bundle. An unknown explicit target fails the transaction. Replay the unchanged bundle to verify its receipt. Changed bundles with conflicting IDs are refused. The importer holds one bundle in memory. Split large exports into closed batches after resolving boundary links. Interrupted database transactions roll back. Unreferenced content-addressed blobs can remain after an aborted import. Reuse the same file directory when retrying.

## Review a migration

Set `ENGINE_READ_ONLY=1` on the API service while comparing the new workspace with the original. For Compose, set it under `services.api.environment` in the installation override and recreate the API. Browser and API edits are blocked, including capture. This setting does not disable database administration or the local import command.

Imported member profiles with `read_only: true` accept only read credentials. Owner-only profile files can be retained by a trusted offline importer as file descriptors in `profile.imported_files` with content in the matching file volume. Keep the directory, database and settings together. The user creation API does not accept imported file descriptors.

Declare structured fields such as a source locator with type `json` in the overlay. These fields accept an object or array. Keep the original file ID in `source_artifact_id` to open the cited file from the note.

Before enabling writes, compare the latest source revisions and test each existing writer against the new API. Older clients that send capture envelopes or batches of operations need an adapter. A change of base URL alone cannot translate these requests.

## Restore test

Quiesce writes, save a PostgreSQL dump and archive the matching ENGINE_FILES directory, overlay and private settings. For Compose, back up the `covey` database and the `files` and `analysis` volumes. Stop submissions first and settle active calls. The analysis ledger contains private questions, results, retry keys and usage estimates. Restore into a fresh, private installation with automatic execution off. Check for outstanding calls on Modal before allowing new ones. Start from the same source revision. Remove any old search.sqlite and rebuild the optional index. Compare counts and check original file digests, exact citations, token totals and agent attribution. Treat copied credentials as sensitive.

For regression tests install httpx into the test environment. Set ENGINE_TEST_DATABASE to a separate empty database whose name starts with engine_test. Run `python -m unittest discover`. The integration tests use temporary schemas. Run `python scripts/bench_engine.py` only against an empty dedicated database after init without examples. Never use private workspaces as benchmark targets.
