"""Local-only chapter preparation. No networking, model loading or upload."""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path

def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024*1024),b""):
            h.update(block)
    return h.hexdigest()

def encode(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")

def check_rows(rows):
    if not rows or len(rows)>5000:
        raise ValueError("SECTION_SIZE")
    for n,r in enumerate(rows,1):
        if r["id"]!=f"{n:04d}" or r["n"]!=n or not re.fullmatch(r"[a-f0-9]{40}",r["hash"]):
            raise ValueError("ROW_IDENTITY")
        if type(r["pause_after_ms"]) is not int or not 0<=r["pause_after_ms"]<=60000:
            raise ValueError("PAUSE_RANGE")
        if r.get("seed_override") is not None and (type(r["seed_override"]) is not int or not 0<=r["seed_override"]<2**32):
            raise ValueError("SEED_RANGE")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--section",required=True,help="Exact independently verified chapter-1 section ID")
    p.add_argument("--tag",required=True)
    a=p.parse_args()
    if not re.fullmatch(r"[0-9]{2}_[A-Za-z0-9_-]+",a.section) or not re.fullmatch(r"[A-Za-z0-9_-]{1,48}",a.tag):
        raise ValueError("IDENTITY")
    if os.environ.get("AUDIOBOOK_CONFIG") or os.environ.get("AUDIOBOOK_LOCK_HELD"):
        raise ValueError("RUNTIME_OVERRIDE")
    os.environ["HF_HUB_OFFLINE"]="1"
    os.environ["TRANSFORMERS_OFFLINE"]="1"
    from audiobook import paths, chunker, pronounce, voicecfg, voice_plan, synth
    from audiobook.__main__ import load_config,config_path
    config=chunker.section_config(load_config(),a.section)
    if voicecfg.variant(config)!="1.7B" or voicecfg.quantize(config)!="none":
        raise ValueError("MODEL_PROFILE")
    if config.get("model",{}).get("speed",1.0)!=1.0 or config.get("pauses_ms",{}).get("enum_pause_ms"):
        raise ValueError("UNSUPPORTED_SETTINGS")
    # Require explicit local HF ref rather than selecting an arbitrary snapshot.
    hub=voicecfg.hub_dir("1.7B")
    hfref=hub/"refs"/"main"
    revision=hfref.read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"[a-f0-9]{40}",revision) or not (hub/"snapshots"/revision).is_dir():
        raise ValueError("MODEL_REVISION_UNVERIFIED")
    sec=paths.OUT/"sections"/a.section
    manifest=sec/"manifest.jsonl"
    ref=paths.ROOT/config["reference"]["path"]
    transcript=paths.ROOT/config["reference"]["ref_text_path"]
    lat=voicecfg.latents_path(config)
    tracked=[config_path(),manifest,paths.TEXT/(a.section+".norm.txt"),
        paths.TEXT/"blocks"/(a.section+".blocks.json"),paths.TEXT/"pronounce.yaml",ref,transcript,lat,hfref]
    if any(not x.is_file() or x.is_symlink() for x in tracked):
        raise ValueError("LOCAL_INPUT_MISSING")
    if any(not x.resolve().is_relative_to(paths.ROOT.resolve()) for x in tracked):
        raise ValueError("INPUT_OUTSIDE_ROOT")
    pins=[sha(x) for x in tracked]
    nn,slug=a.section.split("_",1)
    units=chunker.load_units(nn,slug)
    rows=chunker._read_manifest(manifest)
    check_rows(rows)
    table=pronounce.load_table()
    evidence=voice_plan.plan_section(units,rows,config,table)
    if evidence["blocked"]:
        raise ValueError("HASH_GAP")
    cap=synth.cap_params(config)
    if cap is None:
        raise ValueError("TOKEN_CAP_REQUIRED")
    items=[]
    for row,anchor in zip(rows,evidence["rows"],strict=True):
        prepared,carrier=synth.prepare_synth_text(row["text"],config,table,
            config["model"].get("sentinel",""),synth.row_leadin(row),row["open_end"])
        seed=row.get("seed_override")
        if seed is None: seed=synth.seed_for_chunk(row["hash"])
        item={"id":row["id"],"n":row["n"],"source_hash":row["hash"],
            "input":prepared,"carrier":carrier,"source_anchor":anchor["source_anchor"],
            "seed":seed,"token_cap":synth.max_tokens_for_text(prepared,**cap),
            "pause_after_ms":row["pause_after_ms"],"locked":bool(row.get("locked"))}
        item["input_sha256"]=hashlib.sha256(encode(item)).hexdigest()
        items.append(item)
    if pins!=[sha(x) for x in tracked]:
        raise ValueError("INPUT_CHANGED")
    result={"schema":"kaggle-chapter-plan-v1","section":a.section,"data_class":"private_author_material",
        "upload_authorized":False,"render_authorized":False,"baseline":"b881c6a405ccfdbaa4636f36f74d8a5345ff8993",
        "model":"Qwen/Qwen3-TTS-12Hz-1.7B-Base","model_revision":revision,
        "baseline_dtype":"float32","cloud_dtype_unapproved":True,
        "temperature":config["model"]["temperature"],"language":config["model"]["language"],
        "manifest_sha256":pins[1],"config_sha256":pins[0],"dictionary_sha256":pins[4],
        "reference_sha256":pins[5],"transcript_sha256":pins[6],"latents_sha256":pins[7],
        "source_section_sha256":evidence["source_section_sha256"],"items":items}
    data=encode(result)
    parent=paths.OUT/"kaggle_chapter_plans"
    if paths.OUT.is_symlink() or parent.is_symlink():
        raise ValueError("OUTPUT_PATH")
    parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    dest=parent/(a.tag+".json")
    fd=os.open(dest,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"wb") as stream:
        stream.write(data);stream.flush();os.fsync(stream.fileno())
    print(json.dumps({"state":"LOCAL_PLAN_ONLY","rows":len(items),"carrier_rows":sum(bool(i["carrier"]) for i in items),
        "locked_rows":sum(i["locked"] for i in items),"plan_sha256":hashlib.sha256(data).hexdigest(),
        "upload_authorized":False,"render_authorized":False},sort_keys=True))

if __name__=="__main__":
    try: main()
    except (Exception,SystemExit) as e:
        print("PLAN_HOLD",type(e).__name__)
        raise SystemExit(2) from None
