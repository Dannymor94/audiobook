import json
import numpy as np
import soundfile as sf
import pytest
from audiobook.chapter_quality import build, DIMENSIONS
from audiobook.verified_assembly import snapshot, verify_candidate, sha, canonical
from audiobook.production_inventory import sha256_file


def fixture(tmp_path, *, bad=False):
    live=tmp_path/"live";live.mkdir();chunks=live/"chunks";chunks.mkdir()
    x=np.sin(np.arange(24000)*2*np.pi*150/24000)*.1
    sf.write(chunks/"0001.wav",x,24000,subtype="PCM_16")
    manifest=canonical({"id":"0001","hash":"a"*40,"text":"Мама.","status":"done","duration_ms":1000,"pause_after_ms":0})
    m=live/"manifest.jsonl";m.write_bytes(manifest)
    audio={"0001":sha256_file(chunks/"0001.wav")}
    human={"manifest_sha256":sha(manifest),"rows":[dict(id="0001",dimension=d,hash="a"*40,
        wav_sha256=audio["0001"],rating="bad" if bad and d=="stress" else "ok",
        independently_reviewed=True) for d in DIMENSIONS]}
    summary,report=build(manifest,audio,human=human,waveforms={"0001":{"status":"measured","signals":[]}})
    s=live/"summary.json";s.write_bytes(canonical(summary))
    r=live/"report.json";r.write_bytes(canonical(report))
    return m,sha(manifest),chunks,s,sha256_file(s),r,sha256_file(r),{"pauses_ms":{"crossfade":0}},tmp_path/"out"


def fake_master(src,out,*args,**kwargs):
    # Test double only: not valid MP3, no production claim.
    out.write_bytes(b"synthetic master test bytes")


def test_exact_snapshot_and_tamper(tmp_path):
    a=fixture(tmp_path)
    receipt=snapshot(*a,tags={},master_fn=fake_master)
    out=a[-1]
    d=sha256_file(out/"receipt.json")
    assert receipt["release_authorized"] is False
    assert receipt["owner_review_candidate"] is True
    assert verify_candidate(out,d)["byte_integrity_verified"] is True
    (out/"candidate.mp3").write_bytes(b"changed")
    with pytest.raises(ValueError,match="OUTPUT_HASH_MISMATCH"):verify_candidate(out,d)


def test_known_defect_blocks_before_writes(tmp_path):
    a=fixture(tmp_path,bad=True)
    with pytest.raises(ValueError,match="KNOWN_DEFECT_OR_INCOMPLETE"):snapshot(*a,tags={},master_fn=fake_master)
    assert not a[-1].exists()


def test_stale_live_audio_blocks(tmp_path):
    a=fixture(tmp_path)
    p=a[2]/"0001.wav"
    sf.write(p,np.full(24000,.2),24000,subtype="PCM_16")
    with pytest.raises(ValueError,match="CURRENT_AUDIO_OR_MANIFEST_CHANGED"):snapshot(*a,tags={},master_fn=fake_master)
    assert not a[-1].exists()


def test_live_change_during_master_no_receipt(tmp_path):
    a=fixture(tmp_path)
    def mutate(src,out,*args,**kwargs):
        fake_master(src,out,*args,**kwargs)
        sf.write(a[2]/"0001.wav",np.full(24000,.2),24000,subtype="PCM_16")
    with pytest.raises(ValueError,match="LIVE_INPUT_CHANGED"):snapshot(*a,tags={},master_fn=mutate)
    assert not (a[-1]/"receipt.json").exists()


def test_snapshot_wav_changed(tmp_path):
    a=fixture(tmp_path)
    snapshot(*a,tags={},master_fn=fake_master)
    out=a[-1];d=sha256_file(out/"receipt.json")
    sf.write(out/"snapshot/chunks/0001.wav",np.full(24000,.2),24000,subtype="PCM_16")
    with pytest.raises(ValueError,match="CHUNK_RECEIPT_MISMATCH"):verify_candidate(out,d)


def test_existing_output_not_overwritten(tmp_path):
    a=fixture(tmp_path);a[-1].mkdir()
    with pytest.raises(ValueError,match="NEW_ISOLATED_OUTPUT_REQUIRED"):snapshot(*a,tags={},master_fn=fake_master)


def test_receipt_requires_exact_hash(tmp_path):
    a=fixture(tmp_path)
    snapshot(*a,tags={},master_fn=fake_master)
    with pytest.raises(ValueError,match="FROZEN_INPUT_CHANGED"):verify_candidate(a[-1],"0"*64)
