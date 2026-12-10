"""Read-only local chapter inventory. No synthesis, repair, upload or approval.

Run in the existing owner-local book checkout while render workers are stopped:
    PYTHONPATH=src python -m audiobook.production_inventory
Only aggregate counts are printed by default; do not publish private output.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import json
from pathlib import Path
import re

from audiobook import paths

HASH = re.compile(r"[0-9a-f]{40}")
ID = re.compile(r"[0-9]{4,}")
SHA256 = re.compile(r"[0-9a-f]{64}")


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def wav_valid(path, duration_ms):
    """Decode all frames; a header or file-exists check is not sufficient."""
    import numpy as np
    import soundfile as sf
    if type(duration_ms) is not int or duration_ms <= 0 or path.is_symlink():
        return False
    try:
        with sf.SoundFile(str(path)) as stream:
            if (stream.format != "WAV" or stream.channels != 1
                    or stream.samplerate != 24000 or stream.frames <= 0
                    or abs(round(stream.frames / 24) - duration_ms) > 2):
                return False
            frames = 0
            nonzero = False
            for block in stream.blocks(blocksize=65536, dtype="float32"):
                if not np.isfinite(block).all():
                    return False
                nonzero = nonzero or bool(np.any(block != 0))
                frames += len(block)
            return frames == stream.frames and nonzero
    except (OSError, RuntimeError, ValueError):
        return False


def inventory_section(sec_dir, fresh, *, check_wav=wav_valid):
    """Current manifest identity is provided by the real local chunk builder.
    Counts describe availability, not lexical/stress/voice acceptance.
    """
    manifest = sec_dir / "manifest.jsonl"
    counts = Counter()
    if not fresh:
        return {"state":"EMPTY_SOURCE", "total":0, "counts":{}}
    if not manifest.is_file():
        state = "ORPHAN_ARTIFACTS" if sec_dir.exists() and any(sec_dir.iterdir()) else "UNCHUNKED"
        return {"state":state, "total":len(fresh), "counts":{}}
    raw = manifest.read_bytes()
    try:
        rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
        def identity(items):
            result = []
            seen = set()
            for row in items:
                cid, digest = row["id"], row["hash"]
                if (not ID.fullmatch(cid) or not HASH.fullmatch(digest)
                        or cid in seen):
                    raise ValueError("invalid identity")
                seen.add(cid)
                result.append((cid,digest))
            return result
        if identity(rows) != identity(fresh):
            return {"state":"STALE_MANIFEST", "total":len(fresh), "counts":{}}
    except (TypeError, KeyError, ValueError, AttributeError):
        return {"state":"INVALID_MANIFEST", "total":len(fresh), "counts":{}}
    for row in rows:
        path = sec_dir / "chunks" / f"{row['id']}.wav"
        valid = path.is_file() and not path.is_symlink() and check_wav(path,row.get("duration_ms"))
        status = row.get("status")
        if row.get("locked"):
            approved = row.get("approved_wav_sha256")
            if not valid or (approved is not None and
                    (not isinstance(approved,str) or not SHA256.fullmatch(approved)
                     or sha256_file(path) != approved)):
                counts["locked_blocked"] += 1
            elif approved is None:
                counts["locked_unpinned"] += 1
            else:
                counts["locked_verified_bytes"] += 1
        elif status == "done" and valid and row.get("seed_provenance") != "unknown":
            counts["existing_candidate"] += 1
        elif path.exists() or path.is_symlink():
            counts["existing_needs_review"] += 1
        elif status in ("manual","qc_fail"):
            counts["missing_manual"] += 1
        elif status == "dup":
            counts["duplicate_pending"] += 1
        elif status in (None,"pending","timeout","done"):
            counts["missing_render_candidate"] += 1
        else:
            counts["unknown_status"] += 1
    if manifest.read_bytes() != raw:
        return {"state":"CONCURRENT_CHANGE", "total":len(fresh), "counts":{}}
    return {"state":"INVENTORIED", "total":len(rows), "counts":dict(counts)}


def run(config):
    from audiobook.chunker import build_manifest, load_units, section_config
    from audiobook.export import book_order
    from audiobook.voicecfg import latents_path
    # Never evaluate reuse with a missing reference identity.
    if not latents_path(config).is_file():
        return {"state":"LATENTS_MISSING", "sections":[]}
    sections = []
    for index,name in enumerate(book_order(config),1):
        try:
            nn,slug = name.split("_",1)
            fresh = build_manifest(load_units(nn,slug),section_config(config,name))
            result = inventory_section(paths.OUT / "sections" / name,fresh)
        except (OSError,ValueError,TypeError,KeyError,SystemExit):
            result = {"state":"SOURCE_OR_CONFIG_ERROR","total":None,"counts":{}}
        sections.append(dict(index=index,**result))
    return {"state":"LOCAL_INVENTORY_ONLY" if sections else "NO_SECTIONS",
            "sections":sections,"quality_accepted":False,"gpu_authorized":False}


if __name__ == "__main__":
    from audiobook.__main__ import load_config
    print(json.dumps(run(load_config()),ensure_ascii=False,indent=2))
