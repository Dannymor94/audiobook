"""Isolated author-voice pilot executor. Explicit local approval, no cache promotion."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import time

from audiobook import control_pilot as cp, chunker, paths, pronounce, probe, voice_plan
from audiobook import gamebox_diagnostic as gd, gamebox_return as gr
from audiobook import generation_context as gc, render_transaction as rt
from audiobook.gamebox import require_gamebox
from audiobook.production_inventory import sha256_file, wav_valid
from audiobook.recovery_audit import queue_audit
from audiobook.durability import sync_directory

POLICY="author-voice-pilot-result-v1"
STOCK_REVISION="fd4b254389122332181a7c3db7f27e918eec64e3"
MAX_SECONDS=60
MAX_TOTAL_SECONDS=180
MAX_TIMEOUT=600
MAX_PLAN_BYTES=1024**2


def load_plan(tag,pin):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",tag) or not rt.SHA.fullmatch(pin):
        raise ValueError("PILOT_PIN_INVALID")
    parent=paths.OUT/"control_pilot"
    f=parent/(tag+".json")
    if parent.is_symlink() or f.is_symlink() or not f.is_file() or f.stat().st_size>MAX_PLAN_BYTES:
        raise ValueError("PILOT_PLAN_FILE_HOLD")
    raw=f.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=pin:
        raise ValueError("PILOT_PLAN_PIN_MISMATCH")
    plan=json.loads(raw,object_pairs_hook=voice_plan._unique_object)
    if (plan.get("policy")!=cp.POLICY or plan.get("render_authorized") is not False
            or plan.get("production_authorized") is not False or plan.get("quality_approved") is not False
            or plan.get("workers")!=1 or not cp.NAME.fullmatch(plan["section"])):
        raise ValueError("PILOT_PLAN_INVALID")
    return plan


def validate_audio(wav,remaining):
    import numpy as np
    import soundfile as sf
    if (not isinstance(wav,np.ndarray) or wav.ndim!=1 or not len(wav)
            or len(wav)>24000*min(MAX_SECONDS,remaining) or not np.isfinite(wav).all()
            or not np.any(wav!=0)):
        raise ValueError("PILOT_AUDIO_INVALID_OR_LIMIT")
    out=io.BytesIO()
    sf.write(out,wav,24000,format="WAV",subtype="FLOAT")
    return out.getvalue(),len(wav)


def render_items(dest,plan,items,engine,verify):
    """Call exactly once per selected item; persist valid takes; no retries."""
    records=[]
    frames=0
    for item,text,carrier in items:
        verify()
        if frames>=MAX_TOTAL_SECONDS*24000:
            raise ValueError("PILOT_TOTAL_AUDIO_LIMIT")
        started=time.monotonic()
        wav=engine.synth(text,item["seed"],leadin=carrier)
        raw,n=validate_audio(wav,(MAX_TOTAL_SECONDS*24000-frames)/24000)
        verify()
        target=dest/(item["id"]+".wav")
        rt.write_new(target,raw)
        duration=round(n/24)
        if not wav_valid(target,duration):
            raise ValueError("PILOT_STORED_AUDIO_INVALID")
        record=dict(id=item["id"],chunk_hash=item["chunk_hash"],input_identity=item["input_identity"],
                    seed=item["seed"],context_sha256=plan["context_sha256"],
                    wav_sha256=sha256_file(target),duration_ms=duration,
                    wall_ms=round((time.monotonic()-started)*1000),quality_approved=False)
        rt.write_new(dest/(item["id"]+".json"),rt.canonical(record))
        records.append(record)
        frames+=n
    return records


def run(tag,pin,*,approved):
    require_gamebox()
    if approved is not True:
        raise ValueError("PILOT_OWNER_APPROVAL_REQUIRED")
    if (os.environ.get("AUDIOBOOK_CONFIG") or os.environ.get("AUDIOBOOK_LOCK_HELD")
            or os.environ.get("AUDIOBOOK_DEVICE")!="cpu"
            or os.environ.get("HF_HUB_OFFLINE")!="1" or os.environ.get("TRANSFORMERS_OFFLINE")!="1"):
        raise ValueError("PILOT_RUNTIME_HOLD")
    plan=load_plan(tag,pin)
    section=plan["section"]
    service=gr.service_observation()
    if gr.service_state(service)["blockers"]:
        raise ValueError("PILOT_SERVICE_HOLD")
    with gd.diagnostic_lock(paths.OUT) as verify_lock:
        queue=queue_audit(paths.OUT/"queue")
        if any(queue.get(k,0) for k in gd.QUEUE_HOLDS):
            raise ValueError("PILOT_QUEUE_HOLD")
        queue_pin=gd.queue_snapshot(paths.OUT/"queue")
        from audiobook.pilot_recovery import audit as pilot_audit
        if pilot_audit(paths.OUT,verify_audio=True)["review_required"]:
            raise ValueError("PILOT_RECOVERY_REVIEW")
        from audiobook.__main__ import load_config,config_path
        from audiobook.synth import prepare_synth_text,row_leadin,worker_config
        from audiobook.worker import TimeoutSynth
        nn,slug=section.split("_",1)
        sec=paths.OUT/"sections"/section
        manifest=sec/"manifest.jsonl"
        files=(config_path(),manifest,paths.TEXT/(section+".norm.txt"),
               paths.TEXT/"blocks"/(section+".blocks.json"))
        if sec.is_symlink() or any(p.is_symlink() or not p.is_file() for p in files):
            raise ValueError("PILOT_SOURCE_HOLD")
        pins=[sha256_file(p) for p in files]
        config=chunker.section_config(load_config(),section)
        table=pronounce.load_table()
        watch=probe.load_watch()
        rows=chunker._read_manifest(manifest)
        rebuilt=cp.build(chunker.load_units(nn,slug),rows,config,table,watch,
                         max_chunks=plan["max_chunks"],max_chars=plan["max_chars"])
        context=gc.capture(config,1)
        rebuilt.update(section=section,manifest_file_sha256=pins[1],
                       context_sha256=context["context_sha256"],
                       model_revision=context["model_revision"],workers=1)
        if rebuilt!=plan or context["model_revision"]!=STOCK_REVISION:
            raise ValueError("PILOT_PLAN_OR_MODEL_CHANGED")
        if not plan["selected"]:
            raise ValueError("PILOT_EMPTY")
        resources=gc.resources(gc.available_memory(),shutil.disk_usage(paths.OUT).free,1,
                               MAX_TOTAL_SECONDS*24000*4)
        if resources["ram_state"]!="within_estimate" or resources["disk_state"]!="within_estimate":
            raise ValueError("PILOT_RESOURCE_HOLD")
        byid={r["id"]:r for r in rows}
        items=[]
        for item in plan["selected"]:
            row=byid[item["id"]]
            text,carrier=prepare_synth_text(row["text"],config,table,
                config["model"].get("sentinel",""),row_leadin(row),row["open_end"])
            if voice_plan.digest([text,carrier])!=item["input_identity"]:
                raise ValueError("PILOT_INPUT_MISMATCH")
            items.append((item,text,carrier))
        def verify():
            verify_lock()
            if (pins!=[sha256_file(p) for p in files] or pronounce.load_table()!=table
                    or probe.load_watch()!=watch or queue_audit(paths.OUT/"queue")!=queue
                    or gd.queue_snapshot(paths.OUT/"queue")!=queue_pin
                    or gr.service_observation()!=service or load_plan(tag,pin)!=plan):
                raise ValueError("PILOT_INPUT_CHANGED")
        verify()
        worker=gc.bind_worker(config,worker_config(config,1),context["context_sha256"])
        if not worker["cap"]:
            raise ValueError("PILOT_TOKEN_CAP_REQUIRED")
        timeout=min(MAX_TIMEOUT,float(config.get("render",{}).get("chunk_timeout_s",120)))
        if not 0<timeout<=MAX_TIMEOUT:
            raise ValueError("PILOT_TIMEOUT_INVALID")
        dest=paths.OUT/"control_pilot"/(tag+".takes")
        # No resume/retry over partial evidence. An exclusive attempt is durable.
        dest.mkdir(mode=0o700)
        sync_directory(dest.parent)
        rt.write_new(dest/"STARTED.json",rt.canonical(dict(policy=POLICY,plan_sha256=pin,
                     context_sha256=context["context_sha256"],quality_approved=False)))
        # Guard only this child; not enable the queue's experimental mode globally.
        previous=os.environ.get("AUDIOBOOK_RESEARCH_PROCESS_GUARD")
        os.environ["AUDIOBOOK_RESEARCH_PROCESS_GUARD"]="1"
        try:
            with TimeoutSynth(worker,timeout,restart_on_timeout=False) as engine:
                records=render_items(dest,plan,items,engine,verify)
        finally:
            if previous is None:
                os.environ.pop("AUDIOBOOK_RESEARCH_PROCESS_GUARD",None)
            else:
                os.environ["AUDIOBOOK_RESEARCH_PROCESS_GUARD"]=previous
        verify()
        if gc.capture(config,1)["context_sha256"]!=context["context_sha256"]:
            raise ValueError("PILOT_CONTEXT_CHANGED")
        for record in records:
            if sha256_file(dest/(record["id"]+".wav"))!=record["wav_sha256"]:
                raise ValueError("PILOT_RESULT_CHANGED")
        receipt=dict(policy=POLICY,plan_sha256=pin,records=records,quality_approved=False,
                     production_authorized=False,release_authorized=False)
    # No final marker until successful lock exit. Cooperating writers must stay stopped.
    rt.write_new(dest/"READY.json",rt.canonical(receipt))
    return dict(state="listening_candidate",takes=len(records),
                duration_ms=sum(r["duration_ms"] for r in records),
                quality_approved=False,production_authorized=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag",required=True)
    parser.add_argument("--plan-sha256",required=True)
    parser.add_argument("--owner-approved-pilot",action="store_true")
    args=parser.parse_args()
    try:
        result=run(args.tag,args.plan_sha256,approved=args.owner_approved_pilot)
    except (Exception,SystemExit):
        print(json.dumps(dict(state="hold",reason="PILOT_EXECUTION_HOLD",
                              production_authorized=False)))
        return 2
    print(json.dumps(result,indent=2))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
