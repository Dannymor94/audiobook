# Quality preflight C — measured production throughput R1

Separate quality-preflight research branch, frozen production b881c6a unchanged. A+B CI 49064671972 PASS. No real Gamebox access; no benchmark or acoustic measurement performed.

## Source findings and priority

1. worker._worker_loop assigns BLAS environment from explicit cpu_threads or full os.cpu_count, while device.threads_per_worker splits default Torch threads by worker count. Two workers can oversubscribe. generation_context intentionally records current behavior. No patch to production defaults; first measure one worker with explicit reviewed thread budget, then separate two-worker trial only if resources and quality justify it. Check actual process CPU affinity and cgroup quotas; logical CPUs alone do not describe available compute.
2. bench.effective_rtf excludes model startup, carrier trim, failed attempts, file checks, and listening. It measures generated audio, not accepted speech. Old bench proc calls synthesize directly without full production input/cap; do not run as production capacity proof.
3. TimeoutSynth keeps weights and latents resident, but timeout respawn loads again. Avoid repeated grids and use a representative bounded pilot; do not weaken caps/retry limits. Existing guarded pilot never retries automatically. Model file hashing at context verification is deliberate; do not remove integrity checks to improve speed.
4. reuse.leaders scans across book and validates WAVs but matches legacy hash, which is not a full context pin. Keep verified existing audio, reject unproven reuse. No bulk rerender of accepted material, no approximate hash cache or production migration. Need actual book inventory and context review before estimating savings.
5. Current parallel legacy path uses static groups and has process-safety caveats documented R9. Do not start it merely because 2-worker benchmark is faster. Full render remains blocked.

## Metric and local tool

Pilot receipt records wall_ms per take (synthesis + trim + verification + WAV persistence, excluding initial verify and startup), duration_ms of kept audio. New read-only pilot_throughput module joins independently reviewed exact audio identities with a complete verified pilot package. All takes including rejected count toward cost. Missing or uncertain ratings are never silently accepted. Input review JSON schema: policy pilot-throughput-review-v1; ready_sha256 exact READY pin; ratings array {id,wav_sha256,decision} (accepted/rejected/uncertain) with every take exactly once; observed_elapsed_ms optional, independently measured from command launch to completion including model load and checks. This is operator-provided timing, not trusted instrumentation. Listening time measured separately; the resulting rate is not final chapter acceptance or full-book ETA.

```bash
.venv/bin/python -B -m audiobook.pilot_throughput --tag trial01 --ready-sha256 PIN --review PRIVATE.json --review-sha256 PIN
```

Local only, stopped service and existing lock. No write to cache or report file. Report generated take RTF, accepted take RTF and accepted audio seconds/hour if elapsed provided; no estimate if denominator absent. Example synthetic: 15s generated, 10s accepted, 90s summed take wall, 120s elapsed => generated take RTF 6, accepted take RTF 9, end-to-end accepted RTF 12, 300 accepted audio seconds/hour. Not Gamebox measurements. Seven synthetic cases.

## Bounded actual test plan

C0: inventory available RAM, disk, CPU affinity/cgroup quota, actual model identity and licenses, old service disabled and processes checked; independent expected section inventory and backup. One worker RAM planning 16 GiB, two 28 GiB (12 GiB per copy plus 4 GiB reserve), not measured requirements. Account for Whisper/native libraries, filesystem, OS, peak and swap; abort on pressure. Do not create another GPU run.

C1: reuse the already required B0 control pilot as baseline measurement; no extra generation just for timing. Record launch-to-exit wall time externally, exact READY pin, per-take receipts, owner-rated decisions. Observe process-tree memory/CPU/swap and cold start separately using local operator measurements; no new dependencies. Report acceptance yield, first-load cost and representative RTF. If output quality insufficient, fix that before optimizing CPU.

C2: only if actual bottleneck and acceptance permit, compare fixed CPU thread options at one worker using same reviewed seed/input/ref/snapshot, separate pinned context and isolated candidate path. Test a half-thread alternative only if evidence of oversubscription. At most 4 representative pairs; stop if swap/failure or unacceptable audio. Candidate settings can change numerical output. No automatic thread change.

C3: two workers only when memory headroom, affinity/quota and process containment support it. Explicit equal Torch/BLAS budget per worker, compare end-to-end accepted audio per hour over same workload. Account for model startup twice; no hidden model reloads or unbounded worker restart. Existing fixed-config pilot executor does not implement this 2-worker A/B; requires separate reviewed implementation or owner-local benchmark. No bypass of guards.

C4: calculate remaining time only after real independent remaining audio denominator and representative accepted throughput, with cold starts and QC/assembly separately budgeted. Do not extrapolate synthetic rates or use total historical 12h estimate as fact. Select fastest quality-acceptable configuration, freeze it before rendering. No production authorization from metrics.

## Conclusion

A: exact-input audit, B: naturalness test matrix, C: throughput evidence and plan. Stop adding research machinery pending Gamebox; none of A/B/C changes the frozen operating checkout. Keep private reference and manuscript local. No automatic approval, render or merge.
