from audiobook.cloud_quota import admit
from test_cloud_quota import quota,request,NOW
import json
from pathlib import Path
import pytest

def dual(**kw):
    d=request(max_gpu_count=2,accelerator="NvidiaTeslaT4",dual_t4_evidence={
        "provider_timeout_verified":True,"allocation_verified":True,
        "max_debit_multiplier":2,"account":"demo","receipt_sha256":"a"*64})
    d.update(kw);return d

def test_conservative_two_gpu_reservation():
    r=admit([],quota(),dual(),NOW)
    assert r["allowed"] and r["reserved_seconds"]==1200 and r["reserve_seconds"]==21600
def test_dual_evidence_required():
    assert admit([],quota(),dual(dual_t4_evidence={}),NOW)["reason"]=="DUAL_T4_EVIDENCE_REQUIRED"
@pytest.mark.parametrize("key,value",[("provider_timeout_verified",False),("allocation_verified",False),("max_debit_multiplier",1),("account","wrong"),("receipt_sha256","invalid")])
def test_bad_evidence(key,value):
    r=dual();r["dual_t4_evidence"][key]=value
    assert admit([],quota(),r,NOW)["reason"]=="DUAL_T4_EVIDENCE_REQUIRED"
def test_reserve_two_cards():
    q=quota();q.update(remaining="6.30h",used="23.70h")
    assert admit([],q,dual(),NOW)["reason"]=="RESERVE_LIMIT"
def test_existing_hold_still_blocks():
    p=Path(__file__).resolve().parents[1]/"cloud/ledger/gpu-events.jsonl"
    e=[json.loads(l) for l in p.read_text().splitlines()]
    assert admit(e,quota(),dual(),NOW)["reason"]=="OUTSTANDING_GPU_JOB"

@pytest.mark.parametrize("accelerator,count", [("NvidiaTeslaT4",1),("NvidiaTeslaP100",2),("unknown",1),(None,1),("",1)])
def test_accelerator_count_fail_closed(accelerator,count):
    assert admit([],quota(),request(accelerator=accelerator,max_gpu_count=count),NOW)["reason"]=="UNQUALIFIED_GPU_BOUND"


# REV-01: independent controller instances share one durable mock REST ledger.
from audiobook.cloud_controller import (
    AdmissionBlocked, SubmissionUnknown, GitHubLedger, reserve_intent, submit_once,
)
from audiobook.cloud_quota import replay
import base64
import hashlib
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock

class FakeLedgerAPI:
    def __init__(self, events=()):
        from audiobook.cloud_controller import serialize
        self.raw = serialize(list(events))
        self.lock = Lock()
        self.puts = 0
        self.lose_ack = False

    def blob(self):
        return hashlib.sha1(b"blob " + str(len(self.raw)).encode() + b"\0" + self.raw).hexdigest()

    def __call__(self, method, path, body=None):
        with self.lock:
            if method == "GET":
                return {"encoding":"base64", "sha":self.blob(),
                        "content":base64.b64encode(self.raw).decode()}
            assert method == "PUT" and body["branch"] == "canonical"
            self.puts += 1
            if body["sha"] != self.blob():
                raise RuntimeError("409 stale blob")
            self.raw = base64.b64decode(body["content"])
            if self.lose_ack:
                raise TimeoutError("write committed; response lost")
            return {"content":{"sha":self.blob()}}

def controller_args(**kw):
    d=dict(quota=quota(),request=dual(),key="run-1",slug="fixture-1",
           plan=b"fixture plan",code=b"fixture code",model_digest="c"*64,
           verify=lambda *args: True,clock=lambda: NOW)
    d.update(kw)
    return d

def test_controller_cas_precedes_submit_and_binds_identity():
    api=FakeLedgerAPI()
    store=GitHubLedger(api,branch="canonical")
    calls=[]
    def send(req,slug,plan,code,model):
        jobs,_=replay(store.read().events)
        j=jobs["run-1"]
        assert j["state"]=="SUBMITTING" and j["reserved_seconds"]==1200
        assert j["plan_sha256"]==hashlib.sha256(plan).hexdigest()
        assert j["code_sha256"]==hashlib.sha256(code).hexdigest()
        calls.append(slug)
        return "demo/fixture-1/1"
    result=submit_once(store,submit=send,**controller_args())
    assert replay(result.events)[0]["run-1"]["state"]=="SUBMITTED"
    assert calls==["fixture-1"]
    with pytest.raises(AdmissionBlocked,match="OUTSTANDING"):
        submit_once(store,submit=send,**controller_args())
    assert len(calls)==1

def test_two_controllers_racing_one_submit():
    api=FakeLedgerAPI()
    barrier=Barrier(2)
    calls=[]
    def verified(*args):
        barrier.wait(timeout=5)
        return True
    def send(req,slug,*args):
        calls.append(slug)
        return "demo/"+slug+"/1"
    def attempt(i):
        try:
            submit_once(GitHubLedger(api,branch="canonical"),submit=send,
                        **controller_args(key=f"run-{i}",slug=f"fixture-{i}",verify=verified))
            return True
        except RuntimeError:
            return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(attempt,[1,2]))
    assert sorted(results)==[False,True] and len(calls)==1
    assert len(replay(GitHubLedger(api,branch="canonical").read().events)[0])==1

def test_lost_cas_ack_never_submits():
    api=FakeLedgerAPI()
    api.lose_ack=True
    store=GitHubLedger(api,branch="canonical")
    calls=[]
    with pytest.raises(TimeoutError):
        submit_once(store,submit=lambda *a:calls.append(a),**controller_args())
    assert calls==[] and replay(store.read().events)[0]["run-1"]["state"]=="SUBMITTING"

def test_provider_timeout_holds_and_no_retry():
    api=FakeLedgerAPI()
    store=GitHubLedger(api,branch="canonical")
    calls=[]
    def send(*args):
        calls.append(args)
        raise TimeoutError("provider outcome unknown")
    with pytest.raises(SubmissionUnknown):
        submit_once(store,submit=send,**controller_args())
    assert replay(store.read().events)[0]["run-1"]["state"]=="UNKNOWN"
    with pytest.raises(AdmissionBlocked):
        submit_once(store,submit=send,**controller_args())
    assert len(calls)==1

def test_unverified_evidence_never_writes_or_submits():
    api=FakeLedgerAPI()
    calls=[]
    with pytest.raises(AdmissionBlocked,match="EVIDENCE_UNVERIFIED"):
        submit_once(GitHubLedger(api,branch="canonical"),
                    submit=lambda *a:calls.append(a),**controller_args(verify=lambda *a:False))
    assert api.puts==0 and calls==[]

def test_quota_expiry_during_cas_blocks_submit():
    api=FakeLedgerAPI()
    store=GitHubLedger(api,branch="canonical")
    times=iter([NOW,"2026-11-27T17:16:00+00:00"])
    calls=[]
    with pytest.raises(AdmissionBlocked,match="ADMISSION_EXPIRED"):
        submit_once(store,submit=lambda *a:calls.append(a),**controller_args(clock=lambda:next(times)))
    assert calls==[] and replay(store.read().events)[0]["run-1"]["state"]=="SUBMITTING"

def test_real_legacy_hold_controller_never_writes():
    p=Path(__file__).resolve().parents[1]/"cloud/ledger/gpu-events.jsonl"
    api=FakeLedgerAPI([json.loads(l) for l in p.read_text().splitlines()])
    with pytest.raises(AdmissionBlocked,match="OUTSTANDING_GPU_JOB"):
        reserve_intent(GitHubLedger(api,branch="canonical"),**controller_args())
    assert api.puts==0


# PROD-01: billing multiplier is distinct from physical GPU allocation.
def single_debit_dual():
    req=dual()
    req["dual_t4_evidence"].update(max_debit_multiplier=1,
        billing_rule="T4_X2_PER_ELAPSED_SESSION",billing_verified=True,
        billing_receipt_sha256="b"*64)
    return req


def test_t4_two_cards_one_verified_billing_hour():
    req=single_debit_dual()
    result=admit([],quota(),req,NOW)
    assert result["allowed"] and result["reserved_seconds"]==600
    assert result["max_debit_multiplier"]==1
    assert req["max_gpu_count"]==2
    store=GitHubLedger(FakeLedgerAPI(),branch="canonical")
    snap=reserve_intent(store,**controller_args(request=req))
    job=replay(snap.events)[0]["run-1"]
    assert job["max_gpu_count"]==2 and job["max_debit_multiplier"]==1
    assert job["billing_receipt_sha256"]=="b"*64


@pytest.mark.parametrize("key,value",[("billing_rule","wrong"),
    ("billing_verified",False),("billing_receipt_sha256","wrong"),
    ("max_debit_multiplier",True),("max_debit_multiplier",1.0)])
def test_discounted_billing_requires_exact_evidence(key,value):
    req=single_debit_dual()
    req["dual_t4_evidence"][key]=value
    assert admit([],quota(),req,NOW)["reason"]=="DUAL_T4_EVIDENCE_REQUIRED"


from audiobook.cloud_legacy import prepare_legacy_cancellation, REMOTE, KEY
from audiobook.cloud_controller import Snapshot
from audiobook.cloud_gate import ANCHOR_BLOB


def legacy_snapshot():
    path=Path(__file__).resolve().parents[1]/"cloud/ledger/gpu-events.jsonl"
    raw=path.read_bytes()
    blob=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\x00"+raw).hexdigest()
    assert blob==ANCHOR_BLOB
    return Snapshot(blob,[json.loads(l) for l in raw.splitlines()])


def legacy_receipt(**kw):
    d=dict(provider="kaggle",case="285446",remote_ref=REMOTE,state="CANCELLED",
           never_started=True,can_restart=False,usage_seconds=0,accounting_settled=True,
           provider_at="2026-12-09T11:55:00+00:00")
    d.update(kw)
    return d


def test_legacy_cancellation_candidate_preserves_history():
    from audiobook.cloud_quota import event_hash
    before=legacy_snapshot()
    receipt=legacy_receipt()
    after=prepare_legacy_cancellation(before,receipt,verify=lambda r:r==receipt,
                                      now="2026-12-10T00:00:00+00:00")
    assert len(before.events)==2 and after[:2]==before.events and len(after)==3
    assert replay(after)[0][KEY]["state"]=="CANCELLED"
    assert after[-1]["evidence_sha256"]==event_hash(receipt)


@pytest.mark.parametrize("change",[
    dict(remote_ref=REMOTE[:-1]+"2"),dict(never_started=False),dict(can_restart=True),
    dict(usage_seconds=False),dict(usage_seconds=1),dict(accounting_settled=False),
    dict(state="VERIFIED"),dict(case="other"),dict(provider_at="2026-12-11T00:00:00+00:00"),
])
def test_legacy_receipt_rejects_bad_evidence(change):
    with pytest.raises(AdmissionBlocked,match="LEGACY_"):
        prepare_legacy_cancellation(legacy_snapshot(),legacy_receipt(**change),
             verify=lambda r:True,now="2026-12-10T00:00:00+00:00")


def test_legacy_no_authoritative_verification_no_candidate():
    with pytest.raises(AdmissionBlocked,match="LEGACY_EVIDENCE_UNVERIFIED"):
        prepare_legacy_cancellation(legacy_snapshot(),legacy_receipt(),
             verify=lambda r:False,now="2026-12-10T00:00:00+00:00")


def test_legacy_different_anchor_rejected():
    with pytest.raises(AdmissionBlocked,match="LEGACY_ANCHOR_REQUIRED"):
        prepare_legacy_cancellation(Snapshot("a"*40,legacy_snapshot().events),legacy_receipt(),
             verify=lambda r:True,now="2026-12-10T00:00:00+00:00")


def test_canonical_cas_preserves_exact_historical_bytes():
    from audiobook.cloud_controller import serialize
    original=(Path(__file__).resolve().parents[1]/"cloud/ledger/gpu-events.jsonl").read_bytes()
    api=FakeLedgerAPI()
    api.raw=original
    store=GitHubLedger(api,branch="canonical")
    before=store.read()
    receipt=legacy_receipt()
    events=prepare_legacy_cancellation(before,receipt,verify=lambda r:r==receipt,
                                      now="2026-12-10T00:00:00+00:00")
    after=store.cas(before,events)
    assert api.raw==original+serialize(events[2:])
    assert after.events==events


def test_canonical_cas_refuses_missing_final_newline():
    original=(Path(__file__).resolve().parents[1]/"cloud/ledger/gpu-events.jsonl").read_bytes()
    api=FakeLedgerAPI()
    api.raw=original.rstrip(b"\n")
    store=GitHubLedger(api,branch="canonical")
    before=store.read()
    _,tip=replay(before.events)
    events=append_event(before.events,dict(at="2026-12-10T00:00:00+00:00",
        key=KEY,state="UNKNOWN"),expected_tip=tip)
    with pytest.raises(AdmissionBlocked,match="LEDGER_NEWLINE_REQUIRED"):
        store.cas(before,events)
    assert api.puts==0

from audiobook.cloud_quota import append_event
