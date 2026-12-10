# V05 operations — production gate, 2026-12-08

Status: GPU NO GO. This document does not authorize submission.

## Canonical journal

Candidate operational branch: `ops/gpu-ledger`, initialized at `cb4794d8b2226b2b5a6a8166a1df9edb3b0821cd`. The journal `cloud/ledger/gpu-events.jsonl` is unchanged (blob `12f952c89c39ae1a354c7f84cca20bd350fcce7b`). No admission or release is recorded. Development branches are not operational ledgers. Do not enable a live controller until exact branch protection and the dedicated writer identity are verified.

Owner-only administrative setup:
- https://github.com/Dannymor94/audiobook/settings/rules — new branch ruleset, Active, include only `refs/heads/ops/gpu-ledger` (exact branch name).
- `gpu-ledger-immutable`: block force pushes and restrict deletions; empty bypass list.
- Separate `gpu-ledger-writers`: restrict updates; initially empty bypass list (freeze). Later admit only a dedicated controller identity after independent review; never bypass the immutable ruleset. No broad administrator bypass.
- Do not target main or development branches. Do not paste credentials into chat. Verify the resulting rules before any CAS write. The existing public repository must not contain author manuscript, author voice or private artifacts.

## Legacy UNKNOWN

Last read-only evidence: run 48011842448, observed 2026-12-08T07:35:10.635809Z; total/remaining 30h, used 0h, next refresh 2026-12-12 UTC. Exact legacy job remains UNKNOWN. Quota evidence is now historical and cannot authorize admission.

Owner support request at https://www.kaggle.com/contact:
"Please confirm the definitive state of deleted notebook version dannymorozov/audiobook-public-smoke-46019695614/1, submitted on 2026-11-27 at 14:51:50 UTC. The status API no longer returns a definitive state. Please confirm whether it can ever execute again or consume GPU quota, whether all associated GPU usage has been settled, and whether any pending session must be cancelled. Our GPU admission is blocked pending authoritative confirmation. Please also clarify how quota is charged for GPU T4 x2, and the maximum queue lifetime for saved GPU notebook versions."

No automatic terminal transition from deletion, elapsed wall time, a quota reset or 0h usage. Keep the historical event chain. Record exact provider evidence and independent review before any release.

## T4 and image

Official Kaggle CLI issue https://github.com/Kaggle/kaggle-cli/issues/1196 (2026-09-17) confirms NvidiaTeslaT4 maps to two T4 cards. This confirms allocation semantics in the documented pool, not account availability or billing. Keep 1200 GPU-seconds conservative bound at 600s provider timeout. Runtime still needs actual qualification.

Official release https://github.com/Kaggle/docker-python/releases/tag/v174-GPU-151618ddd491958a87b4badd21e5e9fb646f408ad4582dcdde1c331f53864d71 identifies v174. Public CI run 48015325694 attempted digest-only OCI manifest inspection on the published private-byod registry and public GPU registry, both unavailable. No image layers downloaded. This does not prove the registry is globally inaccessible. Need actual target image/ABI evidence before creating compatible frozen runtime. Do not use the GitHub CPU package as a CUDA-compatible package.

## Release gate

Before first synthetic GPU smoke: protected journal and isolated writer, authoritative legacy reconciliation, fresh quota, exact provider timeout/allocation/accounting evidence, verified target runtime/model/plan and mounted inputs, trusted live controller adapter, independent review. Preserve zero-spend guard, 20% quota reserve and single-job limit. Never launch full book under this gate.

## 2026-12-10 production handoff — zero-spend chapter rendering

Owner authorizes free compute, including public platforms. Budget is zero: no paid credits, subscriptions, overage, or automatic billing. Public code and synthetic fixtures may be used publicly; author manuscript, reference recordings, latents and rendered author audio are private by default. Do not send author material through public artifacts or logs. Full-book execution remains gated by accepted author-voice chapter quality.

### Legacy evidence update (redacted operational summary)
Kaggle Support's reply dated 2026-12-09 11:55 UTC was read directly in the owner's mailbox. It identifies the same historical notebook/version discussed above. Support confirms:
- the notebook was deleted on November 27 and its pending T4 x2 run was cancelled;
- the run never started, consumed no quota, and cannot start or consume quota now;
- status for a deleted notebook is unavailable by design;
- queue waiting does not consume GPU quota; T4 x2 is billed as one quota hour per elapsed running hour;
- maximum GPU session duration is 12 hours; weekly quota resets Saturday 00:00 UTC.

This is sufficient provider evidence to prepare a scoped CANCELLED reconciliation, not VERIFIED or COMPLETE. The original email stays in the owner's mailbox. This public summary is not a cryptographic receipt or an authenticated runtime verifier. Independently validate the exact provider reply and canonicalize a minimal evidence receipt before any ledger mutation. Append only through the dedicated authorized writer with CAS, preserving both original events and the immutable anchor. Do not weaken rules, bypass protection, or use stale quota as admission. The existing conservative 2x reservation remains until accounting changes are reviewed and tested; distinguish card allocation from billed quota multiplier.

### Minimal production order
1. Establish the authorized narrow journal writer and reconcile the exact legacy job; refresh live quota and preserve the 20% reserve.
2. Finish the live provider adapter and admission-bound executable for a single bounded synthetic GPU smoke, with stop/receipt/recovery validation. No author data in smoke.
3. Validate private transport, existing author reference/latent provenance, chapter manifest and reusable WAV hashes; exclude already valid chunks.
4. Render missing chunks of chapter 1 in resumable batches; persist and verify each completed batch before advancing. Preserve accepted WAVs and stage repair candidates separately.
5. Check lexical completeness, risk-directed human stress listening and voice/pacing; assemble chapter MP3. Obtain owner acceptance before advancing the production queue chapter by chapter.
6. Measure effective RTF including overhead and retries; schedule within available free budget, reserve and reset boundaries. Fall back only to qualified free resources, not billing.

Status at this handoff: provider reply obtained; protected journal unchanged, writer and live adapter not yet qualified. GPU remains NO GO until gates pass. No render, quota debit, author data transfer, or ruleset modification performed by this documentation change.

## PROD-02 reconciliation result, 2026-12-10

Owner provisioned dedicated GitHub App 6148101 (Audiobook GPU Controller), installed only on audiobook. Read-only auth run 48528211497 succeeded with repository-scoped token and revocation. The owner added only this app to writers rule 29003996; immutable rule 29001892 remains active with no bypass. One-shot reconciliation 48528856253 succeeded, exact append with CAS and readback. Canonical head c9cb0142758554d1cb7321317cba855230f66919; journal blob 9431b459b41197bdfd636d11254244cf714d5160. The historical job is CANCELLED, original two entries preserved. Original support email remains private. Do not retry the reconciliation workflow. Current gate stays NO GO until a verified provider adapter and runtime qualify. The App credential is repository-scoped, not inherently file-scoped; future writer code must enforce exact ledger path and protect secret-bearing workflows.

## PROD-04 status handling correction

The exact test notebook was deleted after a missing status response; deletion acknowledgement and repeat quota 30/30h are recorded in issue #26. Raw CPU control returned HTTP 200 without status; SDK reports default QUEUED. Treat missing, unsupported or transport-error responses as UNKNOWN, never terminal. Retry read-only observations within a fixed 90s queue budget, 60s from observed RUNNING, and 150s absolute budget; keep 120s requested provider timeout and 35s compute watchdog. No reset of deadline or duplicate delete. Persist results then exit immediately; download/QA on CPU only. Previous job remains UNKNOWN until independent terminal/accounting evidence; no new GPU launch from this change. Numeric status encoding is deliberately unqualified and remains UNKNOWN.

### Stop acknowledgement hardening

Review found DeleteKernel may return HTTP 200 with a logical error field (ApiDeleteKernelResponse.error_message). The original test did not inspect that field; its logged deletion acknowledgement is insufficient as a definitive terminal receipt. Both cancellation and deletion now reject malformed or error-bearing replies; accepted replies are still not terminal proof. Request exact-job confirmation from Kaggle support before release of the 120-second hold. No new GPU submission. CI for status correction: run 48550176975, 972 passed, 3 deselected.

## GPU-FIX audit package 1 (2026-12-10)

Live GPU entrypoint disabled pending independent timeout/accelerator qualification. Candidate no longer asserts provider timeout or allocation verified. Stale hardcoded post-legacy blob removed from candidate; historical anchor and CAS remain. Recovery module generates exact-job decisions and terminal candidates only after trusted external evidence; no network submission or mutation. Unknown without remote identity cannot be guessed, terminal accounting required, usage overrun recorded. Stop fallback now handles cancellation rejection/transport exceptions for exact disposable fixture only. Inventory rejects entirely silent WAV without changing approved files. No live watchdog deployment, no secret migration, no GPU run. Next gates: authenticated provider response, protected credential environment, independent watchdog deployment and integration test, runtime qualification. Do not run candidate directly.
