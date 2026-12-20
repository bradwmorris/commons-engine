# Commons Engine guides

[Full documentation](https://commons-knowledge.mintlify.site/) · [Quick start](../README.md)

- [Connect an agent, capture sessions and customise the overlay](team.md)
- [Schema, migration and recovery](upgrade.md)
- [Local semantic search](semantic.md)
- [SQL, Quail, Modal and Qwen](analytics.md)

## What to check before you import

Keep the previous installation and its volumes until a restored copy passes the [upgrade checks](upgrade.md).

- The viewer opens a conversation in a right-hand panel. Token totals are source-reported and can be unknown. Follow tool calls across pages or save a note referencing an event.
- The starter overlay defines the knowledge types, projects and relationships. Each agent can use its own workspace key. Read the [sharing model](team.md) before enabling capture.
- Existing basic SQL can still use traces, spans and legacy review notes. For general knowledge, use read_workspace. SQLite exposes spans.span_link, spans.event_id and traces.total_tokens. DataFusion exposes event_id on span relations and total_tokens on traces.
- The optional [local embedding index](semantic.md) and [Quail worker](analytics.md) are independent. Rebuild the local index after imports and edits. Previewing a selection locally does not verify a paid Modal deployment.
- Folder sync is opt-in for Codex, Claude Code and Pi. Other historical providers require a prepared bundle. Review event omissions and conflicts. An imported background job is a separate trace, excluded from ordinary conversation counts.
- One workspace is shared across all readers. A project label does not restrict access. Use new installation-specific credentials. No automated migration or background service is installed on the host.

The release archive excludes local settings, imported workspace data, model weights and build outputs.

### Docker has run out of networks

If Docker says "all predefined address pools have been fully subnetted", choose an unused private subnet that does not overlap your host, VPN or Docker networks. Add it to the installation’s `compose.override.yaml` and repeat the start command. The subnet below is an example.

```yaml
networks:
  default:
    ipam:
      config:
        - subnet: 10.209.241.0/28
```
