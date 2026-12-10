"""Live read-only gate for the frozen operational GPU ledger.

No provider token, write endpoint or submission implementation is available
here. The historical anchor must remain present even after future appends.
"""
from __future__ import annotations

import json
from urllib.request import Request, HTTPRedirectHandler, build_opener

from .cloud_controller import AdmissionBlocked, GitHubLedger
from .cloud_quota import ACTIVE, replay

REPO = "Dannymor94/audiobook"
BRANCH = "ops/gpu-ledger"
REF = "refs/heads/ops/gpu-ledger"
BASE = "/repos/Dannymor94/audiobook"
IMMUTABLE_ID = 29001892
WRITERS_ID = 29003996
CONTROLLER_APP_ID = 6148101
ANCHOR_BLOB = "12f952c89c39ae1a354c7f84cca20bd350fcce7b"
ANCHOR_COMMIT = "cb4794d8b2226b2b5a6a8166a1df9edb3b0821cd"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise AdmissionBlocked("GITHUB_REDIRECT_REFUSED")


def github_read(method, path, body=None):
    """Public GET only, fixed host/repository, bounded response and no retries."""
    if method != "GET" or body is not None or not path.startswith(f"{BASE}/"):
        raise AdmissionBlocked("READ_ONLY_TRANSPORT")
    req = Request(f"https://api.github.com{path}", headers={
        "Accept":"application/vnd.github+json",
        "X-GitHub-Api-Version":"2022-11-28",
        "User-Agent":"audiobook-v05-read-only-gate",
    })
    fetch = build_opener(NoRedirect()).open
    with fetch(req, timeout=20) as res:
        data = res.read(2*1024*1024+1)
        if len(data)>2*1024*1024:
            raise AdmissionBlocked("RESPONSE_SIZE")
        return json.loads(data)


def check_rule(obj, rule_id, name, types, *, public_observation=False, expected_actors=()):
    if (obj.get("id") != rule_id or obj.get("name") != name
            or obj.get("source") != REPO or obj.get("source_type") != "Repository"
            or obj.get("target") != "branch" or obj.get("enforcement") != "active"
            or obj.get("conditions") != {"ref_name":{"include":[REF],"exclude":[]}}
            or (obj.get("bypass_actors") != list(expected_actors) and not
                (public_observation and "bypass_actors" not in obj))
            or sorted(x.get("type","") for x in obj.get("rules",[])) != sorted(types)):
        raise AdmissionBlocked("RULESET_MISMATCH:" + name)


def inspect_frozen_gate(request=github_read, *, public_observation=False, dedicated_writer=False):
    """Read both exact rules and the canonical ledger. Always NO GO."""
    check_rule(request("GET", f"{BASE}/rulesets/{IMMUTABLE_ID}"),
               IMMUTABLE_ID,"gpu-ledger-immutable",["deletion","non_fast_forward"], public_observation=public_observation)
    actors = [{"actor_id":CONTROLLER_APP_ID,"actor_type":"Integration","bypass_mode":"always"}] if dedicated_writer else []
    check_rule(request("GET", f"{BASE}/rulesets/{WRITERS_ID}"),
               WRITERS_ID,"gpu-ledger-writers",["update"], public_observation=public_observation, expected_actors=actors)
    ledger = GitHubLedger(request,branch=BRANCH).read()
    anchor = GitHubLedger(request,branch=ANCHOR_COMMIT).read()
    if anchor.revision != ANCHOR_BLOB or len(anchor.events)!=2 or ledger.events[:2]!=anchor.events:
        raise AdmissionBlocked("HISTORICAL_ANCHOR_MISMATCH")
    jobs,tip = replay(ledger.events)
    return {"rules_verified":not public_observation,"public_rule_shape_verified":True,"ledger_branch":BRANCH,"ledger_blob":ledger.revision,
            "ledger_tip":tip,"active_jobs":sorted(k for k,v in jobs.items() if v["state"] in ACTIVE),
            "writer_configured":dedicated_writer and not public_observation,"execution_enabled":False,
            "blockers":(["WRITER_NOT_PROVISIONED"] if not dedicated_writer else []) + ["LIVE_PROVIDER_ADAPTER_DISABLED"] +
            (["RULESET_BYPASS_VISIBILITY_REQUIRED"] if public_observation else []) +
            (["OUTSTANDING_GPU_JOB"] if any(v["state"] in ACTIVE for v in jobs.values()) else [])}


if __name__ == "__main__":
    import sys
    print("FROZEN_GATE_EVIDENCE",json.dumps(inspect_frozen_gate(public_observation="--public-observation" in sys.argv, dedicated_writer="--dedicated-writer" in sys.argv),sort_keys=True),flush=True)
