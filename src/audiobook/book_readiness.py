"""Read-only combined book readiness, for owner-local use with workers stopped.

No TTS, queue commands, writes, automatic approvals or network access.
Source/manifest/audio checks are technical diagnostics, not release gates.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re

from audiobook import paths
from audiobook.production_readiness import source_audit
from audiobook.production_inventory import inventory_section
from audiobook.recovery_audit import queue_audit, section_audit

POLICY = "book-readiness-v1"
NAME = re.compile(r"[0-9]{2}_[A-Za-z0-9_]+")
SAFE = {"existing_candidate", "locked_verified_bytes"}
BLOCKING = {"locked_blocked", "locked_unpinned", "existing_needs_review",
            "missing_manual", "unknown_status"}
QUEUE_BLOCKING = {"invalid_job", "invalid_queue_directory", "conflicting_duplicate",
                  "running_pid_unknown", "running_pid_live_or_reused", "temporary_files"}
SOURCE_BLOCKING = {"missing_layer", "invalid_source_path", "block_line_mismatch",
                   "empty_raw_nonempty_norm", "source_decode_or_structure_error",
                   "source_changed"}


def classify(source, inv, recovery, *, excluded=False):
    if excluded:
        return "excluded_review"
    if SOURCE_BLOCKING.intersection(source["issues"]):
        return "source_hold"
    if inv is None or inv["state"] in ("SOURCE_OR_CONFIG_ERROR","LATENTS_MISSING"):
        return "manifest_unverified"
    if inv["state"] == "UNCHUNKED":
        return "chunking_candidate"
    if inv["state"] != "INVENTORIED":
        return "manifest_hold"
    counts=inv["counts"]
    rc=recovery.get("counts",{})
    if (recovery.get("state")!="inventoried" or any(rc.get(k,0) for k in
            ("partial_wav_files","orphan_wav_files","done_invalid_wav",
             "locked_audio_blocked","locked_digest_mismatch","existing_uncommitted_or_review"))):
        return "recovery_hold"
    if sum(counts.values())!=inv["total"] or recovery.get("total")!=inv["total"]:
        return "inventory_mismatch"
    if any(counts.get(k,0) for k in BLOCKING):
        return "audio_review_required"
    if counts.get("duplicate_pending",0):
        return "duplicate_review"
    if counts.get("missing_render_candidate",0):
        return "render_candidate"
    if inv["total"]>0 and sum(counts.get(k,0) for k in SAFE)==inv["total"]:
        return "technical_audio_complete"
    return "unverified"


def summarize(source, names, inventories, recoveries, queue, skip, *, orphan_dirs=0):
    """Match by explicit source identity, never by ordinal position of a list."""
    if len(set(names))!=len(names) or len({n[:2] for n in names})!=len(names):
        raise ValueError("DUPLICATE_SECTION_ID")
    if any(not NAME.fullmatch(n) for n in names):
        raise ValueError("INVALID_SECTION_ID")
    by_index={r["index"]:r for r in source["rows"]}
    if len(by_index)!=len(source["rows"]) or set(by_index)!={n[:2] for n in names}:
        raise ValueError("SOURCE_INVENTORY_MISMATCH")
    if not set(inventories)<=set(names) or not set(recoveries)<=set(names):
        raise ValueError("UNKNOWN_SECTION_EVIDENCE")
    rows=[]
    for name in sorted(names):
        src=by_index[name[:2]]
        excluded=name in skip or src.get("current_render_excluded",False)
        inv=inventories.get(name)
        rec=recoveries.get(name,{})
        state=classify(src,inv,rec,excluded=excluded)
        counts=inv["counts"] if inv else {}
        rows.append(dict(index=name[:2],state=state,
                         excluded_by_config=name in skip,
                         excluded_by_length=src.get("current_render_excluded",False),
                         source_issues=src["issues"],
                         chunks=inv["total"] if inv else None,
                         technical_candidates=sum(counts.get(k,0) for k in SAFE),
                         missing_render_candidates=counts.get("missing_render_candidate",0),
                         inventory_counts=counts,
                         recovery_counts=rec.get("counts",{}),
                         quality="not_evaluated",assembly_provenance="not_evaluated"))
    active=[r for r in rows if r["state"]!="excluded_review"]
    known=[r for r in active if r["state"] in ("technical_audio_complete","render_candidate",
           "audio_review_required","duplicate_review","recovery_hold","inventory_mismatch")
           and r["chunks"] is not None]
    totals=Counter(r["state"] for r in rows)
    return dict(policy=POLICY,sections=len(rows),section_states=dict(totals),
                source_layers=source["layers"],source_issue_counts=source["issue_counts"],
                active_sections=len(active),counted_sections=len(known),
                known_chunks=sum(r["chunks"] for r in known),
                known_technical_candidates=sum(r["technical_candidates"] for r in known),
                known_missing_render_candidates=sum(r["missing_render_candidates"] for r in known),
                chunk_denominator_complete=len(known)==len(active) and bool(active),
                orphan_output_directories=orphan_dirs,
                unknown_skip_entries=len(set(skip)-set(names)),
                queue=queue,queue_hold=any(queue.get(k,0) for k in QUEUE_BLOCKING),
                rows=rows,resume_authorized=False,release_authorized=False,
                quality_evaluated=False,assembly_provenance_evaluated=False)


def run(config):
    from audiobook.chunker import build_manifest,load_units,section_config
    from audiobook.voicecfg import latents_path
    source=source_audit(paths.TEXT)
    names=set()
    for p in paths.TEXT.glob("[0-9][0-9]_*.txt"):
        name=p.name.removesuffix(".txt")
        name=name.removesuffix(".norm").removesuffix(".acc")
        names.add(name)
    for p in (paths.TEXT/"blocks").glob("*.blocks.json"):
        names.add(p.name.removesuffix(".blocks.json"))
    skip=set((config.get("render") or {}).get("skip_sections") or [])
    by_index={r["index"]:r for r in source["rows"]}
    inventories={}
    recoveries={}
    q=queue_audit(paths.OUT/"queue")
    # Do not scan audio while any reported child may still be active.
    live=any(q.get(k,0) for k in ("running_pid_unknown","running_pid_live_or_reused"))
    for name in sorted(names):
        src=by_index[name[:2]]
        if (live or name in skip or src.get("current_render_excluded")
                or SOURCE_BLOCKING.intersection(src["issues"])):
            continue
        sec=paths.OUT/"sections"/name
        if sec.is_symlink() or (sec/"chunks").is_symlink() or (sec/"manifest.jsonl").is_symlink():
            inventories[name]=dict(state="INVALID_OUTPUT_PATH",total=None,counts={})
            continue
        cfg=section_config(config,name)
        if not latents_path(cfg).is_file():
            inventories[name]=dict(state="LATENTS_MISSING",total=None,counts={})
            continue
        try:
            nn,slug=name.split("_",1)
            fresh=build_manifest(load_units(nn,slug),cfg)
            inv=inventory_section(sec,fresh)
            inventories[name]=inv
            if inv["state"]=="INVENTORIED":
                recoveries[name]=section_audit(sec)
        except (OSError,ValueError,TypeError,KeyError,IndexError,SystemExit):
            inventories[name]=dict(state="SOURCE_OR_CONFIG_ERROR",total=None,counts={})
    orphans=sum(p.name not in names or p.is_symlink()
                for p in (paths.OUT/"sections").glob("*"))
    result=summarize(source,sorted(names),inventories,recoveries,q,skip,orphan_dirs=orphans)
    result["audio_scan_skipped_live_queue"]=live
    return result


LABELS={
    "excluded_review":"Исключён — проверить основание",
    "source_hold":"Проверить исходный текст",
    "manifest_unverified":"Манифест не проверен",
    "chunking_candidate":"Требуется разбиение",
    "manifest_hold":"Проверить манифест",
    "recovery_hold":"Проверить восстановление",
    "inventory_mismatch":"Несогласованные данные",
    "audio_review_required":"Проверить аудио",
    "duplicate_review":"Проверить дубликаты",
    "render_candidate":"Кандидат на продолжение",
    "technical_audio_complete":"Технически полный комплект WAV",
    "unverified":"Не проверено",
}


def format_report(report):
    lines=["Готовность аудиокниги — техническая диагностика",
           f"Разделов: {report['sections']}; учтено аудио: {report['counted_sections']}/{report['active_sections']}",
           "Раздел | WAV-кандидаты / чанки | состояние"]
    for row in report["rows"]:
        total=row["chunks"] if row["chunks"] is not None else "?"
        lines.append(f"{row['index']} | {row['technical_candidates']} / {total} | {LABELS[row['state']]}")
    lines.append("Очередь: "+json.dumps(report["queue"],ensure_ascii=False))
    if report["queue_hold"]:
        lines.append("Очередь требует проверки; автоматический запуск запрещён.")
    lines.append("Полнота знаменателя: "+("да" if report["chunk_denominator_complete"] else "нет"))
    lines.append("Качество речи и происхождение сборки не оценены; разрешение на рендер/выпуск не выдано.")
    return "\n".join(lines)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json",action="store_true")
    args=parser.parse_args()
    from audiobook.__main__ import load_config
    report=run(load_config())
    print(json.dumps(report,ensure_ascii=False,indent=2) if args.json else format_report(report))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
