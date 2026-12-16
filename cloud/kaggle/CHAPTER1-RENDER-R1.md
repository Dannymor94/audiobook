# Chapter 1 — Kaggle preparation R1

Status: PLAN ONLY. Branch from pinned local production candidate. Do not copy private text, author WAV, transcript, latents, manifests or generated speech to Kaggle or GitHub. No automated GPU submission. No relaxation of gamebox guard. No full book render.

## Confirmed infrastructure

- Manual T4x2 smoke: PASS (owner evidence).
- Kaggle API quota at 2026-12-16 10:47 UTC: 29.98 h remaining; deleted test identity remains UNKNOWN.
- Private public-synthetic K4 notebook staged by QUICK_SAVE, GPU/TPU/Internet disabled; exact source and metadata readback PASS: https://www.kaggle.com/code/dannymorozov/audiobook-k4-manual-49778664517
- Evidence: https://github.com/Dannymor94/audiobook/actions/runs/49778664517
- K4 speech generation not yet tested. CustomVoice FP16 is a technical probe, not author voice acceptance.

## Chapter preparation

Use a separate local checkout, verified quiet machine, existing private files and dependencies. Identify the exact chapter 1 section from the manuscript/section map; do not assume 01_ or 238 rows. With existing current manifest, local 1.7B model snapshot, reference and transcript and 1.7B latents, run:
`PYTHONPATH=src .venv/bin/python -B cloud/kaggle/prepare_chapter_plan.py --section EXACT_SECTION --tag ch1-r1`
Local output only in gitignored out/kaggle_chapter_plans; never upload or commit. Script reuses existing plan_section, prepare_synth_text, seed_for_chunk and cap; validates source coverage, manifest, pins, ordered rows, token cap, pauses, carrier and lock flags. No audio, no model load, no mutation of existing manifest. Does not verify every snapshot byte, provenance of latents, completeness of real book, or concurrent writer exclusion. Require quiescent input and separately reviewed chapter scope; no auto adoption of locked WAV. This candidate script has not run on the author's machine.

## Gates for Kaggle rendering

1. K4 technical PASS, manual stop and quota check.
2. Owner explicitly approves transferring specified author reference and chapter materials to a private Kaggle notebook/dataset, subject to rights/retention. Default remains NO TRANSFER. An author-voice test requires private inputs; public K4 cannot prove author voice.
3. Build separate GPU adapter, no patch of local host guard; exact revision/dependencies, actual dtype, single worker/device, clone mode matching reference transcript, deterministic seeds, actual carrier trimming using same ASR/alignment path, cap-hit rejection. No silent FP16 substitution for FP32 production. Model and dependencies public; no private data download/upload while internet enabled unless separately reviewed.
4. Bounded author-voice pilot: max 12 chunks/1200 chars and 180 s audio; verify duration/trim, voice, stress, naturalness and omissions on listening. Independent stop and accounting or explicit attended manual stop. No production cache writes.
5. On explicit pilot quality acceptance and exact chapter-plan approval, render chapter in small batches, one worker initially, each chunk durable WAV + receipt bound to plan/model/runtime/seed and actual WAV SHA-256. No auto retries, no overwrite, no blind reuse of existing audio. Preserve verified output locally after each batch, recheck quota and stop. No production ETA before pilot.
6. Assemble in order locally using existing audited assembly path after all chunks accepted, no music/effects; preserve old chapter; separate output version. Full decode and human listening required.

No provider resource launched by this package. No private source or voice read by cloud CI.
