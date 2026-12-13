"""Read-only pronunciation coverage of exact prepared and carrier-padded inputs.

Research only. Counts are text evidence, not acoustic or normative approval.
No model loading, auto-case replacement, manuscript modification or synthesis.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import re
from pathlib import Path

from audiobook import chunker, leadin, pronounce, voicecfg
from audiobook.production_inventory import sha256_file

WORD=re.compile(r"[А-Яа-яЁё]+")
POLICY="quality-preflight-a-v1"


def audit_rows(rows,config,table,watch):
    """Use stored carrier and open_end, and the exact one-pass respell matcher."""
    from audiobook.synth import prepare_synth_text, row_leadin
    pat=pronounce.build_pattern(table)
    folded={}
    for key in table:
        if WORD.fullmatch(key):
            folded.setdefault(key.lower(),set()).add(key)
    counts=Counter({key:0 for key in (
        "chunks","carrier_chunks","model_input_changed","body_matches_without_carrier",
        "carrier_only_matches","cross_boundary_matches","actual_body_matches",
        "input_changed_without_body_change","compound_components","watch_occurrences",
        "watch_with_rule","watch_without_rule","case_variant_without_rule")})
    for row in rows:
        counts["chunks"]+=1
        body=voicecfg.prepare_text(row["text"],config,row["open_end"])
        phrase=row_leadin(row)
        if phrase is leadin.AUTO:
            phrase=leadin.fires(body,config)
        padded=leadin.pad(body,phrase) if phrase else body
        boundary=len(phrase)+1 if phrase else 0
        actual,carrier=prepare_synth_text(row["text"],config,table,
            config["model"].get("sentinel",""),row_leadin(row),row["open_end"])
        empty,_=prepare_synth_text(row["text"],config,{},
            config["model"].get("sentinel",""),row_leadin(row),row["open_end"])
        counts["carrier_chunks"]+=int(bool(carrier))
        counts["model_input_changed"]+=int(actual!=empty)
        body_hits=list(pat.finditer(body)) if pat else []
        hits=list(pat.finditer(padded)) if pat else []
        counts["body_matches_without_carrier"]+=len(body_hits)
        body_spans=[]
        for m in hits:
            if m.end()<=boundary:
                counts["carrier_only_matches"]+=1
            elif m.start()<boundary:
                counts["cross_boundary_matches"]+=1
                body_spans.append((0,m.end()-boundary))
            else:
                counts["actual_body_matches"]+=1
                body_spans.append((m.start()-boundary,m.end()-boundary))
        if actual!=empty and pronounce.respell(body,table)==body:
            counts["input_changed_without_body_change"]+=1
        for m in WORD.finditer(body):
            word=m.group()
            covered=any(a<=m.start() and b>=m.end() for a,b in body_spans)
            # Component boundaries are not equivalent to pronunciation approval.
            compound=(m.start()>0 and body[m.start()-1] in "-‐‑" or
                      m.end()<len(body) and body[m.end()] in "-‐‑")
            if compound:
                counts["compound_components"]+=1
            if word.lower() in watch:
                counts["watch_occurrences"]+=1
                counts["watch_with_rule" if covered else "watch_without_rule"]+=1
            if not covered and word.lower() in folded and word not in folded[word.lower()]:
                counts["case_variant_without_rule"]+=1
    return dict(counts=dict(counts),acoustic_verified=False,automatic_replacements=0)


def main():
    """Local only. Report aggregate counts without text, rules or paths."""
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--expected-sections-file",required=True,type=Path)
    p.add_argument("--expected-sections-sha256",required=True)
    a=p.parse_args()
    try:
        from audiobook import paths, book_readiness as br, gamebox_diagnostic as gd
        from audiobook import gamebox_return as gr
        from audiobook.gamebox import require_gamebox
        from audiobook.__main__ import load_config, config_path
        from audiobook.probe import load_watch
        from audiobook.recovery_audit import queue_audit
        require_gamebox()
        expected=br.read_expected_sections(a.expected_sections_file,a.expected_sections_sha256)
        service=gr.service_observation()
        if gr.service_state(service)["blockers"]:
            raise ValueError("QUALITY_SERVICE_HOLD")
        with gd.diagnostic_lock(paths.OUT) as verify:
            queue=queue_audit(paths.OUT/"queue")
            if any(queue.get(k,0) for k in gd.QUEUE_HOLDS):
                raise ValueError("QUALITY_QUEUE_HOLD")
            qpin=gd.queue_snapshot(paths.OUT/"queue")
            config=load_config()
            table=pronounce.load_table()
            watch=load_watch()
            observed={x.name.removesuffix(".norm.txt") for x in paths.TEXT.glob("[0-9][0-9]_*.norm.txt")}
            blocks={x.name.removesuffix(".blocks.json") for x in
                    (paths.TEXT/"blocks").glob("*.blocks.json")}
            if observed!=set(expected) or blocks!=set(expected):
                raise ValueError("QUALITY_SCOPE_MISMATCH")
            inputs=[config_path(),*(paths.TEXT/(s+".norm.txt") for s in expected),
                    *(paths.TEXT/"blocks"/(s+".blocks.json") for s in expected)]
            if any(x.is_symlink() or not x.is_file() for x in inputs):
                raise ValueError("QUALITY_INPUT_PATH")
            pins=[sha256_file(x) for x in inputs]
            total=Counter()
            for s in expected:
                nn,slug=s.split("_",1)
                cfg=chunker.section_config(config,s)
                rows=chunker.build_manifest(chunker.load_units(nn,slug),cfg,pronounce_table=table)
                total.update(audit_rows(rows,cfg,table,watch)["counts"])
            verify()
            if (br.read_expected_sections(a.expected_sections_file,a.expected_sections_sha256)!=expected
                    or pins!=[sha256_file(x) for x in inputs] or pronounce.load_table()!=table
                    or load_watch()!=watch or queue_audit(paths.OUT/"queue")!=queue
                    or gd.queue_snapshot(paths.OUT/"queue")!=qpin
                    or gr.service_observation()!=service):
                raise ValueError("QUALITY_INPUT_CHANGED")
        print(json.dumps(dict(policy=POLICY,sections=len(expected),counts=dict(total),
                              acoustic_verified=False,automatic_replacements=0,
                              production_authorized=False),indent=2))
        return 0
    except (Exception,SystemExit):
        print(json.dumps(dict(state="hold",reason="QUALITY_AUDIT_HOLD",production_authorized=False)))
        return 2


if __name__=="__main__":
    raise SystemExit(main())
