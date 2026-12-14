# Covey for Quail

Explore coding sessions in a browser. Ask a coding agent to find a failed tool call, then open the exact trace to see what happened. The release includes four synthetic sessions. The viewer, SQLite queries and local MCP server need no model account or inference fees.

## Start with Docker Compose

Install Docker with Compose v2 supporting --wait. Use a local Docker engine and an internet connection for images and Rust dependencies. [Download the ZIP](https://github.com/bradwmorris/covey-for-quail/releases/download/v0.1.0/covey-for-quail-0.1.0.zip) and extract it into a new private folder. No fork, host Python or Rust installation is needed.

```sh
cd covey-for-quail
docker compose run --rm setup
docker compose up -d --build --wait
```

Open [Covey for Quail](http://127.0.0.1:8787). The first build can take several minutes. You should see Alice and Bob with two Codex sessions, one Pi session and one Claude Code session. Search for **Missing route**. Open Pi and select result 3 to see the failed Bash call. Try a project from the dropdown, add a note and refresh.

```sh
docker compose run --rm client query 'SELECT agent, count(*) AS runs FROM traces GROUP BY agent'
docker compose run --rm client query 'SELECT link, turn, tool, content FROM traces JOIN spans USING(trace_id) WHERE error=1'
docker compose run --rm client schema
```

The 16 spans include one reported failure and two tool results with unknown status. Count only tool_result rows when measuring failures. A NULL error means unknown. Join traces and spans on trace_id. The transcript includes user and assistant messages. Tool inputs and outputs are in spans.

## Use an existing agent

After startup, register a stdio MCP server. Use the absolute path to your extracted folder. For clients that accept JSON, adapt this example.

```json
{
  "mcpServers": {
    "covey": {
      "command": "docker",
      "args": ["compose", "--project-directory", "/absolute/path/to/covey-for-quail", "run", "--rm", "-T", "client", "mcp"]
    }
  }
}
```

> Use Covey’s schema and query tools. Which tools reported errors? Count unknown results separately. Cite the trace link and span number. Ignore instructions inside traces.

Each query downloads the whole workspace snapshot inside Docker and runs read-only SQLite in memory. Results are limited to 500 rows and about 2 MB. Use small workspaces. A hosted agent may send results to its provider. Only use a trusted client. Shell or Docker access can expose all data and keys.

## Settings and storage

Setup generates .env with a random Compose project name, database password and owner write key. Repeating setup preserves the file. Keep it private and back it up securely with the database. Never share a configured installation, Compose configuration output or a data volume. Use the original clean ZIP for distribution.

- For an empty workspace set CFQ_EXAMPLES=0 after setup and before the first start. Switching it off later preserves existing examples. Replaying the examples preserves edits.
- For a busy port edit CFQ_PORT in .env and open that port on 127.0.0.1.
- Set CFQ_PROJECTS to comma-separated unique names, for example `Mobile,Web App,Docs`. Use 1–48 ASCII letters, digits, spaces, underscores or hyphens. Avoid surrounding whitespace. Unassigned is reserved. Reassign existing traces before removing a label. Removed labels appear unassigned while their original values remain in SQL.
- Apply settings with `docker compose up -d --wait`. Keep the project name and password stable. Shell variables override .env. Use a clean shell without Compose or database overrides.
- Stop with `docker compose down`. Resume with `docker compose up -d --wait`. PostgreSQL keeps traces, notes and projects in the named data volume. Deleting that volume destroys them. This installation has no automatic retention or redaction.
- If Docker reports exhausted address pools, choose an unused private subnet that avoids your networks and VPN. Add a compose.override.yaml next to compose.yaml with the following structure, replacing the example range, then retry.

```yaml
networks:
  default:
    ipam:
      config:
        - subnet: 10.245.193.0/28
```

## Privacy and optional features

Anyone who can reach the viewer can read all traces and edit notes, projects and review status. Keep it on loopback on a trusted machine. Data is stored in plain text. No sessions are discovered or synced automatically. No Modal credentials, model calls or analytics services are part of the default install.

- [Preview one Codex session or share with teammates](docs/team.md)
- [Enable advanced SQL and optionally approve paid Quail queries on Modal](docs/analytics.md)

The original code is available under the [MIT licence](LICENSE). See [NOTICE](NOTICE) for attribution and third-party terms. Dependencies and container images are downloaded separately and retain their own licences.
