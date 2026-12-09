"""Prepare only: exact legacy cancellation using externally authenticated evidence.

No mailbox access, provider calls, branch changes or ledger writes. A trusted
reviewer must verify receipt against the original provider message, not merely
its digest. Caller must independently authorize the canonical CAS writer.
"""
from .cloud_controller import AdmissionBlocked
from .cloud_gate import ANCHOR_BLOB
from .cloud_quota import append_event, event_hash, replay, timestamp

KEY = "legacy-46019695614"
REMOTE = "dannymorozov/audiobook-public-smoke-46019695614/1"
SUPPORT_CASE = "285446"


def prepare_legacy_cancellation(snapshot, receipt, *, verify, now):
    """Return candidate events without writing. Never infer closure from quota."""
    if snapshot.revision != ANCHOR_BLOB or len(snapshot.events) != 2:
        raise AdmissionBlocked("LEGACY_ANCHOR_REQUIRED")
    jobs, tip = replay(snapshot.events)
    job = jobs.get(KEY)
    if not job or job["state"] != "UNKNOWN" or job["remote_ref"] != REMOTE:
        raise AdmissionBlocked("LEGACY_JOB_MISMATCH")
    expected = {
        "provider": "kaggle", "case": SUPPORT_CASE, "remote_ref": REMOTE,
        "state": "CANCELLED", "never_started": True, "can_restart": False,
        "usage_seconds": 0, "accounting_settled": True,
    }
    if not isinstance(receipt, dict) or set(receipt) != set(expected) | {"provider_at"}:
        raise AdmissionBlocked("LEGACY_RECEIPT_SCHEMA")
    for key, value in expected.items():
        if type(receipt[key]) is not type(value) or receipt[key] != value:
            raise AdmissionBlocked("LEGACY_RECEIPT_MISMATCH")
    try:
        if not timestamp(snapshot.events[-1]["at"]) <= timestamp(receipt["provider_at"]) <= timestamp(now):
            raise AdmissionBlocked("LEGACY_RECEIPT_TIME")
    except (ValueError, TypeError) as exc:
        raise AdmissionBlocked("LEGACY_RECEIPT_TIME") from exc
    # Freeze canonical digest before independent verification; reject mutation.
    digest = event_hash(receipt)
    if verify(dict(receipt)) is not True or event_hash(receipt) != digest:
        raise AdmissionBlocked("LEGACY_EVIDENCE_UNVERIFIED")
    return append_event(snapshot.events, {
        "at": now, "key": KEY, "state": "CANCELLED", "remote_ref": REMOTE,
        "evidence_sha256": digest, "observation": "PROVIDER_CONFIRMED_NEVER_STARTED",
    }, expected_tip=tip)
