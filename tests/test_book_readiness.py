from collections import Counter
from audiobook.book_readiness import summarize, format_report, read_expected_sections
import hashlib
import json
import pytest


def source(*rows):
    return dict(rows=list(rows),layers={"norm":len(rows)},issue_counts=dict(Counter(x for row in rows for x in row['issues'])))


def row(i,issues=(),**kwargs):
    return dict(index=i,issues=list(issues),**kwargs)


def inv(counts,state="INVENTORIED",total=None):
    return dict(state=state,counts=counts,total=sum(counts.values()) if total is None else total)


def rec(n,**counts):
    return dict(state="inventoried",total=n,counts=counts)


def test_partial_inventory_not_complete_denominator():
    names=["01_a","02_b","03_c"]
    s=source(row("01"),row("02"),row("03",current_render_excluded=True))
    r=summarize(s,names,{"01_a":inv({"existing_candidate":2,"missing_render_candidate":1})},
                {"01_a":rec(3)}, {},set())
    assert [x["state"] for x in r["rows"]]==["render_candidate","manifest_unverified","excluded_review"]
    assert r["known_chunks"]==3 and not r["chunk_denominator_complete"]
    assert not r["release_authorized"] and not r["resume_authorized"]


def test_source_and_recovery_take_precedence():
    names=["01_a","02_b"]
    s=source(row("01",["block_line_mismatch"]),row("02"))
    v=inv({"existing_candidate":2})
    r=summarize(s,names,dict.fromkeys(names,v),
        {"01_a":rec(2),"02_b":rec(2,partial_wav_files=1)}, {},set())
    assert [x["state"] for x in r["rows"]]==["source_hold","recovery_hold"]


def test_technical_complete_never_quality_accepted():
    r=summarize(source(row("01")),["01_a"],
                {"01_a":inv({"locked_verified_bytes":1,"existing_candidate":2})},
                {"01_a":rec(3)},{"invalid_job":1},set())
    assert r["rows"][0]["state"]=="technical_audio_complete"
    assert r["queue_hold"] and r["observed_chunk_denominator_complete"]
    assert not r["chunk_denominator_complete"]
    assert not r["quality_evaluated"] and not r["release_authorized"]
    assert "01_a" not in format_report(r)


def test_stale_manifest_and_missing_latents_distinct():
    r=summarize(source(row("01"),row("02")),["01_a","02_b"],
                {"01_a":inv({},state="STALE_MANIFEST",total=2),
                 "02_b":inv({},state="LATENTS_MISSING")},{},{},set())
    assert [x["state"] for x in r["rows"]]==["manifest_hold","manifest_unverified"]


def test_unknown_skip_and_orphan_visible():
    r=summarize(source(row("01")),["01_a"],{},{},{},{"99_missing"},orphan_dirs=2)
    assert r["unknown_skip_entries"]==1 and r["orphan_output_directories"]==2


def test_mismatched_inventory_fails_closed():
    r=summarize(source(row("01")),["01_a"],{"01_a":inv({"existing_candidate":2})},
                {"01_a":rec(1)},{},set())
    assert r["rows"][0]["state"]=="inventory_mismatch"
    assert not r["chunk_denominator_complete"]


def test_reject_wrong_section_identity():
    with pytest.raises(ValueError,match="SOURCE_INVENTORY_MISMATCH"):
        summarize(source(row("02")),["01_a"],{},{},{},set())


def test_manual_and_duplicate_not_render_candidates():
    names=["01_a","02_b"]
    r=summarize(source(row("01"),row("02")),names,
                {"01_a":inv({"missing_manual":1}),"02_b":inv({"duplicate_pending":1})},
                {n:rec(1) for n in names},{},set())
    assert [x["state"] for x in r["rows"]]==["audio_review_required","duplicate_review"]


def test_expected_inventory_detects_entirely_missing_section():
    args=(source(row("01")),["01_a"],{"01_a":inv({"existing_candidate":2})},
          {"01_a":rec(2)},{},set())
    missing=summarize(*args,expected_sections=["01_a","02_b"])
    assert missing["observed_chunk_denominator_complete"]
    assert not missing["chunk_denominator_complete"]
    assert missing["expected_section_inventory_state"]=="mismatch"
    assert missing["expected_missing_sections"]==1
    assert missing["unexpected_sections"]==0
    exact=summarize(*args,expected_sections=["01_a"])
    assert exact["chunk_denominator_complete"]
    assert not exact["resume_authorized"]


def test_recovery_hold_does_not_hide_inventory_mismatch():
    r=summarize(source(row("01")),["01_a"],
                {"01_a":inv({"existing_candidate":2})},
                {"01_a":rec(1,partial_wav_files=1)},{},set(),
                expected_sections=["01_a"])
    assert r["rows"][0]["state"]=="inventory_mismatch"
    assert not r["chunk_denominator_complete"]


def test_missing_recovery_cannot_prove_denominator():
    r=summarize(source(row("01")),["01_a"],
                {"01_a":inv({"existing_candidate":2})},{},{},set(),
                expected_sections=["01_a"])
    assert r["rows"][0]["state"]=="recovery_hold"
    assert not r["chunk_denominator_complete"]


def test_expected_inventory_pin_exact_bytes(tmp_path):
    p=tmp_path/"expected.json"
    p.write_text(json.dumps(["01_a","02_b"]),encoding="utf-8")
    sha=hashlib.sha256(p.read_bytes()).hexdigest()
    assert read_expected_sections(p,sha)==["01_a","02_b"]
    p.write_bytes(p.read_bytes()+b"\n")
    with pytest.raises(ValueError,match="EXPECTED_SECTIONS_PIN_MISMATCH"):
        read_expected_sections(p,sha)


@pytest.mark.parametrize("names",[[],["01_a","01_b"],["01_a","01_a"],["../01_a"],[1],{}])
def test_bad_expected_inventory_rejected(tmp_path,names):
    p=tmp_path/"expected.json"
    p.write_text(json.dumps(names),encoding="utf-8")
    with pytest.raises(ValueError,match="INVALID_EXPECTED_SECTIONS"):
        read_expected_sections(p,hashlib.sha256(p.read_bytes()).hexdigest())
