"""Offline R5/LoRA chapter preparation; no synthesis, upload or mutation of any input.
Usage: python3 prepare_ch1_unicode.py FULL_PLAN.json PRIVATE_OVERLAY.json OUTPUT_DIR
       python3 prepare_ch1_unicode.py PILOT.json PRIVATE_OVERLAY.json OUTPUT_DIR --pilot-only
Output deliberately NOT render-authorized. A separate renderer is required.
"""
import argparse
import collections
import hashlib
import json
import os
import re
from pathlib import Path

ACUTE="\u0301"
VOWELS="аеёиоуыэюя"
WORD=re.compile(r"[А-Яа-яЁё]+")
HEX=re.compile(r"[0-9a-f]{64}")
LINK_PIN="25852f1844aecac975153b076b0c20af5f26ecad8e71c89ed6e4b8cae133d314"
SOURCE_PIN="302ec082901a4fe9b828fb664f3ab1b2b4b50de88a6139a7ed327faeca1e5442"
MANIFEST_PIN="99289c37c28e95a1fb24af19e959525f568a3e60a0e82e6012e15daf04c9a4ca"
PILOT_PIN="9423f0be32b995b5140cfa484d67e45a5001d0d7cda3eef8f4b6adbfde48b6aa"
OVERLAY_PIN="a3902cdad75b7cfd22d54edc9f0060e03e48a073e60761dde31a3df386709268"
CONTROL_IDS=("0003","0012","0022","0037","0135","0147","0163")
PROFILE={"section":"08_glava_1_zver_vnutri_nas_instinkty_eto_ne",
 "model":"Qwen/Qwen3-TTS-12Hz-1.7B-Base",
 "model_revision":"fd4b254389122332181a7c3db7f27e918eec64e3",
 "reference_sha256":"42e4a5433fec5d1361f001c8aaf66756c76c18e3347dbdf49c034f6270beb9e3",
 "transcript_sha256":"16e7a8102e2daf45c5ce44dfe259ba8d773806c72c77854d63146140dcb66977",
 "temperature":1.0,"data_class":"private_author_material"}
def require(ok,code):
    if not ok: raise ValueError(code)
def encode(o):
    return json.dumps(o,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")
def sha(b):return hashlib.sha256(b).hexdigest()
def plain(s):return s.replace(ACUTE,"").casefold().replace("ё","е")
def validate_target(target,word):
    require(target is None or isinstance(target,str) and plain(target)==plain(word),"OVERLAY_LEXICAL_CHANGE")
    if target is None:return
    require(target.count(ACUTE)==1 and "ё" not in target.lower() and
            target.index(ACUTE)>0 and target[target.index(ACUTE)-1].lower() in VOWELS
            or target.count(ACUTE)==0 and target.lower().count("ё")==1,"OVERLAY_STRESS")
    require(WORD.fullmatch(target.replace(ACUTE,"")) is not None,"OVERLAY_TARGET")
def load_overlay(raw):
    require(sha(raw)==OVERLAY_PIN,"OVERLAY_SHA")
    o=json.loads(raw)
    require(o.get("schema")=="ch1-production-stress-overlay-v1" and o["linked_sha256"]==LINK_PIN and
            o["source_plan_sha256"]==SOURCE_PIN and o["manifest_sha256"]==MANIFEST_PIN,"OVERLAY_IDENTITY")
    require(o["section"]==PROFILE["section"] and all(o["model_profile"].get(k)==v for k,v in PROFILE.items()),"OVERLAY_PROFILE")
    rows=o["occurrences"];require(len(rows)==2380,"OVERLAY_COUNT")
    grouped=collections.defaultdict(list)
    for r in rows:
        a,b=r["chunk_start"],r["chunk_end"]
        require(type(a)==int and type(b)==int and 0<=a<b and b-a==len(r["word"]) and WORD.fullmatch(r["word"]),"OVERLAY_SPAN")
        require(re.fullmatch(r"[a-f0-9]{40}",r["chunk_hash"]) and r["status"] in ("auto","unresolved"),"OVERLAY_ROW")
        validate_target(r["target"],r["word"]);grouped[r["chunk_id"]].append(r)
    require(set(grouped)=={f"{n:04d}" for n in range(1,239)},"OVERLAY_CHUNKS")
    for rs in grouped.values():
        rs.sort(key=lambda r:r["chunk_start"])
        require(len({r["chunk_hash"] for r in rs})==1 and all(a["chunk_end"]<=b["chunk_start"] for a,b in zip(rs,rs[1:])),"OVERLAY_OVERLAP")
    return o,grouped
def validate_plan(raw,pilot):
    require(sha(raw)==(PILOT_PIN if pilot else SOURCE_PIN),"SOURCE_PLAN_SHA")
    p=json.loads(raw)
    require(p.get("schema")==("kaggle-ch1-r6-pilot-v1" if pilot else "kaggle-chapter-plan-v1"),"PLAN_SCHEMA")
    require(all(p.get(k)==v for k,v in PROFILE.items()) and p["language"] in ("ru","Russian","russian"),"PLAN_PROFILE")
    require((p["source_plan_sha256"]==SOURCE_PIN if pilot else p["manifest_sha256"]==MANIFEST_PIN),"PLAN_MANIFEST")
    expected=CONTROL_IDS if pilot else tuple(f"{n:04d}" for n in range(1,239))
    require(tuple(i["id"] for i in p["items"])==expected,"PLAN_ORDER")
    for i in p["items"]:
        body=dict(i);pin=body.pop("input_sha256",None)
        require(pin==sha(encode(body)) and i["n"]==int(i["id"]),"PLAN_ITEM_SHA")
        require(type(i["seed"])==int and 0<=i["seed"]<2**32 and type(i["token_cap"])==int and i["token_cap"]>0
                and type(i["pause_after_ms"])==int and 0<=i["pause_after_ms"]<=60000,"ITEM_PARAMS")
    return p
def transform(item, rows):
    """Absolute per-occurrence spans only, no fuzzy matching or shifting."""
    text=item["input"]
    require(all(r["chunk_hash"]==item["source_hash"] for r in rows),"CHUNK_HASH")
    # Existing acute marks are stripped for span checking but not silently removed:
    # if present in input, raw prepared offsets must be independently re-established.
    if ACUTE in text: raise ValueError("PREEXISTING_ACUTE_REVIEW")
    tokens={(m.start(),m.end()):m.group() for m in WORD.finditer(text)}
    edits=[]; reasons=collections.Counter(); unmatched=[]
    for r in rows:
        a,b=r["chunk_start"],r["chunk_end"]
        actual=tokens.get((a,b))
        if actual is None or plain(actual)!=plain(r["word"]):
            unmatched.append((a,b));continue
        if actual.isupper() and not r["word"].isupper():
            unmatched.append((a,b));continue
        if any(c.isupper() for c in actual[1:]) and (sum(c.isupper() for c in actual[1:])!=1 or
                next(c for c in actual[1:] if c.isupper()).lower() not in VOWELS):
            unmatched.append((a,b));continue
        target=r["target"]
        if target is None:
            reasons["unresolved"]+=1;continue
        # Keep prepared sentence capitalization. Do not remove any existing ё.
        if any(c.lower()=="ё" and target.replace(ACUTE,"")[idx].lower()!="ё" for idx,c in enumerate(actual)):
            unmatched.append((a,b));continue
        target=(target[0].upper() if actual[0].isupper() else target[0].lower())+target[1:]
        edits.append((a,b,target));reasons[r["decision"]]+=1
    if unmatched:raise ValueError("SOURCE_SPAN_MISMATCH")
    covered={(r["chunk_start"],r["chunk_end"]) for r in rows}
    unlinked=[(a,b) for (a,b),word in tokens.items() if sum(c.lower() in VOWELS for c in word)>=2 and (a,b) not in covered]
    result=text
    for a,b,target in reversed(edits):
        result=result[:a]+target+result[b:]
    require(plain(result)==plain(text),"RESULT_LEXICAL_CHANGE")
    candidate={**item,"input":result};candidate.pop("input_sha256")
    candidate["input_sha256"]=sha(encode(candidate))
    return candidate,{"mapped":len(rows),"applied":len(edits),"unresolved":reasons["unresolved"],
                      "unlinked_multivowel":len(unlinked),"changed":result!=text}
def prepare(raw,overlay_raw,pilot=False):
    p=validate_plan(raw,pilot)
    overlay,groups=load_overlay(overlay_raw)
    out=[]; audits=[]
    for item in p["items"]:
        flags=[]
        if item.get("carrier") is not None:flags.append("CARRIER_TRIM_REQUIRED")
        if item.get("locked") is not False:flags.append("LOCKED_TAKE_REQUIRED")
        if item["token_cap"]>512:flags.append("CAP_REVIEW_REQUIRED")
        candidate=None;metrics={"mapped":len(groups[item["id"]])}
        try:
            candidate,metrics=transform(item,groups[item["id"]])
            if metrics["unresolved"]:flags.append("CONTEXT_REVIEW_REQUIRED")
            if metrics["unlinked_multivowel"]:flags.append("UNLINKED_WORD_REVIEW")
        except ValueError as ex: flags.append(str(ex))
        # Neither locked material nor carrier rows can be automatically promoted.
        out.append({"id":item["id"],"original":item,"candidate":candidate,"flags":flags})
        audits.append({"id":item["id"],"flags":flags,**metrics})
    report={"schema":"ch1-production-preparation-report-v1","scope":"control_only" if pilot else "full_chapter",
       "source_sha256":sha(raw),"overlay_sha256":sha(overlay_raw),"rows":len(out),
       "candidate_rows":sum(r["candidate"] is not None for r in out),
       "rows_requiring_review":sum(bool(r["flags"]) for r in out),
       "flags":dict(collections.Counter(f for r in out for f in r["flags"])),
       "mapped":sum(r["mapped"] for r in audits),"applied":sum(r.get("applied",0) for r in audits),
       "unlinked_multivowel":sum(r.get("unlinked_multivowel",0) for r in audits),"acoustic_verified":False,
       "render_authorized":False,"rows_detail":audits}
    payload={"schema":"ch1-unicode-production-candidate-v1","scope":report["scope"],
       "source_sha256":sha(raw),"overlay_sha256":sha(overlay_raw),
       "profile":{k:p[k] for k in (*PROFILE,"language")},"render_authorized":False,"rows":out}
    return payload,report
def write_new(path,b):
    with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as f:f.write(b)
def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("plan",type=Path);a.add_argument("overlay",type=Path);a.add_argument("output",type=Path)
    a.add_argument("--pilot-only",action="store_true");args=a.parse_args()
    payload,report=prepare(args.plan.read_bytes(),args.overlay.read_bytes(),args.pilot_only)
    args.output.mkdir(mode=0o700,parents=False,exist_ok=False)
    write_new(args.output/"candidate.private.json",encode(payload))
    write_new(args.output/"report.json",encode(report))
    print(json.dumps({k:v for k,v in report.items() if k!="rows_detail"},ensure_ascii=False,indent=2))
if __name__=="__main__":main()
