# Gamebox return — read-only first entry

Run only on restored Linux danny-serv in the reviewed research checkout. Before powering up, avoid unexpected automatic queue execution if the old user service was enabled; an already enabled service can start before this script. If needed, owner/local agent must isolate the service before normal startup. This script cannot prevent boot-time execution. Do not launch the service, update dependencies or queue jobs automatically. Verify backups and private local model/reference assets separately.

From the checkout:

```bash
bash scripts/gamebox/return-check.sh
```

This reports HOLD if the installed user service is not loaded, inactive/dead, disabled or masked, has a PID, wrong KillMode or a populated/unverified reported cgroup. It does not modify service settings. Existing .venv only, offline flags, CPU, no sourcing .env, no uv sync. Then runs existing canonical-lock diagnostic with one worker, verifies service state again, and prints aggregate counts. No actual generation or approval. A disabled inactive service and empty reported cgroup do not prove all manually launched processes have stopped; check those locally. A missing unit/manager is a conservative hold. No automatic repair. Do not use the historical README enable --now instructions during return.

For complete denominator and advisory disk estimate, pass independently verified local section inventory and pin, and remaining estimated PCM bytes:

```bash
bash scripts/gamebox/return-check.sh --expected-sections-file PRIVATE.json --expected-sections-sha256 TRUSTED_PIN --remaining-audio-bytes N
```

Without these inputs, unknown denominator/disk estimate remains a hold. No invented book totals. The report never authorizes rendering or release, even if it says local_review_candidate. No hard network sandbox; offline library flags and no network commands in the wrapper. Actual author voice, licenses, hardware, process tree, backup integrity, benchmark and listening still require local verification. Eleven synthetic test cases.