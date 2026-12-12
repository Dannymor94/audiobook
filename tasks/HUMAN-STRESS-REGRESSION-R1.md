# Frozen human stress regression R1

43 historical owner ratings from V08, V09, V10, V11 and V15, joined on run, sample identity and exact recorded audio SHA-256 against pinned published manifests. Raw rating objects preserved; both source commits, paths and Git blob identities recorded. No audio retrieved/rehashed in this pass. V08 excerpts and V09 full phrases may share generation ancestry; counts are not independent observations. V09 A/B encoding is per-manifest source_id, not a global label. V15 sample 9 remains raw wrong but ambiguous for binary evaluation. 33 correct / 10 wrong raw; 33 correct / 9 wrong unambiguous. Four lexical human-correct ratings disagree with ASR. No naturalness/author voice claims on synthetic reference.

Evaluator requires exact test/run/sample and SHA-256, rejects duplicates, counts missed defects, false alarms, abstention and missing coverage. No new audio may inherit historical human labels. The six regression tests use oracle fixtures to test evaluator mechanics; no actual detector ran. Predictions must be produced blind to labels, independently of this file; this evaluator does not prove that condition. A perfect retrospective match is not generalization or production approval. Actual original audio rehashing, held-out human listening, model/license/author voice gate remain outstanding. No GPU or new TTS.

```sh
uv run --offline --no-sync python -m audiobook.human_stress_regression --fixture tests/fixtures/human-stress-v1.json
```

Optional --predictions JSON array: each item has test, run, sample (string), sha256, prediction (correct/wrong/abstain). Predictions are not provided as an oracle to acoustic inference.