# Covey for Quail · Import and team access

## Import a single file

Use a private shell in the extracted folder. Choose a static, reviewed copy of one Codex JSONL session. The following POSIX commands pass just that file through stdin. Preview first. No write key is passed to the preview client.

```sh
docker compose run --rm -T client sync codex - < session.jsonl
```

Read the complete normalized output. Prompts, paths, tool arguments and outputs may contain secrets or other people's data. The adapter can omit unsupported events, reasoning and media, flatten branches and retain machine-generated user messages. It cannot guarantee redaction. Keep the file unchanged. Only send when authorised to share every visible field with the entire workspace.

For the owner of the generated installation, use the first write entry in .env. Keep owner first when adding teammates. Disable shell tracing. This command sends to your local Docker installation.

```sh
CFQ_IMPORT_KEY=$(sed -n 's/^CFQ_KEYS=team:owner:write:\([^,]*\).*/\1/p' .env) \
  docker compose run --rm -T importer sync codex - --send < session.jsonl
```

Refresh the viewer. Exact retries append zero spans. Changed history can conflict. Requests are limited to 8 MiB. Use pi or claude in place of codex for their supported JSONL formats. There is no background capture.

## Trusted collaborators

Everyone with a tunnel can read the entire workspace and edit reviews. Projects are filters. Give access only to trusted collaborators. Keep the service private. Use an authenticated, restricted SSH tunnel with local forwarding, for example `ssh -N -L 8787:127.0.0.1:8787 user@host`. Change the right port to match the host. Never expose Postgres or the API publicly.

For each writer generate a distinct key in a private terminal using `docker compose run --rm --entrypoint python client -c "import secrets; print(secrets.token_hex(32))"`. Append `,team:casey:write:HEXKEY` to CFQ_KEYS in .env, replacing casey with a unique simple handle and HEXKEY with that key. Reserve alice and bob for examples. Apply with `docker compose up -d --wait`. Give each person only their own key via a secure channel. Remove their entry and recreate the API to revoke writes. Revoke tunnel access separately.

Teammates with Python 3.11+ can use covey.py and adapters.py from a clean ZIP through their local tunnel. Preview with `python3 covey.py sync codex session.jsonl`. After review, supply COVEY_WRITE_KEY privately in the environment and use the same command with --send. Unset the key afterwards. The default local tunnel address is http://127.0.0.1:8787. Use `python3 covey.py mcp` for read-only stdio tools without a write key.
