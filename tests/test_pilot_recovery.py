"""Synthetic pilot recovery evidence, no model or private book files."""
import hashlib
import json
import numpy as np
import soundfile as sf
import pytest
from audiobook import pilot_recovery as pr, jobqueue as jq, paths

def put(p,obj):
    raw=json.dumps(obj,sort_keys=True).encode()
    p.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()

def fixture(tmp_path,*,ready=False):
    out=tmp_path/"out"
    root=out/"control_pilot"
    folder=root/"trial.takes"
    folder.mkdir(parents=True)
    context="a"*64
    item=dict(id="0001",chunk_hash="b"*40,input_identity="c"*64,seed=1)
    plan=dict(policy="author-voice-pilot-plan-v1",context_sha256=context,selected=[item])
    pin=put(root/"trial.json",plan)
    put(folder/"STARTED.json",dict(policy=pr.POLICY,plan_sha256=pin,
                                   context_sha256=context,quality_approved=False))
    wav=folder/"0001.wav"
    sf.write(str(wav),np.ones(2400,dtype=np.float32)*.1,24000,subtype="FLOAT")
    rec=dict(**item,context_sha256=context,quality_approved=False,duration_ms=100,
             wav_sha256=hashlib.sha256(wav.read_bytes()).hexdigest())
    put(folder/"0001.json",rec)
    if ready:
        put(folder/"READY.json",dict(policy=pr.POLICY,plan_sha256=pin,records=[rec],
            quality_approved=False,production_authorized=False,release_authorized=False))
    return out,folder

def test_missing_root_is_clean(tmp_path):
    r=pr.audit(tmp_path)
    assert not r["review_required"] and not r["resume_authorized"]

def test_interrupted_preserves_valid_take(tmp_path):
    out,folder=fixture(tmp_path)
    before={p.name:p.read_bytes() for p in folder.iterdir()}
    r=pr.audit(out,verify_audio=True)
    assert r["review_required"] and r["counts"]["verified_takes"]==1
    assert r["counts"]["interrupted_attempts"]==1
    assert before=={p.name:p.read_bytes() for p in folder.iterdir()}

def test_ready_valid_and_changed_bytes(tmp_path):
    out,folder=fixture(tmp_path,ready=True)
    assert not pr.audit(out,verify_audio=True)["review_required"]
    (folder/"0001.wav").write_bytes(b"corrupt")
    r=pr.audit(out,verify_audio=True)
    assert r["review_required"] and r["counts"]["invalid_or_partial_takes"]==1

def test_crash_before_started(tmp_path):
    out=tmp_path/"out"
    (out/"control_pilot"/"trial.takes").mkdir(parents=True)
    assert pr.audit(out)["review_required"]

def test_manual_and_queue_hold(tmp_path,monkeypatch):
    out,folder=fixture(tmp_path)
    monkeypatch.setattr(paths,"OUT",out)
    monkeypatch.delenv(jq.LOCK_HELD_ENV,raising=False)
    root=jq.queue_root()
    jq.add_job(["probe","--max","1"],root)
    with pytest.raises(SystemExit,match="PILOT_RECOVERY_REVIEW"):
        with jq.heavy_command_lock("assemble"):
            pytest.fail("unresolved pilot bypassed")
    calls=[]
    assert jq.run_worker(root,lambda *a:calls.append(a) or 0,say=lambda s:None)==1
    assert not calls
