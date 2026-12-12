import io
import numpy as np
import soundfile as sf
import pytest
from audiobook.render_transaction import prepare, plan, recover
from audiobook.production_inventory import sha256_file

CONTEXT="b"*64
ROW=dict(id="0001",hash="a"*40,status="pending",text="Мама.")

def audio(value=.1):
    f=io.BytesIO()
    sf.write(f,np.sin(np.arange(24000)*2*np.pi*150/24000)*value,24000,format="WAV",subtype="PCM_16")
    return f.getvalue()

def setup(tmp_path):
    chunks=tmp_path/"chunks";chunks.mkdir()
    prepare(chunks,ROW,CONTEXT,audio(),123,1000)
    return chunks

def test_missing_receipt_not_adopted(tmp_path):
    p=tmp_path/"0001.wav";p.write_bytes(audio())
    assert plan(tmp_path,ROW,CONTEXT)["state"]=="HOLD_UNRECEIPTED_WAV"
    with pytest.raises(ValueError,match="RECOVERY_NOT_AUTHORIZED"):
        recover(tmp_path,ROW,CONTEXT,"c"*64)

def test_recover_staged_then_retry_before_manifest_write(tmp_path):
    c=setup(tmp_path)
    p=plan(c,ROW,CONTEXT)
    assert p["state"]=="READY_STAGED_WAV"
    new=recover(c,ROW,CONTEXT,p["receipt_sha256"])
    assert new["status"]=="done" and new["seed"]==123 and new["duration_ms"]==1000
    assert sha256_file(c/"0001.wav")==p["wav_sha256"]
    assert plan(c,ROW,CONTEXT)["state"]=="READY_EXISTING_WAV"
    assert recover(c,ROW,CONTEXT,p["receipt_sha256"])==new
    assert ROW["status"]=="pending"

def test_stale_context_or_row_blocks(tmp_path):
    c=setup(tmp_path)
    assert plan(c,ROW,"d"*64)["state"]=="HOLD_INVALID_TRANSACTION"
    assert plan(c,{**ROW,"status":"timeout"},CONTEXT)["state"]=="HOLD_INVALID_TRANSACTION"

def test_final_conflict_preserved(tmp_path):
    c=setup(tmp_path)
    p=plan(c,ROW,CONTEXT)
    final=c/"0001.wav";final.write_bytes(audio(.2))
    before=final.read_bytes()
    assert plan(c,ROW,CONTEXT)["state"]=="HOLD_FINAL_CONFLICT"
    with pytest.raises(ValueError,match="RECOVERY_NOT_AUTHORIZED"):
        recover(c,ROW,CONTEXT,p["receipt_sha256"])
    assert final.read_bytes()==before

def test_staged_tamper(tmp_path):
    c=setup(tmp_path)
    (c/".render-transactions-v1/0001/audio.wav").write_bytes(audio(.2))
    assert plan(c,ROW,CONTEXT)["state"]=="HOLD_INVALID_TRANSACTION"

def test_crash_before_receipt(tmp_path):
    c=setup(tmp_path)
    (c/".render-transactions-v1/0001/receipt.json").unlink()
    assert plan(c,ROW,CONTEXT)["state"]=="HOLD_INVALID_TRANSACTION"
    assert not (c/"0001.wav").exists()

def test_locked_never_prepared(tmp_path):
    with pytest.raises(ValueError,match="ROW_NOT_RENDERABLE"):
        prepare(tmp_path,{**ROW,"locked":True},CONTEXT,audio(),123,1000)

def test_wrong_receipt_digest(tmp_path):
    c=setup(tmp_path)
    with pytest.raises(ValueError,match="RECOVERY_NOT_AUTHORIZED"):
        recover(c,ROW,CONTEXT,"f"*64)
    assert not (c/"0001.wav").exists()

def test_invalid_audio_never_commits(tmp_path):
    with pytest.raises(ValueError,match="INVALID_STAGED_WAV"):
        prepare(tmp_path,ROW,CONTEXT,b"invalid",123,1000)
    assert not (tmp_path/".render-transactions-v1/0001/receipt.json").exists()
    assert not (tmp_path/"0001.wav").exists()
