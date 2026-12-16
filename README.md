# Obsidian RAG Chat

Ask questions about your Obsidian notes in English, Korean or Japanese. Select a citation to read the original passage alongside the answer. The app runs on your computer and uses OpenAI to generate answers in both keyword and hybrid search modes.

[English](README.md) | [한국어](README_KO.md) | [日本語](README_日本語.md)

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Docker](https://img.shields.io/badge/docker-%230db7ed.svg?logo=docker&logoColor=white)](https://www.docker.com/)
[![FastAPI](https://img.shields.io/badge/FastAPI-005571?logo=fastapi)](https://fastapi.tiangolo.com/)
[![CI](https://github.com/wonhongChang/ObsidianRagChat/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/wonhongChang/ObsidianRagChat/actions/workflows/ci.yml)

[Demo](#demo) · [Architecture](#architecture) · [Verification](#verification) · [Quick Start](#quick-start) · [Usage](#usage)

## Demo

The meeting notes mention both June 10 and June 17. Which date should go in the launch announcement? Select `[1]` in the answer to read the passage confirming the change without leaving the chat.

![The room booking app launches on June 17 at 10 a.m. The expanded note shows the original June 10 plan.](assets/screenshots/demo-en-answer.png)

### Why was it pushed back?

The follow-up doesn’t name the app. The chat uses the previous question to find a different note, `[2]`, about duplicate bookings on slow connections.

![The follow-up uses the previous question to find the duplicate booking issue and the need to retest.](assets/screenshots/demo-en-followup.png)

Each language uses six fictional notes. The demo replays real hybrid search results and model answers, including the original excerpts and a verified Redis cache hit. Times and token counts come from individual requests, not a benchmark.

<details>
<summary>Tag search, cached answer and start screen</summary>

### What needs testing before launch?

![A question filtered by #Meetings shows the checks for duplicate bookings and cancellations.](assets/screenshots/demo-en-tag.png)

### The same question in a new chat

With the same settings, Redis returned the original answer and sources without another model call.

![The launch date is unchanged and the response is marked Cached.](assets/screenshots/demo-en-cache.png)

### Start screen

![English start screen with a question about the last meeting.](assets/screenshots/demo-en.png)

Open `http://127.0.0.1:3000?lang=en` after starting the app. Append `&demo=answer`, `&demo=followup`, `&demo=tag` or `&demo=cache` to replay an example. Sending a new question uses your configured backend and may include the sample conversation.

</details>

## Architecture

![Obsidian RAG Chat architecture](assets/architecture/obsidian_rag_architecture_enterprise.png)

[Open the full-size diagram](assets/architecture/obsidian_rag_architecture_enterprise.svg)

The sync worker checks for changed notes on startup and waits ten minutes between runs. The web server checks Redis before searching. On a miss it searches the vault index and numbers the matching excerpts. The note limit counts files, not passages.

**How notes are split.** The hybrid index uses Markdown headings (levels 1–3) to split notes into sections. It can combine short sections at the same level. Long sections are split into chunks of up to 512 tokens with about 50 tokens of overlap, keeping Korean and Japanese characters intact.

**How evidence is selected.** Hybrid search keeps up to five distinct passages per selected note. If the initial search hits its limit, the app can reuse the query vector to look inside those notes for missing evidence without another embedding request.

| Search path | Which notes compete? |
|---|---|
| Keyword search (default) | Elasticsearch searches filenames and text, giving filenames triple weight. An optional tag filter narrows the search. No embedding key or Qdrant is needed. |
| Hybrid, no tag | Qdrant ranks passages by meaning. Elasticsearch supplies filename and folder candidates across pages. Reciprocal Rank Fusion (RRF) combines the two **note rankings**, not vector and full-text scores. A folder name is a hint, not a filter. |
| Hybrid, with tags | Elasticsearch lists every path matching at least one tag. Qdrant ranks passages only within that set, without a title boost. No matching paths means no query embedding. A filter error never widens the search to the whole vault. |

Most answers appear as the model writes them. For [simple price comparisons](tests/EVALUATION.md#price-comparisons), the app checks the sources, quantities, rates and one-time fees. In the two-quote example shown above, Python calculates both totals and the difference. For three or more quotes, it sorts them by total cost. If verification is inconclusive, the app may make a second model request for a regular answer using the full context.

<details>
<summary>Ranking rules, comparisons and additional evidence</summary>

**When a body match can move up.** For untagged hybrid requests of at least five notes, the app can make one extra Elasticsearch lookup. If the only body match or the leader by at least 30% is already a vector candidate below fifth place, it can move to fifth. The path and content hash must agree across indexes. The first four stay put. Single-fragment queries and failed lookups skip this body adjustment.

**Comparing two subjects.** For untagged hybrid requests of five or more notes without a clear body leader, only the last slot is reconsidered. If it repeats clues found in two earlier notes, a single candidate that adds a new clue about the other subject can replace it.

For explicit Korean comparisons such as `Atlas에서 구독 내역과 결제 내역을 각각 비교해 줘`, the app may also search the two subjects separately. All selected notes must be in the named folder. Only existing candidates in that folder compete. The split searches select a note; the original question still determines its supporting passages.

**Comparisons within a tag.** For hybrid requests of at least five notes, a question like `#Ops Compare production and staging timeout defaults` can bring in the missing side. The app protects a last note that already gives a quantity for a requested environment. A single candidate can replace it when the scores are close or when a table row matches the missing environment, field (or documented alias) and unit. The note limit and embedding request count stay the same.

For a standalone comparison of defaults, the app can place the two values and their source numbers next to each other in the model input. This adds some input tokens but keeps the original excerpts. The lookup is omitted when the match is ambiguous. For example, “no longer defaults to 5 ms” stays in the excerpt without a separate claim that the default is 5 ms.

**From passages to an answer.** The count limits notes, not passages. Hybrid search ignores tag-only opening blocks in multi-chunk notes with a known chunk count. When titles tie, up to two distinct passages per note help break the tie. Exact copies still share a result slot.

**Context limits.** Looking up more passages can add a Qdrant round trip. If that lookup fails, the original matches remain available. Multiple passages leave less room for surrounding text, so a distant exception may still be missing.

**Optional evidence.** Hybrid search can add one short passage (up to 128 tokens) from matches ranked 6–10 within a selected note. It must match two query terms and either have a heading that matches two terms or sit next to a primary match.

When the five primary matches miss a function's defaults, a table row or a parameter list, the app also checks the original vector hits for those structures. It can append one more whole chunk across all notes (up to 512 tokens, space permitting) without changing note order or making another request. The model is asked to cite each fact separately and to distinguish missing evidence in an excerpt from missing information in the full note.

</details>

## Verification

### From search to answer

The [24-question review](tests/EVALUATION.md#everyday-questions) used one vault of 36 fictional notes in three languages. For questions about changed plans, rental prices and other everyday decisions, we checked which notes the app found, whether the conclusion was right and whether the cited text supported the details.

### Before and after

The app puts the matching passage first when a note is long. When comparing settings, it can also pair values with their source numbers alongside the original excerpts if the mapping is clear.

| Check on synthetic notes | Before | After |
|---|---:|---:|
| [Known supporting sentence retained in the model input for a long note](tests/EVALUATION.md#context-retention-no-api-key) | 10/30 | 30/30 |
| [Correct comparison of settings with supporting citations, filtered by tag](tests/EVALUATION.md#paired-answer-review) | 5/18 | 18/18 |

You can [run the first check locally](#development-and-testing). The second result comes from testing six development examples in three languages. Each check isolates a specific change; neither measures accuracy across an entire vault.

[Unseen questions and selection criteria](tests/EVALUATION.md#unseen-questions) · [Answer detail and citation review](tests/EVALUATION.md#answer-fidelity)

## Tech Stack

| Role | Technology |
|------|------------|
| Frontend | React 19 + Vite 8.3.8 + TypeScript + Tailwind CSS v4 |
| API | FastAPI (Python 3.11+) |
| Vector DB | Qdrant (optional, hybrid mode) |
| Full-text Search | Elasticsearch 8.19.26 |
| Cache | Redis 7.2.17 (30 min TTL) |
| LLM | `gpt-6-luna` (server-selected, OpenAI Responses API) |
| Embedding | text-embedding-3-small (1536 dimensions, filename prefix included) |
| Runtime | Docker + Docker Compose |

## Quick Start

You'll need Docker Compose and an OpenAI API key with access to `gpt-6-luna`. For a fresh installation, you can start with just the [sample note](#usage).

```bash
git clone https://github.com/wonhongChang/ObsidianRagChat.git
cd ObsidianRagChat
```

Create a local `.env` from [the example](.env.example). Supply an absolute path to a vault you are authorized to index.

```bash
# Required for answers and follow-up rewriting
OPENAI_API_KEY=
OBSIDIAN_VAULT_PATH=/path/to/your/obsidian/vault

# Optional: leave blank for Elasticsearch-only search
OPENAI_EMBEDDING_API_KEY=
# To explicitly reuse the same key if it permits embeddings, replace the line above with:
# OPENAI_EMBEDDING_API_KEY=${OPENAI_API_KEY}
QDRANT_URL=
QDRANT_API_KEY=
```

The app uses `OPENAI_API_KEY` for answers and follow-up rewriting. It never silently reuses that key for embeddings. To enable hybrid search, configure Qdrant and set `OPENAI_EMBEDDING_API_KEY` explicitly.

**Data sharing and costs**

Start with a vault containing only notes you are authorized to share with the configured services. For an uncached answer, OpenAI receives the question and selected note excerpts, including filenames and tags. Follow-ups can send conversation history both for rewriting and for answering. These calls can incur charges even in keyword mode. Hybrid mode also sends filenames, passages and search queries for embedding and stores vectors and note content in the configured Qdrant instance.

If local matching does not settle a folder comparison, the two phrases extracted from the question may be sent to OpenAI in one additional paid embedding request, followed by one batched Qdrant lookup. No note text is added to that embedding request.

```bash
docker compose up -d --build

# Check the app and retrieval mode
curl http://127.0.0.1:3000/health
```

The `retrieval_mode` field in `/health` shows `lexical` (keyword) or `hybrid`. Check the [indexed note count](http://127.0.0.1:3000/api/notes/count), then [open the chat](http://127.0.0.1:3000).

Compose publishes the UI and API proxy at `127.0.0.1:3000`, Elasticsearch at `127.0.0.1:9201`, and Redis at `127.0.0.1:6379`. Containers use `elasticsearch:9200` and `redis:6379`. Existing deployments must recreate services for new port bindings to take effect; back up persistent data before a database upgrade. Loopback is not authentication: do not expose these ports through a tunnel, public proxy, or LAN binding without authentication and per-vault access controls.

## Usage

Create `Launch meeting.md` in your vault with the following text. If the app is already running, wait for the next sync.

```markdown
#Meetings

We moved the room booking app launch from June 10 to June 17 at 10 a.m.
On a slow connection, tapping the booking button twice created duplicate reservations.
We postponed the launch by a week to retest the fix.
```

Start a **New chat** and ask these questions one at a time:

```text
#Meetings When is the room booking app launch now?
Why did we move it? #Meetings
```

Check the citation for **June 17 at 10 a.m.** The follow-up uses the conversation to identify the launch without repeating the app's name.

Put tags at the top of the note, before the first blank line or Markdown heading. A tag at the start of a question begins a new topic. Repeat the tag at the end of a follow-up to keep the same filter and refer back to the conversation. If you include multiple tags, a note can match any of them.

Redis reuses answers when the question, relevant history and settings match. If a sync invalidates the cache while an answer is being generated, later requests won't reuse that answer.

If an answer stream breaks, the app discards the partial reply and excludes that exchange from the next question. The server checks that the final answer matches the streamed text before caching it. This detects delivery errors, not incorrect claims.

### Multilingual Answers

Vault Markdown is indexed as UTF-8 text. In hybrid mode, all languages share the same embedding model. `response_language` controls generation, not retrieval, and is included in the Redis cache key so answers in different languages do not collide.

With `auto`, the app checks the latest question, excluding hashtags, even when no notes match. If the language is unclear (for example, only digits or kanji), the empty-result message defaults to Korean. An explicit language takes priority.

## Project Structure

```text
ObsidianRagChat/
|- app.py                         # FastAPI endpoints, history and cache keys
|- sync_documents.py              # Incremental vault sync
|- frontend/                      # React chat and streaming client
|- embed/                         # Markdown loading, chunking, embeddings and Qdrant
|- search/                        # Elasticsearch, question classification and Redis
|- search/notes.py                # Keyword and hybrid search execution
|- rag/generator.py               # Model input, generation and answer events
|- rag/price_comparison.py        # Source checks, totals and price rankings
|- rag/{retrieval,comparison}.py  # Note ranking and comparison rules
|- rag/context.py                 # Evidence selection and context limits
|- scripts/                       # Offline evaluation and maintenance
|- tests/                         # Synthetic fixtures and regression checks
|- docker-compose.yml             # Local services and port bindings
```

## Development and Testing

[CI](.github/workflows/ci.yml) runs on pushes to `main` and pull requests. It checks the Python backend, tests and builds the frontend, and builds all three application images. It does not deploy them.

From the repository root in a local Python 3.11 virtual environment, not the runtime image:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest tests -q
python -m scripts.evaluate_rag
```

The default commands use synthetic data, mocked services and in-memory Qdrant. No vault, keys or paid calls are required. The first run may download tokenizer data. Only the optional `--retrieval` benchmark calls paid embeddings. [Test coverage and limitations](tests/EVALUATION.md)

To check the frontend locally with Node.js 22, run these commands from `frontend/`:

```bash
npm ci
npm test
npm run lint
npm run build
```

## API

<details>
<summary>Request and endpoints</summary>

Both search endpoints accept the same input. `query` takes 1–4,000 characters, `top_k` limits notes (1–50), and `response_language` accepts `auto`, `en`, `ko` or `ja`.

```json
{
  "query": "Question text",
  "top_k": 5,
  "response_language": "auto",
  "ignore_token_limit": false,
  "history": []
}
```

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/search` | Full RAG answer |
| `POST` | `/api/search/stream` | Streams the answer and sources via SSE. Calculated comparisons and cache hits send the answer text in one event |
| `DELETE` | `/api/cache` | Clear RAG response cache |
| `GET` | `/api/cache/stats` | Redis keyspace statistics, not the answer reuse rate |
| `GET` | `/api/notes/count` | Number of notes indexed in Elasticsearch |
| `GET` | `/health` | Health check |

</details>

## Operations and upgrades

```bash
# Follow the sync log
docker compose logs -f sync

# Apply app or key changes without recreating database services
docker compose up -d --build --no-deps web frontend sync
```

If search is empty, check the vault mount, retrieval mode and sync logs first. Do not clear an index as a routine upgrade step.

**Upgrading an existing index?** Sync reuses complete, unchanged notes with compatible 1,536-dimensional `text-embedding-3-small` vectors. Restarting does not apply new chunk boundaries to those notes. To adopt them, back up the index and plan a targeted reindex. Sync uploads replacement vectors before removing old ones and checks Elasticsearch and Qdrant independently on the next pass. The two writes are not atomic.

## Security

The app is intended for one trusted user. The default Compose stack does not provide authentication or per-note permissions.

- Do not commit `.env`; it is covered by `.gitignore`.
- Keep all API keys private. Do not print `.env`, share expanded Compose output, or put keys in the frontend.
- Avoid verbose production logs that expose private vault paths or note contents.
