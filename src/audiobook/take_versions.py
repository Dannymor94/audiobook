"""Local version bundle for two receipted takes of the same chunk.

Research only: prepare isolated, independently copied versions, then verify
either version by a pinned READY receipt. Never replace live audio or approve.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import stat

from audiobook import render_transaction as rt
from audiobook.durability import sync_directory
from audiobook.production_inventory import sha256_file

POLICY="take-version-bundle-v1"
MAX_MANIFEST=64*1024**2


def checked_file(p,limit):
    if p.is_symlink() or not p.is_file() or p.stat().st_size>limit:
        raise ValueError("VERSION_FILE_INVALID")
    return p


def read_row(section,cid,manifest_pin):
    if section.is_symlink() or not section.is_dir() or not rt.CID.fullmatch(cid):
        raise ValueError("VERSION_SECTION_INVALID")
    if not isinstance(manifest_pin,str) or not rt.SHA.fullmatch(manifest_pin):
        raise ValueError("VERSION_MANIFEST_PIN_INVALID")
    p=checked_file(section/"manifest.jsonl",MAX_MANIFEST)
    raw=p.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=manifest_pin:
        raise ValueError("VERSION_MANIFEST_CHANGED")
    rows=[json.loads(line) for line in raw.splitlines() if line.strip()]
    matches=[r for r in rows if r.get("id")==cid]
    if len(matches)!=1:
        raise ValueError("VERSION_CHUNK_IDENTITY")
    return matches[0]


def validate_take(section,row,context):
    chunks=section/"chunks"
    if (not isinstance(row.get("hash"),str) or not rt.HASH.fullmatch(row["hash"])
            or row.get("status")!="done" or row.get("seed_provenance")=="unknown"
            or row.get("reused_from") or type(row.get("seed")) is not int):
        raise ValueError("VERSION_ROW_INVALID")
    if not rt.verify_completed(chunks,row,context):
        raise ValueError("VERSION_TRANSACTION_REQUIRED")
    wav=chunks/(row["id"]+".wav")
    if row.get("locked") and row.get("approved_wav_sha256")!=sha256_file(wav):
        raise ValueError("VERSION_LOCK_DIGEST_MISMATCH")
    return row["transaction_wav_sha256"]


def copy_pinned(src,dst,pin,limit):
    checked_file(src,limit)
    with src.open("rb") as f,dst.open("xb") as out:
        shutil.copyfileobj(f,out)
        out.flush()
        os.fsync(out.fileno())
    if sha256_file(dst)!=pin or sha256_file(src)!=pin:
        raise ValueError("VERSION_COPY_CHANGED")
    sync_directory(dst.parent)


def write_json(path,value):
    raw=rt.canonical(value)
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"wb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    sync_directory(path.parent)
    return hashlib.sha256(raw).hexdigest()


def copy_take(source,dest,row,context):
    cid=row["id"]
    source_chunks=source/"chunks"
    source_tx=rt.directory(source_chunks)/cid
    dest.mkdir(mode=0o700)
    chunks=dest/"chunks"
    chunks.mkdir(mode=0o700)
    tx=chunks/".render-transactions-v1"/cid
    tx.mkdir(mode=0o700,parents=True)
    copy_pinned(source_chunks/(cid+".wav"),chunks/(cid+".wav"),
                row["transaction_wav_sha256"],rt.MAX_BYTES)
    copy_pinned(source_tx/"audio.wav",tx/"audio.wav",
                row["transaction_wav_sha256"],rt.MAX_BYTES)
    copy_pinned(source_tx/"receipt.json",tx/"receipt.json",
                row["transaction_receipt_sha256"],64*1024)
    pin=write_json(dest/"row.json",row)
    validate_take(dest,row,context)
    for folder in (tx.parent,chunks,dest):
        sync_directory(folder)
    return pin


def stage(original,candidate,bundle,*,cid,original_manifest_pin,
          candidate_manifest_pin,context):
    """Caller holds canonical heavy lock; both sources stopped and local.

    Only a same-input, same-context seed alternative. Changed dictionary or
    segmentation requires a different migration protocol. No approval implied.
    """
    if not isinstance(context,str) or not rt.SHA.fullmatch(context):
        raise ValueError("VERSION_CONTEXT_INVALID")
    if original.resolve()==candidate.resolve():
        raise ValueError("VERSION_SOURCES_NOT_DISTINCT")
    if bundle.exists() or bundle.is_symlink():
        raise ValueError("VERSION_BUNDLE_EXISTS")
    # Require caller-selected existing private parent outside both source trees.
    if bundle.parent.is_symlink() or not bundle.parent.is_dir():
        raise ValueError("VERSION_PARENT_INVALID")
    target=bundle.resolve()
    if any(target==p.resolve() or p.resolve() in target.parents for p in (original,candidate)):
        raise ValueError("VERSION_DESTINATION_IN_SOURCE")
    old=read_row(original,cid,original_manifest_pin)
    new=read_row(candidate,cid,candidate_manifest_pin)
    old_sha=validate_take(original,old,context)
    new_sha=validate_take(candidate,new,context)
    if old.get("locked") or new.get("locked"):
        raise ValueError("VERSION_LOCKED_TAKE_HOLD")
    identity=("id","hash","text","n","leadin","open_end","cont","pause_after_ms")
    if any(k not in old or k not in new or old[k]!=new[k] for k in identity):
        raise ValueError("VERSION_INPUT_MISMATCH")
    if old_sha==new_sha or old["seed"]==new["seed"]:
        raise ValueError("VERSION_NOT_DISTINCT")
    needed=2*sum((p/"chunks"/(cid+".wav")).stat().st_size for p in (original,candidate))
    if shutil.disk_usage(bundle.parent).free<rt.DISK_FLOOR_BYTES+needed:
        raise ValueError("VERSION_DISK_HEADROOM_HOLD")
    bundle.mkdir(mode=0o700)
    sync_directory(bundle.parent)
    versions={}
    for role,source,row,manifest_pin in (("original",original,old,original_manifest_pin),
                                         ("candidate",candidate,new,candidate_manifest_pin)):
        pin=copy_take(source,bundle/role,row,context)
        versions[role]=dict(row_sha256=pin,source_manifest_sha256=manifest_pin,
                            wav_sha256=row["transaction_wav_sha256"])
    if (read_row(original,cid,original_manifest_pin)!=old
            or read_row(candidate,cid,candidate_manifest_pin)!=new
            or validate_take(original,old,context)!=old_sha
            or validate_take(candidate,new,context)!=new_sha):
        raise ValueError("VERSION_SOURCE_CHANGED")
    ready=dict(policy=POLICY,id=cid,chunk_hash=old["hash"],context_sha256=context,
               versions=versions,application_authorized=False,quality_approved=False)
    return write_json(bundle/"READY.json",ready)


def verify(bundle,ready_pin,role):
    """Select a checked version for local listening, not live rollback."""
    if role not in ("original","candidate") or not isinstance(ready_pin,str) or not rt.SHA.fullmatch(ready_pin):
        raise ValueError("VERSION_SELECTION_INVALID")
    if bundle.is_symlink() or not bundle.is_dir():
        raise ValueError("VERSION_BUNDLE_INVALID")
    raw=checked_file(bundle/"READY.json",64*1024).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=ready_pin:
        raise ValueError("VERSION_READY_PIN_MISMATCH")
    ready=json.loads(raw)
    if (ready.get("policy")!=POLICY or ready.get("application_authorized") is not False
            or ready.get("quality_approved") is not False
            or set(ready["versions"])!={"original","candidate"}):
        raise ValueError("VERSION_READY_INVALID")
    source=bundle/role
    if source.is_symlink() or not source.is_dir():
        raise ValueError("VERSION_PATH_INVALID")
    row_raw=checked_file(source/"row.json",64*1024).read_bytes()
    entry=ready["versions"][role]
    if hashlib.sha256(row_raw).hexdigest()!=entry["row_sha256"]:
        raise ValueError("VERSION_ROW_PIN_MISMATCH")
    row=json.loads(row_raw)
    if (row["id"]!=ready["id"] or row["hash"]!=ready["chunk_hash"]
            or not rt.CID.fullmatch(row["id"])
            or validate_take(source,row,ready["context_sha256"])!=entry["wav_sha256"]):
        raise ValueError("VERSION_EVIDENCE_MISMATCH")
    return dict(role=role,wav_sha256=entry["wav_sha256"],seed=row["seed"],
                duration_ms=row["duration_ms"],application_authorized=False,
                quality_approved=False)
