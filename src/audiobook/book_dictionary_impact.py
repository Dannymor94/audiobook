"""Whole-book dictionary impact, read-only and local. No TTS or application."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

from audiobook import book_readiness as br, chunker, paths, pronounce, voice_plan
from audiobook.production_inventory import wav_valid, sha256_file, SHA256
from audiobook.render_transaction import has_row_evidence
from audiobook.gamebox import require_gamebox
from audiobook.gamebox_diagnostic import diagnostic_lock, queue_snapshot, QUEUE_HOLDS, Hold
from audiobook.recovery_audit import queue_audit


def classify(plan, old, chunks):
    """Distinguish estimated synthesis impact from existing audio safety."""
    counts=Counter()
    for item,row in zip(plan["rows"],old,strict=True):
        if item["id"]!=row["id"]:
            raise ValueError("IMPACT_ID_MISMATCH")
        wav=chunks/(row["id"]+".wav")
        action=item["action"]
        present=wav.exists() or wav.is_symlink()
        if action=="blocked_hash_gap":
            state="hash_gap_hold"
        elif item["hash_changed"]:
            if row.get("locked"):
                state="locked_change_hold"
            elif has_row_evidence(row,chunks):
                state="transaction_change_hold"
            elif present:
                state="new_candidate_preserve_existing"
            else:
                state="changed_missing_candidate"
        elif has_row_evidence(row,chunks):
            # Whole-context fingerprint includes dictionary bytes; do not claim
            # that an unchanged chunk hash alone transfers transaction provenance.
            state="transaction_context_review"
        elif row.get("locked"):
            approved=row.get("approved_wav_sha256")
            state=("unchanged_locked_verified" if isinstance(approved,str)
                   and SHA256.fullmatch(approved) and wav_valid(wav,row.get("duration_ms"))
                   and sha256_file(wav)==approved else "locked_audio_hold")
        elif row.get("status")=="done" and row.get("seed_provenance")!="unknown" and wav_valid(wav,row.get("duration_ms")):
            state="unchanged_audio_candidate"
        elif present or row.get("status") in ("manual","qc_fail","dup"):
            state="existing_review"
        else:
            state="missing_audio_candidate"
        counts[state]+=1
    return dict(counts)


def run(config,expected_sections,rules):
    expected=br.validate_expected_sections(expected_sections)
    rules=voice_plan.validate_rules(rules)
    if not rules:
        raise ValueError("EMPTY_CANDIDATE_RULES")
    report=dict(policy="book-dictionary-impact-v1",sections_expected=len(expected),
                sections_checked=0,sections=[],counts={},impact_complete=False,
                application_authorized=False,render_authorized=False)
    require_gamebox()
    with diagnostic_lock(paths.OUT) as verify_lock:
        queue=queue_audit(paths.OUT/"queue")
        if any(queue.get(k,0) for k in QUEUE_HOLDS):
            raise Hold("QUEUE_REVIEW_REQUIRED")
        before=queue_snapshot(paths.OUT/"queue")
        table=pronounce.load_table()
        names=set()
        for p in paths.TEXT.glob("[0-9][0-9]_*.txt"):
            names.add(p.name.removesuffix(".txt").removesuffix(".norm").removesuffix(".acc"))
        for p in (paths.TEXT/"blocks").glob("*.blocks.json"):
            names.add(p.name.removesuffix(".blocks.json"))
        if names!=expected:
            report.update(missing_sections=len(expected-names),unexpected_sections=len(names-expected))
            return report
        totals=Counter()
        hits=Counter()
        frozen=[]
        for name in sorted(expected):
            result={"index":name[:2],"state":"hold"}
            report["sections"].append(result)
            sec=paths.OUT/"sections"/name
            chunks=sec/"chunks"
            manifest=sec/"manifest.jsonl"
            norm=paths.TEXT/(name+".norm.txt")
            blocks=paths.TEXT/"blocks"/(name+".blocks.json")
            inputs=(manifest,norm,blocks)
            try:
                if (sec.is_symlink() or chunks.is_symlink()
                        or any(p.is_symlink() or not p.is_file() for p in inputs)):
                    raise ValueError("INVALID_IMPACT_INPUT")
                snapshots=[sha256_file(p) for p in inputs]
                nn,slug=name.split("_",1)
                cfg=chunker.section_config(config,name)
                old=chunker._read_manifest(manifest)
                plan=voice_plan.plan_section(chunker.load_units(nn,slug),old,cfg,table,rules=rules)
                counts=classify(plan,old,chunks)
                if snapshots!=[sha256_file(p) for p in inputs]:
                    raise ValueError("IMPACT_INPUT_CHANGED")
                frozen.append((inputs,snapshots))
                totals.update(counts)
                hits.update({r["key"]:r["hits_including_carrier"] for r in plan["candidate_rule_hits"]})
                result.update(state="checked",counts=counts,actions=plan["counts"],
                              locked_hash_changes=plan["locked_hash_changes"])
                report["sections_checked"]+=1
            except (OSError,ValueError,TypeError,KeyError,IndexError,SystemExit):
                result["reason"]="SECTION_INPUT_OR_PLAN_HOLD"
        verify_lock()
        if (queue_audit(paths.OUT/"queue")!=queue or queue_snapshot(paths.OUT/"queue")!=before
                or pronounce.load_table()!=table
                or any([sha256_file(p) for p in inputs]!=digests for inputs,digests in frozen)):
            raise Hold("IMPACT_INPUT_CHANGED")
        report.update(counts=dict(totals),rules_with_hits=sum(v>0 for v in hits.values()),
                      rules_without_hits=len(rules)-sum(v>0 for v in hits.values()))
    report["impact_complete"]=report["sections_checked"]==len(expected)
    # Scope is dictionary proposals only. No source edits, migration or quality verdict.
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-sections-file",type=Path,required=True)
    parser.add_argument("--expected-sections-sha256",required=True)
    parser.add_argument("--rules-file",type=Path,required=True)
    args=parser.parse_args()
    try:
        from audiobook.__main__ import load_config
        expected=br.read_expected_sections(args.expected_sections_file,args.expected_sections_sha256)
        if args.rules_file.is_symlink() or not args.rules_file.is_file():
            raise ValueError("INVALID_RULES_FILE")
        rules=json.loads(args.rules_file.read_text(encoding="utf-8"),
                         object_pairs_hook=voice_plan._unique_object)
        result=run(load_config(),expected,rules)
    except (Exception,SystemExit):
        print(json.dumps({"state":"hold","reason":"LOCAL_IMPACT_CHECK_FAILED",
                          "application_authorized":False,"render_authorized":False}))
        return 2
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result["impact_complete"] else 2


if __name__=="__main__":
    raise SystemExit(main())
