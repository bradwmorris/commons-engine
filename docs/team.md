# Connect a person or agent

Invite a trusted collaborator through **Users**. Create an identity, choose a scope and issue a key. Deliver it privately. A read key retrieves the shared workspace, a write key adds editing and linking, and a capture key can only submit sessions. Keep owner access personal. To rotate, issue the replacement, update the client, then revoke the old key. Disabling a member via POST /deactivate with their id retains attribution.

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

Inbox shows every visible object by latest activity, regardless of review status. A new span moves its trace to the top. Other objects move up when edited.

The Traces list orders conversations by their latest appended activity. Replaying a run or renaming it leaves its position unchanged. The default first page refreshes on focus and every 30 seconds while visible.

Open a trace to see the latest 50 spans, newest first. Scroll down for earlier activity. The reader checks for new spans every ten seconds while visible. It follows the conversation at the top and keeps your place when you scroll down. Scroll back to the top to catch up. A link to a particular span still opens that span.

## Show Codex thread names

Everyone with workspace access can see these titles. Choose whole threads that belong in this workspace. Keep mixed or private threads out. Put their approved Codex thread IDs, one per line, in a private file outside the repository. On the Engine host run

```sh
python scripts/codex_titles.py /private/approved-ids.txt --watch
```

The helper reads Codex’s local session index once a minute. It writes only the selected names to `codex-titles.json` in the mounted overlay. Pass `--overlay /path/to/overlay` for a custom overlay and `--index /path/to/session_index.jsonl` for a different index. Keep the output private. Remove an ID to withdraw its name on the next refresh. If refresh stops for an hour, Engine falls back to stored titles. The list, search and trace reader use the current name. Stored records and revisions stay intact.

## Change the overlay

### Give your agent its own folder

Run this once from the Engine checkout with Python 3.11 or later.

```sh
python3 scripts/overlay.py init ../my-overlay
```

Give your coding agent access to the new folder. It contains `AGENTS.md`, `config/workspace.json`, skills, workflows and a small example page. The standard interface stays in place. Keep this folder private and under separate version control. Use a new folder for each workspace.

### Ask for a change

> Read AGENTS.md. Call this workspace Field Lab. Add Experiments with a question and sample size. Require the question and reject negative sample sizes. Let an experiment link to a source using “tests”. Try the example Tasks page. Change only the overlay and show me a preview.

The agent can add this type inside `types` and append `tests` to `relations`.

```json
{"experiment": {"question": "text", "sample_size": "number"}}
```

These rules go under the top-level `validation` key.

```json
{
  "experiment": {
    "question": {"required": true},
    "sample_size": {"min": 0}
  }
}
```

Use `choices` for a list of allowed text values, `min` and `max` for numbers, and `required` for a value that must be present. Engine checks new records and changed values. Tightening a rule leaves older values intact. Check existing records before renaming or removing fields.

Fields can be `text`, `number`, `boolean`, `user` or `json`. Keep the `trace` and `note` types and the `derived_from` relationship. Keep `workspace_id` stable. Change `name` for the sidebar and `workspace` for the workspace label.

### Replace as much of the interface as you want

To try one page, copy `examples/task-page/index.js` from your overlay into `config/ui/index.js`. Set `"ui": {"entry": "index.js"}` in `config/workspace.json`. The rest of the interface stays the same.

The entry is a browser JavaScript module. Export just the parts you want to replace.

| Key | What it replaces | Extra inputs |
| --- | --- | --- |
| `rows.note` | One note row | `record` |
| `details.note` | The note panel content | `record`, `event`, `start` |
| `pages.task` | The Tasks list and pager | `kind`, `query`, `toolbar`, `onSearch` |
| `navigation` | The sidebar contents | `items` with keys and labels |
| `app` | The entire interface, including navigation and routing | Provide your own layout and styles |

Use `avatars(record)` from the hook context next to the record title. For example, `root.append(avatars(record), record.title)` renders a compact group of circular portraits. The shared `api` helper requests `participants=1` on objects, search and connections. This adds saved contributor, speaker and linked user references without copying photos into each row. User fields and the originating conversation can also supply participants.

Set `profile.avatar_image` to a base64 PNG, JPEG or WebP under 3 MB when creating a user. Missing photos fall back to initials. To match a capture provider or a retired account to its current username, export `avatarAliases` from the workspace UI module, for example `avatarAliases: { helper: "team-helper" }`. List automated importer usernames in `serviceAccounts` to omit them from participant stacks. Both options affect display only.

Page hooks can append controls to `toolbar` and register `onSearch(callback)` to filter the current page. The callback receives the trimmed search text on mount and on each input. Without a callback, submitting a search searches the workspace.

Set `appearance` in the workspace JSON for colours. An existing `COMMONS_APPEARANCE` palette in the API service environment overrides this value. Restart the service after changing environment settings.

Use any defined type in place of `note` or `task`. This example replaces the whole interface.

```js
export default {
  async app({ root, api }) {
    const heading = document.createElement("h1")
    heading.textContent = (await api("overlay")).name
    root.append(heading)
  }
}
```

Each function receives a detached `root` to fill, `config`, `me`, `api`, `notify(message)` and an abort `signal`. Append content before returning. Stop pending work when the signal aborts. Inside the standard interface, use `go("task")`, `open(id)` and `refresh()` to switch pages, open the side panel and reload the list.

Use `api("objects?kind=task")` to read records. A second argument sends a POST. Send the current revision for edits and handle conflicts. Respect `me.scope`. Use `textContent` for record text.

Keep files directly in `config/ui/`. Declare optional styles in `ui.styles` and imported modules, images or fonts in `ui.assets`, each as a list of filenames. Use relative module imports. Scope CSS to your view. Only run reviewed code. It has the browser user’s access to the workspace.

### Preview and apply

Edit a separate draft if the current folder is already mounted. Mounted files can affect your workspace immediately. Run these commands from Engine with the draft path.

```sh
python3 scripts/overlay.py check ../my-overlay
python3 scripts/preview.py ../my-overlay
```

The check validates the configuration and declared files. Node, when installed, checks JavaScript syntax. Open [the preview](http://127.0.0.1:8788). It uses its own database, files and example conversations. Check the name and **Schema**, create a test record, try an invalid value and open a task. Visit `/?base=1` to bypass custom UI code.

Use `--port 8789` if the preview port is taken. If Docker has exhausted its network pools, add `--subnet` with an unused private subnet. Keep it separate from the installation’s network. Stop the preview with the same folder path. This removes its disposable volumes.

```sh
python3 scripts/preview.py ../my-overlay --stop
```

To activate a reviewed version, set `ENGINE_OVERLAY_DIR` in Engine’s private `.env` to the absolute path of the overlay’s **config** directory. Run `docker compose up -d --wait api`. Check **Overlay**, **Schema** and a record in the live workspace. Keep keys and private records outside the overlay.

To roll back, point that setting at the previous overlay’s config directory, or remove the setting for the stock installation. Run the same Compose command. Data changes remain in the database.

For upgrades, keep the overlay folder, the installation’s `.env`, Compose project name and volumes. Back up the installation. Check and preview a copy of the overlay with the new Engine version, then rebuild with `docker compose up -d --build --wait`. Check the workspace ID and open an existing record.

### Give an agent the workspace guides

Set `ENGINE_GUIDE_ROOT` to the overlay root when launching the local MCP client. It checks the workspace ID against the API. Call `read_guide` without a path to list guides, skills and workflows. Pass a listed path to read it. Review the files before sharing them.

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

### Preserve analysis history during a workspace rename

If you change an existing workspace ID, set `ENGINE_ANALYSE_NAMESPACE` on the API service to the installation’s original ID before restarting. Keep that value stable for subsequent upgrades. Existing job lookups and retry keys use this namespace together with the original owner ID. Keep each installation's data and analysis volumes separate.
