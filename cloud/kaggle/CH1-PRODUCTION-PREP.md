# Chapter 1: production text preparation (after R9)

**Status: TEXT_OVERLAY_PREPARED / FULL_PLAN_REQUIRED / NO_GPU_LAUNCH.**

Stop iterative single-fragment GPU experiments. Keep the accepted R5 voice/reference/model and R8.2/R9 LoRA+Unicode approach as a *candidate*, not as a verified acoustic solution. No full render is authorized by this prep stage.

## Actual private-input review (2026-12-22)

- 238/238 manifest chunks, 2,380 linked word occurrences, verified exact linked file and complete multiset match with the archived map; source plan SHA bound to the previously verified pilot.
- Original map: 2,247 auto, 133 unresolved. Revised overlay: 2,379 proposed annotations (including 132 of 133 previously unresolved); 1 context is still insufficient. Existing automatic entries are not independent phonetic verification. Context decisions were based on partial, multivowel neighboring words, not complete source sentences.
- All 7 available original pilot inputs transform with exact source-span match. 102/102 linked occurrences applied, 0 unmatched or unlinked multivowel occurrences in these 7 inputs. These are CPU checks only.
- Codes and aggregate evidence only in the public repository. Private overlay, source plan, sentence inputs and sound stay private.

## Recover the exact original full plan (not the seven-row pilot)

The full plan was originally exported by `cloud/kaggle/prepare_chapter_plan.py` into `out/kaggle_chapter_plans/`. The digest of the original bytes is
`302ec082901a4fe9b828fb664f3ab1b2b4b50de88a6139a7ed327faeca1e5442`.
The original is distinct from `ch1-r6-pilot.json`. If unavailable, regenerate from the exact original repository/data/config state and verify its hash. Never select a different plan silently.

With the matching 238-row plan and the private companion overlay:

```sh
python3 cloud/kaggle/prepare_ch1_unicode.py FULL_PLAN.json ch1-production-stress-overlay.private.json NEW_OUTPUT_DIR
```

This performs CPU-only preparation, validates the matching source plan and overlay pins, retains the original item and proposed item per source ID, seed, cap, pause and anchor, emits an independent report, and refuses to replace an output directory. It does NOT generate audio. Carrier/locked/cap/mismatched spans and unresolved/unlinked words are flagged, not skipped or declared usable. Original plan, source and caches are unchanged.

Run synthetic tests with `cd cloud/kaggle && python3 -m unittest -v test_prepare_ch1_unicode`.

## Remaining gates (one final control, not a series)

1. Recover original full plan; run entire 238-row preparation; review any flagged items and resolve source text context, carrier and locked take semantics. Check cap/seed order, timing, chapter assembly and coverage. Verify real inter-session checkpoint recovery before production. 
2. Use **one** control run of a representative batch from the actual prepared chapter with frozen runtime. Review correctness of pronunciation, regressions and voice. The exact previously accepted R8.2 A sample is a reference, not a guarantee of all-word annotation sounding natural. No further incremental fragment rounds if this gate fails; reassess method.
3. Only on accepted control and explicit full-chapter authorization, execute bounded/resumable production. Stop and retain partial work when quota/time expires. Check missing/duplicate rows, cap hits, WAV identity, ordering, pauses and assembly. Then listen to and review the complete chapter. Technical PASS is not acoustic PASS.

The code does not upload data, install dependencies, render, or submit Kaggle jobs. The full original plan was not available at the time of this revision. The seven-row CPU check cannot establish full-plan compatibility.
