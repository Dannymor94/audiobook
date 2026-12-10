"""Provider-neutral recovery decisions for an append-only GPU ledger.

No network, submission, deletion or credential access. Terminal evidence must be
authenticated by an independent trusted verifier; never infer it from quota or
elapsed time. Caller writes candidates using the canonical append-only CAS.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import timedelta
import re

from .cloud_controller import AdmissionBlocked
from .cloud_quota import ACTIVE, append_event, event_hash, replay, timestamp

HEX = re.compile(r"[0-9a-f]{64}")


def recovery_plan(snapshot, *, now):
    jobs, tip = replay(snapshot.events)
    at = timestamp(now)
    if snapshot.events and at < timestamp(snapshot.events[-1]["at"]):
        raise AdmissionBlocked("RECOVERY_CLOCK_REVERSED")
    active = [(key, job) for key, job in jobs.items() if job["state"] in ACTIVE]
    if not active:
        return {"action": "IDLE", "submission_authorized": False, "tip": tip}
    if len(active) != 1:
        raise AdmissionBlocked("RECOVERY_MULTIPLE_ACTIVE")
    key, job = active[0]
    history = [event for event in snapshot.events if event["key"] == key]
    ref = job["remote_ref"]
    intent = next((e for e in history if e["state"] == "SUBMITTING"), None)
    if job["state"] == "COMPLETE_UNVERIFIED":
        action = "VERIFY_OUTPUT_AND_ACCOUNTING"
    elif not ref:
        action = "RECONCILE_IDENTITY_NO_RESUBMIT"
    elif any(e.get("observation")=="WATCHDOG_STOP_INTENT" for e in history):
        action = "RECONCILE_STOP_CLAIM"
    elif intent is None:
        action = "RECONCILE_EXACT_REMOTE"
    else:
        queue, runtime = job.get("max_queue_seconds"), job.get("timeout_seconds")
        if type(queue) is not int or queue < 1 or type(runtime) is not int or runtime < 1:
            raise AdmissionBlocked("RECOVERY_BOUNDS_MISSING")
        start = timestamp(intent["at"])
        first = next((timestamp(e["at"]) for e in history if e["state"] == "RUNNING"), None)
        deadline = min(start + timedelta(seconds=queue+runtime),
                       first + timedelta(seconds=runtime) if first else start+timedelta(seconds=queue))
        action = "STOP_EXACT_REMOTE" if at >= deadline else (
            "RECONCILE_EXACT_REMOTE" if job["state"]=="UNKNOWN" else "OBSERVE_EXACT_REMOTE")
    return {"action": action, "key": key, "remote_ref": ref, "state":job["state"],
            "revision":snapshot.revision, "tip":tip,
            "reserved_seconds":job["reserved_seconds"], "submission_authorized":False}


def prepare_terminal(snapshot, receipt, *, verify, now):
    """Prepare a single append. Does not release holds without external proof."""
    jobs, tip = replay(snapshot.events)
    required = {"provider", "account", "key", "remote_ref", "state",
                "provider_at", "can_restart", "accounting_settled", "usage_seconds"}
    if not isinstance(receipt, dict) or set(receipt) not in (required, required | {"output_sha256"}):
        raise AdmissionBlocked("RECOVERY_RECEIPT_SCHEMA")
    key = receipt["key"]
    if not isinstance(key,str):
        raise AdmissionBlocked("RECOVERY_KEY")
    job = jobs.get(key)
    if not job or job["state"] not in ACTIVE or not job["remote_ref"]:
        raise AdmissionBlocked("RECOVERY_REMOTE_NOT_BOUND")
    state = receipt["state"]
    if state not in ("CANCELLED","FAILED","VERIFIED"):
        raise AdmissionBlocked("RECOVERY_TERMINAL_REQUIRED")
    if (receipt["provider"] != job["provider"] or receipt["account"] != job["account"]
            or receipt["remote_ref"] != job["remote_ref"]
            or receipt["can_restart"] is not False or receipt["accounting_settled"] is not True
            or type(receipt["usage_seconds"]) is not int or receipt["usage_seconds"] < 0):
        raise AdmissionBlocked("RECOVERY_RECEIPT_MISMATCH")
    if (state=="VERIFIED") != ("output_sha256" in receipt):
        raise AdmissionBlocked("RECOVERY_OUTPUT_REQUIRED")
    if state=="VERIFIED" and (job["state"]!="COMPLETE_UNVERIFIED" or
            not isinstance(receipt["output_sha256"],str) or not HEX.fullmatch(receipt["output_sha256"])):
        raise AdmissionBlocked("RECOVERY_OUTPUT_REQUIRED")
    if state!="VERIFIED" and job["state"]=="COMPLETE_UNVERIFIED":
        raise AdmissionBlocked("RECOVERY_TRANSITION_REQUIRES_RECONCILIATION")
    try:
        # Receipt must be no earlier than the last observation of this job.
        last = next(e["at"] for e in reversed(snapshot.events) if e["key"]==key)
        if not timestamp(last)<=timestamp(receipt["provider_at"])<=timestamp(now):
            raise AdmissionBlocked("RECOVERY_RECEIPT_TIME")
        if timestamp(now)<timestamp(snapshot.events[-1]["at"]):
            raise AdmissionBlocked("RECOVERY_CLOCK_REVERSED")
    except (TypeError,ValueError) as exc:
        raise AdmissionBlocked("RECOVERY_RECEIPT_TIME") from exc
    digest=event_hash(receipt)
    if verify(deepcopy(receipt)) is not True or event_hash(receipt)!=digest:
        raise AdmissionBlocked("RECOVERY_EVIDENCE_UNVERIFIED")
    event=dict(at=now,key=key,state=state,remote_ref=job["remote_ref"],
               evidence_sha256=digest,usage_seconds=receipt["usage_seconds"],
               accounting_settled=True,observation="INDEPENDENT_PROVIDER_TERMINAL_RECEIPT")
    if state=="VERIFIED":
        event["output_sha256"]=receipt["output_sha256"]
    return append_event(snapshot.events,event,expected_tip=tip)
