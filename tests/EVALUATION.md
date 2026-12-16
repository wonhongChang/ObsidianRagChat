# Evaluating Obsidian RAG Chat

These checks answer different questions. A relevant file in the top five can still lose its supporting paragraph, and a model can misread two correctly retrieved values.

| Question | Evidence | Reproducibility |
|---|---|---|
| How did the complete search and answer path handle everyday questions? | [Everyday questions](#everyday-questions) | Recorded hybrid run on new synthetic notes, not part of CI |
| Did the supporting sentence reach the model input? | [30 known passages](#reproducible-fixture) | Public, no API key |
| Did vector search find the expected file? | [Historical vector-only run](#isolated-vector-retrieval-optional-paid-api) | Public fixture, paid embeddings |
| Did the generated answer say the right thing and cite it correctly? | [Paired answer review](#paired-answer-review) | Historical review, not part of the public test command |
| Did an explanation preserve the conditions or the geometry in the excerpt? | [Answer fidelity](#answer-fidelity) | Fixed inputs, offline routing tests and a separate paid review |
| Did a further change generalize to unfamiliar notes? | [Unseen questions](#unseen-questions) | Rejected candidate, synthetic notes, separate paid review |
| Can a local citation check prevent a bad answer from being shown? | [Citation and delivery checks](#citation-and-delivery-checks) | Offline regression tests and a separate fixed-stream review |

## What CI checks

[GitHub Actions](../.github/workflows/ci.yml) runs on pushes to `main`, pull requests and manual dispatch. The backend job uses Python 3.11, runs `pip check`, pytest and the public 30-question context report. It enables the opt-in BuildKit test with `TEST_DOCKER_BUILD_CONTEXT=1`. That test checks a synthetic directory against the repository's Docker ignore rules. The frontend job uses Node 22 for the stream tests, lint and a production build. A separate job builds the web, sync and frontend images without starting the stack or publishing images.

The jobs do not use a vault, service credentials or paid inference. Package installation, image pulls and the first tokenizer download still require network access. A green run does **not** measure the accuracy of generated answers or prove that a live index is up to date.

## Everyday questions

On 2026-12-16, we tested the backend at `d67769a` on **36 new fictional notes in one index**. We fixed the notes, questions and scoring criteria before the run. The 24 questions were distinct, eight each in Korean, English and Japanese. They covered direct and cross-language lookup, changed plans, comparisons, follow-ups, tags and missing information. Each follow-up used the actual answer to its opening question.

We ran the sync worker once, then called `/api/search/stream` through FastAPI's test client with the default five-note limit and automatic language selection. The test used isolated Elasticsearch and Redis instances, in-memory Qdrant, live embeddings and `gpt-6-luna`. We scored the first uncached answer only.

| Check | Result |
|---|---:|
| All required notes retrieved, excluding three questions with no recorded answer | 21/21 |
| Required passages present in the actual model input for those questions | 21/21 |
| Correct main conclusion or appropriate abstention | 23/24 |
| All required details, scope and supporting citations under the strict rubric | 21/24 |

One answer identified different rental providers as cheaper in its opening and closing sentences, despite calculating both totals correctly. It failed both answer checks. Two more answers failed the stricter review: a handkerchief became a hand towel, and a statement about an unknown instructor did not clearly limit its scope to the excerpts. Neither was a wrong source number.

This is a single recorded run, not an accuracy estimate for personal vaults or a comparison with earlier fixed-excerpt studies. The notes were short, three questions used tags and three required only an abstention. Review was model-assisted, not a user study. It used 19,562 answer tokens, 545 rewrite tokens and 4,529 embedding tokens including indexing. The question packets, model responses and individual judgments are kept separately from the public fixture.

## Price comparisons

**Multiple sellers (v16).** For a price ranking, the server looks for one group of 3–10 quotes among the retrieved notes. It checks the proposed group against the structured response and preserves the original citation numbers when sorting. The default search returns at most five notes. A failed check sends the whole question to the regular answer path, which does not guarantee a correct ranking.

| Matched comparison against v15 | Strict passes before / after | Completed Python calculations before / after |
|---|---:|---:|
| Archived 120 questions | 105 / 109 | 15 / 22 |
| Three-seller subset of those 120 | 3 / 7 | 0 / 7 |
| Independent 12 (9 simple, 3 boundary cases) | 5 / 7 | 0 / 2 |

We replayed the archived retrieval results and identical model requests, paying for nine changed extractions. The new set used 39 synthetic notes, live retrieval and generation, with identical requests shared across versions. On those 12 questions, correct conclusions rose from 7 to 8. Strict scoring also requires complete citations and all requested conditions. Neither set lost a previously correct answer. The new descending four-seller example was sorted correctly; only **2 of 9** new simple comparisons reached Python. The three boundary cases stayed on ordinary generation. All nine newly calculated answers across both sets had correct amounts, ordering and citations. This small sample does not establish reliability on other queries. Answer tokens rose 0.8% on the archive and 23.2% on the new set, including fallback calls.

### Earlier two-quote checks

The conflicting rental recommendation above motivated a separate answer path. When more than two excerpts contain prices, the server looks for a pair using words shared with the question in filenames or excerpts. It keeps all search results and original source IDs. A structured model call sees the full context and the proposed IDs and money tokens. The calculator checks the returned IDs, amounts, rate cues and quantity before using decimal arithmetic for the totals and decision. The streaming endpoint sends calculated text in one event, followed by sources and completion. It never streams the extraction itself.

**Fixed-evidence checks, not a new retrieval benchmark.** Both fresh baseline repeats of the original rental question were correct, so the original error was intermittent. An early candidate rejected prices that included billing units. After accepting verbatim spans such as “$16 a night”, a new extraction produced $40 versus $46 and one consistent $6 saving. A separate museum example produced a tie at $48 after accounting for one booking fee. The same inputs now have offline checks in [the calculator tests](test_price_comparison.py) and [endpoint tests](test_answer_delivery.py).

That earlier review used 30 live calls in total (18,134 input and output tokens), including development retries and a set of 12 synthetic questions across three languages. We only regenerated selected answers; unchanged paths reused baseline responses. We replayed the recorded extractions while adjusting validation. In a final two-case probe, both versions got a parking comparison right, but the candidate unnecessarily abstained on conditional first-use fees. Those terms now stay on the general path.

**Pair selection review (2026-12-16).** Four separate synthetic collections, each with 10 Korean, 10 English and 10 Japanese questions, used live embeddings and answer requests, hybrid retrieval and up to five notes. We shared the response for identical provider requests to isolate code changes. The first two candidates each lost a previously correct answer and were rejected. Their evaluation sets became regression cases: we replayed their actual retrieved excerpts and reused responses only for matching requests. Only the last collection was unseen by the final candidate.

| Collection | Strict passes before / after | Python calculations before / after | Answer tokens before / after (input + output) |
|---|---:|---:|---:|
| Previous 30, freshly sampled | 26 / 26 | 0 / 4 | 22,664 / 25,146 |
| First new 30, now regression | 27 / 27 | 0 / 4 | 23,188 / 26,407 |
| Second new 30, now regression | 24 / 25 | 0 / 5 | 22,231 / 23,020 |
| Final independent 30 | 27 / 27 | 0 / 2 | 22,880 / 26,704 |

Strict passes require a consistent decision, requested details and supporting citations. The paired comparison lost no passing answers, but four previously correct general answers failed on resampling in **both** arms. The final holdout showed no accuracy gain: two three-way comparisons and one tie still failed. This is an AI-reviewed stress test, not an estimate of accuracy on personal notes.

Of 28 extraction attempts, 15 produced calculated answers. All 15 matched the expected sources, totals and decision. The other 13 used regular generation, including two incorrect candidate selections. Such fallbacks can cost a second call and still make arithmetic errors. Across all four sets, modeled answer token usage rose 11.3%, excluding embeddings and follow-up rewrites. The calculator is not a general price parser; it does not validate ordinary answers.

## Citation and delivery checks

**Keep immediate streaming by default.** The client now rejects broken or out-of-order frames, incomplete responses and final text that differs from the displayed deltas. Failed turns stay out of the next request. The server checks the completed body before caching it. A cache hit still sends its body as a token, without repeating it in the completion event.

The citation experiment was retired from the server. It buffered comparison and source requests, checked explicit numbered labels against the excerpts sent to the model and could remove one spurious same-number Markdown link. It could not verify the underlying claims and could suppress a valid uncited refusal.

In 106 archived synthetic responses, 93 correct answers had explicit labels. We changed one reference per answer in two separate tests. The local rules detected all 93 out-of-range numbers and all 93 placeholder links, but only 52 of the 93 questions would have used buffering. The remaining 41 would still expose the injected error. Switching to a different **in-range** number did not trip the check in any of 61 multi-source examples. These injections are not model error rates.

A separate review used 24 new synthetic multi-note questions (eight per language). We recorded one real model stream per question and replayed it through the direct, withhold-only and single-repair policies. All three returned **identical answers**. The right sources were selected in 24/24, but two conclusions misapplied their evidence: the wrong day before a midnight deadline and an unnecessary refusal after subtracting a packaging fee. Fourteen answers met the strict rubric, or 19 if five borderline omissions are accepted. No natural answer was repaired. The 24 calls used 12,461 input and 2,680 output tokens, with no extra validation calls. These are fixed excerpts, not a benchmark of retrieval or a live vault.

Run the public regressions offline: `python -m pytest tests/test_context.py tests/test_context_budget.py tests/test_answer_delivery.py tests/test_luna_api.py tests/test_cache.py` and, in `frontend`, `npm test`. The historical model streams and scoring files are not part of these unit tests.

### Stability checks

- Follow-ups use only the current request's conversation window. Repeating “그 설정값은?” in three different conversations must not cause a cache hit across topics. Both JSON and streaming answers use the same cache generation. A generation change during a request prevents reuse of its answer, even if invalidation races the final write. When Redis cannot supply a generation, the request bypasses the cache.
- Keyword timeouts and failed shards are errors, not evidence that a note is missing. Neither endpoint generates or caches an answer from that partial result. Blocking SDK and storage calls run outside the event loop; the health endpoint must still respond during a stalled cache lookup.
- Comparison lookups use the final numbered excerpts. Clipped evidence or an ambiguous assignment such as `-5 ms`, `1,200 ms` or `10-15 ms` skips the extra lookup rather than presenting a different number. The original text remains available to the model.
- A sentence such as `Production RenderLag no longer defaults to 5 ms.` used to produce a lookup listing 5 ms as the current default. Six English, Korean and Japanese regression examples cover overrides, former values and a historical table heading. The app now omits that optional lookup without filtering the excerpts. This checks the model input, not the model's interpretation of it.

On a local replay of the archived synthetic data, all 93 sets of ranked excerpts and model inputs matched the previous implementation. The replay used saved vectors, in-memory Qdrant, recorded Elasticsearch responses and controlled comparison candidates. In a separate fixed-excerpt check, all 130 model input hashes matched. These sets overlap. Neither comparison measures the accuracy of newly generated answers.

## Unseen questions

**Decision: keep the current prompt.** This follow-up review on 2026-12-16 tested extra guidance based on the question, the requested language and the detected language of the first source excerpt. The aim was to keep counts, qualifications, names and spatial relationships intact. The candidate was evaluated separately from the running service and is not part of the application.

We used the 18 questions from [the earlier review](#answer-fidelity) for development. A separate author prepared 24 different synthetic notes, questions and scoring criteria, eight questions per language. We recorded the file hash and fixed the candidate before opening the new set. Each question had one fixed excerpt. Both versions used the same question, language and evidence, `gpt-6-luna`, and a 1,600-token answer limit. The two answers were presented in randomized order for review. No retrieval or live vault was tested.

| First answer per question | Current | Candidate | Input + output tokens |
|---|---:|---:|---:|
| Familiar development questions | 13/18 | 18/18 | 9,413 → 10,090 |
| Unseen questions, all | 19/24 | 17/24 | 13,998 → 14,500 |
| Of those, changed model inputs | 10/11 | 9/11 | 6,272 → 6,743 |
| Of those, identical model inputs | 9/13 | 8/13 | 7,726 → 7,757 |

The current baseline was generated again, not copied from the previous 15/18 run. Details that had previously passed were sometimes missing, including the number of workspaces and the exposed clay on a mug. The paying-adult rule was present in the first new baseline answer but its citation was missing. Across three trials per familiar failure, strict passes went from 0/3 to 3/3 for the staff count, 2/3 to 3/3 for the admission rule and 0/3 to 3/3 for the staggered pattern. These repeats informed selection and are not extra independent questions.

**Why the candidate failed.** On the 11 unseen questions with changed inputs, one answer recovered the type of rope repair. Two previously passing answers failed. One called a mill a watermill without any evidence about its power source. Another did not specify that the 90-minute deadline started when a notice was posted. All 48 answers on the new set cited the one available note, so reference numbers alone could not detect these errors. On the 13 identical inputs, two passes were lost and one gained through regeneration alone. We do not attribute that difference to the instructions.

The strict review required explicit quantities, exceptions and temporal or spatial qualifiers. Accepting three debatable omissions (the notice being posted, per-rental pricing, and “just” before a join) gives **20/24 for both versions**. Neither reading satisfies the release rule: improved results on unseen questions with no lost passes or new unsupported facts on changed inputs, plus at most 15% extra tokens. The gap is a warning about fitting familiar questions, not proof of its cause or a population accuracy estimate.

**Other checks.** A broader variant changed a printed proof strip to film and mistranslated a fabric detail. We therefore left explicit comparisons and code-like identifiers alone. Against 63 older questions and one meeting follow-up, this guarded candidate preserved all 64 passes. Nine model inputs changed and received new answers; the other 55 used earlier responses after full message-hash checks. This regression check did not override the unseen failures.

New-set token use increased 3.59% overall and 7.51% for changed inputs. Including development, rejected variants and additional checks, there were 160 new calls (119,970 input and 11,753 output tokens). No new embeddings were purchased. The experimental runner, synthetic packets and raw answers remain local.

## Answer fidelity

On 2026-12-16 we isolated generation from retrieval. Starting from `969a45d`, we kept the question, excerpts, history, response language, model (`gpt-6-luna`) and output cap fixed within each pair. No personal notes, new retrieval, query rewriting or embeddings were needed. The new rules match wording in the latest question in Korean, English or Japanese, ignoring hashtags. They ask for the circumstances and action behind a cause, or the relationships between elements in a visual description. They do not check the resulting text or guarantee a verbatim quote. [Routing tests](test_luna_generation.py) use no paid calls.

**Development checks.** The original meeting screenshot omitted the slow connection. We reconstructed the input from the recorded history, source order and complete synthetic note chunks (766 input tokens, matching the original count). A first exploratory replay with shorter display excerpts was discarded. The other failure translated a Japanese diagonal lattice as hatching without specifying intersecting lines. We tried multiple formulations on these two questions. A general instruction still dropped details, and applying the longer instructions to every question produced less precise wording in unrelated answers. The final rules are scoped to the requested explanation.

| Development example | Before | Scoped instructions | Input + output tokens, before → after |
|---|---:|---:|---:|
| Release delay: slow connection, two presses, duplicate reservation and retest | 2/3 | 3/3 | 2,492 → 2,564 |
| Japanese to English: color, diagonal grid and release authority | 0/3 | 3/3 | 6,532 → 6,644 |

Each row repeats **one** question three times per version, not three independent questions. We counted “diagonal grid” as preserving the crossing structure. These examples informed the instructions. The remaining 62 previously passing questions from the [comparison review](#paired-answer-review) retained their passes: three changed inputs were regenerated; for 59 identical inputs we reused the new baseline answers after checking the full message hashes. Counting the first trial of the lattice question only, the 36 general questions went from 35 to 36 passes in this review. This differs from the earlier comparison experiment below, where none of those inputs changed.

**New questions.** We fixed 12 new questions and their rubrics before choosing the instructions. After those 12 did not exercise the visual branch, we added a separate six-question visual probe without changing the rules. Each set was evenly split between the three question languages, with one synthetic excerpt per question. Both sides were generated once, including for identical inputs. Passing required the requested facts, qualifications and support in the numbered source, or a justified refusal.

| New set | Strict passes before → after | Changed prompts | Input + output tokens before → after |
|---|---:|---:|---:|
| Mixed questions | 9/12 → 10/12 | 3/12 | 5,956 → 6,076 |
| Additional visual descriptions | 4/6 → 5/6 | 4/6 | 3,130 → 3,294 |

The mixed set required explicit counts: the old answer omitted “two” workspaces, and both versions omitted “one” extra staff member. If implied counts were accepted, both would pass 11/12. Both dropped “paying” from “per paying adult.” In the visual probe the old answer read a filled disc as a physically hard object. Both versions changed a product name and failed to specify the exact midpoint between two motifs. The name changed differently on identical input; sampling alone can change the output.

On each side, all 17 factual answers pointed to the expected note; a single available source makes citation selection trivial. The correct number did not guarantee complete support: the unsupported description of hardness and the altered name occurred before, the altered name persisted after, and both versions broadened the admission rule. The fee question correctly declined to infer a price from an unrelated map charge. No previously passing case became a failure. Only seven prompts changed (5/7 → 7/7); the other eleven are controls. These small, manually reviewed sets do not measure retrieval, real-vault accuracy or a reliable effect size.

The two new sets used 9,086 → 9,370 tokens (+3.13%). Across development, rejected variants and both new sets there were 202 actual generation calls (274,012 input and 11,499 output tokens); replayed answers were not billed again. Token counts are not dollar costs. The raw review packets stay outside this repository.

## Paired answer review

This earlier experiment changed tagged comparisons only. All 36 general-question inputs matched their earlier hashes, so their recorded answers were reused. The unchanged result is a control, not a second generation run.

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

The evaluator retrieves `3 * k` chunks, keeps the highest-scoring hit per file, and takes up to `k` files. These scores were recorded in a previous vector-only run. They do not evaluate Elasticsearch-only retrieval, the deployed hybrid pipeline, or answers from `gpt-6-luna`.

The [README examples](../frontend/src/demoConversations.ts) replay a separate hybrid search over six fictional notes per language. Each follow-up used the first question and answer as history. The tagged question started a new chat. Repeating the initial request with empty history returned the same answer and sources from Redis without generating another answer. These examples illustrate behavior, not accuracy or typical latency.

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
