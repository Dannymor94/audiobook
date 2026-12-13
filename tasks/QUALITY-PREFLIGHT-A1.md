# Quality preflight A — pronunciation audit, 2026-12-13

Research branch only, based on frozen b881c6a405ccfdbaa4636f36f74d8a5345ff8993 (CI 49026162701: 1215 pass, 3 deselected). Production readiness branch unchanged. No model, private manuscript or audio sent to a compute service.

## Observed evidence

Repository snapshot text/pronounce.yaml: 24 simple quoted mapping entries, 9 capital-initial and 15 lower-initial keys, 1 multiword key, 6 lowercased key families with multiple case forms; no exact duplicate key and no identical key/value. Static scan identifies 1 letter-changing entry and 1 punctuation-changing entry (existing intentional corrections may be legitimate). None of the 11 historical surface forms замок, мука, муку, орган, органом, ирис, голоден, барсуки, нахала, материшь, исчерпать occurs as a standalone whitespace-delimited key component. This is a snapshot of the tracked dictionary, not the actual local Gamebox file or proof of book occurrence. Do not copy all historical words into global dictionary.

Frozen human oracle: 43 rated samples; 33 correct, 10 wrong raw, one ambiguity (V15 n01), binary 33 correct/9 wrong, 42 total. V09 paired source IDs (not A/B labels): castle and musical organ wrong with both uppercase and plain; suffering муку uppercase correct and plain wrong. These are sample-specific findings; uppercase is neither universal nor useless. V15 flower iris pronounced as ирИс; sweets context not same stress. Four explicit human lexical-correct ratings with ASR disagreement. CF experiments not authorized for production. No inference that stock Qwen voice will match them.

## Source findings

A1 Case-sensitive whole-word regex: uppercase/lowercase misses possible. Longest match at same start, earlier-starting match can win; hyphen is a boundary. Do not switch regex globally to IGNORECASE (replacement capitalization and homograph sense can differ).
A2 pron_audit.book_texts uses build_chunks + prepare_text with default open_end, missing section-specific config and stored carrier. Cannot count exact model-input occurrences or reliably mark a rule dead. New optional quality_preflight audit distinguishes actual body, carrier-only, cross-boundary, case-variant misses and compound components. Counts coverage, not normative correctness.
A3 chunker legacy hash binds unpadded respelled body and carrier text, not all carrier-only/cross-boundary dictionary changes. Existing voice_plan detects blocked_hash_gap; do not activate such changes or reuse those WAVs automatically. Synthetic regression demonstrates same legacy hash, different model input.
A4 Dictionary edits changing a chunk hash change default seed (first eight hex digits). Comparison baseline/candidate requires SAME explicit seed and exact context to isolate spelling effect; changing both confounds acoustic result. Use 2 seeds only in second pass when decision unstable. No global seed rewrite.
A5 load_table YAML safe_load does not explicitly reject duplicate keys, coerces scalar strings; actual tracked simple mapping has no duplicates. Strict parser candidate only after real need, do not modify current dictionary format.
A6 voicecfg open_end ellipsis translates all commas and em-dashes, not only trailing ones. If that optional mode is proposed, isolate test; do not enable as default.
A7 code comment claims byte-for-byte seed reproducibility across machines; actual runtime thread count, model revision, numerical backend and device can change output. Only exact context and observed bytes prove equality. Existing generation_context already protects research path.

## Action after host returns

Read-only exact-input aggregate audit, using independent complete section list (including excluded source sections) and pinned inventory, stopped service and existing lock:
```bash
.venv/bin/python -B -m audiobook.quality_preflight --expected-sections-file PRIVATE.json --expected-sections-sha256 PIN
```
Only in separate research checkout after local review; cannot reuse a plan generated with different code digest. No manuscript strings printed. No full book audio rendering. Use book_dictionary_impact for concrete candidate rules before any application. Candidate changes need contextual human approval and exact audio test. Historical words with no book occurrences require no new production rule. Remaining limitation: diagnostic reconstructs fresh rows, does not verify each existing manifest, and assumes a stable stopped local environment. Existing dictionary/source identity reviewed separately. Five synthetic test scenarios.

## B — naturalness and C — CPU production: next bounded tests

Current tracked config: stock 1.7B, no quantization, ru, temperature 1.0; cpu_threads unset, per-chunk timeout 600s, carrier threshold 55 characters, strip_quotes/ensure_terminal/yo_restore true, sentence 350ms paragraph 900ms, crossfade 0. Comments mention listening preference and ~2x RTF at temperature 1.0, not a measured result on restored host.

B: first listen to baseline exact author voice in existing bounded pilot; do not optimize the robotic CF demo as though it is the stock voice. If unacceptable, prioritize ref quality and context length, then single-factor A/B. 4 public synthetic or locally selected source contexts: short heading, complete paragraph, continuation, question. Baseline vs temperature 0.8 (candidate, not recommendation), same seed/other settings; 8 takes, separate owner-approved isolated plan; no reuse. If timbre still drifts, compare carrier on/off on short contexts only, then alternate approved local ref (recompute model-specific latents, separate context). Do not combine changes. Blind preference A/B with randomized labels, separate lexical/stress/voice/naturalness, reject missing or extra words; no automatic ASR approval. Budget second pass only for undecided pairs. Pilot executor currently fixed to production config; these A/B experiments need separate approved design, not bypass runtime checks.

C: measure first load time, per-take synthesis+carrier trim, elapsed total, peak RSS/swap, failures and accepted audio seconds. RTF = wall seconds / accepted audio seconds; estimate remaining duration only with real independent remaining denominator and measured representative rates, separate cold start. One worker first, 16 GiB advisory RAM minimum; 2 workers advisory 28 GiB, only if actual memory and no swap/oversubscription; compare same settings/CPU threads and measured outputs with separate context. Do not enable INT8 based on speed alone; compare voice and stress if ever considered. Avoid repeated whole-model hashing during each chunk; current bounded pilot rechecks file identity at start/end and service/source checks between takes. Reuse accepted exact WAVs only after context/manifest/receipt review. Do not auto-QC rewrite locked chunks; legacy transaction integration still HOLD. No speculative completion time.

Result: text-level preparation only; final stock acoustic and performance evidence needs Gamebox. No production config/dictionary changes.
