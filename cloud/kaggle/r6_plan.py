"""Select bounded carrier-free CH1 pilot from the existing local plan."""
import argparse
import hashlib
import json
import re
from pathlib import Path

MODEL = "Qwen/Qwen3-TTS-12Hz-1.7B-Base"
REVISION = "fd4b254389122332181a7c3db7f27e918eec64e3"
WAV_SHA = "42e4a5433fec5d1361f001c8aaf66756c76c18e3347dbdf49c034f6270beb9e3"
TXT_SHA = "16e7a8102e2daf45c5ce44dfe259ba8d773806c72c77854d63146140dcb66977"
SECTION = "08_glava_1_zver_vnutri_nas_instinkty_eto_ne"

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")

def digest(data):
    return hashlib.sha256(data).hexdigest()

def validate_item(item):
    body = dict(item)
    pin = body.pop("input_sha256", None)
    if pin != digest(canonical(body)):
        raise ValueError("ITEM_SHA")
    if type(item["n"]) is not int or item["id"] != f'{item["n"]:04d}':
        raise ValueError("ITEM_ID")
    if not re.fullmatch("[0-9a-f]{40}", item["source_hash"]):
        raise ValueError("SOURCE_HASH")
    if not isinstance(item["input"], str) or not item["input"].strip():
        raise ValueError("INPUT_TEXT")
    if type(item["seed"]) is not int or not 0 <= item["seed"] < 2**32:
        raise ValueError("SEED")
    if type(item["token_cap"]) is not int or item["token_cap"] < 1:
        raise ValueError("CAP")

def validate_profile(plan):
    expected = {"section": SECTION, "model": MODEL, "model_revision": REVISION,
                "reference_sha256": WAV_SHA, "transcript_sha256": TXT_SHA,
                "temperature": 1.0, "data_class": "private_author_material"}
    if any(plan.get(k) != v for k, v in expected.items()) or plan.get("language") not in ("ru", "Russian", "russian"):
        raise ValueError("PLAN_PROFILE")

def validate_pilot(plan):
    validate_profile(plan)
    if plan.get("schema") != "kaggle-ch1-r6-pilot-v1" or not re.fullmatch("[0-9a-f]{64}", plan["source_plan_sha256"]):
        raise ValueError("PILOT_SCHEMA")
    items = plan["items"]
    if not 2 <= len(items) <= 12 or len({i["id"] for i in items}) != len(items):
        raise ValueError("PILOT_COUNT")
    for item in items:
        validate_item(item)
        if item.get("carrier") is not None or item.get("locked") is not False or item["token_cap"] > 512:
            raise ValueError("PILOT_CARRIER_LOCK_OR_CAP")
    if sum(len(i["input"]) for i in items) > 1200 or sum(i["token_cap"] for i in items) > 2160:
        raise ValueError("PILOT_BUDGET")
    if [i["n"] for i in items] != sorted(i["n"] for i in items):
        raise ValueError("PILOT_ORDER")
    return items

def select(raw):
    source = json.loads(raw)
    validate_profile(source)
    if source.get("schema") != "kaggle-chapter-plan-v1":
        raise ValueError("SOURCE_SCHEMA")
    items = []
    for item in source["items"]:
        validate_item(item)
        if item.get("carrier") is not None or item.get("locked") is not False or item["token_cap"] > 512:
            continue
        if sum(len(i["input"]) for i in items) + len(item["input"]) > 1200:
            continue
        if sum(i["token_cap"] for i in items) + item["token_cap"] > 2160:
            continue
        items.append(item)
        if len(items) == 12:
            break
    pilot = {k: source[k] for k in ("section", "model", "model_revision", "reference_sha256",
             "transcript_sha256", "temperature", "language", "data_class")}
    pilot.update(schema="kaggle-ch1-r6-pilot-v1", source_plan_sha256=digest(raw), items=items)
    validate_pilot(pilot)
    return pilot

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    data = canonical(select(args.source.read_bytes()))
    with args.output.open("xb") as target:
        target.write(data)
    print("R6_PILOT_SHA256", digest(data), "rows", len(json.loads(data)["items"]))

if __name__ == "__main__":
    main()
