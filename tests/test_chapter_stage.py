"""Chapter provenance: artificial tones, no model and no private source."""
import hashlib
import json
import subprocess
import numpy as np
import soundfile as sf
import pytest
from audiobook import chapter_stage as cs, paths, export, render_transaction as rt
from audiobook.production_inventory import sha256_file

def setup(tmp_path):
    sec=tmp_path/"01_fixture"
    chunks=sec/"chunks"
    chunks.mkdir(parents=True)
    rows=[]
    items=[]
    for i,f in enumerate((440,660),1):
        cid=f"{i:04d}"
        wav=chunks/(cid+".wav")
        signal=(.2*np.sin(2*np.pi*f*np.arange(24000)/24000)).astype(np.float32)
        sf.write(str(wav),signal,24000,subtype="FLOAT")
        pin=sha256_file(wav)
        rows.append(dict(id=cid,hash="a"*40,text="Synthetic",status="done",
                         duration_ms=1000,pause_after_ms=100,seed=1,locked=True,
                         approved_wav_sha256=pin))
        items.append(dict(id=cid,wav_sha256=pin))
    m=sec/"manifest.jsonl"
    m.write_text("".join(json.dumps(r)+"\n" for r in rows),encoding="utf-8")
    config={"pauses_ms":{"crossfade":0},"master":{"sample_rate":44100}}
    tags={"title":"Fixture","album":"Book","artist":"Author"}
    data=dict(policy=cs.INPUT_POLICY,section=sec.name,manifest_sha256=sha256_file(m),
              settings_sha256=cs.settings(config,tags,None),chunks=items)
    return sec,data,config,tags

def test_pin_and_order(tmp_path):
    sec,data,cfg,tags=setup(tmp_path)
    assert len(cs.source_inventory(sec,data))==2
    data["chunks"].reverse()
    with pytest.raises(ValueError,match="CHAPTER_INPUT_ORDER_MISMATCH"):
        cs.source_inventory(sec,data)

def test_wav_changed(tmp_path):
    sec,data,cfg,tags=setup(tmp_path)
    (sec/"chunks"/"0001.wav").write_bytes(b"changed")
    with pytest.raises(ValueError,match="CHAPTER_WAV_PIN_MISMATCH"):
        cs.source_inventory(sec,data)

def test_transaction_hold(tmp_path):
    sec,data,cfg,tags=setup(tmp_path)
    (sec/"chunks"/".render-transactions-v1").mkdir()
    with pytest.raises(ValueError,match="TRANSACTION_LEGACY_MUTATION_HOLD"):
        cs.source_inventory(sec,data)

def test_settings_changed_before_output(tmp_path):
    sec,data,cfg,tags=setup(tmp_path)
    cfg["pauses_ms"]["crossfade"]=10
    dest=tmp_path/"stage"
    with pytest.raises(ValueError,match="CHAPTER_SETTINGS_CHANGED"):
        cs.build(sec,dest,data,"b"*64,cfg,tags,None,lambda:None)
    assert not dest.exists()

@pytest.mark.skipif(paths.ffmpeg() is None or export.ffprobe() is None,
                    reason="local ffmpeg/ffprobe unavailable")
def test_real_assembly_and_pinned_mp3(tmp_path):
    sec,data,cfg,tags=setup(tmp_path)
    dest=tmp_path/"stage"
    # Real assembly, real codec; no model. Use direct encoding for the fixture.
    def encode(wav,mp3,config,**kwargs):
        subprocess.run([str(paths.ffmpeg()),"-v","error","-nostdin","-i",str(wav),
                        "-c:a","libmp3lame","-ar","44100",str(mp3)],check=True,timeout=30)
    before={p.name:sha256_file(p) for p in (sec/"chunks").iterdir()}
    r=cs.build(sec,dest,data,"b"*64,cfg,tags,None,lambda:None,master_fn=encode)
    assert r["wav_duration_ms"]==2100 and not r["release_authorized"]
    raw=rt.canonical(r)
    (dest/"READY.json").write_bytes(raw)
    pin=hashlib.sha256(raw).hexdigest()
    assert cs.verify_bundle(dest,pin,sec,data,"b"*64,cfg,tags,None)==r
    assert before=={p.name:sha256_file(p) for p in (sec/"chunks").iterdir()}
    (dest/"section.mp3").write_bytes(b"changed")
    with pytest.raises(ValueError,match="CHAPTER_OUTPUT_CHANGED"):
        cs.verify_bundle(dest,pin,sec,data,"b"*64,cfg,tags,None)
