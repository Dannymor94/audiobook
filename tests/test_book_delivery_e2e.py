"""End-to-end actual FFmpeg: isolated chapters, book versions, local rollback."""
import hashlib
import json
import numpy as np
import pytest
import soundfile as sf
from audiobook import book_versions as bv, chapter_stage as cs, delivery_audit as da
from audiobook import export, paths, render_transaction as rt
from audiobook.production_inventory import sha256_file


@pytest.mark.skipif(paths.ffmpeg() is None or export.ffprobe() is None,
                    reason="local ffmpeg/ffprobe unavailable")
def test_chapter_to_version_rollback(tmp_path):
    out=tmp_path/"out"
    stages=out/"chapter_stage"
    stages.mkdir(parents=True)
    config=dict(book=dict(title="Тестовая книга",author="Автор"),
                master=dict(sample_rate=44100,lufs=-18,true_peak=-2,highpass_hz=60,lra=11,
                            head_ms=100,tail_ms=100),
                pauses_ms=dict(crossfade=0))
    inventory=dict(policy=da.POLICY,title=config["book"]["title"],
                   author=config["book"]["author"],cover=False,sample_rate=44100,
                   channels=1,tracks=[])
    sources=dict(policy=bv.SOURCE_POLICY,tracks=[])
    originals={}
    for i,freq in enumerate((440,660),1):
        section=f"{i:02d}_fixture"
        sec=out/"sections"/section
        chunks=sec/"chunks"
        chunks.mkdir(parents=True)
        wave=chunks/"0001.wav"
        sf.write(str(wave),(.2*np.sin(2*np.pi*freq*np.arange(48000)/24000)).astype(np.float32),
                 24000,subtype="FLOAT")
        wav_pin=sha256_file(wave)
        originals[wave]=wav_pin
        manifest=sec/"manifest.jsonl"
        manifest.write_text(json.dumps(dict(id="0001",hash="a"*40,text="Synthetic",
            status="done",duration_ms=2000,pause_after_ms=100,seed=1,locked=True,
            approved_wav_sha256=wav_pin))+"\n",encoding="utf-8")
        label=f"Глава {i}"
        tags=dict(title=label,album=inventory["title"],artist=inventory["author"])
        data=dict(policy=cs.INPUT_POLICY,section=section,manifest_sha256=sha256_file(manifest),
                  settings_sha256=cs.settings(config,tags,None),
                  chunks=[dict(id="0001",wav_sha256=wav_pin)])
        inp=hashlib.sha256(rt.canonical(data)).hexdigest()
        tag=f"chapter{i}"
        dest=stages/tag
        receipt=cs.build(sec,dest,data,inp,config,tags,None,lambda:None)
        raw=rt.canonical(receipt)
        rt.write_new(dest/"READY.json",raw)
        pin=hashlib.sha256(raw).hexdigest()
        assert cs.verify_bundle(dest,pin,sec,data,inp,config,tags,None)==receipt
        inventory["tracks"].append(dict(name=section,title=label,
            sha256=receipt["mp3_sha256"],duration_ms=receipt["mp3_duration_ms"]))
        sources["tracks"].append(dict(name=section,tag=tag,ready_sha256=pin))
    versions=out/"book_versions"
    pins=[]
    for tag in ("v1","v2"):
        dest,receipt=bv.stage(out,tag,inventory,sources,rt.canonical(inventory),
                              rt.canonical(sources),config,lambda:None)
        raw=rt.canonical(receipt)
        rt.write_new(dest/"READY.json",raw)
        pin=hashlib.sha256(raw).hexdigest()
        pins.append(pin)
        assert bv.verify_version(versions,tag,pin)==receipt
        assert receipt["technical_audit"]["checks"]["m4b"]["decoded"]
    first=bv.select(versions,"v1",pins[0],None,approved=True)
    second=bv.select(versions,"v2",pins[1],first,approved=True)
    third=bv.select(versions,"v1",pins[0],second,approved=True)
    assert bv.current_pin(versions)==third
    assert bv.verify_version(versions,"v2",pins[1])["tag"]=="v2"
    assert all(sha256_file(p)==pin for p,pin in originals.items())
    # Reject unexpected directory, even empty; retained candidate never modified.
    (versions/"v2"/"unexpected").mkdir()
    with pytest.raises(ValueError,match="VERSION_UNEXPECTED_DIRECTORY"):
        bv.verify_version(versions,"v2",pins[1])
