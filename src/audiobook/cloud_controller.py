"""REV-01: durable admission boundary; no live Kaggle adapter in this module.

One canonical append-only ledger is required. GitHub branch must disallow
rewinds/deletion and non-controller writers before live qualification.
An ambiguous write or submission is never retried automatically.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
import re
from pathlib import PurePosixPath
from urllib.parse import urlencode

from .cloud_quota import admit, append_event, replay, timestamp

SHA = re.compile(r"[0-9a-f]{40}")
LEDGER = "cloud/ledger/gpu-events.jsonl"


class AdmissionBlocked(RuntimeError):
    pass


class SubmissionUnknown(RuntimeError):
    pass


@dataclass(frozen=True)
class Snapshot:
    revision: str
    events: list


def serialize(events):
    return "".join(json.dumps(e, sort_keys=True, separators=(",", ":"), allow_nan=False)
                   + "\n" for e in events).encode("utf-8")


class GitHubLedger:
    """Contents API CAS using the observed blob SHA, not only the chain tip.

    request(method, path, body=None) must perform authenticated GitHub REST
    requests, return decoded JSON on success and raise on all other outcomes.
    No retries for writes. Supply the same protected canonical branch for all
    controllers. No branch or ledger creation is performed here.
    """
    def __init__(self, request, *, branch):
        if not isinstance(branch, str) or not branch:
            raise ValueError("CANONICAL_BRANCH_REQUIRED")
        self.request = request
        self.branch = branch
        self.path = str(PurePosixPath("/repos/Dannymor94/audiobook/contents") / LEDGER)

    def _read_bytes(self):
        obj = self.request("GET", self.path + "?" + urlencode({"ref": self.branch}))
        if obj.get("encoding") != "base64" or not SHA.fullmatch(obj.get("sha", "")):
            raise AdmissionBlocked("INVALID_LEDGER_RESPONSE")
        raw = base64.b64decode("".join(obj["content"].split()), validate=True)
        blob = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
        if blob != obj["sha"]:
            raise AdmissionBlocked("LEDGER_BLOB_MISMATCH")
        events = [json.loads(line) for line in raw.splitlines()]
        replay(events)
        return Snapshot(obj["sha"], events), raw

    def read(self):
        return self._read_bytes()[0]

    def cas(self, before, events):
        if len(events) <= len(before.events) or events[:len(before.events)] != before.events:
            raise AdmissionBlocked("APPEND_ONLY_REQUIRED")
        replay(events)
        # Preserve the exact historical bytes, including whitespace and key order.
        # Re-read against the same revision; the PUT still uses the original CAS.
        current, prior = self._read_bytes()
        if current != before:
            raise AdmissionBlocked("LEDGER_CHANGED")
        if prior and not prior.endswith(b"\n"):
            raise AdmissionBlocked("LEDGER_NEWLINE_REQUIRED")
        raw = prior + serialize(events[len(before.events):])
        expected = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
        result = self.request("PUT", self.path, {
            "branch": self.branch, "sha": before.revision,
            "message": "GPU ledger: append controller events",
            "content": base64.b64encode(raw).decode("ascii"),
        })
        if result.get("content", {}).get("sha") != expected:
            raise AdmissionBlocked("CAS_ACK_UNVERIFIED")
        observed, actual = self._read_bytes()
        if actual != raw or observed.revision != expected or observed.events != events:
            raise AdmissionBlocked("CAS_READBACK_MISMATCH")
        return observed


def reserve_intent(store, *, quota, request, key, slug, plan, code, model_digest,
                   verify, clock):
    """Persist both events in one CAS. verify is the trusted evidence boundary.

    The verifier must independently authenticate quota, provider bounds,
    and the binding between request and immutable package bytes. A boolean
    supplied by a caller is not sufficient; no live verifier is wired yet.
    """
    if not isinstance(plan, bytes) or not isinstance(code, bytes):
        raise AdmissionBlocked("IMMUTABLE_PACKAGE_REQUIRED")
    before = store.read()
    if not verify(quota, request, plan, code, model_digest, slug):
        raise AdmissionBlocked("EVIDENCE_UNVERIFIED")
    now = clock()
    decision = admit(before.events, quota, request, now)
    if not decision["allowed"]:
        raise AdmissionBlocked(decision["reason"])
    jobs, tip = replay(before.events)
    if key in jobs or any(j["account"] == request["account"] and j["slug"] == slug
                          for j in jobs.values()):
        raise AdmissionBlocked("JOB_IDENTITY_REUSED")
    job = {k: request[k] for k in ("provider", "resource", "account", "data_class",
                                   "accelerator", "timeout_seconds", "max_gpu_count",
                                   "max_queue_seconds")}
    job.update(slug=slug, reserved_seconds=decision["reserved_seconds"],
               plan_sha256=hashlib.sha256(plan).hexdigest(),
               code_sha256=hashlib.sha256(code).hexdigest(), model_sha256=model_digest,
               quota_observed_at=decision["observed_at"], quota_refresh_at=decision["refresh_at"],
               max_debit_multiplier=decision["max_debit_multiplier"])
    if request["accelerator"] == "NvidiaTeslaT4" and decision["max_debit_multiplier"] == 1:
        job["billing_receipt_sha256"] = request["dual_t4_evidence"]["billing_receipt_sha256"]
    events = append_event(before.events, dict(at=now, key=key, state="RESERVED", job=job),
                          expected_tip=tip)
    _, tip = replay(events)
    events = append_event(events, dict(at=now, key=key, state="SUBMITTING"),
                          expected_tip=tip)
    committed = store.cas(before, events)
    if committed.events != events:
        raise AdmissionBlocked("CAS_READBACK_MISMATCH")
    return committed


def submit_once(store, *, submit, quota, request, key, slug, plan, code,
                model_digest, verify, clock):
    """Orchestrator contract, tested with a fake provider only.

    submit receives the same verified immutable package; a real adapter must
    disable retries, use the exact slug/version and verify provider settings.
    Recovery never calls this function for an existing key or slug.
    """
    committed = reserve_intent(store, quota=quota, request=request, key=key, slug=slug,
                               plan=plan, code=code, model_digest=model_digest,
                               verify=verify, clock=clock)
    # A slow CAS cannot turn a fresh quota observation into stale permission.
    now = clock()
    if not admit(committed.events[:-2], quota, request, now)["allowed"]:
        raise AdmissionBlocked("ADMISSION_EXPIRED_AFTER_CAS")
    if timestamp(now) < timestamp(committed.events[-1]["at"]):
        raise AdmissionBlocked("CLOCK_REVERSED")
    _, tip = replay(committed.events)
    try:
        remote_ref = submit(request, slug, plan, code, model_digest)
        if not isinstance(remote_ref, str):
            raise ValueError("REMOTE_VERSION_REQUIRED")
        events = append_event(committed.events, dict(at=clock(), key=key,
                              state="SUBMITTED", remote_ref=remote_ref), expected_tip=tip)
    except Exception as exc:
        # Even if this write fails, SUBMITTING remains an active hold.
        try:
            events = append_event(committed.events, dict(at=clock(), key=key,
                                  state="UNKNOWN"), expected_tip=tip)
            store.cas(committed, events)
        except Exception:
            pass
        raise SubmissionUnknown("SUBMISSION_OUTCOME_UNKNOWN_NO_RETRY") from exc
    try:
        return store.cas(committed, events)
    except Exception as exc:
        raise SubmissionUnknown("SUBMISSION_RECEIPT_UNCOMMITTED_NO_RETRY") from exc
