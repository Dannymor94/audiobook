"""Two synthetic transaction takes; live output is never changed."""
import io
import json
import numpy as np
import soundfile as sf
import pytest
from audiobook import take_versions as tv, render_transaction as rt
from audiobook.production_inventory import sha256_file

PIN="a"*64
ROW=dict(id="0001",hash="b"*40,text="Synthetic.",n=1,leadin=None,open_end=False,
         cont=False,pause_after_ms=350,status="pending",locked=False)

def make(root,seed,amp,monkeypatch,**extra):
    chunks=root/"chunks"
    chunks.mkdir(parents=True)
    b=io.BytesIO()
    sf.write(b,np.ones(2400,dtype=np.float32)*amp,24000,format="WAV",subtype="FLOAT")
    monkeypatch.setattr(rt,"require_disk_headroom",lambda *a:None)
    receipt=rt.prepare(chunks,ROW,PIN,b.getvalue(),seed,100)
    row=rt.recover(chunks,ROW,PIN,rt.digest(receipt))
    row.update(extra)
    m=root/"manifest.jsonl"
    m.write_text(json.dumps(row))
    return sha256_file(m)

def setup(tmp_path,monkeypatch,**extra):
    old=tmp_path/"old"
    new=tmp_path/"new"
    op=make(old,123,.1,monkeypatch)
    npin=make(new,124,.2,monkeypatch,**extra)
    bundle=tmp_path/"versions"
    kwargs=dict(cid="0001",original_manifest_pin=op,candidate_manifest_pin=npin,context=PIN)
    return old,new,bundle,kwargs

def snapshot(*roots):
    return {str(p):p.read_bytes() for root in roots for p in root.rglob("*") if p.is_file()}

def test_two_versions_and_original_selection(tmp_path,monkeypatch):
    old,new,bundle,kw=setup(tmp_path,monkeypatch)
    before=snapshot(old,new)
    pin=tv.stage(old,new,bundle,**kw)
    first=tv.verify(bundle,pin,"original")
    second=tv.verify(bundle,pin,"candidate")
    assert first["seed"]==123 and second["seed"]==124
    assert first["wav_sha256"]!=second["wav_sha256"]
    assert not first["application_authorized"] and not second["quality_approved"]
    assert snapshot(old,new)==before
    assert (old/"chunks/0001.wav").stat().st_ino!=(bundle/"original/chunks/0001.wav").stat().st_ino
    with pytest.raises(ValueError,match="VERSION_BUNDLE_EXISTS"):
        tv.stage(old,new,bundle,**kw)

def test_manifest_pin_and_context_mismatch(tmp_path,monkeypatch):
    old,new,bundle,kw=setup(tmp_path,monkeypatch)
    with pytest.raises(ValueError,match="VERSION_MANIFEST_CHANGED"):
        tv.stage(old,new,bundle,**{**kw,"candidate_manifest_pin":"f"*64})
    with pytest.raises(ValueError,match="COMPLETED_TRANSACTION_CONTEXT_HOLD"):
        tv.stage(old,new,bundle,**{**kw,"context":"f"*64})
    assert not bundle.exists()

def test_changed_actual_input_held(tmp_path,monkeypatch):
    old,new,bundle,kw=setup(tmp_path,monkeypatch,text="Different.")
    with pytest.raises(ValueError,match="VERSION_INPUT_MISMATCH"):
        tv.stage(old,new,bundle,**kw)
    assert not bundle.exists()

def test_locked_original_protected(tmp_path,monkeypatch):
    old,new,bundle,kw=setup(tmp_path,monkeypatch)
    m=old/"manifest.jsonl"
    row=json.loads(m.read_text())
    row.update(locked=True,approved_wav_sha256=row["transaction_wav_sha256"])
    m.write_text(json.dumps(row))
    kw["original_manifest_pin"]=sha256_file(m)
    with pytest.raises(ValueError,match="VERSION_LOCKED_TAKE_HOLD"):
        tv.stage(old,new,bundle,**kw)
    assert not bundle.exists()

def test_corrupt_candidate_or_ready_never_selected(tmp_path,monkeypatch):
    old,new,bundle,kw=setup(tmp_path,monkeypatch)
    pin=tv.stage(old,new,bundle,**kw)
    (bundle/"candidate/chunks/0001.wav").write_bytes(b"bad")
    with pytest.raises(ValueError,match="COMPLETED_TRANSACTION_BYTES_HOLD"):
        tv.verify(bundle,pin,"candidate")
    assert tv.verify(bundle,pin,"original")["seed"]==123
    with pytest.raises(ValueError,match="VERSION_READY_PIN_MISMATCH"):
        tv.verify(bundle,"f"*64,"original")

def test_failed_copy_has_no_ready(tmp_path,monkeypatch):
    old,new,bundle,kw=setup(tmp_path,monkeypatch)
    before=snapshot(old,new)
    def fail(*a):
        raise OSError("fixture")
    monkeypatch.setattr(tv,"copy_pinned",fail)
    with pytest.raises(OSError):
        tv.stage(old,new,bundle,**kw)
    assert not (bundle/"READY.json").exists() and snapshot(old,new)==before
