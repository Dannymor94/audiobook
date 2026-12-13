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
