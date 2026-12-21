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

## Show Codex thread names

Everyone with workspace access can see these titles. Choose whole threads that belong in this workspace. Keep mixed or private threads out. Put their approved Codex thread IDs, one per line, in a private file outside the repository. On the Engine host run

```sh
python scripts/codex_titles.py /private/approved-ids.txt --watch
```

The helper reads Codex’s local session index once a minute. It writes only the selected names to `codex-titles.json` in the mounted overlay. Pass `--overlay /path/to/overlay` for a custom overlay and `--index /path/to/session_index.jsonl` for a different index. Keep the output private. Remove an ID to withdraw its name on the next refresh. If refresh stops for an hour, Engine falls back to stored titles. The list, search and trace reader use the current name. Stored records and revisions stay intact.

## Change the overlay

Edit the fictional starter in `overlay/workspace.json` or keep your own repository with `config/workspace.json`. Set `ENGINE_OVERLAY_DIR` in the Compose .env file to the absolute path of that config directory and recreate the API container. Compose mounts the directory read-only. Keep secrets outside it. Open **Overlay** at `/#overlay` and verify the active configuration.

Use a stable `workspace_id` for the installation and edit `workspace` to change its display name. Define projects, types and relations. Fields support text, number, boolean, user and json. Keep the trace and note keys, the derived_from relation and any keys already in use. Removing a type keeps existing records searchable. Restore its definition to edit them.

Set `appearance` in the JSON for custom colors. To reuse an existing palette, supply `COMMONS_APPEARANCE` as a JSON object via the API service’s private Compose `env_file` override. This replaces the file palette. Recreate the API container after changing environment settings.

For a local agent, optionally set `ENGINE_GUIDE_ROOT` to the repository root containing `config/workspace.json` when launching the MCP client. It checks the workspace ID against the API before serving. Call `read_guide` without a path to list available guides, skills and workflows. Pass a listed path to read it. Review this material before sharing it. The application does not install skills on the host.

## Paged analytics reads

GET /snapshot?offset=0&limit=40 returns traces, spans, version and next_offset. Send the same version on every following page, advancing offset to next_offset until it is null. A conflict means the selection changed. Restart the read. Use spans=0, transcript=0, content=0 or notes=0 to skip unneeded data. Use /runs/UUID for individual span paging. Store event_id with trace_id for durable references.

### Sidebar branding

Set `name` in the workspace JSON to change the sidebar label. Add an optional
`icon` alongside it. Use the four numbers from the SVG viewBox and the path's
`d` value. The icon uses the text colour in light and dark modes. For example,

```json
{
  "name": "Studio",
  "icon": { "viewBox": [0, 0, 24, 24], "path": "M12 2L22 12L12 22L2 12Z" }
}
```

Merge these keys into the existing overlay and refresh. Leave `workspace_id` unchanged.
