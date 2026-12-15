# Interactive session investigation — 2026-12-16

Decision: HOLD automatic GPU submission. No provider mutation or new session in this investigation.

## Independently inspected evidence
- Exact diagnostic run https://github.com/Dannymor94/audiobook/actions/runs/49653628097 (commit ab4d105ad171f3c09a1b4c3034de30963c06f5c1): both deleted versions return HTTP 403 for GetKernel and GetKernelSessionStatus; CPU saved version returns explicit error. GPU quota 29.98h remaining / 30h, 0.02h used at 2026-12-15 21:37:53 UTC. No per-session accounting proof. Cancellation request serializes kernelSessionId, timeout request serializes sessionTimeoutSeconds; serialization does not establish server enforcement.
- Owner-supplied manual test GPU_TEST_PASS: two Tesla T4, computation 0.354 and 0.194 s, total 0.838 s. No independent session closure receipt.
- Official SDK main inspected: https://github.com/Kaggle/kaggle-sdk-python/blob/main/kagglesdk/kernels/services/kernels_api_service.py and types/kernels_api_service.py. SaveKernel response supplies kernel identity/version, not session ID; GetKernelSessionStatusResponse has status/failure_message only; CancelKernelSession requires exact kernel_session_id. Never infer from version.
- CreateKernelSession returns generic Operation with asynchronous GetOperation; response/metadata schema is not typed as a session receipt. Request documents T4 and TPU shapes, not a proven CPU-only shape or hard session timeout.
- https://github.com/Kaggle/kaggle-cli/issues/1169: independent report of missing session ID in live RUNNING response.
- https://github.com/Kaggle/kaggle-cli/issues/1213: reporter claims working interactive Jupyter proof of concept; maintainer explicitly declined support for this execution workflow (https://github.com/Kaggle/kaggle-cli/issues/1213#issuecomment-6026298779). Do not rely on an undocumented interactive transport for unattended GPU runs.

## Next decision
No CreateKernelSession mutation: CPU allocation and safe cleanup contract not established. Do not retry deleted jobs, infer IDs, clear UNKNOWN, re-enable old secret-bearing launchers, or claim enforced timeout. Keep public synthetic K4 manual option separate from automated controller. Manual option requires owner to explicitly stop session; no private author material. No new GPU launch from this branch. Existing protected credential and accounting gates remain unchanged. A future autonomous route needs supported exact session identification, independent stop and verified terminal/accounting evidence, or a different provider with documented lifecycle controls.
