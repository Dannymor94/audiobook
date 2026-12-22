"""CPU-only CH1 manifest-derived Unicode preparation. Does not read voice,
model weights or local caches. Distinct from the original full-plan export.
Inputs: verified manifest JSONL + private overlay from CH1 preparation.
"""
import argparse, collections, hashlib, json, math, os, re
from pathlib import Path
ACUTE="\u0301"
VOWELS="аеёиоуыэюя"
WORD=re.compile(r"[А-Яа-яЁё]+")
WORD_MARKED=re.compile(r"[А-Яа-яЁё\u0301]+")
MANIFEST_PIN="99289c37c28e95a1fb24af19e959525f568a3e60a0e82e6012e15daf04c9a4ca"
OVERLAY_PIN="a3902cdad75b7cfd22d54edc9f0060e03e48a073e60761dde31a3df386709268"
PILOT_PIN="9423f0be32b995b5140cfa484d67e45a5001d0d7cda3eef8f4b6adbfde48b6aa"
CONTROL_IDS=("0001","0003","0012","0022","0071","0182")
# Fixed neutral carrier used by the existing chapter configuration.
NEUTRAL="Вот что важно понять."
NEUTRAL_MARKED="Вот что ва́жно поня́ть."
PROFILE={"model":"Qwen/Qwen3-TTS-12Hz-1.7B-Base","model_revision":"fd4b254389122332181a7c3db7f27e918eec64e3",
 "reference_sha256":"42e4a5433fec5d1361f001c8aaf66756c76c18e3347dbdf49c034f6270beb9e3",
 "transcript_sha256":"16e7a8102e2daf45c5ce44dfe259ba8d773806c72c77854d63146140dcb66977",
 "language":"ru","temperature":1.0,"section":"08_glava_1_zver_vnutri_nas_instinkty_eto_ne",
 "data_class":"private_author_material"}
def req(ok,code):
    if not ok:raise ValueError(code)
def encode(o):
    return json.dumps(o,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()
def sha(b):return hashlib.sha256(b).hexdigest()
def plain(s):return s.replace(ACUTE,"").casefold().replace("ё","е")
def vowel_count(s):return sum(c.lower() in VOWELS for c in s)
def marked_word(s):
    if "ё" in s.lower():
        return s.count(ACUTE)==0 and s.lower().count("ё")==1
    return s.count(ACUTE)==1 and s.index(ACUTE)>0 and s[s.index(ACUTE)-1].lower() in VOWELS
def prep_text(s):
    # Mirrors the pinned project's strip_quotes/ensure_terminal and sentinel
    # behavior. No global book-wide ё restoration: the exact overlay supplies
    # explicit contextual ё decisions, and original ё is preserved.
    t=s.translate(str.maketrans("","","«»“”„")).strip()
    if t and t[-1] not in ".!?…:;":t+="."
    if t and t[-1] not in ".!?…:;»\"":t+=" ."
    return t
def cap_for(text):
    # Same R6 length cap, counted without U+0301 so annotations don't bloat it.
    return max(1,math.ceil((3000+len(text.replace(ACUTE,""))*100)*1.5/1000*12))
def mark_body(source,rows,resolve):
    tokens={(x.start(),x.end()):x.group() for x in WORD.finditer(source)}
    expected={k for k,w in tokens.items() if vowel_count(w)>=2}
    edits=[];seen=set()
    for r in rows:
        k=(r["chunk_start"],r["chunk_end"])
        req(k not in seen and tokens.get(k)==r["word"],"MAP_SPAN")
        seen.add(k)
        target=r["target"]
        if target is None:
            req(resolve is not None,"UNRESOLVED_CONTEXT")
            target=resolve(r,source)
        req(isinstance(target,str) and plain(target)==plain(r["word"]) and
            WORD.fullmatch(target.replace(ACUTE,"")) and marked_word(target),"TARGET")
        req(all(c.lower()!="ё" or target.replace(ACUTE,"")[i].lower()=="ё"
                for i,c in enumerate(r["word"])),"YO_REMOVED")
        edits.append((*k,target))
    req(seen==expected,"MAP_COVERAGE")
    out=source
    for a,b,target in sorted(edits,reverse=True):out=out[:a]+target+out[b:]
    req(plain(out)==plain(source),"BODY_CHANGED")
    req(sum(marked_word(w) for w in WORD_MARKED.findall(out) if vowel_count(w)>=2)==len(expected),"BODY_STRESS_COVERAGE")
    return out,len(expected)
def mark_carrier(carrier,previous):
    if carrier is None:return None,"none"
    if carrier==NEUTRAL:return NEUTRAL_MARKED,"neutral"
    # Every context prefix must map to the exact word suffix of the previous
    # manifest row. No fuzzy search, no independent re-accenting of homographs.
    req(previous is not None and carrier.strip(),"CONTEXT_PREFIX")
    tokens=list(WORD.finditer(carrier));prior=WORD_MARKED.findall(previous)
    req(tokens and len(prior)>=len(tokens),"CONTEXT_LENGTH")
    suffix=prior[-len(tokens):]
    req([plain(x.group()) for x in tokens]==[plain(w) for w in suffix],"CONTEXT_SUFFIX")
    out=carrier
    for tok,target in reversed(list(zip(tokens,suffix))):
        word=tok.group()
        if word[0].isupper():target=target[0].upper()+target[1:]
        else:target=target[0].lower()+target[1:]
        req(all(c.lower()!="ё" or target.replace(ACUTE,"")[i].lower()=="ё" for i,c in enumerate(word)),"CARRIER_YO_REMOVED")
        out=out[:tok.start()]+target+out[tok.end():]
    req(plain(out)==plain(carrier),"CARRIER_CHANGED")
    req(all(marked_word(w) for w in WORD_MARKED.findall(out) if vowel_count(w)>=2),"CARRIER_STRESS_COVERAGE")
    return out,"previous"
def build(manifest_raw,overlay_raw,pilot_raw,resolve):
    req(sha(manifest_raw)==MANIFEST_PIN,"MANIFEST_SHA")
    req(sha(overlay_raw)==OVERLAY_PIN,"OVERLAY_SHA")
    req(sha(pilot_raw)==PILOT_PIN,"PILOT_SHA")
    m=[json.loads(line) for line in manifest_raw.splitlines() if line.strip()]
    o=json.loads(overlay_raw);p=json.loads(pilot_raw)
    req(len(m)==238 and len(o["occurrences"])==2380 and o["manifest_sha256"]==MANIFEST_PIN,"COUNTS")
    groups=collections.defaultdict(list)
    for r in o["occurrences"]:groups[r["chunk_id"]].append(r)
    req(set(groups)=={f"{n:04d}" for n in range(1,239)},"MAP_CHUNKS")
    req(all(p.get(k)==v for k,v in PROFILE.items()),"PROFILE")
    items=[];audit=[];prev=None
    for n,r in enumerate(m,1):
        id=f"{n:04d}"
        req(r["id"]==id and r["n"]==n and re.fullmatch(r"[a-f0-9]{40}",r["hash"]) and
            all(x["chunk_hash"]==r["hash"] for x in groups[id]),"ROW_ID")
        req(r["locked"] is False and type(r["pause_after_ms"])==int and 0<=r["pause_after_ms"]<=60000
            and type(r["open_end"]) is bool and type(r["cont"]) is bool,"ROW_FIELDS")
        source=r["text"];req(bool(source.strip()) and (r["leadin"] is None or isinstance(r["leadin"],str)),"TEXT")
        marked,count=mark_body(source,groups[id],resolve)
        carrier,kind=mark_carrier(r["leadin"],prev)
        body=prep_text(marked)
        inp=(carrier+" "+body) if carrier else body
        seed=r["seed_override"] if r["seed_override"] is not None else int(r["hash"][:8],16)
        req(type(seed)==int and 0<=seed<2**32,"SEED")
        item={"id":id,"n":n,"source_hash":r["hash"],"source_anchor":{"kind":"verified_manifest_row",
             "manifest_sha256":MANIFEST_PIN,"source_row_sha256":sha(encode(r)),
             "source_text_sha256":sha(source.encode())},
             "input":inp,"body":body,"carrier":carrier,"carrier_kind":kind,
             "seed":seed,"token_cap":cap_for(inp),"pause_after_ms":r["pause_after_ms"],
             "locked":r["locked"],"open_end":r["open_end"],"cont":r["cont"]}
        req(item["token_cap"]<=512,"TOKEN_CAP")
        item["input_sha256"]=sha(encode(item))
        items.append(item)
        audit.append({"id":id,"mapped_occurrences":count,"carrier_kind":kind,"cap":item["token_cap"],
                      "open_end":r["open_end"],"pause_after_ms":r["pause_after_ms"]})
        prev=marked
    req(sum(x["mapped_occurrences"] for x in audit)==2380,"FULL_COVERAGE")
    # Cross-check the original seven pilot rows (exact syntax/cap/seed+source identity,
    # including existing legacy case marks). The new Unicode body must retain words.
    for original in p["items"]:
        row=items[original["n"]-1]
        req(row["id"]==original["id"] and row["source_hash"]==original["source_hash"] and
            row["seed"]==original["seed"] and row["token_cap"]==original["token_cap"] and
            row["pause_after_ms"]==original["pause_after_ms"] and row["carrier"] is None and
            plain(row["input"])==plain(original["input"]),"PILOT_COMPATIBILITY")
    profile={**PROFILE,"dtype":"float16","attention":"sdpa","adapter_repo":"siriusfreak/qwen3-tts-12hz-1.7b-ru-stress-cf",
             "adapter_revision":"c16b3af3db3095120efc1ebb73f6522442bcb3b1"}
    plan={"schema":"ch1-manifest-production-plan-v1","manifest_sha256":MANIFEST_PIN,
          "overlay_sha256":OVERLAY_PIN,"pilot_sha256":PILOT_PIN,"profile":profile,
          "render_authorized":False,"acoustic_verified":False,"items":items}
    control=[r for r in items if r["id"] in CONTROL_IDS]
    req(tuple(x["id"] for x in control)==CONTROL_IDS and sum(x["token_cap"] for x in control)<=2160,"CONTROL_BUDGET")
    cp={"schema":"ch1-manifest-final-control-v1","production_plan_sha256":sha(encode(plan)),
         "manifest_sha256":MANIFEST_PIN,"profile":profile,"scope":"bounded_control_only",
         "items":control}
    report={"schema":"ch1-manifest-preparation-report-v1","manifest_sha256":MANIFEST_PIN,
            "production_plan_sha256":sha(encode(plan)),"control_plan_sha256":sha(encode(cp)),
            "rows":len(items),"mapped_occurrences":2380,"resolved_positions":2380,
            "carrier_rows":sum(x["carrier"] is not None for x in items),
            "carrier_kinds":dict(collections.Counter(x["carrier_kind"] for x in items)),
            "open_end_rows":sum(x["open_end"] for x in items),"locked_rows":sum(x["locked"] for x in items),
            "control_ids":list(CONTROL_IDS),"control_cap_total":sum(x["token_cap"] for x in control),
            "cap_total":sum(x["token_cap"] for x in items),"max_cap":max(x["token_cap"] for x in items),
            "source_plan_reconstructed":True,"original_full_plan_byte_identity_claimed":False,
            "pilot_comparisons_passed":len(p["items"]),"acoustic_verified":False,"render_authorized":False,
            "rows_detail":audit}
    return plan,cp,report
def write_new(p,b):
    with os.fdopen(os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as f:f.write(b)
def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("manifest",type=Path);a.add_argument("overlay",type=Path)
    a.add_argument("pilot",type=Path);a.add_argument("context_decisions",type=Path);a.add_argument("output",type=Path)
    ns=a.parse_args();dec=json.loads(ns.context_decisions.read_bytes())
    # Private decision bound to exact manifest, chunk ID + start and original source word.
    req(dec.get("manifest_sha256")==MANIFEST_PIN,"CONTEXT_DECISION_PIN")
    used=set()
    def resolve(row,source):
        key=f'{row["chunk_id"]}:{row["chunk_start"]}'
        v=dec["decisions"].get(key)
        req(v is not None and v["word"]==row["word"] and sha(source.encode())==v["source_text_sha256"],"CONTEXT_DECISION")
        used.add(key);return v["target"]
    plan,control,report=build(ns.manifest.read_bytes(),ns.overlay.read_bytes(),ns.pilot.read_bytes(),resolve)
    req(used==set(dec["decisions"]),"EXTRA_CONTEXT_DECISIONS")
    ns.output.mkdir(mode=0o700,parents=False,exist_ok=False)
    for name,obj in [("ch1-production-plan.private.json",plan),("ch1-final-control.private.json",control),("report.json",report)]:
        write_new(ns.output/name,encode(obj))
    print(json.dumps({k:v for k,v in report.items() if k!="rows_detail"},ensure_ascii=False,indent=2))
if __name__=="__main__":main()
