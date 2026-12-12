"""Read-only pilot recovery inventory; no adoption, deletion or new generation."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import re

from audiobook.production_inventory import sha256_file, wav_valid

TAG=re.compile(r"[A-Za-z0-9_-]{1,64}")
CID=re.compile(r"[0-9]{4,}")
SHA=re.compile(r"[0-9a-f]{64}")
POLICY="author-voice-pilot-result-v1"


def read(path,limit):
    if path.is_symlink() or not path.is_file() or path.stat().st_size>limit:
        raise ValueError("PILOT_RECOVERY_FILE_INVALID")
    raw=path.read_bytes()
    if len(raw)>limit:
        raise ValueError("PILOT_RECOVERY_FILE_INVALID")
    value=json.loads(raw)
    if not isinstance(value,dict):
        raise ValueError("PILOT_RECOVERY_JSON_INVALID")
    return value,hashlib.sha256(raw).hexdigest()


def attempt_inventory(folder,plan_path,*,verify_audio=False):
    """Report partial evidence; READY is not an approval or a process attestation."""
    result=Counter()
    try:
        if folder.is_symlink() or not folder.is_dir():
            raise ValueError("PILOT_RECOVERY_DIRECTORY_INVALID")
        plan,pin=read(plan_path,1024**2)
        started,_=read(folder/"STARTED.json",65536)
        context=plan["context_sha256"]
        if (plan.get("policy")!="author-voice-pilot-plan-v1"
                or started.get("policy")!=POLICY or started.get("plan_sha256")!=pin
                or started.get("context_sha256")!=context
                or started.get("quality_approved") is not False
                or not SHA.fullmatch(context)):
            raise ValueError("PILOT_RECOVERY_PLAN_MISMATCH")
        selected=plan["selected"]
        if not isinstance(selected,list) or not 1<=len(selected)<=12:
            raise ValueError("PILOT_RECOVERY_PLAN_INVALID")
        byid={r["id"]:r for r in selected}
        if len(byid)!=len(selected) or any(not CID.fullmatch(i) for i in byid):
            raise ValueError("PILOT_RECOVERY_ID_INVALID")
        expected={"STARTED.json","READY.json"}|{i+s for i in byid for s in (".wav",".json")}
        observed={p.name for p in folder.iterdir()}
        if observed-expected:
            result["unexpected_entries"]+=len(observed-expected)
        records=[]
        for i,item in byid.items():
            w,j=folder/(i+".wav"),folder/(i+".json")
            if not (w.exists() or w.is_symlink() or j.exists() or j.is_symlink()):
                continue
            try:
                rec,_=read(j,65536)
                if (w.is_symlink() or not w.is_file() or not 0<w.stat().st_size<=128*1024**2
                        or rec.get("id")!=i or rec.get("context_sha256")!=context
                        or rec.get("quality_approved") is not False
                        or any(rec.get(k)!=item[k] for k in ("chunk_hash","input_identity","seed"))
                        or not SHA.fullmatch(rec["wav_sha256"])
                        or type(rec.get("duration_ms")) is not int
                        or not 0<rec["duration_ms"]<=60000):
                    raise ValueError("PILOT_RECOVERY_TAKE_INVALID")
                if verify_audio and (sha256_file(w)!=rec["wav_sha256"] or
                                     not wav_valid(w,rec["duration_ms"])):
                    raise ValueError("PILOT_RECOVERY_WAV_INVALID")
                records.append(rec)
                result["verified_takes" if verify_audio else "receipted_takes"]+=1
            except (OSError,ValueError,TypeError,KeyError):
                result["invalid_or_partial_takes"]+=1
        ready_path=folder/"READY.json"
        if not ready_path.exists() and not ready_path.is_symlink():
            result["interrupted_attempts"]+=1
        else:
            ready,_=read(ready_path,1024**2)
            if (ready.get("policy")!=POLICY or ready.get("plan_sha256")!=pin
                    or any(ready.get(k) is not False for k in (
                        "quality_approved","production_authorized","release_authorized"))
                    or ready.get("records")!=records or len(records)!=len(selected)
                    or result["invalid_or_partial_takes"] or result["unexpected_entries"]):
                raise ValueError("PILOT_RECOVERY_READY_INVALID")
            result["complete_attempts"]+=1
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        result["invalid_attempts"]+=1
    return result


def audit(out,*,verify_audio=False):
    totals=Counter()
    root=out/"control_pilot"
    if root.is_symlink() or (root.exists() and not root.is_dir()):
        totals["invalid_attempts"]+=1
    elif root.is_dir():
        for folder in sorted(root.glob("*.takes")):
            tag=folder.name.removesuffix(".takes")
            if not TAG.fullmatch(tag):
                totals["invalid_attempts"]+=1
                continue
            totals.update(attempt_inventory(folder,root/(tag+".json"),verify_audio=verify_audio))
    hold=any(totals[k] for k in ("interrupted_attempts","invalid_attempts",
                                "invalid_or_partial_takes","unexpected_entries"))
    return dict(counts=dict(totals),review_required=hold,audio_verified=verify_audio,
                resume_authorized=False,production_authorized=False)
