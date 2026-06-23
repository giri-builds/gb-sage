# gb-sage

Local-first RAG chatbot + scheduled newsletter agent over personal engineering knowledge bases. Built as an interview-prep tool with grounded, cited answers and as a portfolio artifact for an AI Engineer transition.

## Status

v1 in progress. Milestone tracker:

- [x] M1 — skeleton + `sage doctor`
- [x] M2 — ingest pipeline → Qdrant
- [x] M3 — RAG chat CLI with citations
- [x] M4 — observability (OTel + LGTM stack)
- [x] M5 — guardrails (prompt-injection, PII, grounding, secrets, rate-limit)
- [x] M6 — interview surfaces (`sage quiz`, `sage verify`, journal)
- [x] M7 — newsletter agent (Gmail → classify → dedup → `pending/`)
- [x] M8 — launchd schedule
- [x] M9 — AI code review workflow (GHA)

## Quickstart

```bash
# Install dependencies (use --extra dev for tests)
uv sync --extra dev

# Bring up local services
docker compose up -d

# Install Ollama and pull the default model (one-time)
brew install ollama
brew services start ollama
ollama pull llama3.1:8b

# Verify environment
uv run sage doctor
```

## Daily workflow

```bash
uv run sage chat "what trade-offs does MMR reranking introduce?"
uv run sage quiz --kb ai --topic "RAG evaluation" --n 5 --mode socratic
uv run sage verify "How does Kafka guarantee exactly-once?" --my-answer "..."
uv run sage journal review --since 30d
uv run sage agent run --since 1d            # M7 once OAuth is set up
```

## Gmail OAuth setup (one-time, needed for `sage agent run`)

1. **Enable Gmail API in Google Cloud:**
   - Go to https://console.cloud.google.com → create or select a project.
   - APIs & Services → Library → enable "Gmail API".
2. **Create an OAuth Desktop client:**
   - APIs & Services → Credentials → "Create credentials" → "OAuth client ID".
   - Application type: **Desktop app**. Download the JSON.
3. **Drop the JSON in the project:**
   ```bash
   mv ~/Downloads/client_secret_*.json secrets/credentials.json
   ```
4. **Run the OAuth flow** (opens a browser, requests `gmail.readonly` only):
   ```bash
   uv run sage agent auth
   ```
   Token is cached at `secrets/token.json`. Refreshes automatically.
5. **Recommended: tag interesting emails in Gmail** with a label such as `Notes`, then ensure `.env` matches:
   ```
   GMAIL_QUERY=label:Notes
   ```
   For nested labels use a slash (`label:Personal/Notes`). Without a label filter the agent fetches everything in the time window — noisier and slower. Don't include `newer_than:` in `GMAIL_QUERY`; the CLI's `--since` flag adds it automatically.

## Daily agent flow

```
Gmail (read-only, label:newsletters newer_than:Nd)
  ↓
secrets scanner (drops message on AWS/GitHub/etc. key match — blocks before any LLM call)
  ↓
HTML → markdown extractor (BeautifulSoup + markdownify; strips tracking pixels and UTM params)
  ↓
LLM classifier → {kb: ai|platform|data|none, relevance, interview_value, signals, reason}
  ↓
Qdrant similarity check → verdict: duplicate (drop) | merge (write to _merge/) | new
  ↓
write to pending/<YYYY-MM-DD>/<kb>/ with full frontmatter
  ↓
audit jsonl row in pending/<YYYY-MM-DD>/_audit.jsonl
```

You manually review `pending/` and merge accepted entries into the actual KB repos. The agent never writes to the KB repos directly.

## Architecture

- **LLM:** Ollama (local), `llama3.1:8b` default (instruct-tuned). Pluggable `LLMProvider` ABC for Claude/OpenAI later.
- **Embeddings:** `sentence-transformers` `BAAI/bge-small-en-v1.5` (384-dim, runs on Apple Silicon).
- **Vector store:** Qdrant in Docker, one collection per KB (`kb_ai`, `kb_platform`, `kb_data`).
- **Email:** Gmail API, `gmail.readonly` scope.
- **Scheduler:** macOS `launchd` plist, daily 06:00 (M8).
- **Observability:** OpenTelemetry SDK → OTel Collector → Grafana + Prometheus + Loki + Tempo, all on `127.0.0.1`.
- **Security:** prompt-injection defense, PII redaction, citation grounding, secrets scanner on newsletter HTML, rate limit, all services bound to `127.0.0.1`.

## Knowledge bases indexed

- `/Users/1067761/giri-builds/ai-engineering`
- `/Users/1067761/giri-builds/platform-engineering`
- `/Users/1067761/giri-builds/data-engineering`

## Layout

```
src/sage/
├── cli.py              # Typer entry
├── config.py           # pydantic-settings
├── _doctor.py          # environment health checks
├── llm.py              # LLMProvider ABC + OllamaProvider
├── ingest/             # loader, chunker, embedder, indexer
├── rag/                # retriever, prompt, chat
├── interview/          # quiz, verify, journal
├── agent/              # gmail_client, extractor, classifier, dedup, writer, pipeline
├── guardrails/         # prompt_injection, pii, grounding, secrets, ratelimit
└── obs/                # otel, metrics
```

## Daily schedule (launchd)

The agent runs every morning at 06:00 via macOS `launchd`. If the Mac is asleep at the trigger, launchd fires the job at next wake.

```bash
# Install (idempotent — re-run after editing the plist)
bash launchd/install.sh

# Verify it loaded
launchctl list | grep sage           # expect: <pid>  0  com.giri.sage.newsletter

# Trigger immediately (don't wait for 06:00)
launchctl start com.giri.sage.newsletter

# Watch logs
tail -f ~/Library/Logs/sage/agent.log    # stdout
tail -f ~/Library/Logs/sage/agent.err    # stderr (errors)

# Uninstall
bash launchd/install.sh uninstall
```

**Notes**
- The agent uses an in-process Python interpreter (uv) — no shell environment, so `launchd/sage-agent-daily.sh` sets `PATH` explicitly and sources `.env`. If you install Ollama / uv to a non-standard location, edit the wrapper.
- Logs grow ~5–20 KB per run. Manual cleanup when needed: `find ~/Library/Logs/sage/ -mtime +90 -delete`.
- Structured logs (with span context) flow through OTel to Loki; the plain log file is just stdout/stderr capture for debugging.
- Pre-flight: the wrapper does NOT run `sage doctor` first — if Qdrant or Ollama is down, the agent will fail loudly and the next morning's run will retry. Add `uv run sage doctor || exit 1` to the wrapper if you want hard pre-checks.

## AI code review (GitHub Actions)

Three-pass automated PR review (security → architect → tech-lead synthesis) using Gemini Flash, ported from the naa-JourneyS pattern. Triggers on every PR to `main`, on `/review` comments, and on manual `workflow_dispatch`.

**One-time setup**

1. Push gb-sage to GitHub if you haven't already. The repo can be private.
2. Get a Gemini API key at https://aistudio.google.com/app/apikey (free tier is enough for personal-project review volume).
3. Add it as a repo secret:
   - Repo settings → Secrets and variables → Actions → New repository secret.
   - Name: `GEMINI_API_KEY`. Value: your key.
   - (Optional) `GEMINI_MODELS` to override the model chain. Default is `gemini-2.5-flash`. You can set `gemini-2.5-pro,gemini-2.5-flash` to try Pro first with Flash fallback.
4. Verify branch protection allows the workflow's `pull-requests: write` permission (default for private repos).

**How it works**

- Pass 1 (`persona-security.md`) and Pass 2 (`persona-architect.md`) run **in parallel** — separate Gemini calls, separate findings JSON.
- Pass 3 (`persona-lead.md`) receives both findings sets and synthesizes one ranked, deduped review with verdict (`APPROVE` / `COMMENT` / `REQUEST_CHANGES`).
- Before posting, the orchestrator strips findings that look hallucinated:
  - No backtick-quoted snippet from the NEW-side diff text.
  - Speculative phrases ("could lead to", "if not implemented", "appears to be", etc.).
  - "Missing X" claims without an explicit line citation.
  - `line:1–5` references with no import/export/env context.
  - Inline-comment lines outside the changed hunks (those are moved to the review body instead, since posting them would 422 the whole review).
- A truncation banner is added if the diff exceeds 200K chars.
- PRs > 100K total lines are skipped with an explanatory comment.

**Customizing the persona**

The personas + stack rules live in `.github/ai-review/`:

- `persona-security.md` — what counts as security/correctness defects, plus 12 gb-sage-specific patterns (guardrail bypass, OAuth scope creep, localhost regressions, etc.).
- `persona-architect.md` — 16 gb-sage-specific architecture patterns (LLMProvider abuse, missing OTel spans, Qdrant payload drift, etc.).
- `persona-lead.md` — synthesis-only persona; verbatim from the upstream pattern.
- `stack-rules.md` — forbidden patterns + required patterns + naming conventions, calibrated to the gb-sage stack.

After editing any of these, the next PR review picks up the change automatically — no rebuild needed.

**Manual trigger**

```bash
# Trigger a review on a specific PR from the GitHub UI:
#   Actions → "AI Review" → Run workflow → Enter PR number

# Or comment on the PR:
/review
```

**Cost** — Gemini Flash free tier covers ~1500 requests/day. Each PR review costs 3 calls (security + architect + lead). Comfortable headroom for personal-project volume.
