"""Read-only, local production readiness checks. No TTS, queue mutation or release."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

from audiobook.stress_consensus import align_detailed, VOWELS, WORD
from audiobook.production_inventory import sha256_file, wav_valid

SECTION = re.compile(r"[0-9]{2}_[A-Za-z0-9_]+")
SHA256 = re.compile(r"[0-9a-f]{64}")
POLICY = "production-readiness-v1"


def source_audit(root: Path) -> dict:
    """Compare every layer, including the short sections excluded by book_sections.

    Only section indices and aggregate counts leave this function.
    Accented text is a diagnostic layer, not a source of approval.
    """
    suffixes = {"raw": ".txt", "norm": ".norm.txt", "acc": ".acc.txt", "blocks": ".blocks.json"}
    layers = {k: {} for k in suffixes}
    for path in root.glob("[0-9][0-9]_*.txt"):
        kind = "norm" if path.name.endswith(".norm.txt") else "acc" if path.name.endswith(".acc.txt") else "raw"
        layers[kind][path.name.removesuffix(suffixes[kind])] = path
    for path in (root / "blocks").glob("*.blocks.json"):
        layers["blocks"][path.name.removesuffix(suffixes["blocks"])] = path
    names = sorted(set().union(*(set(d) for d in layers.values())))
    if not names or any(not SECTION.fullmatch(n) for n in names):
        raise ValueError("INVALID_SOURCE_INVENTORY")
    if len({n[:2] for n in names}) != len(names):
        raise ValueError("DUPLICATE_SECTION_INDEX")
    rows = []
    for name in names:
        issues = []
        missing = [k for k,d in layers.items() if name not in d]
        row = dict(index=name[:2], missing=missing, issues=issues)
        rows.append(row)
        if missing:
            issues.append("missing_layer")
            continue
        p = {k:d[name] for k,d in layers.items()}
        if any(f.is_symlink() or not f.is_file() for f in p.values()):
            issues.append("invalid_source_path")
            continue
        try:
            raw = {k:f.read_bytes() for k,f in p.items()}
            row["source_sha256"] = {k:hashlib.sha256(v).hexdigest() for k,v in raw.items()}
            data = json.loads(raw["blocks"])
            if data["nn"] + "_" + data["slug"] != name or not isinstance(data["blocks"],list):
                raise ValueError("BLOCK_IDENTITY")
            norm = raw["norm"].decode("utf-8").splitlines()
            accent = raw["acc"].decode("utf-8").splitlines()
            # Match the existing chunker block-to-line contract.
            expected = sum(0 if b["type"]=="figure_caption" else
                           sum(bool(x.strip()) for x in b["text"].split("\n")) if b["type"]=="stack"
                           else 1 for b in data["blocks"])
            row.update(norm_lines=len(norm), accent_lines=len(accent), expected_lines=expected,
                       current_render_excluded=len(raw["norm"]) < 50)
            if expected != len(norm):
                issues.append("block_line_mismatch")
            if not raw["raw"].strip() and raw["norm"].strip():
                issues.append("empty_raw_nonempty_norm")
            if row["current_render_excluded"]:
                issues.append("short_section_policy_review")
                continue
            if len(norm) != len(accent):
                issues.append("accent_line_mismatch")
                continue
            failures = Counter()
            multisyllables = marked = 0
            for line, annotated in zip(norm,accent):
                aligned, reason = align_detailed(line,annotated)
                if aligned is None:
                    failures[reason] += 1
                    continue
                for m,(_,stress) in zip(WORD.finditer(line),aligned):
                    if sum(c.lower() in VOWELS for c in m.group())>=2:
                        multisyllables += 1
                        marked += stress is not None
            row.update(accent_alignment_failures=dict(failures),
                       aligned_multisyllables=multisyllables, aligned_marked=marked)
            if failures:
                issues.append("accent_alignment_error")
            if marked!=multisyllables:
                issues.append("accent_mark_missing")
            if any(hashlib.sha256(f.read_bytes()).hexdigest()!=row["source_sha256"][k] for k,f in p.items()):
                issues.append("source_changed")
        except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError):
            issues.append("source_decode_or_structure_error")
    return dict(policy=POLICY, sections=len(rows), layers={k:len(v) for k,v in layers.items()},
                issue_counts=dict(Counter(x for row in rows for x in row["issues"])),
                rows=rows, release_authorized=False)


def chapter_review(manifest_bytes, report, summary, audio, *, assembled=None):
    """Classify exact known bytes for owner review, not production release.

    Caller must independently freeze summary/report/manifest hashes and obtain
    audio digests from current WAVs. This does not authenticate human identity
    or prove that a pre-existing assembled MP3 was produced from these bytes.
    """
    from audiobook.chapter_quality import chapter_rows, POLICY as QUALITY_POLICY, DIMENSIONS
    rows = chapter_rows(manifest_bytes)
    digest = hashlib.sha256(manifest_bytes).hexdigest()
    if (summary.get("policy") != QUALITY_POLICY or summary.get("manifest_sha256") != digest
            or summary.get("release_ready") is not False or summary.get("chunks") != len(rows)
            or not isinstance(report,list) or len(report)!=len(rows)
            or {x["id"] for x in report}!=set(rows) or not set(audio)<=set(rows)
            or summary.get("wav_present") != len(audio)):
        raise ValueError("QUALITY_IDENTITY_MISMATCH")
    decisions=[]
    for item in report:
        cid=item["id"]; row=rows[cid]; wav=audio.get(cid)
        if (item["hash"]!=row["hash"] or item.get("wav_sha256")!=wav
                or item.get("render_status")!=row.get("status","unknown")
                or (wav is not None and (not isinstance(wav,str) or not SHA256.fullmatch(wav)))):
            raise ValueError("CURRENT_AUDIO_OR_MANIFEST_CHANGED")
        human=item.get("human",{})
        issues=item.get("issues")
        if (not isinstance(human,dict) or not set(human)<=set(DIMENSIONS)
                or any(x not in ("ok","bad","unsure") for x in human.values())
                or not isinstance(issues,list) or not all(isinstance(x,str) for x in issues)):
            raise ValueError("INVALID_REVIEW_ROW")
        waveform=item.get("measurements",{}).get("waveform",{})
        if wav is None or row.get("status")!="done" or "render_incomplete" in issues or waveform.get("status")=="invalid":
            state="incomplete"
        elif "bad" in human.values() or any(x.startswith("human_occurrence_") or x.startswith("human_") and x.endswith("_bad") for x in issues):
            state="confirmed_defect"
        elif issues or "unsure" in human.values():
            state="review_required"
        elif waveform.get("status")!="measured" or not all(human.get(d)=="ok" for d in DIMENSIONS):
            state="unverified"
        else:
            state="owner_review_candidate"
        decisions.append(dict(id=cid,hash=row["hash"],wav_sha256=wav,state=state))
    counts=Counter(x["state"] for x in decisions)
    return dict(policy=POLICY,manifest_sha256=digest,counts=dict(counts),
                exact_inputs=decisions,
                owner_review_candidate=counts["owner_review_candidate"]==len(rows),
                assembly_provenance="unverified" if assembled is not None else "not_supplied",
                assembled_sha256=assembled, release_authorized=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--text-dir",type=Path)
    args=parser.parse_args()
    from audiobook import paths
    result=source_audit(args.text_dir or paths.TEXT)
    # stdout is aggregate only: no manuscript text, paths or source hashes.
    print(json.dumps({k:v for k,v in result.items() if k!="rows"},ensure_ascii=False))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
