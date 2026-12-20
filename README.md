# Commons Engine

A self-hosted memory workspace for people and their agents. Open a conversation, follow a tool call to its result and save a finding linked to the exact span. Another person or agent can retrieve that evidence later.

This release candidate evolves Covey for Quail in place. One installation has one shared workspace. PostgreSQL holds the records and a local volume holds the attachments. No other application, model account or GPU is required.

## Quick start

Give your agent the following instruction from this checkout.

> Install Commons Engine from this checkout in a new private folder using the four fictional demo sessions. Check the services, find the failed tool result, and give me the local address and trace link. Keep secrets private. Leave my own logs, agent settings, existing databases and external services untouched.

Or use Docker Compose v2 from a **new installation directory**. For existing Covey data follow the [upgrade guide](docs/upgrade.md) first.

```sh
docker compose run --rm setup
docker compose up -d --build --wait
docker compose ps
```

Setup writes a private .env once. Before the first start, set CFQ_EXAMPLES=0 for an empty workspace or change CFQ_PORT if 8787 is busy. Setup and build use network access for software downloads.

Open [Commons Engine](http://127.0.0.1:8787). The browser opens directly as the workspace owner. Keep the app on loopback and restrict access to the host. Everyone who can use the local service has owner access. API clients still use individual keys. Search for **Missing route**. Expand the tool result in the navigation trace, follow the call, then use **Add linked note**. Open the linked span under **Connections** on the note to return to the exact event. Unknown usage appears as unknown.

Click a record title to open it. Click its short ID to copy the full ID, or search by the first five characters. Sources show metadata, files and a map of linked records. Use the chevron beside Commons to collapse the sidebar.

Use **People & agents** to create a separate identity and issue that identity a read, write or capture key. For a local SQL check, supply a read key as ENGINE_KEY through your process environment.

```sh
docker compose run --rm client query "SELECT link, turn, tool, content FROM traces JOIN spans USING(trace_id) WHERE error=1"
```

Stop with `docker compose down`. Restart with `docker compose up -d --wait`. The database and file volumes persist. Removing volumes destroys data.

## What to connect

- [Agent access, capture and overlays](docs/team.md) covers manual imports, ongoing sync, MCP, permissions and evidence links.
- [Schema, upgrades and recovery](docs/upgrade.md) covers the eight tables, import contract, backup, native installation and verification.
- [Semantic search](docs/semantic.md) uses a local, optional EmbeddingGemma index.
- [Quail analytics](docs/analytics.md) adds DataFusion and optional Qwen inference on your Modal account. A paid request requires a separate operator action.

## Privacy

Anyone with a read or write key can read this entire workspace, including historical edits, attachments, tool results and imported messages. A project filter is for organisation only. Use separate installations for distinct trust groups. The operator chooses what to capture and share. Raw inputs and outputs can contain secrets, instructions or other people's information. Inspect files before import. Keep loopback bindings, backups and .env private. There is no automatic discovery of your sessions. An external agent may send results to its own model provider.

## Credits

Built on Covey for Quail. Thanks to Shreya Shankar and the Quail project for the trace analytics approach. See [MIT license](LICENSE) and [attribution](NOTICE). Third-party models and services have their own terms.
