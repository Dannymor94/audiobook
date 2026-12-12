"""Read-only combined book readiness, for owner-local use with workers stopped.

No TTS, queue commands, writes, automatic approvals or network access.
Source/manifest/audio checks are technical diagnostics, not release gates.
"""
from __future__ import annotations

import argparse
import hashlib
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


def validate_expected_sections(names):
    """Independently supplied local inventory; never infer it from observed files."""
    if (not isinstance(names, list) or not names
            or any(not isinstance(n, str) or not NAME.fullmatch(n) for n in names)
            or len(set(names)) != len(names)
            or len({n[:2] for n in names}) != len(names)):
        raise ValueError("INVALID_EXPECTED_SECTIONS")
    return set(names)


def read_expected_sections(path, expected_sha256):
    if not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        raise ValueError("INVALID_EXPECTED_SECTIONS_PIN")
    if path.is_symlink() or not path.is_file():
        raise ValueError("INVALID_EXPECTED_SECTIONS_FILE")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("EXPECTED_SECTIONS_PIN_MISMATCH")
    try:
        names = json.loads(raw)
    except (ValueError, UnicodeError):
        raise ValueError("INVALID_EXPECTED_SECTIONS") from None
    validate_expected_sections(names)
    return names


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
    if (sum(counts.values())!=inv["total"]
            or (recovery.get("state")=="inventoried" and recovery.get("total")!=inv["total"])):
        return "inventory_mismatch"
    if (recovery.get("state")!="inventoried" or any(rc.get(k,0) for k in
            ("partial_wav_files","orphan_wav_files","done_invalid_wav",
             "locked_audio_blocked","locked_digest_mismatch","existing_uncommitted_or_review"))):
        return "recovery_hold"
    if any(counts.get(k,0) for k in BLOCKING):
        return "audio_review_required"
    if counts.get("duplicate_pending",0):
        return "duplicate_review"
    if counts.get("missing_render_candidate",0):
        return "render_candidate"
    if inv["total"]>0 and sum(counts.get(k,0) for k in SAFE)==inv["total"]:
        return "technical_audio_complete"
    return "unverified"


def summarize(source, names, inventories, recoveries, queue, skip, *, orphan_dirs=0,
              expected_sections=None):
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
    expected = None if expected_sections is None else validate_expected_sections(expected_sections)
    observed = set(names)
    missing = 0 if expected is None else len(expected - observed)
    unexpected = 0 if expected is None else len(observed - expected)
    inventory_state = ("not_pinned" if expected is None else
                       "mismatch" if missing or unexpected else "matched")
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
                         recovery_inventory_verified=(rec.get("state")=="inventoried"
                             and inv is not None and rec.get("total")==inv["total"]),
                         quality="not_evaluated",assembly_provenance="not_evaluated"))
    active=[r for r in rows if r["state"]!="excluded_review"]
    known=[r for r in active if r["state"] in ("technical_audio_complete","render_candidate",
           "audio_review_required","duplicate_review","recovery_hold")
           and r["chunks"] is not None and r["recovery_inventory_verified"]
           and sum(r["inventory_counts"].values()) == r["chunks"]]
    totals=Counter(r["state"] for r in rows)
    return dict(policy=POLICY,sections=len(rows),section_states=dict(totals),
                source_layers=source["layers"],source_issue_counts=source["issue_counts"],
                active_sections=len(active),counted_sections=len(known),
                known_chunks=sum(r["chunks"] for r in known),
                known_technical_candidates=sum(r["technical_candidates"] for r in known),
                known_missing_render_candidates=sum(r["missing_render_candidates"] for r in known),
                expected_section_inventory_state=inventory_state,
                expected_missing_sections=missing if expected is not None else None,
                unexpected_sections=unexpected if expected is not None else None,
                observed_chunk_denominator_complete=len(known)==len(active) and bool(active),
                chunk_denominator_complete=(inventory_state=="matched"
                    and len(known)==len(active) and bool(active)),
                orphan_output_directories=orphan_dirs,
                unknown_skip_entries=len(set(skip)-set(names)),
                queue=queue,queue_hold=any(queue.get(k,0) for k in QUEUE_BLOCKING),
                rows=rows,resume_authorized=False,release_authorized=False,
                quality_evaluated=False,assembly_provenance_evaluated=False)


def run(config, *, expected_sections=None):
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
    result=summarize(source,sorted(names),inventories,recoveries,q,skip,orphan_dirs=orphans,
                     expected_sections=expected_sections)
    result["audio_scan_skipped_live_queue"]=live
    if live:
        result["transaction_storage"]={"state":"skipped_live_queue"}
    else:
        from audiobook.render_transaction import storage_audit
        try:
            result["transaction_storage"]={"state":"observed",**storage_audit(paths.OUT/"sections")}
        except OSError:
            result["transaction_storage"]={"state":"read_error"}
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
    if "transaction_storage" in report:
        lines.append("Временные файлы: "+json.dumps(report["transaction_storage"],ensure_ascii=False))
    lines.append("Независимый список разделов: "+report["expected_section_inventory_state"])
    lines.append("Полнота знаменателя: "+("да" if report["chunk_denominator_complete"] else "нет"))
    lines.append("Качество речи и происхождение сборки не оценены; разрешение на рендер/выпуск не выдано.")
    return "\n".join(lines)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json",action="store_true")
    parser.add_argument("--expected-sections-file",type=Path)
    parser.add_argument("--expected-sections-sha256")
    args=parser.parse_args()
    if (args.expected_sections_file is None) != (args.expected_sections_sha256 is None):
        parser.error("EXPECTED_SECTIONS_FILE_AND_PIN_REQUIRED")
    try:
        expected = (None if args.expected_sections_file is None else
                    read_expected_sections(args.expected_sections_file,args.expected_sections_sha256))
    except OSError:
        parser.error("EXPECTED_SECTIONS_READ_ERROR")
    except ValueError as exc:
        parser.error(str(exc))
    from audiobook.__main__ import load_config
    report=run(load_config(),expected_sections=expected)
    print(json.dumps(report,ensure_ascii=False,indent=2) if args.json else format_report(report))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
