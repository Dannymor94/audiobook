# CH1 manifest-derived production candidate — 2026-12-22

**TEXT_PLAN_PASS / FINAL_CONTROL_READY / NO_FULL_RENDER_AUTHORIZATION**

The owner supplied the original manifest. Exact file SHA-256 agrees with the archived map; 238/238 ordered source IDs and SHA1 anchors, 2,380/2,380 multivowel source spans matched with no unlinked spans. The last disputed occurrence was resolved from the full source sentence. Per-occurrence proposals are explicit U+0301 or ё; the original manuscript and cache are unchanged. The lexical checks permit only stress marks/case and verified е→ё restoration. No acoustic accuracy is claimed.

The prior original full plan could not be exported from the owner's Mac because it returned an opaque local ValueError. This candidate uses the verified manifest directly, has a **distinct schema and fresh identity**, and does not claim byte identity to the original full-plan JSON. It preserves source identity, order, original derived or overridden seeds, pauses, continuation/open-end flags, and the 227 recorded lead-ins (19 neutral, 208 exact previous-chunk word suffixes). All eleven remaining rows have no carrier. No locked takes. Five open-end rows require acoustic review. All seven original pilot rows match source/seed/cap/pause and lexical input after ignoring the intended stress and ё differences.

The input cap follows the original R6 length formula, excluding new acute characters. 238 rows, cap total 72,952, max 486. Six actual plan rows selected for ONE final control, aggregate cap 1819, balanced across 2 T4. The full plan, control file, contextual decision, manuscript and audio are private. Public code and notebook do not embed the new manuscript.

## Run one final control

- Import [Audiobook-CH1-Final-Control.ipynb](Audiobook-CH1-Final-Control.ipynb); attach the same private three R9 datasets and one private dataset containing the separately delivered `ch1-final-control.private.json` (do NOT upload the full production plan).
- GPU T4 x2, Internet On for public model and package downloads, Run All, no edits.
- The notebook uses the same pinned R9 worker / adapter and frozen seed. It performs a public-model CPU Whisper preflight (Systran/faster-whisper-small revision `536b0662742c02347bc0e980a01041f333bce120` and specific model.bin SHA), downloads no private material to an external model endpoint, checks strict carrier seam alignment and saves both raw and listen-ready WAV when trim passes. A trim failure is a blocking review item. Initial GPU and CPU setup are still to be verified in live Kaggle; local tests use synthetic audio/timestamps only.
- 900 s program deadline; download results ZIP or the raw/partial ZIP and stop session even on error.

CPU tests 61/61 including the prior R8.2/R9 suite and synthetic manifest/span/carrier/seam/PCM/ZIP tests. Exact real private control-plan parse and profile/seed/cap/pause crosschecks PASS. The original source plan was not available. Chapter rendering requires a production renderer (resume across sessions, actual cap-retry policy, trim, ordered assembly), separate authorization and an accepted final control. Do not iterate another series of tiny pilots; reassess method if the control is unacceptable.
