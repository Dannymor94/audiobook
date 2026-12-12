"""Research-only durable per-chunk render transaction.

Receipts are local evidence, not signatures. No automatic adoption of legacy
WAVs; no model calls. Caller must hold the existing heavy-command lock and
prove the current manifest and generation context before invoking these APIs.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from audiobook.durability import sync_directory
from audiobook.production_inventory import sha256_file, wav_valid

POLICY = "render-transaction-v1"
CID = re.compile(r"[0-9]{4,}")
HASH = re.compile(r"[0-9a-f]{40}")
SHA = re.compile(r"[0-9a-f]{64}")
MAX_BYTES = 128 * 1024**2
# Research transaction mode supports at most two workers. Retain recovery
# evidence; reserve headroom for two stage and two publication copies.
DISK_FLOOR_BYTES = 2 * 1024**3 + 4 * MAX_BYTES


def require_disk_headroom(path, additional_bytes):
    if type(additional_bytes) is not int or not 0<additional_bytes<=MAX_BYTES:
        raise ValueError("INVALID_TRANSACTION_DISK_REQUEST")
    if shutil.disk_usage(path).free < DISK_FLOOR_BYTES + additional_bytes:
        raise ValueError("TRANSACTION_DISK_HEADROOM_HOLD")


def storage_audit(sections):
    """Count retained transaction and partial-file logical bytes, never delete.

    Unknown links or non-regular objects are reported, not followed.
    Caller must stop writers; counts are not a physical allocation guarantee.
    """
    import stat
    totals=dict(transaction_files=0,transaction_bytes=0,partial_files=0,
                partial_bytes=0,unsafe_entries=0)
    def visit(path,kind):
        info=path.lstat()
        if stat.S_ISLNK(info.st_mode):
            totals["unsafe_entries"]+=1
        elif stat.S_ISDIR(info.st_mode):
            for child in path.iterdir():
                visit(child,kind)
        elif stat.S_ISREG(info.st_mode):
            totals[kind+"_files"]+=1
            totals[kind+"_bytes"]+=info.st_size
        else:
            totals["unsafe_entries"]+=1
    if sections.is_symlink() or (sections.exists() and not sections.is_dir()):
        totals["unsafe_entries"]+=1
    elif sections.is_dir():
        for sec in sections.iterdir():
            if sec.is_symlink():
                totals["unsafe_entries"]+=1
                continue
            chunks=sec/"chunks"
            if chunks.is_symlink():
                totals["unsafe_entries"]+=1
                continue
            if not chunks.is_dir():
                continue
            tx=chunks/".render-transactions-v1"
            if tx.exists() or tx.is_symlink():
                visit(tx,"transaction")
            for p in chunks.glob("*.part"):
                visit(p,"partial")
    return dict(**totals,automatic_cleanup=False,logical_bytes_only=True)
RENDERABLE = {None, "pending", "timeout"}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


TRANSACTION_FIELDS=frozenset(("transaction_receipt_sha256","transaction_context_sha256",
                              "transaction_wav_sha256"))


def has_row_evidence(row,chunks):
    # Check metadata as well as a retained directory; an interrupted transaction
    # may have no manifest claim yet. Never interpret an unknown path as clean.
    if TRANSACTION_FIELDS.intersection(row):
        return True
    cid=row.get("id")
    d=chunks/".render-transactions-v1"
    if chunks.is_symlink() or d.is_symlink() or (d.exists() and not d.is_dir()):
        return True
    if isinstance(cid,str) and CID.fullmatch(cid):
        child=d/cid
        return child.exists() or child.is_symlink()
    return False


def require_legacy_section(chunks,rows):
    """Fail closed before legacy writers can change transaction-owned bytes.

    Intentionally section-wide: re-chunk and reuse may move multiple IDs.
    An empty transaction directory is still a mode marker. No writes here.
    """
    d=chunks/".render-transactions-v1"
    if (chunks.is_symlink() or (chunks.exists() and not chunks.is_dir())
            or d.exists() or d.is_symlink()
            or any(TRANSACTION_FIELDS.intersection(row) for row in rows)):
        raise ValueError("TRANSACTION_LEGACY_MUTATION_HOLD")


def identity(row, context_sha256):
    cid, h = row.get("id"), row.get("hash")
    if (not isinstance(cid,str) or not CID.fullmatch(cid)
            or not isinstance(h,str) or not HASH.fullmatch(h)
            or not isinstance(context_sha256,str) or not SHA.fullmatch(context_sha256)):
        raise ValueError("INVALID_RENDER_IDENTITY")
    if row.get("locked") or row.get("status") not in RENDERABLE:
        raise ValueError("ROW_NOT_RENDERABLE")
    # Bind exact previous row, not just the input hash: never silently adopt
    # after a review, another attempt, or any change to the row.
    return dict(id=cid, chunk_hash=h, previous_row_sha256=digest(row),
                context_sha256=context_sha256)


def directory(chunks):
    if chunks.is_symlink() or not chunks.is_dir():
        raise ValueError("INVALID_CHUNKS_DIRECTORY")
    d=chunks/".render-transactions-v1"
    if d.is_symlink() or (d.exists() and not d.is_dir()):
        raise ValueError("INVALID_TRANSACTION_DIRECTORY")
    return d


def publish_exclusive(tmp, dest):
    # No replacement of any existing name, including a symlink.
    os.link(tmp,dest)
    sync_directory(dest.parent)


def write_new(path, data):
    with tempfile.NamedTemporaryFile(prefix=".write-",suffix=".part",
                                     dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    publish_exclusive(tmp,path)
    tmp.unlink()
    sync_directory(path.parent)


def read_receipt(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size>64*1024:
        raise ValueError("INVALID_RECEIPT_PATH")
    raw=path.read_bytes()
    receipt=json.loads(raw)
    if not isinstance(receipt,dict) or canonical(receipt)!=raw:
        raise ValueError("INVALID_RECEIPT")
    return receipt,hashlib.sha256(raw).hexdigest()


def validate_bytes(path, receipt):
    return (not path.is_symlink() and path.is_file()
            and path.stat().st_size==receipt["size"]
            and sha256_file(path)==receipt["wav_sha256"]
            and wav_valid(path,receipt["duration_ms"]))


def prepare(chunks, row, context_sha256, wav, used_seed, duration_ms):
    """Persist staged WAV and receipt before canonical WAV publication.

    wav is already produced WAV bytes. Receipt records the actual used seed,
    never guesses from the chunk hash. A crash before receipt is durable
    leaves only an uncommitted file, which may not be adopted automatically.
    """
    ident=identity(row,context_sha256)
    if (type(used_seed) is not int or used_seed<0 or used_seed>=2**63
            or type(duration_ms) is not int or duration_ms<=0
            or not isinstance(wav,bytes) or not 0<len(wav)<=MAX_BYTES):
        raise ValueError("INVALID_RENDER_RESULT")
    d=directory(chunks)
    cid=ident["id"]
    final=chunks/(cid+".wav")
    if final.exists() or final.is_symlink():
        raise ValueError("EXISTING_WAV_HOLD")
    require_disk_headroom(chunks,len(wav))
    if not d.exists():
        d.mkdir(mode=0o700)
        sync_directory(chunks)
    tx=d/cid
    # Never overwrite failed evidence or retry over the same transaction.
    tx.mkdir(mode=0o700)
    sync_directory(d)
    staged=tx/"audio.wav"
    write_new(staged,wav)
    receipt=dict(policy=POLICY,**ident,seed=used_seed,duration_ms=duration_ms,
                 size=len(wav),wav_sha256=hashlib.sha256(wav).hexdigest())
    if not validate_bytes(staged,receipt):
        raise ValueError("INVALID_STAGED_WAV")
    write_new(tx/"receipt.json",canonical(receipt))
    return receipt


def plan(chunks,row,context_sha256):
    """Return a read-only decision. Never promote an unreceipted WAV."""
    ident=identity(row,context_sha256)
    d=directory(chunks)
    tx=d/ident["id"]
    final=chunks/(ident["id"]+".wav")
    existing=final.exists() or final.is_symlink()
    if not tx.exists() and not tx.is_symlink():
        return dict(state="HOLD_UNRECEIPTED_WAV" if existing else "MISSING",release_authorized=False)
    if tx.is_symlink() or not tx.is_dir():
        return dict(state="HOLD_INVALID_TRANSACTION",release_authorized=False)
    try:
        receipt,rsha=read_receipt(tx/"receipt.json")
        if (receipt.get("policy")!=POLICY or any(receipt.get(k)!=v for k,v in ident.items())
                or set(receipt)!={"policy",*ident,"seed","duration_ms","size","wav_sha256"}
                or type(receipt["seed"]) is not int or not 0<=receipt["seed"]<2**63
                or type(receipt["size"]) is not int or not 0<receipt["size"]<=MAX_BYTES
                or type(receipt["duration_ms"]) is not int or receipt["duration_ms"]<=0
                or not isinstance(receipt["wav_sha256"],str) or not SHA.fullmatch(receipt["wav_sha256"])
                or not validate_bytes(tx/"audio.wav",receipt)):
            raise ValueError("RECEIPT_OR_STAGED_WAV_MISMATCH")
        if existing and not validate_bytes(final,receipt):
            return dict(state="HOLD_FINAL_CONFLICT",release_authorized=False)
    except (OSError,ValueError,TypeError,KeyError):
        return dict(state="HOLD_INVALID_TRANSACTION",release_authorized=False)
    return dict(state="READY_EXISTING_WAV" if existing else "READY_STAGED_WAV",
                receipt_sha256=rsha,wav_sha256=receipt["wav_sha256"],
                seed=receipt["seed"],duration_ms=receipt["duration_ms"],
                release_authorized=False)


def recover(chunks,row,context_sha256,expected_receipt_sha256):
    """Explicit local recovery of exact evidence; return a replacement row.

    The caller must persist the manifest durably after this returns. A crash
    before that write is safe to retry using the same previous row and receipt.
    No automatic release or quality verdict is issued.
    """
    p=plan(chunks,row,context_sha256)
    if (p["state"] not in ("READY_EXISTING_WAV","READY_STAGED_WAV")
            or p["receipt_sha256"]!=expected_receipt_sha256):
        raise ValueError("RECOVERY_NOT_AUTHORIZED_BY_EVIDENCE")
    tx=directory(chunks)/row["id"]
    final=chunks/(row["id"]+".wav")
    if p["state"]=="READY_STAGED_WAV":
        receipt,rsha=read_receipt(tx/"receipt.json")
        if rsha!=expected_receipt_sha256:
            raise ValueError("RECOVERY_COPY_MISMATCH")
        require_disk_headroom(chunks,receipt["size"])
        # Separate inode from the retained evidence, not a mutable hard link
        # between the staged and final WAV. Publish exclusive from new temp.
        with tempfile.NamedTemporaryFile(prefix=final.name+".",suffix=".part",
                                         dir=chunks,delete=False) as f:
            tmp=Path(f.name)
            with (tx/"audio.wav").open("rb") as src:
                import shutil
                shutil.copyfileobj(src,f)
            f.flush()
            os.fsync(f.fileno())
        receipt,rsha=read_receipt(tx/"receipt.json")
        if rsha!=expected_receipt_sha256 or not validate_bytes(tmp,receipt):
            raise ValueError("RECOVERY_COPY_MISMATCH")
        publish_exclusive(tmp,final)
        tmp.unlink()
        sync_directory(chunks)
    check=plan(chunks,row,context_sha256)
    if check["state"]!="READY_EXISTING_WAV" or check["receipt_sha256"]!=expected_receipt_sha256:
        raise ValueError("RECOVERY_FINAL_MISMATCH")
    new=dict(row)
    # A previous failed take's measurements do not belong to new bytes.
    for field in ("cer","transcript","flag_words","ms_per_char","suspect",
                  "min_p","mean_p","peak","takes","take_base","reused_from",
                  "seed_override","seed_provenance","last_reported_seed",
                  "approved_wav_sha256"):
        new.pop(field,None)
    new.update(status="done",seed=p["seed"],duration_ms=p["duration_ms"],
               transaction_receipt_sha256=p["receipt_sha256"],
               transaction_context_sha256=context_sha256,
               transaction_wav_sha256=p["wav_sha256"])
    return new


def init_directory(chunks):
    """Call once under the heavy lock before spawning transaction workers."""
    d=directory(chunks)
    if not d.exists():
        d.mkdir(mode=0o700)
        sync_directory(chunks)
    return d


def verify_completed(chunks,row,context_sha256):
    """Technical consistency of a completed transaction, not voice approval.
    Later QC edits are held rather than silently accepting a stale receipt.
    """
    fields=("transaction_receipt_sha256","transaction_context_sha256","transaction_wav_sha256")
    tx=directory(chunks)/row["id"]
    if not any(k in row for k in fields):
        if tx.exists() or tx.is_symlink():
            raise ValueError("COMPLETED_TRANSACTION_EVIDENCE_MISSING")
        return False  # legacy WAV, no claim of transaction provenance
    if (row.get("status")!="done" or any(not isinstance(row.get(k),str) or not SHA.fullmatch(row[k]) for k in fields)
            or row["transaction_context_sha256"]!=context_sha256
            or tx.is_symlink() or not tx.is_dir()):
        raise ValueError("COMPLETED_TRANSACTION_CONTEXT_HOLD")
    receipt,rsha=read_receipt(tx/"receipt.json")
    if (rsha!=row["transaction_receipt_sha256"] or receipt.get("policy")!=POLICY
            or receipt.get("id")!=row["id"] or receipt.get("chunk_hash")!=row["hash"]
            or receipt.get("context_sha256")!=context_sha256
            or receipt.get("wav_sha256")!=row["transaction_wav_sha256"]
            or receipt.get("seed")!=row.get("seed") or receipt.get("duration_ms")!=row.get("duration_ms")
            or not validate_bytes(chunks/(row["id"]+".wav"),receipt)
            or not validate_bytes(tx/"audio.wav",receipt)):
        raise ValueError("COMPLETED_TRANSACTION_BYTES_HOLD")
    return True


def evidence_audit(sections,context_sha256):
    """Inspect retained receipts and manifest references; never promote/delete.

    Count completed receipts only after checking both WAV copies. Every staged,
    orphaned or ambiguous record is a hold for local operator review.
    """
    from collections import Counter
    totals=Counter()
    fields={"transaction_receipt_sha256","transaction_context_sha256","transaction_wav_sha256"}
    if sections.is_symlink() or (sections.exists() and not sections.is_dir()):
        totals["invalid_path"]+=1
    elif sections.is_dir():
        for sec in sections.iterdir():
            if sec.is_symlink() or not sec.is_dir():
                totals["invalid_path"]+=1
                continue
            chunks=sec/"chunks"
            if chunks.is_symlink() or (chunks.exists() and not chunks.is_dir()):
                totals["invalid_path"]+=1
                continue
            tx=chunks/".render-transactions-v1"
            if tx.is_symlink() or (tx.exists() and not tx.is_dir()):
                totals["invalid_path"]+=1
                continue
            manifest=sec/"manifest.jsonl"
            # Inspect metadata even if transaction directory was lost.
            if not manifest.exists() and not manifest.is_symlink() and not tx.exists():
                continue
            try:
                if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size>64*1024**2:
                    raise ValueError("INVALID_MANIFEST")
                raw=manifest.read_bytes()
                rows=[json.loads(line) for line in raw.splitlines() if line.strip()]
                by_id={}
                for row in rows:
                    cid=row["id"]
                    if not CID.fullmatch(cid) or cid in by_id:
                        raise ValueError("INVALID_ID")
                    by_id[cid]=row
                children={p.name:p for p in tx.iterdir()} if tx.exists() else {}
                for cid in set(children)|{cid for cid,row in by_id.items() if fields.intersection(row)}:
                    row=by_id.get(cid)
                    child=children.get(cid)
                    if row is None:
                        totals["orphan_transaction"]+=1
                        continue
                    if (child is None or child.is_symlink() or not child.is_dir()
                            or {p.name for p in child.iterdir()}!={"audio.wav","receipt.json"}):
                        totals["incomplete_evidence"]+=1
                        continue
                    try:
                        if fields.intersection(row) or row.get("status")=="done":
                            if verify_completed(chunks,row,context_sha256):
                                totals["completed_verified"]+=1
                            else:
                                totals["invalid_evidence"]+=1
                        elif plan(chunks,row,context_sha256)["state"] in ("READY_STAGED_WAV","READY_EXISTING_WAV"):
                            totals["recoverable_review"]+=1
                        else:
                            totals["invalid_evidence"]+=1
                    except (OSError,ValueError,TypeError,KeyError,AttributeError):
                        totals["invalid_evidence"]+=1
                if manifest.read_bytes()!=raw:
                    totals["manifest_changed"]+=1
            except (OSError,ValueError,TypeError,KeyError,AttributeError):
                totals["invalid_manifest"]+=1
    return dict(counts=dict(totals),review_required=any(v for k,v in totals.items()
                if k!="completed_verified"),automatic_recovery=False)
