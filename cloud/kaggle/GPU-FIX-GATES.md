# GPU-FIX operating gates

Status: no new GPU launch. The production entry point is fail-closed.

| Gate | Requirement | Evidence |
| --- | --- | --- |
| 1 | Exact terminal and final accounting for gpu-stop-48532221601 | Pending provider response (case 285446) |
| 2 | Provider timeout 120s and accelerator allocation independently verified | Pending provider / runtime evidence |
| 3 | Secrets confined to a protected Actions environment or dedicated local service | Owner action required |
| 4 | Independent watchdog able to stop exact job after loss of launcher | Read-only diagnostic implemented; live stop route and deployment pending |
| 5 | Fault-injection integration tests | Pending |
| 6 | START/COMPUTE/STOP public synthetic fixture with receipt and settled usage | Pending |

## Credential setup (owner)

The current repository-level GPU_CONTROLLER_PRIVATE_KEY and KAGGLE_API_TOKEN
are broad credentials. Do not copy their values into issues, chats, logs or
source. Disable unused secret-bearing workflows and remove repository-level
credentials until a protected writer is ready. Rotate any previously exposed
keys. Before enabling a new workflow, configure a dedicated protected
environment with exact allowed protected ref, required owner approval if
available, no self-approval if available, and no secret fallback. Pin actions
and dependencies. Dedicated app bypass must remain confined to the writers
rule; immutable history rule must have no bypass. GitHub App contents write
permission is repository-wide even with an exact code-level path allowlist.

## Independent recovery diagnosis

Run on a separate CPU process, without secrets:

    PYTHONPATH=src python3 -m audiobook.cloud_watchdog_probe

This is a read-only one-shot diagnostic, not yet a deployed watchdog or an
automatic stopper. It reads the live canonical journal and emits an exact
recovery decision. Missing status, a 403 after deletion, stale quota, or
elapsed time alone are not terminal evidence. A trusted verifier must
authenticate exact receipt and accounting; append using canonical CAS.
Do not start a new job on an UNKNOWN hold, even after quota reset.

For future production, independent stop worker must be on a different
failure domain from launcher, with exact identity and bounded retries,
durable leases, provider timeout and no automatic submission. Stop and
reconcile even if launcher or CI disappears; do not claim independent
coverage before an interruption drill succeeds.

## Watchdog stop contract

`audiobook.cloud_watchdog.tick` is a dependency-injected independent worker tick.
It reads a durable snapshot, verifies exact provider identity, CAS-claims a
single stop attempt before cancelling, and keeps the hold on acknowledgement
or ambiguity. It has no submit or delete operation. It verifies the session
again after claiming. A lost stop response cannot cause automatic repetition.
A terminal receipt must separately verify exact identity, state and settled
accounting. Existing UNKNOWN jobs require reconciliation rather than blind
cancellation. Synthetic interruption and failure tests accompany this module.
A live authenticated adapter and separate deployment are still required.

## Credential exposure reduction

At this revision the eight legacy workflows that consumed Kaggle or GitHub
App credentials have been changed on the safety branch: seven are inert
manual-only placeholders and the K04 synthetic test workflow no longer
contains its credential-bearing job. Historical run links remain valid.
This does not disable older copies on other branches or revoke repository
secrets. The owner must remove repository-scoped keys and rotate exposed
credentials. The protected environment is not yet provisioned. Do not
re-enable the GPU launcher or place secrets in an unprotected environment.
Watchdog synthetic regression run 48590071289: 1017 passed, 3 deselected.
Support follow-up for case 285446 sent; exact terminal receipt still pending.

## GPU-FIX package 3: canonical writes and recovery escalation

One shared GitHubLedger CAS now preserves historical raw bytes, verifies the
prior revision before PUT and checks the exact appended bytes on readback.
Removed duplicate CAS implementation from the disabled candidate.
An overdue UNKNOWN with a durable remote identity may be stopped only on
fresh authenticated active-session observations, and never by inferring an
ID from a version. An existing durable stop claim is explicitly escalated
for reconciliation, not retried. Missing stop acknowledgement remains
ambiguous. This is a synthetic contract, not a deployed stop service.
No changes to the operational ledger or credentials; no GPU launch.
