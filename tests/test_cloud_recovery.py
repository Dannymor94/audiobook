from audiobook.cloud_recovery import recovery_plan, prepare_terminal
from audiobook.cloud_controller import Snapshot, AdmissionBlocked
from audiobook.cloud_quota import append_event, replay
import pytest

T0="2026-12-10T10:00:00+00:00"
T1="2026-12-10T10:00:01+00:00"
T2="2026-12-10T10:00:02+00:00"
T3="2026-12-10T10:03:00+00:00"
KEY="test-recovery"
REF="demo/test-recovery/1"

def add(events,state,at=T0,**kw):
    return append_event(events,dict(at=at,key=KEY,state=state,**kw),expected_tip=replay(events)[1])

def snap(state="UNKNOWN"):
    e=add([],"RESERVED",job=dict(provider="kaggle",resource="GPU",data_class="public_fixture",
        account="demo",slug=KEY,plan_sha256="a"*64,code_sha256="b"*64,model_sha256="c"*64,
        reserved_seconds=120,timeout_seconds=120,max_queue_seconds=90))
    e=add(e,"SUBMITTING")
    if state=="SUBMITTING":
        return Snapshot("x",e)
    e=add(e,"SUBMITTED",T1,remote_ref=REF)
    if state!="SUBMITTED":
        e=add(e,state,T2)
    return Snapshot("x",e)

def receipt(**kw):
    d=dict(provider="kaggle",account="demo",key=KEY,remote_ref=REF,state="CANCELLED",
           provider_at=T3,can_restart=False,accounting_settled=True,usage_seconds=0)
    d.update(kw)
    return d

def test_idle_is_not_admission():
    assert recovery_plan(Snapshot("x",[]),now=T0)["submission_authorized"] is False

def test_unbound_intent_never_resubmits():
    assert recovery_plan(snap("SUBMITTING"),now=T3)["action"]=="RECONCILE_IDENTITY_NO_RESUBMIT"

def test_deadline_persisted_after_controller_restart():
    assert recovery_plan(snap("SUBMITTED"),now=T2)["action"]=="OBSERVE_EXACT_REMOTE"
    assert recovery_plan(snap("SUBMITTED"),now=T3)["action"]=="STOP_EXACT_REMOTE"

def test_unknown_is_not_terminal_even_after_deadline():
    p=recovery_plan(snap(),now=T3)
    assert p["action"]=="STOP_EXACT_REMOTE" and p["reserved_seconds"]==120
    assert p["submission_authorized"] is False

def test_terminal_requires_authenticated_exact_receipt():
    s=snap()
    e=prepare_terminal(s,receipt(),verify=lambda r:True,now=T3)
    assert e[:-1]==s.events and replay(e)[0][KEY]["state"]=="CANCELLED"

@pytest.mark.parametrize("changes",[{"account":"other"},{"remote_ref":"demo/test-recovery/2"},
    {"accounting_settled":False},{"can_restart":True},{"usage_seconds":False},
    {"usage_seconds":-1},{"provider_at":T0},{"state":"UNKNOWN"},{"provider":"other"}])
def test_bad_receipts_keep_hold(changes):
    s=snap()
    with pytest.raises(AdmissionBlocked):
        prepare_terminal(s,receipt(**changes),verify=lambda r:True,now=T3)
    assert replay(s.events)[0][KEY]["state"]=="UNKNOWN"

def test_unverified_or_unbound_never_closes():
    with pytest.raises(AdmissionBlocked):
        prepare_terminal(snap(),receipt(),verify=lambda r:False,now=T3)
    with pytest.raises(AdmissionBlocked):
        prepare_terminal(snap("SUBMITTING"),receipt(),verify=lambda r:True,now=T3)

def test_verified_requires_output_and_terminal_accounting():
    s=snap("COMPLETE_UNVERIFIED")
    e=prepare_terminal(s,receipt(state="VERIFIED",output_sha256="d"*64),verify=lambda r:True,now=T3)
    assert replay(e)[0][KEY]["state"]=="VERIFIED"

def test_overrun_not_hidden():
    e=prepare_terminal(snap(),receipt(usage_seconds=121),verify=lambda r:True,now=T3)
    assert e[-1]["usage_seconds"]==121
