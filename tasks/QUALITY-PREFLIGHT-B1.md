# Quality preflight B — naturalness and voice fidelity (R1)

Base research branch ad555d0; frozen production readiness b881c6a stays unchanged. A CI 49062212308: 1218 passed, 2 failed, 3 deselected. Both failures are KeyError for a zero-valued report counter. Explicit zero fields added, no change to matching. CI required.

## Observations from actual source, not acoustic claims

- synth.compute_latents uses ICL (reference audio + exact transcript) when ref_text is provided; otherwise x-vector-only. Reference choice changes more than timbre; duration and speaking style can influence tempo. A wrong transcript is a plausible quality risk, not a confirmed cause here. Inspect actual local ref audio and exact transcription first; never upload them.
- synth.synthesize passes temperature and optional token cap to generate_voice_clone; no speed knob (speed != 1 raises). Do not promise speed/expressiveness changes from unsupported settings or introduce pitch shifting. Baseline tracked temperature=1.0. Candidate 0.8 is deliberately experimental, not known better.
- worker uses a persistent process, precomputed latents, seed and threads. Same seed alone does not ensure identical waveform across runtime/model/CPU settings. Record complete pinned context. Retry with another seed invalidates one-factor comparison.
- ref_compare.render_candidate skips existing hash16 WAV and discards actual retry seed; render_tag is truncated and does not bind complete runtime identity. ensure_latents caches by candidate tag/model variant without snapshot revision validation. Do not rely on this legacy command for controlled comparison. Do not delete its old output.
- leadin.trim_carrier aligns Whisper word timestamps and cuts at first own-word alignment; its DP can pair a substitution, not necessarily an exact word match, and it counts carrier words before respelling. A phrase rewrite or ASR error can affect boundary. Test audible leftovers / clipped first syllable. No automatic trimming changes without evidence.
- Assembly trims edges and inserts configured pauses (350/900 ms baseline sentence/paragraph). Pauses can influence perceived rhythm independently of voice, but don't fix wrong stress or poor source generation. Inspect raw kept WAV before mastering; compare assembly pauses using copies of identical WAVs, without new TTS. Existing master uses loudnorm/highpass; no music/effects and no enhancement of expressiveness by processing.
- Legacy calibrate source includes stale XTTS-v2 label and unsupported speed experiments; not a valid new stock Qwen audition route. Avoid automatically launching grids.

## Minimal experiment order

B0 — after restored Gamebox, exact existing approved baseline and bounded control pilot; hear voice, lexical/stress, onset/end, continuity. If acceptable, stop research, keep baseline and advance to controlled chapter. No need to run all variants.

B1 — if necessary, four paired temperature contexts in tests/fixtures/naturalness-public-v1.json: heading, paragraph, continuation, question. Public fixture is artificial, no book content. One explicit seed per pair, temperature 1.0 vs 0.8, same exact text preparation/carrier/dictionary/ref/latents/snapshot/runtime/cap. 8 takes, no automatic retries, max 180 s accepted audio in round, separate owner-approved isolated runner only. If local source chunks used instead, use exact baseline seed and input pin; create a private plan. No fake estimate of actual elapsed time. Existing fixed-config pilot executor cannot execute arbitrary variant plans; do not use overrides to bypass its guards.

B2 — only if short/continuation quality or first-word clipping remains: 2 carrier on/off pairs, only contexts where actual baseline carrier exists. Same chosen temperature, same seed, unchanged ref and body text; 4 takes maximum. Compare first/last words, residual carrier and tempo. Exact input changes must be hash-bound; experimental outputs never live cache.

B3 — if voice itself is wrong after B1/B2, one alternate locally approved reference from same author, exact reviewed transcript, fresh pinned model-specific ICL latents, matched text and seed, two representative pairs. No reference switch without owner approval; recompute latents once, never auto-download weights. Separate context. No claim more or shorter reference is always better.

B4 — if only rhythm across joins is unsatisfactory, assemble same accepted WAV copies with baseline and candidate sentence/paragraph pauses, one factor at a time; no model call. Preserve original WAV. Review first/last word, silence and transition. No change until listener chooses.

## Blind listening decision

Private pack must contain only neutral pair IDs and WAVs (no source text or settings in filenames), counterbalanced A/B ordering, exact SHA-256 per audio; private mapping retained locally. Listen to both variants at equal playback level without changing original WAV. Mark lexical and stress separately (correct/wrong/uncertain); voice matches author / does not / uncertain; naturalness 1–5 (1 robotic, 3 understandable but noticeably synthetic, 5 convincing author reading); preference A/B/tie/uncertain. Note clipping, carrier leakage, repetitions and pauses. A known lexical/stress defect or wrong voice disqualifies a take regardless of naturalness. Uncertain is not pass. Prefer baseline on ties; a candidate needs consistent preference without new defects; ambiguous pairs alone get a second seed. Four pairs cannot establish population-level superiority; owner approval and representative chapter still required. No ASR score used as automatic acceptance. No fabricated acoustic results.

## Handoff to C

Measure baseline accepted audio per elapsed second, startup, trim, peak process-tree memory/swap and failure/retry counts on actual host; current bench effective_rtf = max worker generation times / summed generated audio, excludes start/trim/validation and is not end-to-end accepted throughput. Existing worker sets BLAS env from full CPU count by default even if torch threads split among workers; check oversubscription before 2-worker trial. Never change CPU threads while treating previous output as byte-identical. Package C will specify measured gate; no speculative duration.

Status: source audit and bounded public test design done, not executed acoustically. No model run, no working dictionary/settings changes, no GPU/cloud, no publication.