from audiobook.production_inventory import inventory_section, wav_valid, sha256_file
import json
import numpy as np
import soundfile as sf


def row(n=1, **kw):
    d=dict(id=f"{n:04d}",hash="a"*40,status="done",duration_ms=100,locked=False)
    d.update(kw)
    return d


def setup(tmp_path, rows):
    sec=tmp_path/"section"
    (sec/"chunks").mkdir(parents=True)
    (sec/"manifest.jsonl").write_text("".join(json.dumps(r)+"\n" for r in rows))
    return sec


def wav(sec,n=1,rate=24000):
    p=sec/"chunks"/f"{n:04d}.wav"
    sf.write(str(p),np.full(rate//10,0.1,dtype="float32"),rate,subtype="FLOAT")
    return p


def test_inventory_checks_files_not_just_status(tmp_path):
    rows=[row(),row(2),row(3,status="manual"),row(4,locked=True)]
    sec=setup(tmp_path,rows)
    wav(sec)
    before=(sec/"manifest.jsonl").read_bytes()
    out=inventory_section(sec,rows)
    assert out["counts"]==dict(existing_candidate=1,missing_render_candidate=1,
                               missing_manual=1,locked_blocked=1)
    assert (sec/"manifest.jsonl").read_bytes()==before
    assert len(list((sec/"chunks").iterdir()))==1


def test_no_overwrite_of_untrusted_or_corrupt_existing_audio(tmp_path):
    rows=[row(),row(2,status="pending"),row(3,seed_provenance="unknown")]
    sec=setup(tmp_path,rows)
    (sec/"chunks"/"0001.wav").write_bytes(b"bad")
    wav(sec,2)
    wav(sec,3)
    assert inventory_section(sec,rows)["counts"]=={"existing_needs_review":3}


def test_locked_hash_is_verified(tmp_path):
    rows=[row(locked=True,approved_wav_sha256="b"*64),row(2,locked=True)]
    sec=setup(tmp_path,rows)
    p=wav(sec)
    wav(sec,2)
    assert inventory_section(sec,rows)["counts"]=={"locked_blocked":1,"locked_unpinned":1}
    rows[0]["approved_wav_sha256"]=sha256_file(p)
    (sec/"manifest.jsonl").write_text("".join(json.dumps(r)+"\n" for r in rows))
    assert inventory_section(sec,rows)["counts"]=={"locked_verified_bytes":1,"locked_unpinned":1}


def test_stale_and_duplicate_manifest_fail_closed(tmp_path):
    sec=setup(tmp_path,[row()])
    assert inventory_section(sec,[row(hash="b"*40)])["state"]=="STALE_MANIFEST"
    (sec/"manifest.jsonl").write_text(json.dumps(row())+"\n"+json.dumps(row())+"\n")
    assert inventory_section(sec,[row()])["state"]=="INVALID_MANIFEST"


def test_orphan_and_unchunked(tmp_path):
    sec=tmp_path/"section"
    assert inventory_section(sec,[row()])["state"]=="UNCHUNKED"
    sec.mkdir()
    (sec/"old.wav").write_bytes(b"old")
    assert inventory_section(sec,[row()])["state"]=="ORPHAN_ARTIFACTS"


def test_wave_validation_rejects_wrong_rate_and_nonfinite(tmp_path):
    sec=setup(tmp_path,[row()])
    assert not wav_valid(wav(sec,rate=16000),100)
    p=sec/"chunks"/"0001.wav"
    sf.write(str(p),np.full(2400,np.nan,dtype="float32"),24000,subtype="FLOAT")
    assert not wav_valid(p,100)


def test_all_zero_audio_not_reusable(tmp_path):
    sec=setup(tmp_path,[row()])
    p=sec/"chunks"/"0001.wav"
    sf.write(str(p),np.zeros(2400,dtype="float32"),24000,subtype="FLOAT")
    assert not wav_valid(p,100)
    assert inventory_section(sec,[row()])["counts"]=={"existing_needs_review":1}
