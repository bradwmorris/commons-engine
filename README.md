# Commons Engine

A shared memory for you and your agents. Run it yourself.

[Get started](https://commons-engine.mintlify.site/setup) · [Connect an agent](https://commons-engine.mintlify.site/connect) · [Read the docs](https://commons-engine.mintlify.site/)

Most of what an agent learns while working with you stays in the conversation. The next agent often starts from scratch.

Commons keeps the trace. You can open a conversation, follow a tool call to its result and link a note to that exact moment. A different agent can pick up the note and check the work behind it.

![Claude Code, Codex, Hermes and Pi share context through MCP and use the overlay’s skills, tools and workflows. Qwen on Modal is optional.](docs/engine.png)

## Quick start

Use Git and Docker Compose v2. For an existing Covey installation, read the [upgrade guide](docs/upgrade.md) first.

```sh
git clone https://github.com/bradwmorris/commons-engine.git
cd commons-engine
docker compose run --rm setup
docker compose up -d --build --wait
docker compose ps
```

Open [Commons](http://127.0.0.1:8787). Search for **Missing route**. Expand the failed tool result and choose **Add linked note**. Follow the link under **Connections** back to the span.

Setup creates a private `.env`. To skip the four example conversations, set `CFQ_EXAMPLES=0` after setup and before the first start. Your own sessions stay out until you [choose what to import](https://commons-engine.mintlify.site/capture).

**Keep the app private.** The browser opens as the owner without a sign-in. Anyone who can reach the local port has owner access. Give agents individual keys. All readers can see the whole workspace. Use separate installations for groups that need separate access.

## Make it yours

Ask your coding agent to set up a separate overlay. Give it this prompt from the Engine checkout.

> Run `python3 scripts/overlay.py init ../my-overlay` once. Read the new folder’s AGENTS.md. Set the name to Field Lab, add Experiments with a question and a non-negative sample size, and try the example Tasks page. Change only my overlay. Check it and show me a disposable preview before applying anything.

The helper needs Python 3.11 or later. The [overlay guide](docs/team.md#change-the-overlay) covers preview, activation, rollback and upgrades. Without an overlay, the standard UI works as installed.

- [Customise the overlay](https://commons-engine.mintlify.site/customisation) with your projects, record types, skills and workflows.
- [Explore the schema](https://commons-engine.mintlify.site/ontology). PostgreSQL holds the records. A local volume holds the files.
- [Find related work](https://commons-engine.mintlify.site/search) with Google's EmbeddingGemma running locally.
- [Count and filter traces locally](https://commons-engine.mintlify.site/analytics). For the same question across many messages, ask your agent to [preview an analysis](https://commons-engine.mintlify.site/modal). Running Qwen through Quail on Modal is optional and can incur charges.

The base install needs no model account or GPU. See the [offline guides](docs/) for setup details and recovery.

Commons Engine is a product by [Undo Human](https://undohuman.com).

Built on Covey for Quail. Thanks to Shreya Shankar and the Quail project. [MIT licence](LICENSE) · [Attribution](NOTICE)
