"""Storage headroom and read-only inventory; no model or author audio."""
from collections import namedtuple
import io
import numpy as np
import soundfile as sf
import pytest
from audiobook import render_transaction as rt

ROW=dict(id="0001",hash="a"*40,text="Synthetic.",status="pending")
PIN="b"*64

def audio():
    b=io.BytesIO()
    sf.write(b,np.ones(2400,dtype=np.float32)*.1,24000,format="WAV",subtype="FLOAT")
    return b.getvalue()

def free(monkeypatch,amount):
    usage=namedtuple("Usage","total used free")
    monkeypatch.setattr(rt.shutil,"disk_usage",lambda path:usage(amount,0,amount))

def test_low_disk_blocks_before_staging(tmp_path,monkeypatch):
    chunks=tmp_path/"chunks"
    chunks.mkdir()
    free(monkeypatch,rt.DISK_FLOOR_BYTES)
    with pytest.raises(ValueError,match="TRANSACTION_DISK_HEADROOM_HOLD"):
        rt.prepare(chunks,ROW,PIN,audio(),123,100)
    assert not list(chunks.iterdir())

def test_low_disk_recovery_retains_evidence(tmp_path,monkeypatch):
    free(monkeypatch,10**11)
    receipt=rt.prepare(tmp_path,ROW,PIN,audio(),123,100)
    pin=rt.digest(receipt)
    tx=rt.directory(tmp_path)/ROW["id"]
    before={p.name:p.read_bytes() for p in tx.iterdir()}
    free(monkeypatch,0)
    with pytest.raises(ValueError,match="TRANSACTION_DISK_HEADROOM_HOLD"):
        rt.recover(tmp_path,ROW,PIN,pin)
    assert not (tmp_path/"0001.wav").exists()
    assert {p.name:p.read_bytes() for p in tx.iterdir()}==before
    free(monkeypatch,10**11)
    assert rt.recover(tmp_path,ROW,PIN,pin)["status"]=="done"

def test_storage_audit_counts_no_deletion(tmp_path):
    chunks=tmp_path/"01_a"/"chunks"
    tx=chunks/".render-transactions-v1"/"0001"
    tx.mkdir(parents=True)
    (tx/"audio.wav").write_bytes(b"abc")
    (tx/"receipt.json").write_bytes(b"12345")
    (chunks/"0001.wav.part").write_bytes(b"abcd")
    (chunks/"0001.wav").write_bytes(b"final")
    (tx/"link").symlink_to(chunks/"0001.wav")
    result=rt.storage_audit(tmp_path)
    assert result["transaction_files"]==2 and result["transaction_bytes"]==8
    assert result["partial_files"]==1 and result["partial_bytes"]==4
    assert result["unsafe_entries"]==1 and not result["automatic_cleanup"]
    assert (tx/"audio.wav").read_bytes()==b"abc"
