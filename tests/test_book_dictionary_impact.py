"""Whole book impact uses the actual voice planner, synthetic data only."""
import json
import numpy as np
import soundfile as sf
from audiobook import book_dictionary_impact as bi, chunker, paths, voice_plan

def setup(tmp_path,monkeypatch):
    text=tmp_path/"text"
    out=tmp_path/"out"
    (text/"blocks").mkdir(parents=True)
    (out/"queue").mkdir(parents=True)
    (out/"queue"/"heavy.lock").touch()
    monkeypatch.setattr(paths,"TEXT",text)
    monkeypatch.setattr(paths,"OUT",out)
    monkeypatch.setattr(bi,"require_gamebox",lambda:None)
    monkeypatch.setattr(bi.pronounce,"load_table",lambda:{})
    monkeypatch.setattr(chunker,"latents_hash",lambda cfg:"fixture")
    cfg={"model":{"name":"fixture","seed":42,"temperature":1.0,"language":"ru"},
         "reference":{"path":"fixture.wav"},
         "pauses_ms":{"sentence":350,"paragraph":900,"chapter":2000},
         "chunking":{"target":40,"cap":40,"min_len":1}}
    for name,phrase in (("01_a","Положить на полку."),("02_b","Проверка завершена.")):
        units=[{"type":"paragraph","text":phrase}]
        (text/(name+".norm.txt")).write_text(phrase)
        (text/"blocks"/(name+".blocks.json")).write_text(json.dumps({"blocks":units}))
        sec=out/"sections"/name
        (sec/"chunks").mkdir(parents=True)
        old=chunker.build_manifest(units,cfg,pronounce_table={})
        old[0].update(status="done",duration_ms=100)
        sf.write(sec/"chunks/0001.wav",np.ones(2400,dtype=np.float32)*.1,24000,subtype="FLOAT")
        (sec/"manifest.jsonl").write_text(json.dumps(old[0]))
    return cfg,out

def test_one_change_two_sections(tmp_path,monkeypatch):
    cfg,out=setup(tmp_path,monkeypatch)
    before={str(p):p.read_bytes() for p in out.rglob("*") if p.is_file()}
    r=bi.run(cfg,["01_a","02_b"],{"на полку":"на пОлку"})
    assert r["impact_complete"] and r["sections_checked"]==2
    assert r["counts"]=={"new_candidate_preserve_existing":1,"unchanged_audio_candidate":1}
    assert r["rules_with_hits"]==1 and not r["render_authorized"]
    assert before=={str(p):p.read_bytes() for p in out.rglob("*") if p.is_file()}

def test_missing_expected_section_holds(tmp_path,monkeypatch):
    cfg,out=setup(tmp_path,monkeypatch)
    r=bi.run(cfg,["01_a","02_b","03_c"],{"на полку":"на пОлку"})
    assert not r["impact_complete"] and r["missing_sections"]==1 and r["sections_checked"]==0

def test_locked_changed_and_transaction_unchanged(tmp_path,monkeypatch):
    cfg,out=setup(tmp_path,monkeypatch)
    for name,fields in (("01_a",{"locked":True}),("02_b",{"transaction_context_sha256":"a"*64})):
        m=out/"sections"/name/"manifest.jsonl"
        m.write_text(json.dumps({**json.loads(m.read_text()),**fields}))
    r=bi.run(cfg,["01_a","02_b"],{"на полку":"на пОлку"})
    assert r["counts"]=={"locked_change_hold":1,"transaction_context_review":1}
    assert not r["application_authorized"]

def test_stale_manifest_not_counted(tmp_path,monkeypatch):
    cfg,out=setup(tmp_path,monkeypatch)
    m=out/"sections/02_b/manifest.jsonl"
    m.write_text(json.dumps({**json.loads(m.read_text()),"hash":"a"*40}))
    r=bi.run(cfg,["01_a","02_b"],{"на полку":"на пОлку"})
    assert not r["impact_complete"] and r["sections_checked"]==1

def test_missing_audio_not_counted_as_reusable(tmp_path,monkeypatch):
    cfg,out=setup(tmp_path,monkeypatch)
    (out/"sections/02_b/chunks/0001.wav").unlink()
    r=bi.run(cfg,["01_a","02_b"],{"на полку":"на пОлку"})
    assert r["counts"]["missing_audio_candidate"]==1
