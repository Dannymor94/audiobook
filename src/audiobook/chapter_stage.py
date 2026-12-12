"""Isolated chapter assembly from independently reviewed exact WAV bytes.

No synthesis, no live publication, no automatic quality approval.
Caller of the core API must hold the local heavy lock and stop other writers.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil

from audiobook import assemble, master, chunker, paths, voice_plan, pronounce
from audiobook import render_transaction as rt
from audiobook.production_inventory import sha256_file, wav_valid
from audiobook.durability import sync_directory

POLICY="chapter-assembly-v1"
INPUT_POLICY="chapter-approved-input-v1"
SECTION=re.compile(r"[0-9]{2}_[A-Za-z0-9_-]+")
TAG=re.compile(r"[A-Za-z0-9_-]{1,64}")
MAX_MANIFEST=64*1024**2
MAX_INPUT=16*1024**2


def checked(p,limit=None):
    if (p.is_symlink() or not p.is_file() or p.stat().st_size<=0
            or (limit is not None and p.stat().st_size>limit)):
        raise ValueError("CHAPTER_FILE_INVALID")
    return p


def read_pin(path,pin,limit):
    if not isinstance(pin,str) or not rt.SHA.fullmatch(pin):
        raise ValueError("CHAPTER_PIN_INVALID")
    raw=checked(path,limit).read_bytes()
    if len(raw)>limit or hashlib.sha256(raw).hexdigest()!=pin:
        raise ValueError("CHAPTER_PIN_MISMATCH")
    return raw


def read_input(path,pin):
    data=json.loads(read_pin(path,pin,MAX_INPUT),object_pairs_hook=voice_plan._unique_object)
    if (data.get("policy")!=INPUT_POLICY or not SECTION.fullmatch(data["section"])
            or not rt.SHA.fullmatch(data["manifest_sha256"])
            or not rt.SHA.fullmatch(data["settings_sha256"])):
        raise ValueError("CHAPTER_INPUT_INVALID")
    items=data["chunks"]
    if (not isinstance(items,list) or not items or
            any(not isinstance(i,dict) or set(i)!={"id","wav_sha256"}
                or not rt.CID.fullmatch(i["id"]) or not rt.SHA.fullmatch(i["wav_sha256"])
                for i in items) or len({i["id"] for i in items})!=len(items)):
        raise ValueError("CHAPTER_INPUT_CHUNKS_INVALID")
    return data


def settings(config,tags,cover):
    """Fingerprint exact settings, tags and cover bytes; not an approval."""
    if config.get("credits",{}).get("music"):
        # Chapter stage has no music mixer; avoid confusing a no-effects review.
        raise ValueError("CHAPTER_MUSIC_CONFIG_REVIEW")
    if cover is not None:
        checked(cover)
    return rt.digest(dict(config=config,tags=tags,cover_sha256=sha256_file(cover) if cover else None))


def source_inventory(sec,data,*,decode=True):
    """Only legacy sections; transaction promotion remains a separate protocol."""
    if sec.is_symlink() or not sec.is_dir():
        raise ValueError("CHAPTER_SOURCE_INVALID")
    raw=read_pin(sec/"manifest.jsonl",data["manifest_sha256"],MAX_MANIFEST)
    rows=[json.loads(line,object_pairs_hook=voice_plan._unique_object)
          for line in raw.splitlines() if line.strip()]
    ids=[row["id"] for row in rows]
    if ids!=[item["id"] for item in data["chunks"]] or len(set(ids))!=len(ids):
        raise ValueError("CHAPTER_INPUT_ORDER_MISMATCH")
    chunks=sec/"chunks"
    rt.require_legacy_section(chunks,rows)
    if not chunks.is_dir():
        raise ValueError("CHAPTER_CHUNKS_MISSING")
    for row,item in zip(rows,data["chunks"],strict=True):
        if (row.get("status")!="done" or not rt.HASH.fullmatch(row["hash"])
                or type(row.get("pause_after_ms")) is not int or not 0<=row["pause_after_ms"]<=60000):
            raise ValueError("CHAPTER_ROW_NOT_READY")
        wav=checked(chunks/(row["id"]+".wav"),rt.MAX_BYTES)
        if sha256_file(wav)!=item["wav_sha256"]:
            raise ValueError("CHAPTER_WAV_PIN_MISMATCH")
        if row.get("locked") and row.get("approved_wav_sha256")!=item["wav_sha256"]:
            raise ValueError("CHAPTER_LOCK_PIN_MISMATCH")
        if row.get("seed_provenance")=="unknown" and not row.get("locked"):
            raise ValueError("CHAPTER_UNKNOWN_SEED_HOLD")
        if decode and not wav_valid(wav,row.get("duration_ms")):
            raise ValueError("CHAPTER_WAV_INVALID")
    return rows


def sync_file(p):
    fd=os.open(checked(p),os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def build(sec,dest,data,input_pin,config,tags,cover,verify,*,master_fn=master.master_wav):
    """Produce a new isolated chapter, never overwrite an old candidate."""
    import numpy as np
    import soundfile as sf
    from audiobook import delivery_audit as da
    from audiobook import export
    if settings(config,tags,cover)!=data["settings_sha256"]:
        raise ValueError("CHAPTER_SETTINGS_CHANGED")
    rows=source_inventory(sec,data)
    verify()
    if dest.parent.is_symlink() or not dest.parent.is_dir():
        raise ValueError("CHAPTER_DESTINATION_INVALID")
    if sec.resolve()==dest.resolve() or sec.resolve() in dest.resolve().parents:
        raise ValueError("CHAPTER_DESTINATION_IN_SOURCE")
    # Conservative reserve for untrimmed WAV, pauses and MP3 output.
    ms=sum(r["duration_ms"]+r["pause_after_ms"] for r in rows)
    need=2*1024**3+int(ms*200)
    if shutil.disk_usage(dest.parent).free<need:
        raise ValueError("CHAPTER_DISK_HOLD")
    dest.mkdir(mode=0o700)
    sync_directory(dest.parent)
    rt.write_new(dest/"STARTED.json",rt.canonical(dict(policy=POLICY,input_sha256=input_pin)))
    wave,stats=assemble.join_chunks(rows,sec/"chunks",config)
    if (wave.ndim!=1 or not len(wave) or not np.isfinite(wave).all()
            or not np.any(wave!=0) or [s["id"] for s in stats]!=[r["id"] for r in rows]):
        raise ValueError("CHAPTER_ASSEMBLY_INVALID")
    wav=dest/"section.wav"
    sf.write(str(wav),wave,24000,format="WAV",subtype="FLOAT")
    sync_file(wav)
    assemble.write_index(dest/"section.index.tsv",rows,stats)
    sync_file(dest/"section.index.tsv")
    duration=round(len(wave)/24)
    if not wav_valid(wav,duration):
        raise ValueError("CHAPTER_ASSEMBLY_WAV_INVALID")
    wav_pin=sha256_file(wav)
    verify()
    source_inventory(sec,data,decode=False)
    if settings(config,tags,cover)!=data["settings_sha256"]:
        raise ValueError("CHAPTER_SETTINGS_CHANGED")
    mp3=dest/"section.mp3"
    master_fn(wav,mp3,config,pad=True,tags=tags,cover=cover)
    sync_file(mp3)
    da.decode_check(mp3)
    mp3_ms=round(export.probe_duration(mp3)*1000)
    if mp3_ms<=0:
        raise ValueError("CHAPTER_MP3_DURATION_INVALID")
    verify()
    source_inventory(sec,data,decode=False)
    if sha256_file(wav)!=wav_pin or settings(config,tags,cover)!=data["settings_sha256"]:
        raise ValueError("CHAPTER_BUILD_CHANGED")
    receipt=dict(policy=POLICY,section=data["section"],input_sha256=input_pin,
                 manifest_sha256=data["manifest_sha256"],settings_sha256=data["settings_sha256"],
                 chunks=data["chunks"],wav_sha256=wav_pin,
                 index_sha256=sha256_file(dest/"section.index.tsv"),mp3_sha256=sha256_file(mp3),
                 wav_duration_ms=duration,mp3_duration_ms=mp3_ms,
                 quality_approved=False,production_authorized=False,release_authorized=False)
    sync_directory(dest)
    return receipt


def verify_bundle(dest,ready_pin,sec,data,input_pin,config,tags,cover):
    if dest.is_symlink() or not dest.is_dir():
        raise ValueError("CHAPTER_BUNDLE_INVALID")
    r=json.loads(read_pin(dest/"READY.json",ready_pin,MAX_INPUT))
    if (r.get("policy")!=POLICY or r.get("input_sha256")!=input_pin
            or r.get("section")!=data["section"] or r.get("chunks")!=data["chunks"]
            or r.get("manifest_sha256")!=data["manifest_sha256"]
            or r.get("settings_sha256")!=data["settings_sha256"]
            or settings(config,tags,cover)!=data["settings_sha256"]
            or any(r.get(k) is not False for k in (
                "quality_approved","production_authorized","release_authorized"))):
        raise ValueError("CHAPTER_RECEIPT_MISMATCH")
    source_inventory(sec,data,decode=False)
    for name,key in (("section.wav","wav_sha256"),("section.index.tsv","index_sha256"),
                     ("section.mp3","mp3_sha256")):
        if sha256_file(checked(dest/name))!=r[key]:
            raise ValueError("CHAPTER_OUTPUT_CHANGED")
    return r


def run(input_file,pin,tag,*,approved):
    from audiobook.gamebox import require_gamebox
    from audiobook import gamebox_diagnostic as gd, gamebox_return as gr
    from audiobook.recovery_audit import queue_audit
    from audiobook.pilot_recovery import audit as pilot_audit
    require_gamebox()
    if approved is not True or not TAG.fullmatch(tag):
        raise ValueError("CHAPTER_APPROVAL_REQUIRED")
    if os.environ.get("AUDIOBOOK_CONFIG") or os.environ.get("AUDIOBOOK_LOCK_HELD"):
        raise ValueError("CHAPTER_RUNTIME_OVERRIDE")
    data=read_input(input_file,pin)
    section=data["section"]
    service=gr.service_observation()
    if gr.service_state(service)["blockers"]:
        raise ValueError("CHAPTER_SERVICE_HOLD")
    with gd.diagnostic_lock(paths.OUT) as verify_lock:
        queue=queue_audit(paths.OUT/"queue")
        if any(queue.get(k,0) for k in gd.QUEUE_HOLDS) or pilot_audit(paths.OUT)["review_required"]:
            raise ValueError("CHAPTER_RECOVERY_HOLD")
        queue_pin=gd.queue_snapshot(paths.OUT/"queue")
        from audiobook.__main__ import load_config,config_path
        nn,slug=section.split("_",1)
        sec=paths.OUT/"sections"/section
        files=(config_path(),paths.TEXT/(section+".norm.txt"),
               paths.TEXT/"blocks"/(section+".blocks.json"))
        pins=[sha256_file(checked(p)) for p in files]
        config=chunker.section_config(load_config(),section)
        table=pronounce.load_table()
        rows=source_inventory(sec,data,decode=False)
        voice_plan.plan_section(chunker.load_units(nn,slug),rows,config,table)
        tags=master.book_tags(config,section)
        cover=master.cover_path(config)
        if config.get("book",{}).get("cover") and cover is None:
            raise ValueError("CHAPTER_COVER_MISSING")
        def verify():
            verify_lock()
            if (read_input(input_file,pin)!=data or
                    pins!=[sha256_file(checked(p)) for p in files] or pronounce.load_table()!=table
                    or master.book_tags(config,section)!=tags or master.cover_path(config)!=cover
                    or queue_audit(paths.OUT/"queue")!=queue or
                    gd.queue_snapshot(paths.OUT/"queue")!=queue_pin or
                    gr.service_observation()!=service):
                raise ValueError("CHAPTER_INPUT_CHANGED")
        parent=paths.OUT/"chapter_stage"
        if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
            raise ValueError("CHAPTER_STAGE_INVALID")
        parent.mkdir(mode=0o700,exist_ok=True)
        dest=parent/tag
        receipt=build(sec,dest,data,pin,config,tags,cover,verify)
        verify()
    raw=rt.canonical(receipt)
    rt.write_new(dest/"READY.json",raw)
    return dict(state="chapter_review_candidate",chunks=len(receipt["chunks"]),
                duration_ms=receipt["mp3_duration_ms"],
                ready_sha256=hashlib.sha256(raw).hexdigest(),
                quality_approved=False,release_authorized=False)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",required=True,type=Path)
    p.add_argument("--input-sha256",required=True)
    p.add_argument("--tag",required=True)
    p.add_argument("--owner-approved-chapter",action="store_true")
    a=p.parse_args()
    try:
        r=run(a.input,a.input_sha256,a.tag,approved=a.owner_approved_chapter)
    except (Exception,SystemExit):
        print(json.dumps(dict(state="hold",reason="CHAPTER_STAGE_HOLD",release_authorized=False)))
        return 2
    print(json.dumps(r,indent=2))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
