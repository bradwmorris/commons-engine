# Commons Engine · Optional analytics

For the native `analyse` tool, use the [owner setup and policy guide](site/modal.mdx). Local previews work with the standard Engine image. The steps below are for the separate, advanced SQL interface.

The standard installation has no Modal connection. For advanced SQL or AI previews use a trusted owner account on Mac or Linux with Python 3.12. Start from the extracted folder after the standard setup. The override exposes Postgres on loopback, default 15432. Set CFQ_DB_PORT in .env if occupied. Keep using both files while this option is active. Return to the base configuration with docker compose up -d --wait.

```sh
docker compose -f compose.yaml -f compose.analytics.yaml up -d --wait
python3.12 -m venv .venv
.venv/bin/python -m pip install -r server/requirements-analytics.txt
.venv/bin/python -m server.analytics query 'SELECT count(*) AS n FROM traces'
.venv/bin/python -m server.analytics query --dry-run "SELECT trace_id FROM messages WHERE AI.IF(PROMPT('Is this about tests? {0}', content))"
```

Set COVEY_URL to the viewer URL if you changed ports. The optional stdio command is .venv/bin/python -m server.analytics mcp with this directory as cwd. It uses the database owner in a read-only transaction. Never grant untrusted agents access to the shell, Docker, .env, jobs or Modal credentials. No network MCP listener is required. Use a separate private directory for each installation.

Omit project for the workspace. Use --project with a configured name or Unassigned to filter. A dry run creates an inspectable local AI preview that cannot be approved. Rerun without --dry-run for a new frozen selection awaiting approval. MCP exposes schema, query, query_status and cancel_query. Only the owner CLI can approve. Anyone with equivalent shell access can act as the owner.

## Owner workflow

Keep previews private. Inspect all rows, generated SQL, model and estimated cost. Check permission for every item, including embedded credentials and other people’s data. Cancel if unsure. Replace QUERY_ID and DIGEST with the returned values.

```sh
.venv/bin/python -m server.analytics inspect QUERY_ID
.venv/bin/python -m server.analytics cancel QUERY_ID
```

### Paid steps

Use your own authenticated Modal workspace. Check for an existing `commons-engine-quail` app and `commons-engine-quail-cache` volume first. If either exists, choose a new `ENGINE_MODAL_APP` name in both the deployment and the local client.

After reviewing provider terms and costs, activate your virtual environment. Copy only the worker into an empty directory. Keep installation settings, job files and traces out of the upload.

```sh
. .venv/bin/activate
worker_dir=$(mktemp -d)
cp server/quail_worker.py "$worker_dir/"
(cd "$worker_dir" && modal deploy quail_worker.py)
```

If an older Modal workspace rejects the image builder version, retry from the same clean directory with the newer builder.

```sh
(cd "$worker_dir" && MODAL_IMAGE_BUILDER_VERSION=2025.06 modal deploy quail_worker.py)
```

The worker pins quail-engine 0.2.0 with the compatibility fix credited in NOTICE.

From the original installation, approve only a reviewed pending selection. This sends selected data to Modal and can incur GPU charges.

```sh
.venv/bin/python -m server.analytics approve QUERY_ID DIGEST
.venv/bin/python -m server.analytics status QUERY_ID
```

The owner can add --plan-only to approve to obtain Quail's actual plan before inference. Even planning on Modal uploads the sample and can incur charges. Poll status until awaiting_approval returns with the plan. Then approve without the flag to execute. Do not submit again if the state is submitting. Reconcile uncertain submissions in Modal first. Query IDs are local. Results remain available after client reconnection.

Set ENGINE_MODAL_APP to a deployment-specific name in both the worker deployment and local owner client before creating a separate instance. The volume name follows the app name. Keep each installation and its .jobs directory separate.

## Adapting inference locally

Local generation is an unsupported extension. To experiment, implement the input and output contract in server/quail_worker.py with a local Quail-compatible backend. Replace the Modal submission and polling calls in an isolated copy of server/analytics.py. Keep the preview, checks, row IDs and local join. Verify with fictional rows before using private data. The standard client has no switch to route paid calls locally.

## What runs where

Postgres executes fixed, parameterized reads for selected columns, workspace and optional project. DataFusion runs the user's SELECT locally. The views are traces, notes, messages, spans, tool_calls, tool_results, user_turns, user_replies, agent_replies and last_replies. Reply views pair adjacent messages after omitting tools. Last replies use the final assistant message.

Use user_turns for every user message, including opening and consecutive turns. It carries the same trace and event fields as messages. The content column retains the raw message. The turn_text column includes the most recent preceding assistant message in that trace when available, then the full current user input. For an unambiguous realtime envelope, it keeps the input and drops transcript history. Ambiguous or malformed wrappers stay intact. User roles can include machine-generated text.

Scope the full period in one SQL query using the message timestamp and the requested time zone. Check coverage locally, including missing timestamps. AI queries support one view, one non-null text column and up to eight AI calls. Combine AI.IF predicates with AND and project AI.CLASSIFY, AI.SCORE, AI.EXTRACT or AI.MAP alongside explicit columns. A projected CASE can guard AI.MAP with an AI.CLASSIFY equality test. MAP allows 1–128 generated tokens. Joins and CTEs are available for local SQL. LIMIT after AI applies to the final result only.

The preview and submission both enforce default limits of 5,000 input rows, 8 MiB encoded upload and approximately 500,000 text tokens. Configure ENGINE_MAX_ROWS, ENGINE_MAX_BYTES and ENGINE_MAX_TEXT_TOKENS to lower those limits. Narrow the input SQL when a selection exceeds them. The owner client rereads the selection before submission and final joins. A changed selection requires another preview. Available memory, disk, model context and timeouts still constrain execution. Aggregate in SQL when a summary is sufficient for the client. matched_rows counts all worker matches before final SQL. The separate evidence preview contains at most 20 of those matches.

Quail receives generated SQL, sequential IDs and selected text. IDs, link, project and turn stay local unless included in the text itself. Returned judgments are joined locally before aggregation. Verify inferred counts with human labels before relying on them.

One H100 per model configuration, no minimum replicas, 60 seconds of idle time, 600 seconds per execution, zero configured retries. Pick one COVEY_MODEL for the server and CLI, either qwen3.8-27b-fp8 (default) or qwen3-4b-fp8. The Modal volume caches model files and kernels. A cold start can take several minutes.

The local token estimate uses UTF-8 bytes divided by four, excluding prompt overhead. The admission check compares 660 GPU seconds at COVEY_H100_USD_SECOND (default 0.001192) with COVEY_QUERY_BUDGET_USD (default 1). It excludes startup, CPU, storage and other charges. It cannot cap the bill. COVEY_MAX_SECONDS can shorten the polling deadline. Only active polling enforces a shorter deadline. Check Modal for actual spend.

Local jobs live under .jobs by default. Pending previews expire after 30 minutes. Polling a completed, expired or cancelled job removes the frozen Arrow file. Unpolled files and saved SQL, results and evidence persist on disk. The digest prevents input changes. It cannot authenticate a person with the same shell or filesystem access. Isolate owner credentials if agents are untrusted.

