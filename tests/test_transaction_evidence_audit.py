"""REV-07 transaction evidence audit, synthetic fixtures only."""
import io
import json
import numpy as np
import soundfile as sf
from audiobook import render_transaction as rt

PIN="a"*64
ROW=dict(id="0001",hash="b"*40,text="Synthetic.",status="pending")

def fixture(tmp_path,monkeypatch):
    sec=tmp_path/"01_a"
    chunks=sec/"chunks"
    chunks.mkdir(parents=True)
    m=sec/"manifest.jsonl"
    m.write_text(json.dumps(ROW))
    b=io.BytesIO()
    sf.write(b,np.ones(2400,dtype=np.float32)*.1,24000,format="WAV",subtype="FLOAT")
    monkeypatch.setattr(rt,"require_disk_headroom",lambda *a:None)
    receipt=rt.prepare(chunks,ROW,PIN,b.getvalue(),123,100)
    return chunks,m,rt.digest(receipt)

def test_staged_evidence_requires_review_without_mutation(tmp_path,monkeypatch):
    chunks,m,pin=fixture(tmp_path,monkeypatch)
    before=m.read_bytes()
    r=rt.evidence_audit(tmp_path,PIN)
    assert r["counts"]=={"recoverable_review":1} and r["review_required"]
    assert not (chunks/"0001.wav").exists() and m.read_bytes()==before

def test_completed_and_changed_wav(tmp_path,monkeypatch):
    chunks,m,pin=fixture(tmp_path,monkeypatch)
    row=rt.recover(chunks,ROW,PIN,pin)
    m.write_text(json.dumps(row))
    r=rt.evidence_audit(tmp_path,PIN)
    assert r["counts"]=={"completed_verified":1} and not r["review_required"]
    sf.write(chunks/"0001.wav",np.ones(2400,dtype=np.float32)*.2,24000,subtype="FLOAT")
    r=rt.evidence_audit(tmp_path,PIN)
    assert r["counts"]=={"invalid_evidence":1} and r["review_required"]

def test_missing_receipt_directory_held(tmp_path,monkeypatch):
    chunks,m,pin=fixture(tmp_path,monkeypatch)
    m.write_text(json.dumps(rt.recover(chunks,ROW,PIN,pin)))
    import shutil
    shutil.rmtree(rt.directory(chunks))
    r=rt.evidence_audit(tmp_path,PIN)
    assert r["counts"]=={"incomplete_evidence":1} and r["review_required"]

def test_orphan_and_partial_evidence(tmp_path,monkeypatch):
    chunks,m,pin=fixture(tmp_path,monkeypatch)
    (rt.directory(chunks)/"9999").mkdir()
    (rt.directory(chunks)/"0001"/".write-part.part").write_bytes(b"partial")
    r=rt.evidence_audit(tmp_path,PIN)
    assert r["counts"]=={"orphan_transaction":1,"incomplete_evidence":1}
    assert r["review_required"]
