import json
import numpy as np
import soundfile as sf
from audiobook.recovery_audit import queue_audit, section_audit, audit
from audiobook.production_inventory import sha256_file

def job(root,folder,name,status,**extra):
    d=root/folder;d.mkdir(exist_ok=True,parents=True)
    (d/(name+".json")).write_text(json.dumps(dict(id=name,args=["synth","--section","01_test"],status=status,**extra)))

def test_queue_corrupt_and_pid(tmp_path):
    job(tmp_path,"pending","a","running",pid=123)
    job(tmp_path,"pending","b","running",pid=456)
    job(tmp_path,"pending","c","pending")
    (tmp_path/"pending/d.json").write_text("{")
    r=queue_audit(tmp_path,alive=lambda pid:pid==123)
    assert r["running_pid_live_or_reused"]==1 and r["interrupted"]==1
    assert r["pending"]==1 and r["invalid_job"]==1
    assert (tmp_path/"pending/d.json").read_text()=="{"

def test_conflicting_done_record(tmp_path):
    job(tmp_path,"pending","a","pending",config="one")
    job(tmp_path,"done","a","done",config="two")
    assert queue_audit(tmp_path)["conflicting_duplicate"]==1
    assert (tmp_path/"pending/a.json").exists()

def fixture(tmp_path,status="done",**kw):
    d=tmp_path/"chunks";d.mkdir()
    row=dict(id="0001",hash="a"*40,status=status,duration_ms=1000,**kw)
    (tmp_path/"manifest.jsonl").write_text(json.dumps(row))
    return d/"0001.wav"

def good(p):
    sf.write(p,np.sin(np.arange(24000)*2*np.pi*150/24000)*.1,24000)

def test_existing_corrupt_done_not_reusable(tmp_path):
    p=fixture(tmp_path);p.write_bytes(b"bad")
    before=p.read_bytes()
    assert section_audit(tmp_path)["counts"]["done_invalid_wav"]==1
    assert p.read_bytes()==before

def test_post_rename_pre_manifest_crash(tmp_path):
    p=fixture(tmp_path,status="pending");good(p)
    before=sha256_file(p)
    r=section_audit(tmp_path)
    assert r["counts"]["existing_uncommitted_or_review"]==1
    assert sha256_file(p)==before

def test_valid_done_candidate_not_approval(tmp_path):
    p=fixture(tmp_path);good(p)
    assert section_audit(tmp_path)["counts"]["done_technical_candidate"]==1

def test_locked_hash_mismatch(tmp_path):
    p=fixture(tmp_path,locked=True,approved_wav_sha256="b"*64);good(p)
    assert section_audit(tmp_path)["counts"]["locked_digest_mismatch"]==1

def test_part_orphan_preserved(tmp_path):
    p=fixture(tmp_path)
    (p.parent/"0001.wav.part").write_bytes(b"partial")
    good(p.parent/"0002.wav")
    r=section_audit(tmp_path)["counts"]
    assert r["partial_wav_files"]==1 and r["orphan_wav_files"]==1
    assert r["missing_render_candidate"]==1
    assert (p.parent/"0001.wav.part").exists()

def test_no_automatic_resume(tmp_path):
    target=tmp_path/"absent_out"
    r=audit(target)
    assert r["resume_authorized"] is False and r["release_authorized"] is False
    assert not target.exists()
