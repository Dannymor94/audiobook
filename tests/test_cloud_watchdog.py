from audiobook.cloud_watchdog import tick, STOP_INTENT
from audiobook.cloud_controller import Snapshot, AdmissionBlocked
from audiobook.cloud_quota import replay
from test_cloud_recovery import snap, receipt, T3, T2, KEY, REF
import pytest


class Store:
    def __init__(self,s):
        self.s=s
        self.fail=False
        self.writes=0
    def read(self):
        return self.s
    def cas(self,before,events):
        if self.fail or before!=self.s:
            raise AdmissionBlocked("CAS_CONFLICT")
        self.writes+=1
        self.s=Snapshot(str(self.writes),events)
        return self.s


def active(**kw):
    d=dict(remote_ref=REF,state="RUNNING",session_id=1234)
    d.update(kw)
    return d


def invoke(store,observe=None,stop=None,now=T3,verify=None,terminal=None):
    return tick(store,observe=observe or (lambda ref:active()),
        stop=stop or (lambda ref,sid:"accepted_unverified"),verify_observation=verify or (lambda o:True),
        verify_terminal=terminal or (lambda r:True),clock=lambda:now)


def test_launcher_lost_expired_job_stop_claimed_before_call():
    store=Store(snap("SUBMITTED"))
    calls=[]
    def stop(ref,sid):
        assert store.s.events[-1]["observation"]==STOP_INTENT
        assert replay(store.s.events)[0][KEY]["state"]=="UNKNOWN"
        calls.append((ref,sid))
        return "accepted_unverified"
    assert invoke(store,stop=stop)=="STOP_REQUESTED_HOLD"
    assert calls==[(REF,1234)]
    assert invoke(store,stop=stop)=="STOP_ALREADY_CLAIMED_HOLD"
    assert calls==[(REF,1234)]


def test_predeadline_never_stops():
    store=Store(snap("SUBMITTED"))
    assert invoke(store,now=T2)=="OBSERVE_ONLY_HOLD"
    assert store.writes==0


def test_cas_conflict_never_calls_stop():
    store=Store(snap("SUBMITTED"))
    store.fail=True
    with pytest.raises(AdmissionBlocked):
        invoke(store,stop=lambda *a:pytest.fail("stop called"))
    assert store.writes==0


def test_lost_stop_response_retains_hold_and_never_repeats():
    store=Store(snap("SUBMITTED"))
    def stop(*args):
        raise TimeoutError()
    assert invoke(store,stop=stop)=="STOP_OUTCOME_UNKNOWN_HOLD"
    assert invoke(store,stop=lambda *a:pytest.fail("repeated"))=="STOP_ALREADY_CLAIMED_HOLD"


@pytest.mark.parametrize("o",[None,{},active(remote_ref="other/notebook/1"),active(state="UNKNOWN")])
def test_ambiguous_or_wrong_identity_no_stop(o):
    store=Store(snap("SUBMITTED"))
    assert invoke(store,observe=lambda r:o,stop=lambda *a:pytest.fail("stop called")).endswith("HOLD")
    assert store.writes==0


def test_no_session_id_no_stop():
    store=Store(snap("SUBMITTED"))
    assert invoke(store,observe=lambda r:active(session_id=None))=="SESSION_ID_UNVERIFIED_HOLD"


def test_session_changes_before_claim():
    store=Store(snap("SUBMITTED"))
    replies=iter([active(),active(session_id=4321)])
    assert invoke(store,observe=lambda r:next(replies))=="SESSION_CHANGED_HOLD"
    assert store.writes==0


def test_session_changes_after_claim():
    store=Store(snap("SUBMITTED"))
    replies=iter([active(),active(),active(session_id=4321)])
    assert invoke(store,observe=lambda r:next(replies),stop=lambda *a:pytest.fail("stop called"))=="STOP_CLAIMED_IDENTITY_UNCERTAIN_HOLD"
    assert store.writes==1


def test_terminal_without_accounting_keeps_hold():
    store=Store(snap())
    assert invoke(store,observe=lambda r:active(state="CANCELLED"))=="TERMINAL_ACCOUNTING_PENDING_HOLD"
    assert store.writes==0


def test_terminal_reconciles_exact_authenticated_receipt():
    store=Store(snap())
    assert invoke(store,observe=lambda r:active(state="CANCELLED",terminal_receipt=receipt()))=="TERMINAL_RECONCILED"
    assert replay(store.s.events)[0][KEY]["state"]=="CANCELLED"


def test_terminal_wrong_state_not_applied():
    store=Store(snap())
    assert invoke(store,observe=lambda r:active(state="ERROR",terminal_receipt=receipt()))=="TERMINAL_STATE_MISMATCH_HOLD"
    assert store.writes==0


def test_unverified_terminal_does_not_close():
    store=Store(snap())
    with pytest.raises(AdmissionBlocked):
        invoke(store,observe=lambda r:active(state="CANCELLED",terminal_receipt=receipt()),terminal=lambda r:False)
    assert store.writes==0


def test_observer_down_retains_hold():
    store=Store(snap("SUBMITTED"))
    def observe(ref):
        raise TimeoutError()
    assert invoke(store,observe=observe)=="OBSERVATION_UNAVAILABLE_HOLD"
    assert store.writes==0


def test_expired_unknown_can_stop_only_on_fresh_exact_identity():
    store=Store(snap())
    calls=[]
    def stop(ref,sid):
        calls.append((ref,sid))
        return "accepted_unverified"
    assert invoke(store,stop=stop)=="STOP_REQUESTED_HOLD"
    assert calls==[(REF,1234)]


def test_claim_without_ack_does_not_claim_success():
    store=Store(snap("SUBMITTED"))
    assert invoke(store,stop=lambda ref,sid:None)=="STOP_OUTCOME_UNKNOWN_HOLD"
    assert invoke(store)=="STOP_ALREADY_CLAIMED_HOLD"


def test_invalid_terminal_receipt_preserves_hold():
    store=Store(snap())
    assert invoke(store,observe=lambda r:active(state="CANCELLED",terminal_receipt="invalid"))=="TERMINAL_ACCOUNTING_PENDING_HOLD"
    assert store.writes==0
