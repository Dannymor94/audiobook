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
