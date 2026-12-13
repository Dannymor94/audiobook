# Quality preflight — final review R1

Date: 2026-12-13. Frozen operating branch research/production-readiness-v1 at b881c6a405ccfdbaa4636f36f74d8a5345ff8993, CI 49026162701 (1215 passed, 3 deselected). Research branch baseline 1432d510d672a3505223767533bb22176d86d4a4, CI 49066366934 PASS. No code change to operating branch.

## Verdict

A: exact-input pronunciation audit is optional and read-only; matches are not verified stress. Local book/dictionary inventory still unknown.
B: public synthetic one-factor listening design is ready; not a new executable A/B renderer. Only run variants if baseline fails. No inference from robotic CF demos to author voice.
C: read-only accepted-pilot throughput calculation; no real speed measured, no two-worker authorization. A completed pilot must have all take hashes and explicit listener decisions; unknown elapsed means no end-to-end rate.
Compatibility: actual plan uses selected id/chunk_hash/input_identity/seed and context_sha256; actual take receipt adds WAV hash, duration_ms and wall_ms. READY binds ordered receipts and plan pin. New synthetic integration test uses actual pilot writer + recovery reader + throughput summary with simulated timings, not model output. Protect against symlinked attempt folder, recheck pinned independent section inventory, prevent lower advisory RAM reserve. Final CI required. Source-level review is not a new independent full production audit.

## Minimal handoff — do not run everything

0. Safe boot: prevent legacy queue autostart, check running processes, backup private data before checkout changes. Follow GAMEBOX-OPERATING-R1.md. Confirm local model snapshot revision/license, exact ref/transcript/latents. Existing pilot executor requires the hardcoded stock revision; verify locally, do not bypass or download another model automatically.
1. Keep the frozen operating checkout. Run return-check.sh with independent section inventory and remaining disk estimate once those inputs are ready; inspect HOLDs. Preliminary run without them is optional, not mandatory duplicate work. Do not repair speculative issues or start queued jobs.
2. On confirmed technical candidate, create existing bounded control_pilot plan in same checkout (max 12 chunks / 1200 chars). Exact plan pin and separate owner pilot approval required. No global setting change.
3. Run only the existing B0 pilot, one worker, no automatic retry. Observe elapsed from launch to exit, peak RAM/swap, and cold start while it runs; no extra render for benchmark. Owner listens to retained WAVs once, rates correctness, stress, voice, naturalness and issues. Same accepted/rejected/uncertain decisions feed throughput. No need to re-listen solely for C.
4. If B0 acceptable, skip B1–B4 and C2/C3; evaluate representative single chapter, preserve reviewed existing audio. If B0 fails, target one factor using the A/B design; exact-input audit or dictionary-impact plan only as needed. Separate experiment runner not yet implemented; no bypass of existing pilot guards. Do not run old ref_compare/cache or bulk QC automatically.
5. The quality research checkout is optional, not a replacement for the frozen operating checkout. To analyze existing completed pilot data, use separately reviewed local research environment against read-only copied evidence or equivalent approved local access; actual paths.OUT is tied to checkout. Do not run it against a different output tree by accident, do not copy private files to cloud. Changing checkout changes generation context; never reuse an old plan for a different code digest. Keep accepted historical pilot evidence intact. Re-evaluate only when new generation required.
6. Full-book synthesis remains BLOCKED until owner explicitly approves sound/settings and the single chapter path and recovery policy. Real chapter/render integration and source completeness are not yet proven. No automatic release.

Stop feature expansion. Pending host and actual local evidence are the critical path. No new GPU runs, paid services, publication, production merge, or private-data transfer.
