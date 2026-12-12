import json
from pathlib import Path
import pytest
from audiobook import human_stress_regression as h

@pytest.fixture
def frozen():
    return json.loads((Path(__file__).parent/"fixtures"/"human-stress-v1.json").read_text())

def predictions(frozen):
    # Oracle predictions ONLY test evaluator logic; not acoustic inference.
    return [dict(test=k[0],run=k[1],sample=k[2],sha256=r["sha256"],prediction=label)
            for k,(r,label) in h.index_fixture(frozen).items()]

def test_preserved_counts(frozen):
    r=h.summarize(frozen)
    assert r["ratings"]==43
    assert r["raw_stress"]=={"correct":33,"wrong":10}
    assert r["binary_stress"]=={"correct":33,"wrong":9}
    assert r["ambiguous"]==1 and r["lexical_human_rated"]==4
    assert r["asr_disagrees_human_lexical_correct"]==4
    assert not r["production_authorized"]

def test_oracle_evaluator_not_authorization(frozen):
    r=h.compare(frozen,predictions(frozen))
    assert r["counts"]=={"agreement":42,"ambiguous_excluded":1}
    assert r["detector_regression_clear"] and not r["automatic_acceptance"]

def test_false_negative_and_missing(frozen):
    rows=predictions(frozen)
    iris=next(p for p in rows if p["test"]=="V15-CF" and p["sample"]=="3")
    iris["prediction"]="correct"
    r=h.compare(frozen,rows[:-1])
    assert r["counts"]["missed_human_defect"]==1 and r["binary_missing"]==1
    assert not r["detector_regression_clear"]

def test_abstain_never_passes(frozen):
    rows=predictions(frozen)
    rows[0]["prediction"]="abstain"
    assert not h.compare(frozen,rows)["detector_regression_clear"]

def test_changed_audio_and_duplicate_rejected(frozen):
    rows=predictions(frozen)
    with pytest.raises(ValueError,match="PREDICTION_AUDIO_MISMATCH"):
        h.compare(frozen,[{**rows[0],"sha256":"f"*64}])
    with pytest.raises(ValueError,match="INVALID_PREDICTION_IDENTITY"):
        h.compare(frozen,[rows[0],rows[0]])

def test_ambiguous_raw_rating_preserved(frozen):
    row=h.index_fixture(frozen)[("V15-CF",48840428876,"9")][0]
    assert row["raw_rating"]["stress"]=="wrong"
    assert row["adjudication"]=="ambiguous"
