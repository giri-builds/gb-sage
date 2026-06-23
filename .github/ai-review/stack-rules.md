# Stack Rules — gb-sage

Local-first RAG chatbot + scheduled newsletter agent over personal
engineering knowledge bases. Calibrate severity against these rules.

## Stack one-liner

Python 3.11 + uv. Typer CLI. Pluggable `LLMProvider` ABC; v1 default is
`OllamaProvider` (local Ollama at `http://127.0.0.1:11434`,
`llama3.1:8b`). Embeddings via `sentence-transformers` (`BAAI/bge-small-en-v1.5`,
384-dim). Qdrant in Docker, one collection per KB (`kb_ai`, `kb_platform`,
`kb_data`). Gmail API with `gmail.readonly` scope. macOS `launchd` for daily
scheduling. OpenTelemetry SDK → OTel Collector → Grafana + Prometheus + Loki +
Tempo. All services bind to `127.0.0.1` only. Zero npm deps in the AI review
tooling itself — uses native fetch + `npx -y tsx`.

## Forbidden patterns

- Hardcoded API keys / OAuth tokens in source. Anything matching `gsk_`,
  `sk-`, `sk-ant-`, `ghp_`, `xox[baprs]-`, `AKIA`, `glpat-`, or a literal
  Bearer string assigned to a config field is BLOCKING.
- Committing `secrets/credentials.json` or `secrets/token.json`. The
  `secrets/` folder is gitignored (`.gitignore:14`); a PR adding those
  files anywhere else is BLOCKING.
- Exposing services beyond `127.0.0.1`. Every port in `docker-compose.yml`
  is published as `127.0.0.1:<port>:<port>`. A change to `<port>:<port>`
  (or `0.0.0.0`) is BLOCKING.
- Bypassing or removing guardrail calls in `src/sage/rag/chat.py:ask()`.
  The order is `ratelimit → prompt_injection → retrieve → llm → pii →
  grounding`. Removing any of these is BLOCKING.
- Skipping or reordering the `secrets.scan` call in
  `src/sage/agent/pipeline.py` so newsletter HTML reaches the LLM
  without a credential scan first. BLOCKING.
- Expanding Gmail OAuth scope beyond `gmail.readonly` (in
  `src/sage/agent/gmail_client.py:SCOPES`). BLOCKING.
- Direct LLM HTTP call (`httpx.post` to api.anthropic.com / api.openai.com
  / api.groq.com / generativelanguage.googleapis.com) from anywhere except
  the corresponding `LLMProvider` subclass in `src/sage/llm.py`. BLOCKING.
- Direct file writes from `src/sage/agent/` outside `settings.pending_dir`.
  The agent never writes into `/Users/.../{ai,platform,data}-engineering/`
  — that's the manual-merge boundary. BLOCKING.
- Hardcoded `/Users/1067761/...` paths in source code. Use `settings.*`
  (which reads `pydantic-settings` env). IMPORTANT.
- Tests that require a real running Qdrant or Ollama. The pipeline tests
  use `FakeGmailClient` + stub LLM + stub Qdrant. New tests should follow
  the same dependency-injection pattern. IMPORTANT.
- Skipping git hooks (`--no-verify`) in any included scripts. Doesn't
  apply to the AI review workflow itself but flag any scripts that do.
- Adding new public surfaces (HTTP routes, MCP servers) without rate
  limiting and input length caps. v1 has no HTTP server; if v2 introduces
  one, this rule activates.

## Required patterns

- LLM calls go through `get_llm_provider()` (`src/sage/llm.py`).
  Don't import a provider class directly in business code; accept an
  injected `LLMProvider` for testability.
- Every `ingest` / `rag` / `agent` / `interview` operation wraps work in
  `with span("layer.action", ...)` from `src/sage/obs/otel.py`. New
  operations in those layers MUST add a span — the Tempo trace tree
  is the operational surface.
- Every guardrail block emits `metrics.guardrail_blocks().add(1,
  {"guardrail": ..., "reason": ...})`. Every agent decision emits
  `metrics.agent_messages().add(1, {"outcome": ...})`. New guardrails /
  outcomes need the analogous metric call.
- All external HTTP (`httpx.post`) calls have an explicit `timeout=`.
  `LLM_TIMEOUT` env (default 60) is the established pattern in
  `src/sage/llm.py`.
- Qdrant point IDs derive from `(kb, path, chunk_index)` via
  `indexer.py:_point_id` so re-ingesting the same content is idempotent.
  Don't introduce other ID derivations.
- The `frontmatter` dict in `agent/writer.py` is the contract for what
  ends up in `pending/<date>/<kb>/*.md` and gets parsed when the user
  manually merges into the KB repos. New keys are fine; renaming/removing
  existing ones is IMPORTANT.
- New CLI commands are registered via `@app.command()` or `add_typer(...)`
  in `src/sage/cli.py` so Typer auto-builds help.
- New unit tests live under `tests/unit/`; agent integration tests with
  fakes live under `tests/agent/`. Both work without Qdrant/Ollama running.

## Naming conventions

- Python: snake_case for functions/variables, PascalCase for classes
  (`OllamaProvider`, `RealGmailClient`, `FakeGmailClient`).
- Env vars: SCREAMING_SNAKE_CASE; defaults defined as fields in
  `src/sage/config.py:Settings` (pydantic-settings reads `.env`).
- Module names: short and singular (`agent`, `interview`, `guardrails`),
  matching the Typer subcommand groups.
- Metric names: `sage_<area>_<thing>_<unit>` (e.g. `sage_llm_tokens_total`,
  `sage_retrieve_top_score`).

## Anti-patterns specific to this stack

- **Embedder reload on every call**: `ingest/embedder.py:get_model` is
  `@lru_cache(maxsize=1)`d. Calling `SentenceTransformer(...)` inline
  anywhere else re-pays a ~3s load. IMPORTANT.
- **Qdrant payload key drift**: `indexer.py` writes
  `kb / path / rel_path / title / heading / chunk_index / text /
  content_sha256`. Retriever (`rag/retriever.py`) and dedup
  (`agent/dedup.py`) read these. Renaming a key in the writer without
  updating both readers is BLOCKING.
- **Embedding dim mismatch**: `settings.embedding_dim = 384` is paired
  with `BAAI/bge-small-en-v1.5`. Changing the model without updating the
  dim AND running `sage ingest --rebuild` is BLOCKING.
- **launchd PATH stripping**: `launchd/sage-agent-daily.sh` exports an
  explicit PATH because launchd does NOT inherit your shell env. Removing
  or shortening that PATH breaks the daily run.
- **In-process rate limit assumption**: `guardrails/ratelimit.py` keeps
  bucket state in a module dict. v1 is single-process CLI — fine. If the
  agent or chat path becomes multi-process (workers, pre-fork), the
  limiter must be shared (Redis / file lock).
- **Tests that hit real services**: pipeline tests use
  `FakeGmailClient`, stub LLM, stub Qdrant. New tests reaching real
  services flake in CI without docker-compose primed. Dependency-injection
  is the established pattern.

## Out-of-scope for review

- `pending/` content — the newsletter agent's review queue, manually
  curated. Excluded by the loader.
- `secrets/` content — OAuth tokens. Excluded by the loader. (A PR
  *adding* a tracked file under `secrets/` is still BLOCKING per the
  forbidden-patterns list above.)
- `data/` — Docker volume mounts for Qdrant / Prometheus / Loki / Tempo
  / Grafana. Excluded by the loader; runtime state, not code.
- `*.md` content under `docs/` (none today). Loader excludes; doc churn
  is reviewed by the human reviewer, not the LLM.
- The 79-test fixture data (`tests/agent/fixtures/`, `tests/.../*.jsonl`).
  If a fixture changes meaningfully, the calling test should change too —
  that's the signal.
