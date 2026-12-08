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
