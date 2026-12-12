"""Immutable-by-convention local book versions, no external publication.

An independently approved inventory and pinned chapter READY receipts are
required. Selection is a separate explicit operation, not a quality verdict.
Caller of core functions holds the canonical local lock and stops writers.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import tempfile

from audiobook import chapter_stage as cs, delivery_audit as da, export, master, paths
from audiobook import render_transaction as rt
from audiobook.durability import sync_directory
from audiobook.production_inventory import sha256_file

POLICY="book-version-v1"
SOURCE_POLICY="book-version-sources-v1"
POINTER_POLICY="book-version-selection-v1"
LIMIT=16*1024**2


def directory(p):
    if p.is_symlink() or not p.is_dir():
        raise ValueError("VERSION_DIRECTORY_INVALID")
    return p


def tag_ok(tag):
    if not isinstance(tag,str) or not cs.TAG.fullmatch(tag) or tag=="current":
        raise ValueError("VERSION_TAG_INVALID")
    return tag


def read_pin(p,pin):
    from audiobook.voice_plan import _unique_object
    return json.loads(cs.read_pin(p,pin,LIMIT),object_pairs_hook=_unique_object)


def pin_file(p,pin):
    if not isinstance(pin,str) or not rt.SHA.fullmatch(pin):
        raise ValueError("VERSION_PIN_INVALID")
    if sha256_file(cs.checked(p))!=pin:
        raise ValueError("VERSION_BYTES_CHANGED")
    return p


def resolve_sources(out,inventory,sources):
    """Use pinned chapter-stage output, never timestamp-based live section MP3."""
    da.validate_inventory(inventory)
    if sources.get("policy")!=SOURCE_POLICY or not isinstance(sources.get("tracks"),list):
        raise ValueError("VERSION_SOURCE_INVALID")
    entries=sources["tracks"]
    if [x["name"] for x in entries]!=[x["name"] for x in inventory["tracks"]]:
        raise ValueError("VERSION_SOURCE_ORDER")
    result=[]
    for track,item in zip(inventory["tracks"],entries,strict=True):
        name=track["name"]
        if name in export.CREDIT_NAMES:
            if set(item)!={"name"}:
                raise ValueError("VERSION_CREDIT_SOURCE_INVALID")
            source=directory(out/"credits")/(name+".mp3")
            kind="credits"
        else:
            if set(item)!={"name","tag","ready_sha256"}:
                raise ValueError("VERSION_CHAPTER_SOURCE_INVALID")
            stage=directory(directory(out/"chapter_stage")/tag_ok(item["tag"]))
            receipt=read_pin(stage/"READY.json",item["ready_sha256"])
            if (receipt.get("policy")!=cs.POLICY or receipt.get("section")!=name
                    or receipt.get("mp3_sha256")!=track["sha256"]
                    or receipt.get("mp3_duration_ms")!=track["duration_ms"]
                    or any(receipt.get(k) is not False for k in (
                        "quality_approved","production_authorized","release_authorized"))):
                raise ValueError("VERSION_CHAPTER_RECEIPT_MISMATCH")
            pin_file(stage/"section.wav",receipt["wav_sha256"])
            pin_file(stage/"section.index.tsv",receipt["index_sha256"])
            source=stage/"section.mp3"
            kind="section"
        pin_file(source,track["sha256"])
        result.append(export.Track(source,track["title"],kind,name))
    return result


def files_inventory(dest):
    """Reject symlinks, special files and unexpected directory depth."""
    directory(dest)
    result={}
    allowed_dirs={"mp3_set","m4b_set","mp3_set/mp3"}
    for parent,dirs,files in os.walk(dest,followlinks=False):
        root=Path(parent)
        for name in dirs:
            d=directory(root/name)
            if d.relative_to(dest).as_posix() not in allowed_dirs:
                raise ValueError("VERSION_UNEXPECTED_DIRECTORY")
        for name in files:
            p=root/name
            rel=p.relative_to(dest).as_posix()
            if rel=="READY.json":
                continue
            result[rel]=sha256_file(cs.checked(p))
    return result


def expected_files(inventory):
    titles=[r["title"] for r in inventory["tracks"]]
    m4b=export.ascii_name(inventory["title"],"audiobook")+".m4b"
    return {"STARTED.json","inventory.json","sources.json","mp3_set/contents.tsv",
            "m4b_set/contents.tsv","mp3_set/mp3/playlist.m3u8",
            (Path("m4b_set")/m4b).as_posix()} | {
                (Path("mp3_set")/"mp3"/n).as_posix() for n in export.track_file_names(titles)}


def stage(out,tag,inventory,sources,inventory_raw,sources_raw,config,verify):
    """Create exclusive complete candidate; partial versions stay unselected."""
    da.validate_inventory(inventory)
    if json.loads(inventory_raw)!=inventory or json.loads(sources_raw)!=sources:
        raise ValueError("VERSION_INPUT_BYTES_MISMATCH")
    book=config.get("book") or {}
    if (book.get("title")!=inventory["title"] or book.get("author")!=inventory["author"]
            or int((config.get("master") or {}).get("sample_rate") or 44100)!=inventory["sample_rate"]
            or config.get("credits",{}).get("music")):
        raise ValueError("VERSION_CONFIG_MISMATCH")
    cover=master.cover_path(config)
    if bool(cover)!=inventory["cover"] or (book.get("cover") and cover is None):
        raise ValueError("VERSION_COVER_MISMATCH")
    cover_pin=sha256_file(cs.checked(cover)) if cover else None
    tracks=resolve_sources(out,inventory,sources)
    verify()
    root=out/"book_versions"
    if root.is_symlink() or (root.exists() and not root.is_dir()):
        raise ValueError("VERSION_ROOT_INVALID")
    needed=2*1024**3+3*sum(t.src.stat().st_size for t in tracks)
    if shutil.disk_usage(out).free<needed:
        raise ValueError("VERSION_DISK_HOLD")
    root.mkdir(mode=0o700,exist_ok=True)
    sync_directory(out)
    dest=root/tag_ok(tag)
    dest.mkdir(mode=0o700)
    sync_directory(root)
    inv_pin=hashlib.sha256(inventory_raw).hexdigest()
    src_pin=hashlib.sha256(sources_raw).hexdigest()
    rt.write_new(dest/"STARTED.json",rt.canonical(dict(policy=POLICY,inventory_sha256=inv_pin,
                                                       sources_sha256=src_pin)))
    rt.write_new(dest/"inventory.json",inventory_raw)
    rt.write_new(dest/"sources.json",sources_raw)
    durations=[export.probe_duration(t.src) for t in tracks]
    if any(abs(round(d*1000)-r["duration_ms"])>2 for d,r in zip(durations,inventory["tracks"],strict=True)):
        raise ValueError("VERSION_SOURCE_DURATION")
    mp3dir=dest/"mp3_set"
    m4bdir=dest/"m4b_set"
    mp3dir.mkdir()
    m4bdir.mkdir()
    # Existing exporters log private paths; do not forward them to aggregate CLI.
    with contextlib.redirect_stdout(io.StringIO()):
        mp3=export._export_mp3(config,tracks,durations,mp3dir)
        copied=[export.Track(mp3/n,t.title,t.kind,t.name) for n,t in zip(
            export.track_file_names([t.title for t in tracks]),tracks,strict=True)]
        for t,r in zip(copied,inventory["tracks"],strict=True):
            pin_file(t.src,r["sha256"])
        # Encode from checked physical copies, not mutable live section paths.
        m4b=export._export_m4b(config,copied,durations,m4bdir)
    audit=da.run(inventory,mp3=mp3,m4b=m4b)
    verify()
    resolve_sources(out,inventory,sources)
    if (sha256_file(cs.checked(cover)) if cover else None)!=cover_pin:
        raise ValueError("VERSION_COVER_CHANGED")
    files=files_inventory(dest)
    if set(files)!=expected_files(inventory):
        raise ValueError("VERSION_OUTPUT_SET")
    for rel in files:
        cs.sync_file(dest/rel)
    for folder in (mp3,mp3dir,m4bdir,dest):
        sync_directory(folder)
    receipt=dict(policy=POLICY,tag=tag,inventory_sha256=inv_pin,sources_sha256=src_pin,
                 cover_sha256=cover_pin,files=files,technical_audit=audit,
                 quality_approved=False,release_authorized=False)
    return dest,receipt


def verify_version(root,tag,ready_pin):
    dest=directory(directory(root)/tag_ok(tag))
    receipt=read_pin(dest/"READY.json",ready_pin)
    if (receipt.get("policy")!=POLICY or receipt.get("tag")!=tag
            or receipt.get("quality_approved") is not False
            or receipt.get("release_authorized") is not False):
        raise ValueError("VERSION_READY_INVALID")
    inventory=da.read_inventory(dest/"inventory.json",receipt["inventory_sha256"])
    pin_file(dest/"sources.json",receipt["sources_sha256"])
    if (set(receipt["files"])!=expected_files(inventory)
            or files_inventory(dest)!=receipt["files"]):
        raise ValueError("VERSION_OUTPUT_CHANGED")
    return receipt


def current_pin(root):
    pointer=root/"current.json"
    if not pointer.exists() and not pointer.is_symlink():
        return None
    return sha256_file(cs.checked(pointer,65536))


def select(root,tag,ready_pin,expected_current,*,approved):
    """Local selection/rollback only. CAS under the caller's lock; no audio edits."""
    if approved is not True:
        raise ValueError("VERSION_SELECTION_APPROVAL_REQUIRED")
    verify_version(root,tag,ready_pin)
    if current_pin(root)!=expected_current:
        raise ValueError("VERSION_SELECTION_CONFLICT")
    previous=None
    if expected_current is not None:
        previous=read_pin(root/"current.json",expected_current)
        if previous.get("policy")!=POINTER_POLICY:
            raise ValueError("VERSION_POINTER_INVALID")
    pointer=dict(policy=POINTER_POLICY,tag=tag,ready_sha256=ready_pin,
                 previous=None if previous is None else dict(
                     tag=previous["tag"],ready_sha256=previous["ready_sha256"],
                     pointer_sha256=expected_current),
                 external_publication=False)
    raw=rt.canonical(pointer)
    # Durable pointer history before atomic replacement. Never overwrite history.
    history=root/"selection_history"
    if history.is_symlink() or (history.exists() and not history.is_dir()):
        raise ValueError("VERSION_HISTORY_INVALID")
    history.mkdir(mode=0o700,exist_ok=True)
    sync_directory(root)
    if previous is not None:
        entry=history/(expected_current+".json")
        old=(root/"current.json").read_bytes()
        if hashlib.sha256(old).hexdigest()!=expected_current:
            raise ValueError("VERSION_SELECTION_CONFLICT")
        if entry.exists() or entry.is_symlink():
            pin_file(entry,expected_current)
        else:
            rt.write_new(entry,old)
    with tempfile.NamedTemporaryFile(dir=root,prefix=".current-",suffix=".part",delete=False) as f:
        tmp=Path(f.name)
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    if current_pin(root)!=expected_current:
        raise ValueError("VERSION_SELECTION_CONFLICT")
    tmp.replace(root/"current.json")
    sync_directory(root)
    return hashlib.sha256(raw).hexdigest()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    s=sub.add_parser("stage")
    s.add_argument("--tag",required=True)
    s.add_argument("--inventory",required=True,type=Path)
    s.add_argument("--inventory-sha256",required=True)
    s.add_argument("--sources",required=True,type=Path)
    s.add_argument("--sources-sha256",required=True)
    s.add_argument("--owner-approved-stage",action="store_true")
    v=sub.add_parser("select")
    v.add_argument("--tag",required=True)
    v.add_argument("--ready-sha256",required=True)
    v.add_argument("--expected-current",required=True,help="SHA-256 of pointer, or none")
    v.add_argument("--owner-approved-selection",action="store_true")
    a=p.parse_args()
    try:
        from audiobook.gamebox import require_gamebox
        from audiobook import gamebox_diagnostic as gd, gamebox_return as gr
        from audiobook.recovery_audit import queue_audit
        from audiobook.pilot_recovery import audit as pilot_audit
        from audiobook.__main__ import load_config,config_path
        require_gamebox()
        if os.environ.get("AUDIOBOOK_CONFIG") or os.environ.get("AUDIOBOOK_LOCK_HELD"):
            raise ValueError("VERSION_RUNTIME_OVERRIDE")
        service=gr.service_observation()
        if gr.service_state(service)["blockers"]:
            raise ValueError("VERSION_SERVICE_HOLD")
        with gd.diagnostic_lock(paths.OUT) as verify_lock:
            queue=queue_audit(paths.OUT/"queue")
            if any(queue.get(k,0) for k in gd.QUEUE_HOLDS) or pilot_audit(paths.OUT)["review_required"]:
                raise ValueError("VERSION_RECOVERY_HOLD")
            qpin=gd.queue_snapshot(paths.OUT/"queue")
            def verify():
                verify_lock()
                if (queue_audit(paths.OUT/"queue")!=queue or gd.queue_snapshot(paths.OUT/"queue")!=qpin
                        or gr.service_observation()!=service):
                    raise ValueError("VERSION_ENVIRONMENT_CHANGED")
            if a.command=="stage":
                if not a.owner_approved_stage:
                    raise ValueError("VERSION_STAGE_APPROVAL_REQUIRED")
                inv_raw=cs.read_pin(a.inventory,a.inventory_sha256,LIMIT)
                src_raw=cs.read_pin(a.sources,a.sources_sha256,LIMIT)
                inventory=da.read_inventory(a.inventory,a.inventory_sha256)
                sources=read_pin(a.sources,a.sources_sha256)
                cfg_pin=sha256_file(cs.checked(config_path()))
                cfg=load_config()
                # Independently supplied inventory must also match configured chapter/credit order.
                names=([n for n in ("opening",) if export.credit_text(cfg,n)]
                       +export.book_order(cfg)
                       +[n for n in ("closing",) if export.credit_text(cfg,n)])
                if names!=[r["name"] for r in inventory["tracks"]]:
                    raise ValueError("VERSION_SCOPE_MISMATCH")
                def verify_inputs():
                    verify()
                    if (sha256_file(cs.checked(config_path()))!=cfg_pin
                            or cs.read_pin(a.inventory,a.inventory_sha256,LIMIT)!=inv_raw
                            or cs.read_pin(a.sources,a.sources_sha256,LIMIT)!=src_raw):
                        raise ValueError("VERSION_INPUT_CHANGED")
                dest,receipt=stage(paths.OUT,a.tag,inventory,sources,inv_raw,src_raw,cfg,verify_inputs)
                verify_inputs()
            else:
                verify()
                pin=select(paths.OUT/"book_versions",a.tag,a.ready_sha256,
                           None if a.expected_current=="none" else a.expected_current,
                           approved=a.owner_approved_selection)
                result=dict(state="local_version_selected",current_sha256=pin,
                            external_publication=False)
        if a.command=="stage":
            raw=rt.canonical(receipt)
            rt.write_new(dest/"READY.json",raw)
            result=dict(state="book_review_candidate",tracks=len(inventory["tracks"]),
                        ready_sha256=hashlib.sha256(raw).hexdigest(),release_authorized=False)
    except (Exception,SystemExit):
        print(json.dumps(dict(state="hold",reason="BOOK_VERSION_HOLD",external_publication=False)))
        return 2
    print(json.dumps(result,indent=2))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
