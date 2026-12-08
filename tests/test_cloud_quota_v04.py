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
