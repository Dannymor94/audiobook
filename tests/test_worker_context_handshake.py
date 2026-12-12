"""Synthetic startup handshake; no TTS or weights."""
import pytest
from audiobook.worker import TimeoutSynth

PIN="a"*64

def plain(cfg,iq,oq):
    oq.put("ready")
    iq.get()

def guarded(cfg,iq,oq):
    oq.put({"ready_context":cfg["context_pin"]})
    iq.get()

def wrong(cfg,iq,oq):
    oq.put({"ready_context":"b"*64})
    iq.get()

def test_guarded_spawn_and_restart():
    with TimeoutSynth({"context_pin":PIN,"context_config":{}},1,target=guarded,start_timeout_s=20) as engine:
        assert engine.context_pin==PIN
        engine._kill()
        engine._start()
        assert engine._p.is_alive()

@pytest.mark.parametrize("target",[plain,wrong])
def test_guarded_wrong_handshake_stops_child(target):
    with pytest.raises(RuntimeError,match="WORKER_STARTUP_CONTEXT_HOLD"):
        TimeoutSynth({"context_pin":PIN,"context_config":{}},1,target=target,start_timeout_s=20)

def test_legacy_handshake_unchanged():
    with TimeoutSynth({},1,target=plain,start_timeout_s=20) as engine:
        assert engine.context_pin is None
