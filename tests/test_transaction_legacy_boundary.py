"""Transaction/legacy mutation boundary. No TTS, no private assets."""
import json
import pytest
import numpy as np
import soundfile as sf
from audiobook import render_transaction as rt, synth, reuse, qc, chunker, redo, paths

ROW=dict(id="0001",hash="a"*40,text="Synthetic.",status="done",duration_ms=100)
PIN="b"*64

def fixture(tmp_path,monkeypatch,mode):
    out=tmp_path/"out"
    sec=out/"sections"/"01_test"
    chunks=sec/"chunks"
    chunks.mkdir(parents=True)
    row=dict(ROW)
    if mode=="metadata":
        row["transaction_context_sha256"]=PIN
    else:
        tx=chunks/".render-transactions-v1"
        tx.mkdir()
        if mode=="staged":
            (tx/"0001").mkdir()
    sf.write(chunks/"0001.wav",np.ones(2400,dtype=np.float32)*.1,24000,subtype="FLOAT")
    m=sec/"manifest.jsonl"
    m.write_text(json.dumps(row))
    monkeypatch.setattr(paths,"OUT",out)
    return sec,chunks,m,row

@pytest.mark.parametrize("mode",["metadata","staged","empty"])
def test_legacy_writers_hold_without_mutation(tmp_path,monkeypatch,mode):
    sec,chunks,m,row=fixture(tmp_path,monkeypatch,mode)
    before=m.read_bytes(),(chunks/"0001.wav").read_bytes()
    for operation in (lambda: synth.run({},sec.name),
                      lambda: synth.render_section(None,sec,{}),
                      lambda: synth.render_section_parallel(sec,{}, {},10,1),
                      lambda: qc.run({},sec.name),
                      lambda: reuse.before_render(sec,[row]),
                      lambda: reuse.after_render(sec,[row]),
                      lambda: reuse.resync(sec,[row])):
        with pytest.raises(ValueError,match="TRANSACTION_LEGACY_MUTATION_HOLD"):
            operation()
        assert (m.read_bytes(),(chunks/"0001.wav").read_bytes())==before

@pytest.mark.parametrize("mode",["metadata","staged"])
def test_transaction_leader_not_legacy_reusable(tmp_path,monkeypatch,mode):
    sec,chunks,m,row=fixture(tmp_path,monkeypatch,mode)
    assert not reuse._valid_leader(row,chunks)
    assert reuse.leaders(paths.OUT)=={}

def test_rechunk_holds_before_build_or_move(tmp_path,monkeypatch):
    sec,chunks,m,row=fixture(tmp_path,monkeypatch,"staged")
    text=tmp_path/"text"
    (text/"blocks").mkdir(parents=True)
    (text/"blocks/01_test.blocks.json").write_text(json.dumps({"nn":"01","slug":"test","blocks":[]}))
    (text/"01_test.norm.txt").write_text("a"*80)
    monkeypatch.setattr(paths,"TEXT",text)
    monkeypatch.setattr(chunker,"load_units",lambda *a:pytest.fail("unexpected chunking"))
    before=m.read_bytes(),(chunks/"0001.wav").read_bytes()
    with pytest.raises(ValueError,match="TRANSACTION_LEGACY_MUTATION_HOLD"):
        chunker.run({},sec.name)
    assert (m.read_bytes(),(chunks/"0001.wav").read_bytes())==before

def test_accept_holds_before_copy(tmp_path,monkeypatch):
    sec,chunks,m,row=fixture(tmp_path,monkeypatch,"metadata")
    cand=paths.OUT/"redo"/sec.name/"0001"
    cand.mkdir(parents=True)
    (cand/"variant_01__seed+100.wav").write_bytes(b"fixture")
    before=m.read_bytes(),(chunks/"0001.wav").read_bytes()
    with pytest.raises(ValueError,match="TRANSACTION_LEGACY_MUTATION_HOLD"):
        redo.run_accept({},sec.name,"0001",1)
    assert (m.read_bytes(),(chunks/"0001.wav").read_bytes())==before

def test_plain_legacy_section_remains_allowed(tmp_path):
    chunks=tmp_path/"chunks"
    rt.require_legacy_section(chunks,[ROW])
    assert not chunks.exists()
