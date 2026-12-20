# Optional semantic search

Use Python 3.12 or newer. Ordinary search works without a model. Semantic search uses local Ollama with Google's EmbeddingGemma 2 text-only model. Provision the model once following its license. No model weights are shipped here.

On a private machine with Ollama running, use the following commands in the same environment as the Engine server, with the same PostgreSQL settings and a private, writable ENGINE_FILES directory dedicated to this installation.

```sh
ollama pull embeddinggemma-2:270m-q8_0-text
export ENGINE_OLLAMA_URL=http://127.0.0.1:11434
python -m server.semantic rebuild
```

Set the same variable before starting the server. For containers use a private Ollama service at http://ollama:11434, with no published ports. The alternate loopback port 21434 supports a second local instance. Keep Ollama private. Only enable it if everyone in this workspace may send the indexed material to this service. Requests contain text. No paid inference or cloud embedding endpoint is required.

Rebuild after imports or edits. The disposable search.sqlite cache contains vectors and identifiers. Do not share it or reuse it across databases. It covers visible titles, descriptions, bodies, conversation messages and current complete UTF-8 text attachments marked with a text media type. Tool payloads, standalone background jobs and binary files are excluded. Each 1,200-character passage receives a 768-dimensional vector. The optional cache uses exact cosine ranking, suited to smaller installations. Keyword search remains available if the cache is missing or the service is unavailable. A rebuild replaces the cache atomically. Results require a matching visible record and revision. Remove the cache when restoring an older database and rebuild before enabling semantic search.
