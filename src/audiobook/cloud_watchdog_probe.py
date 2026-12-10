"""One-shot independent, credential-free recovery diagnosis. No remote writes."""
from datetime import datetime, timezone
import json

from .cloud_controller import GitHubLedger, AdmissionBlocked
from .cloud_gate import github_read, inspect_frozen_gate, BRANCH
from .cloud_recovery import recovery_plan


def inspect(*, request=github_read, now=None):
    if now is None:
        now = datetime.now(timezone.utc).isoformat()
    gate=inspect_frozen_gate(request,public_observation=True,dedicated_writer=True)
    snap=GitHubLedger(request,branch=BRANCH).read()
    if snap.revision!=gate["ledger_blob"]:
        raise AdmissionBlocked("WATCHDOG_LEDGER_CHANGED")
    return {"read_only":True,"observed_at":now,"ledger_blob":snap.revision,
            "execution_enabled":False,"rules_fully_verified":gate["rules_verified"],
            "recovery":recovery_plan(snap,now=now)}


if __name__=="__main__":
    print("WATCHDOG_PLAN",json.dumps(inspect(),sort_keys=True),flush=True)
