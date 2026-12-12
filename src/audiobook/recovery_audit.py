"""Read-only post-crash inventory. No queue mutations, WAV deletion or synthesis.

Run on the local gamebox after all workers are stopped. A clean inventory is
not proof of a current manifest, correct pronunciation, or release approval.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

from audiobook.production_inventory import wav_valid, sha256_file

CID = re.compile(r"[0-9]{4,}")
HASH = re.compile(r"[0-9a-f]{40}")
SHA256 = re.compile(r"[0-9a-f]{64}")
POLICY = "local-recovery-audit-v1"
DONE = {"done", "failed", "interrupted"}


def read_json(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size>16*1024**2:
        raise ValueError("INVALID_STATE_PATH")
    return json.loads(path.read_bytes())


def queue_audit(root, *, alive=None):
    if alive is None:
        from audiobook.jobqueue import pid_alive
        alive=pid_alive
    states=Counter()
    records={}
    for folder in ("pending","done"):
        d=root/folder
        if d.is_symlink() or (d.exists() and not d.is_dir()):
            states["invalid_queue_directory"]+=1
            continue
        states["temporary_files"]+=sum(1 for p in d.glob("*.tmp"))
        for p in sorted(d.glob("*.json")):
            try:
                j=read_json(p)
                if (not isinstance(j,dict) or j.get("id")!=p.stem
                        or not isinstance(j.get("args"),list)
                        or not j["args"] or not all(isinstance(a,str) for a in j["args"])):
                    raise ValueError("INVALID_JOB")
                status=j.get("status")
                if status not in ({"pending","running"} if folder=="pending" else DONE):
                    raise ValueError("INVALID_JOB_STATUS")
                records[folder,p.stem]=j
            except (OSError,ValueError,TypeError):
                states["invalid_job"]+=1
    for (folder,jid),j in records.items():
        if folder=="done":
            states["finished_records"]+=1
            continue
        other=records.get(("done",jid))
        if other is not None:
            if any(j.get(k)!=other.get(k) for k in ("id","args","config","created")):
                states["conflicting_duplicate"]+=1
            else:
                states["terminal_duplicate"]+=1
        elif j["status"]=="pending":
            states["pending"]+=1
        else:
            pid=j.get("pid")
            if type(pid) is not int or pid<=0:
                states["running_pid_unknown"]+=1
            elif alive(pid):
                states["running_pid_live_or_reused"]+=1
            else:
                states["interrupted"]+=1
    return dict(states)


def section_audit(sec, *, check_wav=wav_valid):
    m=sec/"manifest.jsonl"
    counts=Counter()
    if m.is_symlink() or not m.is_file() or m.stat().st_size>64*1024**2:
        return {"state":"manifest_missing_or_invalid","counts":{}}
    raw=m.read_bytes()
    try:
        rows=[json.loads(line) for line in raw.splitlines() if line.strip()]
        ids=[r["id"] for r in rows]
        if (not rows or len(set(ids))!=len(ids) or any(not CID.fullmatch(i) for i in ids)
                or any(not HASH.fullmatch(r["hash"]) for r in rows)):
            raise ValueError("MANIFEST_IDENTITY")
    except (ValueError,KeyError,TypeError,AttributeError):
        return {"state":"manifest_invalid","counts":{}}
    chunks=sec/"chunks"
    if chunks.is_symlink() or (chunks.exists() and not chunks.is_dir()):
        return {"state":"invalid_chunks_directory","counts":{}}
    counts["partial_wav_files"]=sum(1 for _ in chunks.glob("*.part"))
    counts["orphan_wav_files"]=sum(p.stem not in set(ids) for p in chunks.glob("*.wav"))
    for row in rows:
        p=chunks/(row["id"]+".wav")
        present=p.exists() or p.is_symlink()
        if row.get("locked"):
            approved=row.get("approved_wav_sha256")
            if not present or not check_wav(p,row.get("duration_ms")):
                counts["locked_audio_blocked"]+=1
            elif not isinstance(approved,str) or not SHA256.fullmatch(approved):
                counts["locked_unpinned"]+=1
            elif sha256_file(p)!=approved:
                counts["locked_digest_mismatch"]+=1
            else:
                counts["locked_bytes_verified"]+=1
        elif row.get("status")=="done" and present:
            if not check_wav(p,row.get("duration_ms")):
                counts["done_invalid_wav"]+=1
            elif row.get("seed_provenance")=="unknown":
                counts["done_unknown_seed"]+=1
            else:
                counts["done_technical_candidate"]+=1
        elif present:
            # Crash after WAV rename but before manifest update is possible.
            # Do not infer the actual seed or promote the orphaned result.
            counts["existing_uncommitted_or_review"]+=1
        elif row.get("status") in ("manual","qc_fail"):
            counts["missing_manual_review"]+=1
        elif row.get("status")=="dup":
            counts["duplicate_pending"]+=1
        elif row.get("status") in (None,"pending","timeout","done"):
            counts["missing_render_candidate"]+=1
        else:
            counts["unknown_status"]+=1
    if m.read_bytes()!=raw:
        return {"state":"concurrent_manifest_change","counts":{}}
    return {"state":"inventoried","counts":dict(counts),"total":len(rows)}


def audit(out, *, alive=None):
    q=queue_audit(out/"queue",alive=alive)
    results=[]
    for i,sec in enumerate(sorted((out/"sections").glob("*")),1):
        if sec.is_symlink() or not sec.is_dir():
            results.append({"index":i,"state":"invalid_section_path","counts":{}})
        else:
            results.append(dict(index=i,**section_audit(sec)))
    totals=Counter()
    for r in results:
        totals.update(r["counts"])
    return dict(policy=POLICY,queue=q,sections=len(results),
                section_states=dict(Counter(r["state"] for r in results)),
                chunk_counts=dict(totals),resume_authorized=False,
                release_authorized=False,requires_current_manifest_check=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    a=p.parse_args()
    from audiobook import paths
    # No paths, text, reference material, or audio hashes printed.
    print(json.dumps(audit(a.out or paths.OUT),ensure_ascii=False))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
