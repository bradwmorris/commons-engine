# Commons Engine · Local release candidate

This is the first Commons Engine candidate based on Covey for Quail. The Python API and viewer replace the Rust service. The repository includes the old SQL schema as a migration fixture. Keep the prior release and all original volumes until a restored copy passes the [upgrade checks](upgrade.md).

- The viewer opens a conversation in a right-hand panel. Token totals are source-reported and can be unknown. Follow tool calls across pages or save a note referencing an event.
- The starter overlay defines the knowledge types, projects and relationships. Each agent can use its own workspace key. Read the [sharing model](team.md) before enabling capture.
- Existing basic SQL can still use traces, spans and legacy review notes. For general knowledge, use read_workspace. SQLite exposes spans.span_link, spans.event_id and traces.total_tokens. DataFusion exposes event_id on span relations and total_tokens on traces.
- The optional [local embedding index](semantic.md) and [Quail worker](analytics.md) are independent. Rebuild the local index after imports and edits. Previewing a selection locally does not verify a paid Modal deployment.
- Folder sync is opt-in for Codex, Claude Code and Pi. Other historical providers require a prepared bundle. Review event omissions and conflicts. An imported background job is a separate trace, excluded from ordinary conversation counts.
- One workspace is shared across all readers. A project label does not restrict access. Use new installation-specific credentials. No automated migration or background service is installed on the host.

The release archive excludes local settings, imported workspace data, model weights and build outputs.
