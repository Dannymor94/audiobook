"""Opt-in transaction integration; no models, no real author data."""
import json
import queue
import numpy as np
import pytest
from audiobook import synth, render_transaction as rt

CONTEXT="b"*64
ROW=dict(id="0001",hash="a"*40,text="Мама.",status="pending")
CFG={"model":{},"render":{}}

def sec(tmp_path):
    p=tmp_path/"sec";p.mkdir()
    (p/"chunks").mkdir()
    (p/"manifest.jsonl").write_text(json.dumps(ROW),encoding="utf-8")
    return p

def samples():
    return np.sin(np.arange(24000)*2*np.pi*150/24000).astype(np.float32)*.1

def fake(*args,**kwargs):
    return samples(),123

def test_sequential_transaction_resume(tmp_path,monkeypatch):
    p=sec(tmp_path)
    monkeypatch.setattr(synth,"_synth_one_chunk",fake)
    assert synth.render_section(None,p,CFG,transaction_context=CONTEXT)[0]==1
    row=synth._read_manifest(p/"manifest.jsonl")[0]
    assert row["status"]=="done" and row["seed"]==123
    def forbidden(*args,**kwargs):
        pytest.fail("already complete")
    monkeypatch.setattr(synth,"_synth_one_chunk",forbidden)
    assert synth.render_section(None,p,CFG,transaction_context=CONTEXT)[:3]==(0,1,0)

def test_recover_after_stage_before_parent_commit(tmp_path,monkeypatch):
    p=sec(tmp_path)
    synth._stage_render_result(p/"chunks",ROW,CONTEXT,samples(),456)
    def forbidden(*args,**kwargs):
        pytest.fail("recovered without synthesis")
    monkeypatch.setattr(synth,"_synth_one_chunk",forbidden)
    assert synth.render_section(None,p,CFG,transaction_context=CONTEXT)[:3]==(0,1,0)
    assert synth._read_manifest(p/"manifest.jsonl")[0]["seed"]==456

def test_legacy_unreceipted_audio_held(tmp_path,monkeypatch):
    p=sec(tmp_path)
    import soundfile as sf
    wav=p/"chunks/0001.wav"
    sf.write(wav,samples(),24000)
    before=wav.read_bytes()
    with pytest.raises(ValueError,match="HOLD_UNRECEIPTED_WAV"):
        synth.render_section(None,p,CFG,transaction_context=CONTEXT)
    assert wav.read_bytes()==before

class Engine:
    def __init__(self,*args):pass
    def __enter__(self):return self
    def __exit__(self,*args):pass

class Proc:
    exitcode=0
    def start(self):pass
    def join(self,timeout=None):pass
    def is_alive(self):return False

def test_worker_stages_parent_publishes(tmp_path,monkeypatch):
    p=sec(tmp_path);chunks=p/"chunks"
    monkeypatch.setattr(synth,"_synth_one_chunk",fake)
    q=queue.Queue();rows=[dict(ROW)]
    rt.init_directory(chunks)
    synth._render_group({},10,"",0,rows,chunks,q,CFG,{},None,Engine,CONTEXT)
    assert not (chunks/"0001.wav").exists()
    q.put(None)
    assert synth._drain_transaction_workers([Proc()],q,[rows],rows,{"0001":rows[0]},chunks,p/"manifest.jsonl",CONTEXT,0)[:3]==(1,0,0)
    assert (chunks/"0001.wav").exists()
    assert synth._read_manifest(p/"manifest.jsonl")[0]["seed"]==123

def test_worker_incomplete_is_failure(tmp_path):
    p=sec(tmp_path);q=queue.Queue();q.put(None);rows=[dict(ROW)]
    with pytest.raises(RuntimeError,match="TRANSACTION_INCOMPLETE_WORKER_RESULTS"):
        synth._drain_transaction_workers([Proc()],q,[rows],rows,{"0001":rows[0]},p/"chunks",p/"manifest.jsonl",CONTEXT,0)

def test_corrupt_done_not_skipped(tmp_path):
    p=sec(tmp_path)
    (p/"chunks/0001.wav").write_bytes(b"bad")
    (p/"manifest.jsonl").write_text(json.dumps({**ROW,"status":"done","duration_ms":1000}),encoding="utf-8")
    with pytest.raises(ValueError,match="TRANSACTION_EXISTING_AUDIO_HOLD"):
        synth.render_section(None,p,CFG,transaction_context=CONTEXT)


def test_completed_valid_wav_replacement_detected(tmp_path,monkeypatch):
    import soundfile as sf
    p=sec(tmp_path)
    monkeypatch.setattr(synth,"_synth_one_chunk",fake)
    synth.render_section(None,p,CFG,transaction_context=CONTEXT)
    wav=p/"chunks/0001.wav"
    sf.write(wav,samples()*.5,24000,subtype="FLOAT")
    before=wav.read_bytes()
    with pytest.raises(ValueError,match="COMPLETED_TRANSACTION_BYTES_HOLD"):
        synth.render_section(None,p,CFG,transaction_context=CONTEXT)
    assert wav.read_bytes()==before


def test_completed_context_change_holds(tmp_path,monkeypatch):
    p=sec(tmp_path)
    monkeypatch.setattr(synth,"_synth_one_chunk",fake)
    synth.render_section(None,p,CFG,transaction_context=CONTEXT)
    with pytest.raises(ValueError,match="COMPLETED_TRANSACTION_CONTEXT_HOLD"):
        synth.render_section(None,p,CFG,transaction_context="c"*64)


def test_completed_receipt_metadata_missing_holds(tmp_path,monkeypatch):
    p=sec(tmp_path)
    monkeypatch.setattr(synth,"_synth_one_chunk",fake)
    synth.render_section(None,p,CFG,transaction_context=CONTEXT)
    m=p/"manifest.jsonl"
    row=synth._read_manifest(m)[0]
    row={k:v for k,v in row.items() if not k.startswith("transaction_")}
    m.write_text(json.dumps(row),encoding="utf-8")
    with pytest.raises(ValueError,match="COMPLETED_TRANSACTION_EVIDENCE_MISSING"):
        synth.render_section(None,p,CFG,transaction_context=CONTEXT)
