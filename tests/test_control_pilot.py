"""Bounded pilot plan: synthetic source, no model weights, no WAVs."""
from copy import deepcopy
import pytest
from audiobook import chunker, control_pilot as cp

@pytest.fixture
def config(monkeypatch):
    monkeypatch.setattr(chunker,"latents_hash",lambda cfg:"fixture")
    return {"model":{"name":"fixture","seed":42,"temperature":1.0,"language":"ru"},
            "reference":{"path":"fixture.wav"},
            "pauses_ms":{"sentence":350,"paragraph":900,"chapter":2000},
            "chunking":{"target":80,"cap":80,"min_len":1}}

def build(config):
    units=[{"type":"paragraph","text":t} for t in
           ("Старый замок закрыт.","Старый замок закрыт.","В саду растёт ирис.",
            "Я вижу цветы.","Что случилось?","Барсуки живут в лесу.")]
    rows=chunker.build_manifest(units,config,pronounce_table={})
    return units,rows

def test_priority_budget_and_duplicate(config):
    units,rows=build(config)
    before=deepcopy(rows)
    p=cp.build(units,rows,config,{},set(),max_chunks=3,max_chars=120)
    assert len(p["selected"])==3 and p["selected_chars"]<=120
    assert p["historical_covered"]==3
    assert len({x["input_identity"] for x in p["selected"]})==3
    assert "орган" in p["historical_not_found"]
    assert rows==before and not p["render_authorized"]

def test_budget_insufficient_not_full_coverage(config):
    units,rows=build(config)
    p=cp.build(units,rows,config,{},set(),max_chunks=1,max_chars=40)
    assert len(p["selected"])==1
    assert p["uncovered_tags"] and p["historical_covered"]<p["historical_available"]

def test_stale_manifest_held(config):
    units,rows=build(config)
    rows[0]["hash"]="a"*40
    with pytest.raises(ValueError,match="STALE_MANIFEST"):
        cp.build(units,rows,config,{},set())

def test_exact_input_and_seed_change(config):
    units,rows=build(config)
    p=cp.build(units,rows,config,{},set())
    rows[0]["seed_override"]=123
    q=cp.build(units,rows,config,{},set())
    old=next(x for x in p["selected"] if x["id"]=="0001")
    new=next(x for x in q["selected"] if x["id"]=="0001")
    assert old["input_identity"]==new["input_identity"]
    assert new["seed"]==123 and old["seed"]!=new["seed"]

@pytest.mark.parametrize("kwargs",[{"max_chunks":13},{"max_chars":1201},{"max_chunks":True}])
def test_budget_cannot_expand(kwargs):
    with pytest.raises(ValueError,match="PILOT_BUDGET_INVALID"):
        cp.choose([],**kwargs)
