"""Synthetic timing and human-review contracts only."""
import pytest
from audiobook import pilot_throughput as pt, pilot_recovery as pr


def fixture():
    records=[dict(id="0001",wav_sha256="a"*64,duration_ms=10000,wall_ms=60000),
             dict(id="0002",wav_sha256="b"*64,duration_ms=5000,wall_ms=30000)]
    ready=dict(policy=pr.POLICY,records=records,quality_approved=False,
               production_authorized=False,release_authorized=False)
    review=dict(policy=pt.REVIEW_POLICY,observed_elapsed_ms=120000,
                ratings=[dict(id="0001",wav_sha256="a"*64,decision="accepted"),
                         dict(id="0002",wav_sha256="b"*64,decision="rejected")])
    return ready,review


def test_rejected_take_cost_is_not_hidden():
    r,v=fixture()
    d=pt.summarize(r,v)
    assert d["generated_take_rtf"]==6
    assert d["accepted_take_rtf"]==9
    assert d["end_to_end_accepted_rtf"]==12
    assert d["accepted_audio_seconds_per_hour"]==300
    assert d["remaining_book_eta"] is None and not d["production_authorized"]


def test_unknown_elapsed_and_uncertain_audio():
    r,v=fixture()
    v.pop("observed_elapsed_ms")
    v["ratings"][0]["decision"]="uncertain"
    d=pt.summarize(r,v)
    assert d["listener_accepted_audio_ms"]==0
    assert d["accepted_take_rtf"] is None and d["end_to_end_accepted_rtf"] is None
    assert d["review_counts"]["uncertain"]==1


@pytest.mark.parametrize("defect",["wrong_hash","duplicate","missing","elapsed"])
def test_bad_evidence_held(defect):
    r,v=fixture()
    if defect=="wrong_hash":
        v["ratings"][0]["wav_sha256"]="c"*64
    elif defect=="duplicate":
        v["ratings"].append(v["ratings"][0])
    elif defect=="missing":
        v["ratings"].pop()
    else:
        v["observed_elapsed_ms"]=1
    with pytest.raises(ValueError):
        pt.summarize(r,v)


def test_thread_grid_ram_affinity():
    gib=1024**3
    assert pt.thread_options(16,8,15*gib)==[]
    single=pt.thread_options(16,8,16*gib)
    assert len(single)==1 and single[0]["torch_threads_per_worker"]==8
    two=pt.thread_options(16,8,28*gib)
    assert len(two)==2 and two[1]["blas_threads_per_worker"]==4
    assert two[1]["benchmark_required"]


def test_invalid_reserve_cannot_lower_memory_gate():
    with pytest.raises(ValueError,match="THROUGHPUT_HOST_INPUT"):
        pt.thread_options(16,8,16*1024**3,reserve_gib=-4)


def test_actual_pilot_receipt_to_human_review(tmp_path,monkeypatch):
    """Use actual pilot writer and recovery reader, not hand-made take receipts."""
    import hashlib
    import numpy as np
    from audiobook import pilot_execute as pe, render_transaction as rt
    root=tmp_path/"control_pilot"
    dest=root/"trial.takes"
    dest.mkdir(parents=True)
    items=[dict(id=f"{i:04d}",chunk_hash="a"*40,input_identity="b"*64,seed=i)
           for i in (1,2)]
    plan=dict(policy="author-voice-pilot-plan-v1",context_sha256="c"*64,selected=items)
    raw=rt.canonical(plan)
    pin=hashlib.sha256(raw).hexdigest()
    rt.write_new(root/"trial.json",raw)
    rt.write_new(dest/"STARTED.json",rt.canonical(dict(policy=pe.POLICY,plan_sha256=pin,
        context_sha256=plan["context_sha256"],quality_approved=False)))
    # Deterministic simulated timing, not benchmark evidence.
    class Engine:
        def synth(self,text,seed,leadin=None):
            return np.full(2400,.1,dtype=np.float32)
    times=iter([10.,11.,12.,13.])
    class Clock:
        @staticmethod
        def monotonic():
            return next(times)
    monkeypatch.setattr(pe,"time",Clock)
    records=pe.render_items(dest,plan,[(i,"Synthetic.",None) for i in items],Engine(),lambda:None)
    ready=dict(policy=pe.POLICY,plan_sha256=pin,records=records,quality_approved=False,
               production_authorized=False,release_authorized=False)
    rt.write_new(dest/"READY.json",rt.canonical(ready))
    assert pr.attempt_inventory(dest,root/"trial.json",verify_audio=True)["complete_attempts"]==1
    review=dict(policy=pt.REVIEW_POLICY,observed_elapsed_ms=3000,
                ratings=[dict(id=r["id"],wav_sha256=r["wav_sha256"],
                              decision="accepted" if i==0 else "uncertain")
                         for i,r in enumerate(records)])
    report=pt.summarize(ready,review)
    assert report["listener_accepted_audio_ms"]==100
    assert report["generated_take_rtf"]==10
    assert report["end_to_end_accepted_rtf"]==30
    assert report["accepted_audio_seconds_per_hour"]==120
    assert not report["production_authorized"]
    (dest/"0001.wav").write_bytes(b"corrupted")
    assert pr.attempt_inventory(dest,root/"trial.json",verify_audio=True)["invalid_attempts"]==1
