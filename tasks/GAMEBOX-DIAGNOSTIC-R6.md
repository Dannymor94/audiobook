# REV-06 — unified Gamebox diagnostic

Run only on the restored local Gamebox, after stopping all workers and checking that no orphan processes remain. From the isolated research checkout with its existing canonical output and queue layout:

```sh
uv run --offline --no-sync python -m audiobook.gamebox_diagnostic
```

For complete denominator and advisory disk estimates add `--expected-sections-file <private-json> --expected-sections-sha256 <trusted-pin> --remaining-audio-bytes <local-estimate>`. Default one CPU worker. No model loads, render, queue mutations, network requests or automatic cleanup. Existing heavy.lock must be a regular file and available exclusively; no creation or bypass. Pending or ambiguous queue blocks further scan. Exit 2 indicates a hold, exit 0 only a technical review candidate; owner listening, actual benchmark, licenses and render approval remain separate. Existing lock does not prove orphan/process-tree absence, protect against noncooperating writers or make file scans atomic. Never stop/delete a process or queue item automatically. Full hashing and double WAV scans may be expensive on actual Gamebox; local performance unmeasured. Keep JSON report private. Default report may hold for missing external inventory and disk estimate. If the lock does not exist, do not manufacture one in a different checkout to circumvent the hold; verify local layout and canonical worker lifecycle first.

REV-05 CI 48960039338 had 1110 passed, 1 failed, 3 deselected. Failure was test fixture fake_home already present. Isolate chunks in a child directory and retain strict no-write assertion. No production code change for this test fix.