# Optional semantic search

Use Python 3.12 or newer. Ordinary search works without a model. Semantic search uses local Ollama with Google's EmbeddingGemma 2 text-only model. Provision the model once following its license. No model weights are shipped here.

On a private machine with Ollama running, use the following commands in the same environment as the Engine server, with the same PostgreSQL settings and a private, writable ENGINE_FILES directory dedicated to this installation.

```sh
ollama pull embeddinggemma-2:270m-q8_0-text
export ENGINE_OLLAMA_URL=http://127.0.0.1:11434
python -m server.semantic rebuild
```

Set the same variable before starting the server.

## Docker Compose

For the standard installation, add this service to a private `compose.override.yaml`. Merge it with any overrides you use already. Leave Ollama’s ports unpublished.

```yaml
services:
  ollama:
    image: ollama/ollama
    volumes:
      - models:/root/.ollama
volumes:
  models:
```

Set `ENGINE_OLLAMA_URL=http://ollama:11434` in your private `.env`. Only enable this if the service may receive workspace text.

```sh
docker compose up -d ollama
docker compose exec ollama ollama pull embeddinggemma-2:270m-q8_0-text
docker compose up -d --wait api
docker compose exec api python -m server.semantic rebuild
```

## Keeping the index current

Rebuild after imports or edits. The disposable search.sqlite cache contains vectors and identifiers. Do not share it or reuse it across databases. It covers visible titles, descriptions, bodies, conversation messages and current complete UTF-8 text attachments marked with a text media type. Tool payloads, standalone background jobs and binary files are excluded. Each 1,200-character passage receives a 768-dimensional vector. The optional cache uses exact cosine ranking, suited to smaller installations. Keyword search remains available if the cache is missing or the service is unavailable. A rebuild replaces the cache atomically. Results require a matching visible record and revision. Remove the cache when restoring an older database and rebuild before enabling semantic search.
