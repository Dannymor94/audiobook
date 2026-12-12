"""Mock engine only: no actual model or private audio."""
import numpy as np
import pytest
from audiobook import pilot_execute as pe

class Engine:
    def __init__(self,outputs):
        self.outputs=iter(outputs)
        self.calls=[]
    def synth(self,text,seed,leadin=None):
        self.calls.append((text,seed,leadin))
        return next(self.outputs)

def items():
    return [(dict(id=f"{i:04d}",chunk_hash="a"*40,input_identity="b"*64,seed=i),
             "Synthetic.",None) for i in (1,2)]

def test_exactly_once_and_receipts(tmp_path):
    e=Engine([np.ones(2400,dtype=np.float32)*.1]*2)
    result=pe.render_items(tmp_path,{"context_sha256":"c"*64},items(),e,lambda:None)
    assert len(e.calls)==2 and len(result)==2
    assert (tmp_path/"0001.wav").is_file() and (tmp_path/"0002.json").is_file()
    assert not (tmp_path/"READY.json").exists()
    assert all(not x["quality_approved"] for x in result)

def test_failure_stops_and_keeps_first(tmp_path):
    e=Engine([np.ones(2400,dtype=np.float32)*.1,None])
    with pytest.raises(ValueError,match="PILOT_AUDIO_INVALID_OR_LIMIT"):
        pe.render_items(tmp_path,{"context_sha256":"c"*64},items(),e,lambda:None)
    assert (tmp_path/"0001.wav").exists() and not (tmp_path/"0002.wav").exists()
    assert len(e.calls)==2

@pytest.mark.parametrize("wav",[np.zeros(2400),np.array([np.nan]),np.ones((2,2)),np.ones(24001)])
def test_bad_audio(wav):
    with pytest.raises(ValueError,match="PILOT_AUDIO_INVALID_OR_LIMIT"):
        pe.validate_audio(wav,1)

def test_requires_approval(monkeypatch):
    monkeypatch.setattr(pe,"require_gamebox",lambda:None)
    with pytest.raises(ValueError,match="PILOT_OWNER_APPROVAL_REQUIRED"):
        pe.run("test","a"*64,approved=False)
