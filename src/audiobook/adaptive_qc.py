"""V09 opt-in read-only planning, no candidate synthesis or audio promotion."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

POLICY = "adaptive-lexical-plan-v1"


def enabled(config: dict) -> bool:
    value = (config.get("qc") or {}).get("adaptive_plan_only", False)
    if type(value) is not bool:
        raise ValueError("adaptive_plan_only must be a boolean")
    return value


def file_sha(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def build_plan(section_dir: Path, measure) -> dict:
    """Read fresh transcripts against stable WAV bytes. Never write files.

    A caller must revalidate the manifest and WAV pins before any future
    execution. Exact lexical matches are not stress approvals.
    """
    from audiobook.qc import normalize_for_cer, _levenshtein

    manifest = section_dir / "manifest.jsonl"
    initial = manifest.read_bytes()
    rows = [json.loads(line) for line in initial.splitlines() if line.strip()]
    ids = [r["id"] for r in rows]
    if len(set(ids)) != len(ids) or any(
        not isinstance(i, str) or not re.fullmatch(r"[0-9]{4,}", i) for i in ids
    ):
        raise ValueError("invalid or duplicate chunk id")
    preserved, repairs, skipped = [], [], []
    pins = {}
    for row in rows:
        cid = row["id"]
        reason = None
        if row.get("locked"):
            reason = "HUMAN_LOCKED"
        elif row.get("reused_from"):
            reason = "REUSE_FOLLOWER"
        elif row.get("status") not in ("done", "qc_fail", "manual"):
            reason = "NOT_RENDERED"
        p = section_dir / "chunks" / f"{cid}.wav"
        if reason is None and (not p.is_file() or p.is_symlink()):
            reason = "MISSING_OR_UNSAFE_WAV"
        if reason:
            skipped.append({"id": cid, "reason": reason})
            continue
        h = row.get("hash")
        text = row.get("text")
        if not isinstance(h, str) or not re.fullmatch(r"[0-9a-f]{40}", h):
            raise ValueError("invalid chunk hash")
        if not isinstance(text, str) or not normalize_for_cer(text):
            raise ValueError("empty lexical reference")
        seed = row.get("seed")
        if seed is None:
            seed = int(h[:8], 16)
        if type(seed) is not int or not 0 <= seed < 2**64 - 2:
            raise ValueError("invalid seed")
        pin = file_sha(p)
        transcript = measure(p, text)
        if not isinstance(transcript, str):
            raise ValueError("invalid transcript")
        if file_sha(p) != pin:
            raise ValueError("WAV changed during measurement")
        pins[cid] = pin
        ref = normalize_for_cer(text)
        hyp = normalize_for_cer(transcript)
        entry = {"id": cid, "chunk_hash": h, "wav_sha256": pin,
                 "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                 "seed": seed, "cer": _levenshtein(ref, hyp) / len(ref),
                 "lexical_exact": ref == hyp, "stress_status": "HUMAN_REVIEW_REQUIRED"}
        if entry["lexical_exact"]:
            preserved.append(entry)
        else:
            repairs.append({**entry, "candidate_seeds": [seed + 1, seed + 2]})
    if manifest.read_bytes() != initial:
        raise ValueError("manifest changed during measurement")
    for cid, pin in pins.items():
        p = section_dir / "chunks" / f"{cid}.wav"
        if p.is_symlink() or file_sha(p) != pin:
            raise ValueError("WAV changed before plan completed")
    return {"policy": POLICY, "manifest_sha256": hashlib.sha256(initial).hexdigest(),
            "preserved": preserved, "repairs": repairs, "skipped": skipped,
            "max_new_takes": 2 * len(repairs), "execution_enabled": False,
            "stress_verified": False, "release_ready": False}


def run(config: dict, section: str) -> int:
    from audiobook import paths, qc

    if not re.fullmatch(r"[a-zA-Z0-9_-]+", section):
        raise ValueError("invalid section")
    root = paths.OUT / "sections" / section
    model = qc.load_whisper()
    try:
        plan = build_plan(root, lambda p, _text: qc.transcribe(model, p))
    finally:
        qc._release(model)
    print(json.dumps(plan, ensure_ascii=False, sort_keys=True, allow_nan=False))
    return 0
