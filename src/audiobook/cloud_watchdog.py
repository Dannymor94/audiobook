"""One independent watchdog tick, with injected provider/store.

No live adapter or credentials. A deployment must supply authenticated
exact-version observations and an exact-session cancel adapter. Durable CAS
claims one stop attempt before the external call. Ambiguity never authorizes
another submission or automatic repeated cancellation.
"""
from datetime import timedelta
from .cloud_controller import AdmissionBlocked
from .cloud_quota import replay, append_event, timestamp
from .cloud_recovery import recovery_plan, prepare_terminal

STOP_INTENT = "WATCHDOG_STOP_INTENT"
TERMINAL_OBS = {"COMPLETE", "ERROR", "CANCELLED"}


def tick(store, *, observe, stop, verify_observation, verify_terminal, clock):
    snap = store.read()
    now = clock()
    plan = recovery_plan(snap, now=now)
    action = plan["action"]
    if action == "IDLE" or not plan.get("remote_ref"):
        return action
    key, ref = plan["key"], plan["remote_ref"]
    # Provider observer is independently authenticated and read-only.
    try:
        observation = observe(ref)
        valid = (isinstance(observation,dict) and observation.get("remote_ref")==ref
                 and verify_observation(observation) is True)
    except Exception:
        return "OBSERVATION_UNAVAILABLE_HOLD"
    if not valid:
        return "OBSERVATION_UNVERIFIED_HOLD"
    state=observation.get("state")
    if state in TERMINAL_OBS:
        receipt=observation.get("terminal_receipt")
        if not isinstance(receipt,dict) or not receipt:
            return "TERMINAL_ACCOUNTING_PENDING_HOLD"
        if receipt.get("key")!=key or receipt.get("remote_ref")!=ref:
            return "TERMINAL_IDENTITY_MISMATCH_HOLD"
        # Successful audio is verified separately; never discard complete work.
        if state=="COMPLETE" and plan["state"]!="COMPLETE_UNVERIFIED":
            return "OUTPUT_VERIFICATION_PENDING_HOLD"
        expected={"COMPLETE":"VERIFIED","ERROR":"FAILED","CANCELLED":"CANCELLED"}[state]
        if receipt.get("state")!=expected:
            return "TERMINAL_STATE_MISMATCH_HOLD"
        candidate=prepare_terminal(snap,receipt,verify=verify_terminal,now=clock())
        committed=store.cas(snap,candidate)
        if committed.events!=candidate:
            raise AdmissionBlocked("WATCHDOG_CAS_READBACK")
        return "TERMINAL_RECONCILED"
    if state not in {"QUEUED","RUNNING"}:
        return "AMBIGUOUS_HOLD"
    if action=="RECONCILE_STOP_CLAIM":
        # A crash after claiming may have happened before or after the call.
        # Require explicit operator/provider reconciliation; do not silently retry.
        return "STOP_ALREADY_CLAIMED_HOLD"
    if action!="STOP_EXACT_REMOTE":
        return "OBSERVE_ONLY_HOLD"
    sid=observation.get("session_id")
    if type(sid) is not int or sid<=1:
        return "SESSION_ID_UNVERIFIED_HOLD"
    if any(e["key"]==key and e.get("observation")==STOP_INTENT for e in snap.events):
        return "STOP_ALREADY_CLAIMED_HOLD"
    # Check exact live identity again before claiming, never infer session ID.
    try:
        again=observe(ref)
        valid=(isinstance(again,dict) and again.get("remote_ref")==ref
               and again.get("session_id")==sid and again.get("state") in {"QUEUED","RUNNING"}
               and verify_observation(again) is True)
    except Exception:
        return "OBSERVATION_UNAVAILABLE_HOLD"
    if not valid:
        return "SESSION_CHANGED_HOLD"
    candidate=append_event(snap.events,dict(at=clock(),key=key,state="UNKNOWN",
        remote_ref=ref,observation=STOP_INTENT,session_id=sid),expected_tip=plan["tip"])
    committed=store.cas(snap,candidate)
    if committed.events!=candidate:
        raise AdmissionBlocked("WATCHDOG_CAS_READBACK")
    # One final read-only observation after durable claim; do not cancel if the
    # provider identity changed or another actor finished the job.
    try:
        final=observe(ref)
        if (not isinstance(final,dict) or final.get("remote_ref")!=ref
            or final.get("session_id")!=sid or final.get("state") not in {"QUEUED","RUNNING"}
            or verify_observation(final) is not True):
            return "STOP_CLAIMED_IDENTITY_UNCERTAIN_HOLD"
        result=stop(ref,sid)
        if result != "accepted_unverified":
            return "STOP_OUTCOME_UNKNOWN_HOLD"
    except Exception:
        return "STOP_OUTCOME_UNKNOWN_HOLD"
    # An acknowledged stop is not terminal or accounting evidence.
    return "STOP_REQUESTED_HOLD"
