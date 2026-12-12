"""Bounded local author-voice pilot planning. No generation or cache mutation."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re

from audiobook import chunker, paths, pronounce, voice_plan, voicecfg
from audiobook import gamebox_diagnostic as gd, gamebox_return as gr
from audiobook import generation_context as gc, probe
from audiobook.book_readiness import NAME
from audiobook.gamebox import require_gamebox
from audiobook.production_inventory import sha256_file
from audiobook.recovery_audit import queue_audit

POLICY="author-voice-pilot-plan-v1"
MAX_CHUNKS=12
MAX_CHARS=1200
# Historical problem families; matching a word is not a stress/sense oracle.
HISTORICAL=frozenset(("замок","мука","муку","орган","органом","ирис",
                      "голоден","барсуки","нахала","материшь"))
AMBIGUOUS=frozenset(("исчерпать",))
STRUCTURAL=frozenset(("short","carrier","continuation","heading","question","ordinary"))
WORD=re.compile(r"[А-Яа-яЁё]+")


def risk_tags(row,anchor,watch):
    words={w.lower() for w in WORD.findall(row["text"])}
    result={f"historical:{w}" for w in words&HISTORICAL}
    result.update(f"ambiguous:{w}" for w in words&AMBIGUOUS)
    result.update(probe.tags_for(row["text"],watch))
    if len(row["text"])<=40:
        result.add("short")
    if row["leadin"]:
        result.add("carrier")
    if row["open_end"] or row["cont"]:
        result.add("continuation")
    if anchor["role"].startswith("chapter_") or anchor["role"]=="heading":
        result.add("heading")
    if anchor["role"]=="question":
        result.add("question")
    if not result:
        result.add("ordinary")
    return result


def weight(tag):
    return 8 if tag.startswith("historical:") else 3 if tag.startswith("homograph:") else 1


def choose(items,max_chunks=MAX_CHUNKS,max_chars=MAX_CHARS):
    """Deterministic weighted coverage; never claim an optimal or complete corpus."""
    if (type(max_chunks) is not int or not 1<=max_chunks<=MAX_CHUNKS
            or type(max_chars) is not int or not 1<=max_chars<=MAX_CHARS):
        raise ValueError("PILOT_BUDGET_INVALID")
    pool=list(items)
    selected=[]
    used=set()
    covered=set()
    remaining=max_chars
    # Prefer new exact input identities, not repeated takes of the same input.
    while len(selected)<max_chunks:
        eligible=[x for x in pool if x["input_identity"] not in used
                  and x["chars"]<=remaining and set(x["tags"])-covered]
        if not eligible:
            break
        item=min(eligible,key=lambda x:(-sum(weight(t) for t in set(x["tags"])-covered),
                                       x["chars"],x["id"]))
        selected.append(item)
        used.add(item["input_identity"])
        covered.update(item["tags"])
        remaining-=item["chars"]
    return sorted(selected,key=lambda x:x["id"])


def build(units,rows,config,table,watch,*,max_chunks=MAX_CHUNKS,max_chars=MAX_CHARS):
    from audiobook.synth import prepare_synth_text, row_leadin, seed_for_chunk, chunk_fragments
    # Exact baseline check, actual ordered source spans, no alignment guesses.
    plan=voice_plan.plan_section(units,rows,config,table)
    all_items=[]
    for row,item in zip(rows,plan["rows"],strict=True):
        if len(chunk_fragments(row["text"],config))!=1:
            raise ValueError("PILOT_FRAGMENT_MODE_UNSUPPORTED")
        model_input,carrier=prepare_synth_text(row["text"],config,table,
            config["model"].get("sentinel",""),row_leadin(row),row["open_end"])
        seed=row.get("seed_override")
        if seed is None:
            seed=seed_for_chunk(row["hash"])
        if type(seed) is not int or not 0<=seed<2**63:
            raise ValueError("PILOT_SEED_INVALID")
        all_items.append(dict(id=row["id"],chunk_hash=row["hash"],chars=len(row["text"]),
            input_identity=voice_plan.digest([model_input,carrier]),
            seed=seed,source_anchor=item["source_anchor"],locked=bool(row.get("locked")),
            tags=sorted(risk_tags(row,item["source_anchor"],watch))))
    selected=choose(all_items,max_chunks,max_chars)
    available={t for x in all_items for t in x["tags"]}
    covered={t for x in selected for t in x["tags"]}
    return dict(policy=POLICY,source_section_sha256=plan["source_section_sha256"],
                manifest_identity_sha256=plan["baseline_manifest_sha256"],
                dictionary_sha256=plan["baseline_dictionary_sha256"],
                section_chunks=len(rows),selected=selected,
                selected_chars=sum(x["chars"] for x in selected),
                covered_tags=sorted(covered),uncovered_tags=sorted(available-covered),
                historical_not_found=sorted(HISTORICAL-{t.split(":",1)[1] for t in available
                                                         if t.startswith("historical:")}),
                historical_available=sum(t.startswith("historical:") for t in available),
                historical_covered=sum(t.startswith("historical:") for t in covered),
                max_chunks=max_chunks,max_chars=max_chars,
                quality_approved=False,render_authorized=False,production_authorized=False)


def run(section,tag,*,max_chunks=MAX_CHUNKS,max_chars=MAX_CHARS):
    require_gamebox()
    if not NAME.fullmatch(section) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",tag):
        raise ValueError("PILOT_ID_INVALID")
    if (os.environ.get("AUDIOBOOK_CONFIG") or os.environ.get("AUDIOBOOK_LOCK_HELD")
            or os.environ.get("AUDIOBOOK_DEVICE","cpu")!="cpu"):
        raise ValueError("PILOT_RUNTIME_OVERRIDE")
    service=gr.service_observation()
    if gr.service_state(service)["blockers"]:
        raise ValueError("PILOT_SERVICE_HOLD")
    with gd.diagnostic_lock(paths.OUT) as verify_lock:
        queue=queue_audit(paths.OUT/"queue")
        if any(queue.get(k,0) for k in gd.QUEUE_HOLDS):
            raise ValueError("PILOT_QUEUE_HOLD")
        queue_pin=gd.queue_snapshot(paths.OUT/"queue")
        from audiobook.__main__ import load_config,config_path
        sec=paths.OUT/"sections"/section
        manifest=sec/"manifest.jsonl"
        nn,slug=section.split("_",1)
        files=(config_path(),manifest,paths.TEXT/(section+".norm.txt"),
               paths.TEXT/"blocks"/(section+".blocks.json"))
        if (sec.is_symlink() or any(p.is_symlink() or not p.is_file() for p in files)):
            raise ValueError("PILOT_SOURCE_HOLD")
        pins=[sha256_file(p) for p in files]
        config=chunker.section_config(load_config(),section)
        if not voicecfg.latents_path(config).is_file():
            raise ValueError("PILOT_LATENTS_MISSING")
        table=pronounce.load_table()
        watch=probe.load_watch()
        result=build(chunker.load_units(nn,slug),chunker._read_manifest(manifest),
                     config,table,watch,max_chunks=max_chunks,max_chars=max_chars)
        if not result["selected"]:
            raise ValueError("PILOT_NO_CANDIDATES")
        # No model weights loaded: only local file/runtime identity inventory.
        context=gc.capture(config,1)
        verify_lock()
        if (pins!=[sha256_file(p) for p in files] or pronounce.load_table()!=table
                or probe.load_watch()!=watch or queue_audit(paths.OUT/"queue")!=queue
                or gd.queue_snapshot(paths.OUT/"queue")!=queue_pin
                or gr.service_observation()!=service):
            raise ValueError("PILOT_INPUT_CHANGED")
        result.update(section=section,manifest_file_sha256=pins[1],
                      context_sha256=context["context_sha256"],
                      model_revision=context["model_revision"],workers=1)
    # Private plan only. No path, source text or identifiers on stdout.
    parent=paths.OUT/"control_pilot"
    if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
        raise ValueError("PILOT_OUTPUT_HOLD")
    parent.mkdir(mode=0o700,exist_ok=True)
    dest=parent/(tag+".json")
    raw=json.dumps(result,ensure_ascii=False,sort_keys=True,indent=2).encode("utf-8")
    fd=os.open(dest,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    from audiobook.durability import sync_directory
    sync_directory(parent)
    return dict(state="plan_only",selected=len(result["selected"]),chars=result["selected_chars"],
                historical_available=result["historical_available"],
                historical_covered=result["historical_covered"],
                uncovered_tag_count=len(result["uncovered_tags"]),
                plan_sha256=hashlib.sha256(raw).hexdigest(),render_authorized=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--section",required=True)
    parser.add_argument("--tag",required=True)
    parser.add_argument("--max-chunks",type=int,default=MAX_CHUNKS)
    parser.add_argument("--max-chars",type=int,default=MAX_CHARS)
    args=parser.parse_args()
    try:
        result=run(args.section,args.tag,max_chunks=args.max_chunks,max_chars=args.max_chars)
    except (Exception,SystemExit):
        print(json.dumps(dict(state="hold",reason="LOCAL_PILOT_PLAN_FAILED",render_authorized=False)))
        return 2
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
