# Final integration review R9 — research branch

Baseline 7747785: CI 49024480860 FAIL, 1213 passed, 1 portability failure (path concatenation), 3 deselected. Fixed pathlib paths. Added real end-to-end synthetic integration: full chapter assembly and actual two-pass mastering, two independent complete book version builds, pinned validation, local select/rollback and original WAV preservation. This is core API integration, not real Gamebox CLI test. CI required. Also reject unexpected directories in version package and recognize new assembly/export processes in preflight. Updated operating guide.

## Gate decisions

- Technical preparation: candidate after green CI. Do not equate synthetic CI with production approval.
- Local host: BLOCKED pending restored Gamebox, actual stopped service/process review, local backup, model/latent/reference/license and independent scope. No remote access to Gamebox from this review.
- Pilot: implemented, no actual author voice test. Requires exact final checkout, actual plan pin, explicit pilot approval. Hardcoded stock snapshot must be verified locally. Full context includes source/code/dependency hashes, so changes invalidate old plans and transaction receipts. No automatic retry.
- Chapter render: BLOCKED. Existing production synth path is legacy; transaction path remains opt-in research, and legacy QC/reuse/redo can change WAVs. No proven safe automatic resume for real data or integrated production render-to-approved-chapter workflow. New assembly accepts independently approved exact WAV hashes, not automatically generated approval. Do not enable all research features together.
- Final delivery: core stage consumes pinned historical chapter receipts and independent approved inventory; no claim of current underlying live source identity. Before accepting a chapter receipt run chapter_stage.verify_bundle against exact reviewed inputs. Actual M4B speech equivalence, long-book timing and owner listening remain open. Local selection is not upload/publication.
- Remaining process risk: old autoqueue can start before gate; inherited lock env/direct Python APIs/old checkout bypass cooperative controls; parent-death guard is not cgroup containment. Partial stage outputs retained; operator reviews after interruption. Never infer quiescence from stale PID.
- Privacy: no author text, voice, model weights, real WAVs or outputs used. No new GPU runs, paid resources, merge or production activation.

## Freeze scope

Stop expanding research features. Next useful action after final CI: restored host return-check, aggregate JSON, resolve actual holds. Then owner approves exact bounded pilot and hears output. Only after acceptable quality and measured RTF decide safest single-chapter synthesis route; do not authorize full book or silently change pronunciation. Final delivery after explicit approval and complete independent inventory. All manual preparation steps are documented; no invented chapter count or ETA.