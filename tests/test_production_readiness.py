import hashlib
import json
from pathlib import Path
import pytest
from audiobook.production_readiness import source_audit, chapter_review
from audiobook.chapter_quality import build, DIMENSIONS

def section(root, *, norm="Мама.", acc="М+ама.", raw="Мама.", blocks=None, name="01_test"):
    (root/"blocks").mkdir(exist_ok=True)
    (root/(name+".txt")).write_text(raw,encoding="utf-8")
    (root/(name+".norm.txt")).write_text(norm,encoding="utf-8")
    (root/(name+".acc.txt")).write_text(acc,encoding="utf-8")
    (root/"blocks"/(name+".blocks.json")).write_text(json.dumps({"nn":name[:2],"slug":name[3:],"blocks":blocks if blocks is not None else [{"type":"paragraph"}]}),encoding="utf-8")

def test_source_excluded_explicit(tmp_path):
    section(tmp_path)
    r=source_audit(tmp_path)
    assert r["sections"]==1 and r["issue_counts"]=={"short_section_policy_review":1}
    assert r["release_authorized"] is False

def test_missing_layer(tmp_path):
    section(tmp_path)
    (tmp_path/"01_test.acc.txt").unlink()
    assert source_audit(tmp_path)["issue_counts"]=={"missing_layer":1}

def test_block_and_accent_counts(tmp_path):
    line="Мама читает длинное предложение очень внимательно."
    section(tmp_path,norm=line,raw=line,acc=line+"\nМама.",blocks=[])
    r=source_audit(tmp_path)
    assert r["issue_counts"]=={"block_line_mismatch":1,"accent_line_mismatch":1}

def test_accent_alignment_error(tmp_path):
    line="Мама читает длинное предложение очень внимательно."
    section(tmp_path,norm=line,raw=line,acc="Папа читает длинное предложение очень внимательно.")
    assert source_audit(tmp_path)["issue_counts"]=={"accent_alignment_error":1}

def test_duplicate_section_index(tmp_path):
    section(tmp_path)
    section(tmp_path,name="01_other")
    with pytest.raises(ValueError,match="DUPLICATE_SECTION_INDEX"):source_audit(tmp_path)

def data():
    manifest=json.dumps({"id":"0001","hash":"a"*40,"text":"Мама.","status":"done"}).encode()
    wav={"0001":"b"*64}
    return manifest,wav

def test_machine_pass_not_owner_review():
    manifest,wav=data()
    summary,report=build(manifest,wav)
    r=chapter_review(manifest,report,summary,wav)
    assert r["counts"]=={"unverified":1} and r["release_authorized"] is False

def test_exact_review_still_no_release():
    manifest,wav=data()
    human={"manifest_sha256":hashlib.sha256(manifest).hexdigest(),"rows":[{"id":"0001","dimension":d,"hash":"a"*40,"wav_sha256":"b"*64,"rating":"ok","independently_reviewed":True} for d in DIMENSIONS]}
    summary,report=build(manifest,wav,human=human,waveforms={"0001":{"status":"measured","signals":[]}})
    r=chapter_review(manifest,report,summary,wav,assembled="c"*64)
    assert r["owner_review_candidate"] is True and r["release_authorized"] is False
    assert r["assembly_provenance"]=="unverified"
    with pytest.raises(ValueError,match="CURRENT_AUDIO_OR_MANIFEST_CHANGED"):chapter_review(manifest,report,summary,{"0001":"d"*64})

def test_human_error_overrides_machine():
    manifest,wav=data()
    human={"manifest_sha256":hashlib.sha256(manifest).hexdigest(),"rows":[{"id":"0001","dimension":"stress","hash":"a"*40,"wav_sha256":"b"*64,"rating":"bad","independently_reviewed":True}]}
    summary,report=build(manifest,wav,human=human)
    assert chapter_review(manifest,report,summary,wav)["counts"]=={"confirmed_defect":1}

def test_wrong_summary_rejected():
    manifest,wav=data()
    summary,report=build(manifest,wav)
    summary["manifest_sha256"]="f"*64
    with pytest.raises(ValueError,match="QUALITY_IDENTITY_MISMATCH"):chapter_review(manifest,report,summary,wav)
