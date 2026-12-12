"""Isolated candidate assembly with byte-level provenance; never authorizes release.

No TTS, no production writes, no automatic approval. Run only on owner-local
machine with render workers stopped. Existing legacy assemble/master/export
commands remain unchanged.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil

from audiobook.production_inventory import sha256_file, wav_valid
from audiobook.production_readiness import chapter_review
from audiobook.chapter_quality import chapter_rows

POLICY = "verified-assembly-candidate-v1"
SHA = re.compile(r"[0-9a-f]{64}")
CID = re.compile(r"[0-9]{4,}")
MAX_WAV = 128 * 1024**2


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_exact(path, expected, *, max_bytes=MAX_WAV):
    if (not isinstance(expected,str) or not SHA.fullmatch(expected)
            or path.is_symlink() or not path.is_file()
            or path.stat().st_size>max_bytes):
        raise ValueError("INVALID_FROZEN_INPUT")
    data=path.read_bytes()
    if len(data)>max_bytes or sha(data)!=expected:
        raise ValueError("FROZEN_INPUT_CHANGED")
    return data


def inventory(manifest, chunks):
    rows=chapter_rows(manifest)
    if any(not CID.fullmatch(cid) for cid in rows):
        raise ValueError("INVALID_CHUNK_ID")
    audio={}
    for cid,row in rows.items():
        p=chunks/f"{cid}.wav"
        if row.get("status")!="done" or not p.is_file() or p.is_symlink():
            raise ValueError("INCOMPLETE_CHAPTER")
        if p.stat().st_size>MAX_WAV or not wav_valid(p,row.get("duration_ms")):
            raise ValueError("INVALID_CHUNK_AUDIO")
        audio[cid]=sha256_file(p)
    return audio


def check_output(out, forbidden):
    out=out.resolve()
    if out.exists() or not out.parent.is_dir() or any(out.is_relative_to(p.resolve()) for p in forbidden):
        raise ValueError("NEW_ISOLATED_OUTPUT_REQUIRED")
    if any((p/".git").exists() for p in (out,*out.parents)):
        raise ValueError("OUTPUT_OUTSIDE_GIT_REQUIRED")
    return out


def snapshot(manifest_path, manifest_sha, chunks, summary_path, summary_sha,
             report_path, report_sha, config, out, *, tags, cover=None,
             assemble_fn=None, master_fn=None):
    """Technical candidate only. Input quality evidence must be explicitly pinned.

    Known defects block construction; unverified chunks may enter a technical
    candidate, but cannot become an owner-review candidate or a release.
    Snapshot bytes, not the live paths, are consumed by the existing stages.
    """
    from audiobook import paths
    from audiobook.assemble import assemble_section
    from audiobook.master import master_wav
    assemble_fn=assemble_fn or assemble_section
    master_fn=master_fn or master_wav
    out=check_output(out,[paths.ROOT,paths.OUT,chunks,manifest_path.parent])
    manifest=read_exact(manifest_path,manifest_sha)
    summary_raw=read_exact(summary_path,summary_sha)
    report_raw=read_exact(report_path,report_sha)
    audio=inventory(manifest,chunks)
    review=chapter_review(manifest,json.loads(report_raw),json.loads(summary_raw),audio)
    if any(review["counts"].get(k,0) for k in ("incomplete","confirmed_defect")):
        raise ValueError("KNOWN_DEFECT_OR_INCOMPLETE")
    config_raw=canonical(config)
    tags_raw=canonical(tags)
    # Detach from caller-owned dicts; freeze all effective settings.
    config=json.loads(config_raw)
    tags=json.loads(tags_raw)
    cover_sha=None
    cover_data=None
    if cover is not None:
        cover_sha=sha256_file(cover)
        cover_data=read_exact(cover,cover_sha,max_bytes=16*1024**2)
    out.mkdir(mode=0o700,exist_ok=False)
    snap=out/"snapshot";snap.mkdir(mode=0o700)
    snap_chunks=snap/"chunks";snap_chunks.mkdir(mode=0o700)
    (snap/"manifest.jsonl").write_bytes(manifest)
    (snap/"config.json").write_bytes(config_raw)
    (snap/"tags.json").write_bytes(tags_raw)
    (snap/"quality-summary.json").write_bytes(summary_raw)
    (snap/"quality-report.json").write_bytes(report_raw)
    local_cover=None
    if cover_data is not None:
        local_cover=snap/("cover"+cover.suffix)
        local_cover.write_bytes(cover_data)
    for cid,d in audio.items():
        (snap_chunks/f"{cid}.wav").write_bytes(read_exact(chunks/f"{cid}.wav",d))
    # No reads from the live chunk folder by either stage.
    wav,_=assemble_fn(snap,config)
    if wav!=snap/"section.wav" or not wav.is_file() or wav.is_symlink():
        raise ValueError("ASSEMBLY_OUTPUT_IDENTITY")
    wav_sha=sha256_file(wav)
    mp3=out/"candidate.mp3"
    master_fn(wav,mp3,config,pad=True,tags=tags,cover=local_cover)
    if not mp3.is_file() or mp3.is_symlink() or mp3.stat().st_size<=0:
        raise ValueError("MASTER_OUTPUT_MISSING")
    if sha256_file(wav)!=wav_sha or inventory(manifest,snap_chunks)!=audio:
        raise ValueError("SNAPSHOT_CHANGED")
    for p,d in ((manifest_path,manifest_sha),(summary_path,summary_sha),(report_path,report_sha)):
        read_exact(p,d)
    if inventory(manifest,chunks)!=audio or (cover is not None and sha256_file(cover)!=cover_sha):
        raise ValueError("LIVE_INPUT_CHANGED")
    for name,data in (("manifest.jsonl",manifest),("config.json",config_raw),("tags.json",tags_raw),
                      ("quality-summary.json",summary_raw),("quality-report.json",report_raw)):
        read_exact(snap/name,sha(data))
    if local_cover is not None:
        read_exact(local_cover,cover_sha,max_bytes=16*1024**2)
    receipt=dict(policy=POLICY,manifest_sha256=manifest_sha,
                 quality_summary_sha256=summary_sha,quality_report_sha256=report_sha,
                 ordered_chunks=[dict(id=cid,wav_sha256=d) for cid,d in audio.items()],
                 config_sha256=sha(config_raw),tags_sha256=sha(tags_raw),cover_sha256=cover_sha,
                 cover_file=local_cover.name if local_cover is not None else None,
                 section_wav_sha256=wav_sha,candidate_mp3_sha256=sha256_file(mp3),
                 quality_counts=review["counts"],owner_review_candidate=review["owner_review_candidate"],
                 release_authorized=False)
    # Only a successfully completed, checked build emits a receipt.
    receipt_path=out/"receipt.json"
    receipt_path.write_bytes(canonical(receipt))
    return receipt


def verify_candidate(out, receipt_sha):
    """Verify exact snapshot and result bytes, NOT authenticity or audible quality."""
    receipt=json.loads(read_exact(out/"receipt.json",receipt_sha))
    if receipt.get("policy")!=POLICY or receipt.get("release_authorized") is not False:
        raise ValueError("INVALID_RECEIPT")
    snap=out/"snapshot"
    if snap.is_symlink() or (snap/"chunks").is_symlink():
        raise ValueError("INVALID_SNAPSHOT_PATH")
    manifest=read_exact(snap/"manifest.jsonl",receipt["manifest_sha256"])
    summary=json.loads(read_exact(snap/"quality-summary.json",receipt["quality_summary_sha256"]))
    report=json.loads(read_exact(snap/"quality-report.json",receipt["quality_report_sha256"]))
    for name,key in (("config.json","config_sha256"),("tags.json","tags_sha256")):
        read_exact(snap/name,receipt[key])
    audio=inventory(manifest,snap/"chunks")
    if receipt["ordered_chunks"]!=[dict(id=cid,wav_sha256=d) for cid,d in audio.items()]:
        raise ValueError("CHUNK_RECEIPT_MISMATCH")
    review=chapter_review(manifest,report,summary,audio)
    if (review["counts"]!=receipt["quality_counts"]
            or review["owner_review_candidate"]!=receipt["owner_review_candidate"]
            or any(review["counts"].get(k,0) for k in ("incomplete","confirmed_defect"))):
        raise ValueError("QUALITY_RECEIPT_MISMATCH")
    name=receipt["cover_file"]
    if name is not None:
        if not re.fullmatch(r"cover\.[A-Za-z0-9]+",name):
            raise ValueError("INVALID_COVER_PATH")
        read_exact(snap/name,receipt["cover_sha256"],max_bytes=16*1024**2)
    elif receipt["cover_sha256"] is not None:
        raise ValueError("COVER_RECEIPT_MISMATCH")
    for p,key in ((snap/"section.wav","section_wav_sha256"),(out/"candidate.mp3","candidate_mp3_sha256")):
        if p.is_symlink() or not p.is_file() or sha256_file(p)!=receipt[key]:
            raise ValueError("OUTPUT_HASH_MISMATCH")
    return dict(policy=POLICY,byte_integrity_verified=True,
                owner_review_candidate=review["owner_review_candidate"],release_authorized=False)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--verify-receipt-sha256")
    for name in ("manifest","chunks","summary","report","config","tags"):
        p.add_argument("--"+name,type=Path)
    for name in ("manifest","summary","report","config","tags"):
        p.add_argument("--"+name+"-sha256")
    p.add_argument("--cover",type=Path)
    a=p.parse_args()
    if a.verify_receipt_sha256:
        print(json.dumps(verify_candidate(a.out,a.verify_receipt_sha256)))
        return 0
    if os.environ.get("GITHUB_ACTIONS"):
        raise ValueError("LOCAL_ONLY")
    if any(getattr(a,k) is None for k in ("manifest","chunks","summary","report","config","tags",
                    "manifest_sha256","summary_sha256","report_sha256","config_sha256","tags_sha256")):
        p.error("all frozen input paths and hashes required")
    os.umask(0o077)
    config=json.loads(read_exact(a.config,a.config_sha256))
    tags=json.loads(read_exact(a.tags,a.tags_sha256))
    snapshot(a.manifest,a.manifest_sha256,a.chunks,a.summary,a.summary_sha256,
             a.report,a.report_sha256,config,a.out,tags=tags,cover=a.cover)
    print(json.dumps({"candidate_created":True,"receipt_sha256":sha256_file(a.out/"receipt.json"),
                      "release_authorized":False}))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
