# Evaluating Obsidian RAG Chat

Three checks answer different questions. A relevant file in the top five can still lose its supporting paragraph, and a model can misread two correctly retrieved values.

| Question | Evidence | Reproducibility |
|---|---|---|
| Did the supporting sentence reach the model input? | [30 known passages](#reproducible-fixture) | Public, no API key |
| Did vector search find the expected file? | [Historical vector-only run](#isolated-vector-retrieval-optional-paid-api) | Public fixture, paid embeddings |
| Did the generated answer say the right thing and cite it correctly? | [Paired answer review](#paired-answer-review) | Historical review, not part of the public test command |

## Paired answer review

**What changed.** A production note can name a setting and define its alias, while a staging table uses only that alias. For example, one synthetic note gave `PierceStep = 26 mm` and defined `needle pitch` as the same field. Another gave `staging | needle pitch | 11 mm`. One failure mode was dropping that second source. Another was finding both values but incorrectly saying one was unavailable.

For eligible tagged comparisons the selector now protects a useful last note and checks a candidate row's environment, field and unit together. For an unambiguous standalone defaults question it can also present the two values alongside their original source numbers. Both excerpts remain available to verify the mapping. See [selection and lookup tests](test_comparison_evidence.py) for public examples of matches and deliberate refusals.

**Design.** Round 12 evaluated the round 11 build. Round 13 reused those questions, expected facts and review criteria to develop and select the change. The comparison below is a **regression check**, not a new holdout or an estimate of accuracy on arbitrary vaults. All three sets used synthetic notes, Korean, English and Japanese questions, no conversation history, automatic response language, up to five notes, and `gpt-6-luna` with an output cap of 1,600 tokens.

| Set and unit of evaluation | Required evidence present, before → after | Correct answer **and** supported citations, before → after | Answers containing unsupported claims, before → after |
|---|---:|---:|---:|
| General: 31 notes, 36 questions (12 per language) | 57/57 → 57/57 | 35/36 → 35/36 | 0 → 0 |
| Controlled: 9 questions with the fifth and sixth candidates fixed | 15/18 → 18/18 | 6/9 → 9/9 | 0 → 0 |
| Similar settings: 54 notes, 6 comparisons × 3 languages | 27/36 → 36/36 | 5/18 → 18/18 | 2 → 0 |

The controlled set isolates the last-slot decision; it does **not** test retrieval from an index. The 18 similar-setting questions describe only six underlying comparisons. In nine cases selection changed; the other nine already contained both pieces of evidence. No previously passing answer failed the final check. The remaining partial answer translated a Japanese diagonal lattice as diagonal hatching without making the crossing lines explicit.

**Scoring.** Each recorded answer was checked against the required facts and the numbered excerpts actually supplied, not against the extra lookup. A strict pass required the right values, units and attribution, an explicit limitation where necessary, and citations supporting all factual claims, including extra details. A correct refusal without factual claims did not need a citation. A supported but incomplete answer failed strict scoring; a false claim that a supplied fact was missing counted as unsupported. All 12 required abstentions or qualifications were retained. Of the general answers, 32 made factual claims and all 32 had supporting citations in each version.

### Why retrieval alone was rejected

Only the **18 similar-setting questions** are compared here. Columns count answers except for tokens. The citation column checks whether stated facts are supported, not whether all requested facts were given.

| Variant | Correct content | Supported citations | Unsupported claims in answer | Strict passes | Input + output tokens |
|---|---:|---:|---:|---:|---:|
| Previous build | 5 | 16 | 2 | 5 | 15,227 |
| Selection change alone | 9 | 13 | 5 | 9 | 15,464 |
| Selection + general comparison instructions | 13 | 15 | 2 | 12 | 16,935 |
| Selection + source-linked values and tailored instructions | 18 | 18 | 0 | 18 | 16,619 |

Selection alone recovered all 36 required evidence items but **increased** unsupported answers from two to five. General instructions lost two previously correct answers. The final variant changed the presentation and the instructions together, so this run cannot isolate their individual effects.

**Cost and replay.** Across the three sets, token totals for comparable runs went from 96,731 input + 3,655 output to 98,425 input + 3,338 output (100,386 → 101,763, **+1.37%**). For the 18 targeted questions alone the total increased **9.14%**. Token counts are not an invoice: input and output can have different prices.

The replay reused saved embeddings, isolated Elasticsearch results and in-memory Qdrant. For the final variant, 42 model inputs matched the previous build and three matched other archived inputs. Their recorded responses were reused after hash checks; 18 answers were newly generated. Across **all variants**, 45 new generations used 41,384 tokens. No repeated sampling was used to measure variability. The full replay artifacts are not distributed here. The public tests below verify the mechanisms, not these exact model outputs.

### Reproduce the source mapping without a model

The public [comparison example](test_comparison_evidence.py) uses different values from the historical review. Note 3 gives a production default of 14 ms and defines `raster delay` as an alias for `RenderLag`. Note 1 gives staging a default of 4 ms under that alias. Run the following after the test setup below:

```bash
python -m pytest -q tests/test_comparison_evidence.py
```

The staging value needs **both** note numbers: one proves the value, the other proves which setting it belongs to. The tests also check that conflicting rows, unrelated units and unproven aliases cannot supply a pair. This checks the input constructed for the model; no answer is generated.

## Regression Suite

From a local Python 3.11 virtual environment at the repository root (or a dedicated CI test environment), not from the runtime web image:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest tests -q
```

Default collection excludes personal scenarios. The suite uses synthetic documents, mocked external APIs, and in-memory Qdrant; no production index or paid API is used. The first `tiktoken` run may download tokenizer data. Qdrant local mode may warn that payload indexes have no effect.

The suite covers [standalone and follow-up requests](test_question_detector.py), [streaming and non-streaming answers](test_luna_generation.py), [indexing failures](test_indexing.py), [cache failures and history isolation](test_cache.py). Mocked Responses events check how the application handles `gpt-6-luna` output, not live model availability or answer correctness.

The optional [build context test](test_build_context.py) requires local Docker BuildKit and `TEST_DOCKER_BUILD_CONTEXT=1`. It exports a synthetic scratch build without starting the app or touching a running stack.

### Targeted search checks

| Test | What would fail? |
|---|---|
| [Chunking](test_chunker.py) | A short fact disappears next to a longer section, a heading changes mid-window, or a window splits a character. |
| [Context budget](test_context_budget.py) | Headers, separators or the omission marker push note context past 110,000 tokens (180,000 in expanded mode). These are context limits, not guaranteed model capacity. |
| [Ranking and evidence](test_retrieval.py) | A filename on page two is ignored, a long title match crowds out another file, duplicate content gets extra votes, or chunks from different generations mix. An incomplete **title** scan must fall back to the vector ranking. |
| [Tag scope](test_tag_scope.py) | A later eligible path cannot win, a stronger out-of-scope hit leaks in, or a failed **tag** scan returns a partial winner. An empty scope must skip query embedding. |
| [Body match](test_body_ranking.py) | A weak, stale or partial match changes the top five, a title-only candidate gets promoted, or a lookup failure loses the fused ranking. |
| [Comparison coverage](test_comparison.py) | A note with a unique clue gets dropped, or a weak or ambiguous candidate replaces the last note. |
| [Tagged comparisons](test_tag_comparison.py) | A tag acts as evidence, a tie wins, or the comparison escapes its filtered scope or spends another embedding request. |
| [Comparison evidence](test_comparison_evidence.py) | A numeric fifth note is lost, unrelated rows are joined or a guessed alias is used. Check that the lookup never displaces evidence. |
| [Split search](test_split_search.py) | An unsupported query triggers paid work, a subject picks a different folder or stale generation, or an optional failure breaks the primary search. |
| [No results](test_empty_language.py) | An empty search ignores an explicit language or uses the language of a hashtag or rewritten follow-up instead of the latest question. |
| [Evidence refill](test_evidence_refill.py) | The fifth passage or a passage below the global cutoff is lost. The extra lookup must reuse the original query vector, stay within selected paths and generations, and preserve rankings even if the lookup fails. |
| [Short passage](test_supplement.py) and [structured evidence](test_structured.py) | A stale, unrelated or partial passage is included, duplicate text consumes a slot, or a pass adds more than one passage. Integration and budget tests check database call counts and fallback when a later source would be truncated. |
| [Incremental sync](test_sync.py) | A failed upload, mixed chunk versions, an incomplete batch or an Elasticsearch error prevents a safe retry. |

The 1,001-path tag case simulates two Elasticsearch pages. It seeds only two eligible points and a stronger out-of-scope point in memory. It tests filtering and ordering, not throughput on 1,001 real notes.

The untagged hybrid path checks the Elasticsearch `text` field after title ranking succeeds, only for requests of five or more notes with at least six distinct vector paths. It skips queries with fewer than two distinct word fragments. The query uses `minimum_should_match: 2` and compares the two highest BM25 scores, independently of the vector and filename rankings. A sole match or a leader scoring at least 1.30 times the runner-up may move from below fifth to fifth, only if the path and content hash match a vector candidate. This is a heuristic, not a confidence estimate. It can displace useful evidence. The tests simulate the Elasticsearch responses; they do not establish that the threshold generalizes.

For explicit comparisons without tags, only the last requested note can be replaced, and only after successful hybrid ranking (at least five requested, more than five vector paths, no clear body leader). A note carrying the optional supplementary passage is protected. Two earlier notes must repeat the last note's query clues before the local selector can replace it. A single remaining vector candidate must match at least two distinct passages and connect another subject to a new clue. This check uses retrieved passages before evidence refill, not an old document prefix.

If that check selects nothing, a narrow Korean pattern naming a folder, two subjects and an explicit comparison can trigger one extra embedding request for two phrases and one Qdrant batch. The selected notes must share that folder. One winner must be among the earlier results, and the other must be an unselected candidate from the same folder. Each hit must match its candidate's path, content hash and chunk version. The original query supplies the passages, so a split search hit is not guaranteed to appear in the final answer context.

Tagged hybrid comparisons use a separate rule, never the folder split. With at least five requested and exactly two recognized scopes (production, staging, draft, development or test), an earlier note must connect a Latin identifier to one side. Protect a last note with supplementary evidence, a unique matched clue, a recognized scope/identifier pair or a quantity for a requested scope. Only one lower-scoring positive candidate may supply the missing side. Prose still needs 90% of the last score. An exact three-cell scope/field/value row can qualify below that threshold if its field or explicitly defined alias and unit match the earlier evidence.

For standalone tagged default comparisons, the model may receive a compact lookup in addition to the actual excerpts. It needs one anchored default, a matching table introduced as defaults, and enough remaining context. Check citations against the original numbered excerpts, never the lookup alone. These patterns are conservative heuristics, not general unit conversion, version resolution or table parsing. Changing the limit may change the evidence.

## Reproducible Fixture

[`fixtures/rag_cases.json`](fixtures/rag_cases.json) defines 10 synthetic English notes and 30 questions: 10 Korean, 10 English, and 10 Japanese. Each question has one expected document and an exact supporting sentence. The script places sentences at the beginning, middle, and end of padded documents to reproduce the old 4,000-character context-prefix defect.

### Context Retention (No API Key)

```bash
python -m scripts.evaluate_rag
```

The evaluator supplies a known relevant chunk and checks whether its supporting sentence survives context assembly. The baseline reconstructs the previous `parent_text = document[:4000]` behavior; it is not a run of the entire old application.

| Context construction | Evidence retained |
|---|---:|
| Previous document-prefix baseline | 10 / 30 |
| Matched chunk first + neighboring chunks | 30 / 30 |
| New assembly with legacy prefix payloads | 30 / 30 |

These deliberately constructed cases demonstrate the regression fix, not a general 3x improvement in answer quality. Legacy points work without a forced re-embedding; neighboring context is populated as documents are indexed again.

### Isolated Vector Retrieval (Optional Paid API)

Skip this step for a free, offline regression run or a lexical-only deployment. To opt into the paid vector benchmark, set an authorized `OPENAI_EMBEDDING_API_KEY` in the environment or local `.env`. A dedicated key is recommended; to explicitly reuse a chat key that permits embeddings, use the unquoted line `OPENAI_EMBEDDING_API_KEY=${OPENAI_API_KEY}` below `OPENAI_API_KEY`. Then run locally:

```bash
python -m scripts.evaluate_rag --retrieval --top-k 5
```

Only synthetic fixture chunks and questions are sent to the [OpenAI embeddings API](https://developers.openai.com/api/docs/guides/embeddings). Retrieval uses an ephemeral in-memory Qdrant collection, never the configured production database. No LLM answers are generated. Use `--output path/to/result.json` to retain per-case results.

| Metric | Historical fixture result |
|---|---:|
| Embedding model | text-embedding-3-small |
| Questions | 30 |
| Recall@5 (expected file present) | 1.000 |
| MRR@5 (reciprocal rank of expected file) | 0.907 |
| Supporting sentence in assembled context | 30 / 30 |
| Embedding input tokens | 17,170 |

The evaluator retrieves `3 * k` chunks, keeps the highest-scoring hit per file, and takes up to `k` files. These scores were recorded in a previous vector-only run. They do not evaluate Elasticsearch-only retrieval, the deployed hybrid pipeline, or answers from `gpt-6-luna`. The README screenshots are demo fixtures, not evaluation transcripts.

## Limits of the public fixture

- This is a small, answerable-only synthetic set, not a held-out real-world benchmark. Repetitive padding and a ten-document corpus make retrieval relatively easy.
- The optional ranking test is a **vector-only baseline**. It does not run the application's filename/vector rank fusion, body check, comparison selection, tag filtering, question classification, query rewriting, cache, or answer generation.
- With a five-note request, hybrid search ranks up to 50 initial vector hits after filtering metadata-only openings. It may fetch further title matches and recover up to five distinct primary passages per selected note. The optional lookup adds database latency. It cannot rescue a note that never made the shortlist.
- Hybrid retrieval can also use one extra short passage across all notes, from the original vector hits only. It checks distinct passages 6–10 in each selected note, in descending vector score. The text must share two distinct non-stopword terms with the query, excluding tags. Its heading must also share two terms, or the passage must be adjacent to a primary hit. The matcher uses runs of Latin letters and digits (minimum three characters) or Korean/Japanese/CJK characters (minimum two), not a morphological analyzer. It can miss inflected or unsegmented terms.
- After final selection and refill, a separate pass checks unused original vector hits for notes with five primary matches. It can append one structured chunk per query. Signals are a named Python function with a default value, a Markdown table row whose first cell shares a query term with existing evidence, or a parameter list with two familiar keys and a new one. Function and key matches require corresponding intent. These are heuristics, not parsers: alternate syntax, missing candidates and ambiguous labels can still cause misses or irrelevant additions.
- Multiple matched passages share a 2,600-token evidence budget per note, with at most 256 additional tokens of neighboring text. The short supplement (128 tokens) and structured chunk (512 tokens) must each fit whole, including their separators, with the rendered note still within 2,600 tokens. On global overflow the app drops structured evidence first, then the short supplement if necessary. A single hit can use more nearby context, within the 4,000-token note limit. The context-retention fixture starts **after** passage selection and cannot detect every miss.
- Neither fixture command grades generated answers, citations or abstention. The separate paired review above does not test load, latency, arbitrary table layouts, unit conversion or general multilingual performance. An independent evaluation would need new documents and questions, including mismatched units, conflicting versions and missing evidence on one side.

## Operational boundaries

With no embedding key, sync and search use Elasticsearch without calling embeddings or Qdrant. An uncached answer can still incur generation charges. The application reads `OPENAI_API_KEY` for answers and follow-up rewriting; there is no automatic fallback to it for embeddings. With an authorized embedding key and Qdrant configured, sync reuses compatible `text-embedding-3-small` 1,536-dimensional vectors. Changing the answer model does not require clearing an index. A complete legacy generation with an unchanged file hash is not automatically rechunked; adopting new boundaries requires a planned reindex of the affected notes.

New vectors are uploaded before stale vectors are deleted. Qdrant and ES are reconciled independently on the next sync, including incomplete chunk generations. This is retryable reconciliation, **not an atomic transaction**: mixed generations can be visible briefly, and multiple simultaneous sync workers are not supported.

Redis failures no longer discard an answer. Invalidation is best effort and scoped to `rag:*`; if invalidation fails, stale answers may survive until their TTL. A versioned index/cache protocol would be needed for stricter consistency. Authentication, document-level access control, and load testing remain prerequisites for a public multi-user deployment.
