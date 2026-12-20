# Connect a person or agent

Invite a trusted collaborator through **People & agents**. Create an identity, choose a scope and issue a key. Deliver it privately. A read key retrieves the shared workspace, a write key adds editing and linking, and a capture key can only submit sessions. Keep owner access personal. To rotate, issue the replacement, update the client, then revoke the old key. Disabling a member via POST /deactivate with their id retains attribution.

## Browser access

The browser opens directly as the active owner. The default trust boundary is the local machine. Any person or process able to reach the loopback service can act as the owner, including via a forwarded port. Keep the service on a trusted host. Do not publish the app or database. Keep individual API keys for agents and automation. Projects do not partition the workspace.

For private remote use, [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve) can proxy HTTPS to the local port. Set ENGINE_TAILSCALE_HOST to the exact private DNS name including any nonstandard port and ENGINE_TAILSCALE_LOGIN to the one permitted Tailscale user login. Recreate the API service after configuration changes. Only trust identity headers from Serve over a private loopback listener. Never enable public forwarding. The local owner and the permitted Tailscale account share the same browser attribution.

## Agent tools

Use Python 3.12 or newer from this checkout. Supply ENGINE_KEY via a secret manager or a private process environment. COVEY_URL defaults to http://127.0.0.1:8787. Register the stdio command `python covey.py mcp` in this directory. The retained filename supports existing clients. Give the agent [the starter instructions](../overlay/AGENTS.md) and a member key. Restrict its shell access separately.

- schema and query run read-only SQL over the trace data. The local SQLite query path is best suited to small workspaces.
- read_workspace takes a path. Start with /overlay, /objects?kind=trace or /search?q=checkout. Use /runs/UUID?offset=0&limit=50 and /runs/UUID?event_id=EVENT to page and jump to evidence. The default maximum page size is 200. Include background=all when listing traces to include background jobs. To inspect a run's native events use telemetry=1. Read knowledge via /objects/UUID and /history/UUID.
- write_workspace takes path, data and a stable key. Example below. For direct HTTP use a bearer key and Idempotency-Key on writes. Retries return the IDs. Changing the operation under the same key conflicts.

```json
{
  "path": "/objects",
  "key": "checkout-finding-001",
  "data": {
    "kind": "note",
    "title": "Missing settings route",
    "body": "The navigation check failed on /settings.",
    "evidence": {"kind": "span", "id": "TRACE_UUID", "event_id": "EVENT_ID"}
  }
}
```

Replace the placeholders with the trace and event IDs from the reader. To edit, POST /objects/UUID with revision and changed fields. On conflict read the object again. A link uses /links with from_ref, relation, to_ref and optional explanation. Reference kinds are object, span, artifact and user. Attach files at /artifacts with object_id, kind, content_base64 and metadata. Include supersedes_id to preserve a revised version. A passage reference names its artifact version and locator. The API limits requests to 32 MiB including base64 overhead. GET /artifacts/UUID returns metadata and available bytes.

## Select sessions

Use a private, reviewed copy of a Codex, Pi or Claude Code JSONL file. Omit --send to preview without writing. The preview prints full content locally. Folder scans print counts and filenames. Never share this output without review.

```sh
python covey.py sync codex session.jsonl
python covey.py sync codex session.jsonl --send
python capture.py codex /private/reviewed-folder
python capture.py codex /private/reviewed-folder --send --watch 30
```

Capture uses ENGINE_KEY or COVEY_WRITE_KEY. The Docker importer takes CFQ_IMPORT_KEY from the process and can read stdin via `docker compose run --rm -T importer sync codex - --send < session.jsonl`. Folder capture scans only the selected tree, including .jsonl.gz, and skips symlinks. Interrupt to stop. Restarting replays files safely. Unreadable, incomplete or conflicting inputs are reported and retried on the next watch pass. Review logs for skips. Do not point it at a mixed-trust folder. Media, unsupported event variants, hidden blocks and selected system context are omitted. One run requires a single stable source ID. Historical providers can be imported through the bundle format. There is no live Slack or Amp connector.

## Change the overlay

Edit overlay/workspace.json or mount your own private overlay directory. The starter data is fictional. Set the name, theme, projects, types and relations. A type maps fields to text, number, boolean or user. Add a type such as investment with a text thesis and number conviction. Keep the trace and note keys and the derived_from relation. Preserve populated keys across edits. Changes take effect on reload. Verify Inventory against the reviewed file before giving the agent its guidance. Removing a custom type keeps its existing records readable through Search. Restore its definition to edit those records. Only share reviewed guidance and inventory. The application does not install skills on the host.

## Paged analytics reads

GET /snapshot?offset=0&limit=40 returns traces, spans, version and next_offset. Send the same version on every following page, advancing offset to next_offset until it is null. A conflict means the selection changed. Restart the read. Use spans=0, transcript=0, content=0 or notes=0 to skip unneeded data. Use /runs/UUID for individual span paging. Store event_id with trace_id for durable references.
