"""Readback-bound reservation view for candidate preparation only."""
from .cloud_controller import AdmissionBlocked
from .cloud_quota import replay


def reservation_view(store, key):
    snap = store.read()
    jobs, tip = replay(snap.events)
    job = jobs.get(key)
    if not job or job["state"] != "SUBMITTING":
        raise AdmissionBlocked("SUBMITTING_RESERVATION_REQUIRED")
    return dict(job, ledger_tip=tip)


def verify_reservation_view(store, key, candidate):
    # Read again rather than trusting a copied assertion or caller hash.
    try:
        return reservation_view(store,key) == candidate
    except AdmissionBlocked:
        return False
