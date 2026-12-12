"""REV-06: one local diagnostic, no synthesis, queue writes or authorization.

Requires stopped Gamebox workers and an existing canonical lock. Never creates
the lock, bypasses it via environment, or starts a process to render.
"""
from __future__ import annotations

import argparse
import hashlib
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import stat

from audiobook import paths
from audiobook.gamebox import require_gamebox
from audiobook import book_readiness as br, generation_context as gc
from audiobook.recovery_audit import queue_audit

POLICY="gamebox-diagnostic-v1"
QUEUE_HOLDS=br.QUEUE_BLOCKING | {"pending","interrupted","terminal_duplicate"}

class Hold(RuntimeError):
    pass


@contextmanager
def diagnostic_lock(out):
    """Use the exact existing flock, never create/truncate or trust lock env."""
    import fcntl
    q=out/"queue"
    lock=q/"heavy.lock"
    if out.is_symlink() or q.is_symlink():
        raise Hold("UNSAFE_QUEUE_PATH")
    try:
        # O_NONBLOCK also avoids hanging on an unexpected FIFO.
        fd=os.open(lock,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    except OSError:
        raise Hold("EXISTING_LOCK_UNAVAILABLE") from None
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise Hold("INVALID_LOCK_FILE")
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            raise Hold("HEAVY_LOCK_BUSY") from None
        def verify():
            if out.is_symlink() or q.is_symlink():
                raise Hold("UNSAFE_QUEUE_PATH")
            try:
                current=lock.lstat()
            except OSError:
                raise Hold("LOCK_IDENTITY_CHANGED") from None
            if (current.st_dev,current.st_ino)!=(info.st_dev,info.st_ino):
                raise Hold("LOCK_IDENTITY_CHANGED")
        verify()
        yield verify
        verify()
    finally:
        os.close(fd)


def queue_snapshot(root):
    """Private exact-byte snapshot; never include names or digests in reports."""
    if root.is_symlink() or not root.is_dir():
        raise Hold("UNSAFE_QUEUE_PATH")
    result={}
    for folder in ("pending","done"):
        directory=root/folder
        if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
            raise Hold("UNSAFE_QUEUE_PATH")
        if not directory.exists():
            result[folder]=None
            continue
        records={}
        for path in sorted(directory.iterdir()):
            info=path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_size>16*1024**2:
                raise Hold("UNSAFE_QUEUE_RECORD")
            if path.suffix not in (".json",".tmp"):
                raise Hold("UNKNOWN_QUEUE_RECORD")
            raw=path.read_bytes()
            after=path.lstat()
            if (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns)!=(
                    after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns):
                raise Hold("QUEUE_CHANGED_DURING_DIAGNOSTIC")
            records[path.name]=hashlib.sha256(raw).hexdigest()
        result[folder]=records
    return result


def report_base():
    return dict(policy=POLICY,state="hold",checks={},blockers=[],
                diagnostic_complete=False,render_authorized=False,
                resume_authorized=False,release_authorized=False,
                owner_listening_required=True,local_benchmark_required=True)


def run(*,workers=1,expected_sections=None,remaining_audio_bytes=None):
    report=report_base()
    checks=report["checks"]
    blockers=report["blockers"]
    stage="host"
    try:
        require_gamebox()
        checks["host"]="approved_hostname"
        stage="lock"
        with diagnostic_lock(paths.OUT) as verify_lock:
            checks["lock"]="held"
            stage="queue"
            before=queue_audit(paths.OUT/"queue")
            checks["queue"]=before
            if any(before.get(k,0) for k in QUEUE_HOLDS):
                raise Hold("QUEUE_REVIEW_REQUIRED")
            queue_bytes=queue_snapshot(paths.OUT/"queue")
            if queue_audit(paths.OUT/"queue")!=before:
                raise Hold("QUEUE_CHANGED_DURING_DIAGNOSTIC")
            stage="pilot_recovery"
            from audiobook.pilot_recovery import audit as pilot_audit
            checks["pilot_recovery"]=pilot_audit(paths.OUT,verify_audio=True)
            if checks["pilot_recovery"]["review_required"]:
                raise Hold("PILOT_RECOVERY_REVIEW")
            stage="configuration"
            from audiobook.__main__ import load_config
            config=load_config()
            stage="resources"
            checks["resources"]=gc.resources(gc.available_memory(),
                shutil.disk_usage(paths.OUT).free,workers,remaining_audio_bytes)
            checks["ffmpeg_available"]=paths.ffmpeg() is not None
            if not checks["ffmpeg_available"]:
                blockers.append("FFMPEG_MISSING")
            for key in ("ram_state","disk_state"):
                if checks["resources"][key]!="within_estimate":
                    blockers.append(key.upper()+"_UNVERIFIED")
            # Refuse heavy scans under ambiguous queue or without the lock.
            verify_lock()
            stage="book"
            checks["book"]=br.run(config,expected_sections=expected_sections)
            book=checks["book"]
            if not book["chunk_denominator_complete"]:
                blockers.append("BOOK_DENOMINATOR_UNVERIFIED")
            if book["orphan_output_directories"] or book["unknown_skip_entries"]:
                blockers.append("BOOK_INVENTORY_REVIEW")
            if any(row["state"] not in ("technical_audio_complete","render_candidate")
                   for row in book["rows"]):
                blockers.append("SECTION_REVIEW_REQUIRED")
            storage=book.get("transaction_storage",{})
            if storage.get("state")!="observed" or storage.get("unsafe_entries"):
                blockers.append("TRANSACTION_STORAGE_REVIEW")
            verify_lock()
            stage="context"
            checks["context"]=gc.capture(config,workers)
            stage="transactions"
            from audiobook.render_transaction import evidence_audit
            checks["transaction_evidence"]=evidence_audit(
                paths.OUT/"sections",checks["context"]["context_sha256"])
            if checks["transaction_evidence"]["review_required"]:
                blockers.append("TRANSACTION_EVIDENCE_REVIEW")
            stage="final_consistency"
            verify_lock()
            if (queue_audit(paths.OUT/"queue")!=before
                    or queue_snapshot(paths.OUT/"queue")!=queue_bytes):
                raise Hold("QUEUE_CHANGED_DURING_DIAGNOSTIC")
        # Only complete after the lock context's final identity verification.
        report["diagnostic_complete"]=True
    except Hold as exc:
        blockers.append(str(exc))
    except (Exception,SystemExit):
        # Do not echo paths, config, source text or exception payload.
        blockers.append(stage.upper()+"_CHECK_FAILED")
    if report["diagnostic_complete"] and not blockers:
        report["state"]="technical_review_candidate"
    # Never label the host or book ready to render; no quality or live load test.
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers",type=int,choices=(1,2),default=1)
    parser.add_argument("--expected-sections-file",type=Path)
    parser.add_argument("--expected-sections-sha256")
    parser.add_argument("--remaining-audio-bytes",type=int)
    args=parser.parse_args()
    if (args.expected_sections_file is None)!=(args.expected_sections_sha256 is None):
        parser.error("EXPECTED_SECTIONS_FILE_AND_PIN_REQUIRED")
    if args.remaining_audio_bytes is not None and args.remaining_audio_bytes<0:
        parser.error("INVALID_REMAINING_AUDIO_BYTES")
    try:
        expected=None if args.expected_sections_file is None else br.read_expected_sections(
            args.expected_sections_file,args.expected_sections_sha256)
    except (OSError,ValueError):
        parser.error("EXPECTED_SECTIONS_READ_OR_PIN_FAILED")
    result=run(workers=args.workers,expected_sections=expected,
               remaining_audio_bytes=args.remaining_audio_bytes)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result["state"]=="technical_review_candidate" else 2


if __name__=="__main__":
    raise SystemExit(main())
