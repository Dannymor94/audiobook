"""Human stress regression: exact prior audio identities, not new audio approval."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re

SHA=re.compile(r"[0-9a-f]{64}")
LABELS={"correct","wrong"}
PREDICTIONS=LABELS|{"abstain"}


def index_fixture(fixture):
    if (fixture.get("policy")!="frozen-human-stress-v1"
            or fixture.get("scope")!="public_synthetic_research_only"):
        raise ValueError("INVALID_HUMAN_FIXTURE")
    result={}
    for source in fixture["sources"]:
        for row in source["rows"]:
            raw=row["raw_rating"]
            key=(source["test"],source["run"],row["sample"])
            label=raw.get("stress",raw.get("rating"))
            expected_sample=str(raw["id"]) if "id" in raw else f"{raw['group']}-{raw['label']}"
            if (key in result or type(source["run"]) is not int or expected_sample!=row["sample"]
                    or not SHA.fullmatch(row["sha256"]) or row["sha256"]!=raw.get("sha256",raw.get("audio_sha256"))
                    or label not in LABELS or row["adjudication"] not in ("ambiguous","unambiguous")
                    or raw.get("lexical") not in (None,*LABELS)):
                raise ValueError("INVALID_HUMAN_RATING")
            result[key]=(row,label)
    if not result:
        raise ValueError("EMPTY_HUMAN_FIXTURE")
    return result


def summarize(fixture):
    rows=index_fixture(fixture)
    raw=Counter(label for _,label in rows.values())
    binary=Counter(label for row,label in rows.values() if row["adjudication"]=="unambiguous")
    return dict(ratings=len(rows),unique_audio=len({r["sha256"] for r,_ in rows.values()}),
                raw_stress=dict(raw),binary_stress=dict(binary),
                ambiguous=len(rows)-sum(binary.values()),
                lexical_human_rated=sum("lexical" in r["raw_rating"] for r,_ in rows.values()),
                asr_disagrees_human_lexical_correct=sum(r["raw_rating"].get("lexical")=="correct"
                    and r.get("asr_exact") is False for r,_ in rows.values()),
                production_authorized=False)


def compare(fixture,predictions):
    """Predictions classify the same exact bytes, never reuse labels for new takes.

    Inference must be blind to expected labels; this function cannot establish
    inference independence or validate actual audio bytes.
    """
    refs=index_fixture(fixture)
    seen=set()
    counts=Counter()
    for p in predictions:
        key=(p["test"],p["run"],p["sample"])
        if key in seen or key not in refs or p.get("prediction") not in PREDICTIONS:
            raise ValueError("INVALID_PREDICTION_IDENTITY")
        row,human=refs[key]
        if p.get("sha256")!=row["sha256"]:
            raise ValueError("PREDICTION_AUDIO_MISMATCH")
        seen.add(key)
        if row["adjudication"]=="ambiguous":
            counts["ambiguous_excluded"]+=1
        elif p["prediction"]=="abstain":
            counts["abstained"]+=1
        elif human=="wrong" and p["prediction"]=="correct":
            counts["missed_human_defect"]+=1
        elif human=="correct" and p["prediction"]=="wrong":
            counts["false_alarm"]+=1
        else:
            counts["agreement"]+=1
    required={key for key,(row,_) in refs.items() if row["adjudication"]=="unambiguous"}
    missing=len(required-seen)
    return dict(counts=dict(counts),binary_required=len(required),binary_missing=missing,
                coverage_complete=missing==0,
                detector_regression_clear=missing==0 and not any(counts[k] for k in
                    ("abstained","missed_human_defect","false_alarm")),
                automatic_acceptance=False,production_authorized=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture",required=True,type=Path)
    parser.add_argument("--predictions",type=Path)
    args=parser.parse_args()
    fixture=json.loads(args.fixture.read_text(encoding="utf-8"))
    report=summarize(fixture) if args.predictions is None else compare(
        fixture,json.loads(args.predictions.read_text(encoding="utf-8")))
    print(json.dumps(report,indent=2))
    return 0 if args.predictions is None or report["detector_regression_clear"] else 2


if __name__=="__main__":
    raise SystemExit(main())
