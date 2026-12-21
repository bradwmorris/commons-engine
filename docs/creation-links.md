# Codex creation links

An agent creating an object with `POST /objects` receives a one-time
`creation_receipt` when the overlay supports the `created` relation.
Preserve the full JSON result in the tool output. Reads and idempotent
retries omit this receipt. Reuse the same key after an uncertain write.

For a CLI save, supply the connected overlay’s stable workspace ID and a
unique key for the intended operation.

```sh
python covey.py create object.json --workspace "$WORKSPACE_ID" --key "$REQUEST_KEY"
```

The CLI reads `CODEX_THREAD_ID` in the calling process. The MCP server uses
only per-call `_meta.threadId` with a verified `ENGINE_GUIDE_ROOT`.
A trusted caller can also send the canonical UUID in
`X-Commons-Codex-Thread` with the matching `X-Commons-Codex-Store`.
Only forward these values from the host session routed to this installation.
Do not derive them from model arguments, search results or timestamps.

The server records the origin on the creation change and links the matching
Codex run immediately. For a future run, it queues the object in the same
transaction. A matching captured save result upgrades the link to the result
event. Without a caller ID the full first-save receipt must arrive through
sync before the server can create a link. A truncated or missing receipt
cannot establish the exact event.

By default the agent writer and capture contributor use the same identity.
For a dedicated collector, set the API’s private `ENGINE_CAPTURE_BINDING`
JSON with `store` matching the overlay workspace ID, `owner_id` identifying
the collector and `writer_id` identifying its agent writer. This does not
issue credentials or change scopes. Keep these settings out of version control.

To check a real save, compare the returned ID and the result event against
the `created` link from both objects. Verify that the run contributor and
run ID belong to the originating session. Repeat sync and verify that the
link count stays at one.

Run the read-only check from the repository root with a connected read key
and an existing native creation receipt.

```sh
python -m tests.verify_creation "$WORKSPACE_ID" "$THREAD_ID" "$OBJECT_ID"
```
