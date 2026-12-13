"""Public synthetic examples of actual matching and cache boundary risks."""
import pytest
from audiobook import quality_preflight as qa, chunker, pronounce, voice_plan, synth


@pytest.fixture
def cfg(monkeypatch):
    monkeypatch.setattr(chunker,"latents_hash",lambda c:"fixture")
    return {"model":{"name":"fixture","seed":42,"temperature":1.0,"language":"ru"},
            "reference":{"path":"fixture.wav"},
            "pauses_ms":{"sentence":350,"paragraph":900},
            "chunking":{"target":80,"cap":80,"min_len":1}}


def row(text,carrier=None):
    return dict(text=text,leadin=carrier,open_end=False)


def test_case_gap_and_homograph_no_automatic_edit(cfg):
    table={"замок":"замОк"}
    result=qa.audit_rows([row("Замок открыт."),row("закрыли замок.")],cfg,table,{"замок"})
    c=result["counts"]
    assert c["case_variant_without_rule"]==1
    assert c["watch_occurrences"]==2 and c["watch_without_rule"]==1
    assert c["actual_body_matches"]==1
    assert result["automatic_replacements"]==0


def test_carrier_only_not_counted_as_body(cfg):
    result=qa.audit_rows([row("Далее.", "Старый замок.")],cfg,{"замок":"зАмок"},{"замок"})
    c=result["counts"]
    assert c["carrier_only_matches"]==1
    assert c["actual_body_matches"]==0 and c["input_changed_without_body_change"]==1


def test_phrase_priority_crosses_carrier_boundary(cfg):
    table={"старый замок":"старый зАмок","замок":"замОк"}
    c=qa.audit_rows([row("замок открыт.","старый")],cfg,table,{"замок"})["counts"]
    assert c["cross_boundary_matches"]==1
    assert c["body_matches_without_carrier"]==1
    assert c["actual_body_matches"]==0 and c["watch_with_rule"]==1


def test_hash_gap_existing_and_seed_confound(cfg):
    cfg["render"]={"leadin":{"context":{"mode":"previous","max_chars":60}}}
    units=[{"type":"paragraph","text":"Замок закрыт."},
           {"type":"paragraph","text":"Проверка завершена."}]
    baseline=chunker.build_manifest(units,cfg,pronounce_table={})
    table={"Замок":"ЗАмок"}
    edited=chunker.build_manifest(units,cfg,pronounce_table=table)
    assert baseline[0]["hash"]!=edited[0]["hash"]
    assert synth.seed_for_chunk(baseline[0]["hash"])!=synth.seed_for_chunk(edited[0]["hash"])
    assert baseline[1]["hash"]==edited[1]["hash"]
    plan=voice_plan.plan_section(units,baseline,cfg,{},rules=table)
    assert plan["blocked"] and plan["rows"][1]["action"]=="blocked_hash_gap"


def test_compound_and_longest_match(cfg):
    c=qa.audit_rows([row("старый замок и замок-ключ.")],cfg,
        {"старый замок":"старый зАмок","замок":"замОк"},{"замок"})["counts"]
    assert c["actual_body_matches"]==2
    assert c["watch_with_rule"]==2
    assert c["compound_components"]==2
