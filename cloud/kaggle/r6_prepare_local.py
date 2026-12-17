"""Export the bounded R6 pilot from a local CH1 manifest; no model or latents needed."""
import argparse
import hashlib
import json
import os
from pathlib import Path

import r6_plan
from prepare_chapter_plan import check_rows


def build_pilot(units, old, config, table, provenance):
    from audiobook import chunker, synth, voice_plan, voicecfg

    if (voicecfg.variant(config) != "1.7B" or voicecfg.quantize(config) != "none"
            or config["model"]["temperature"] != 1.0
            or config["model"]["language"] not in ("ru", "Russian", "russian")
            or config["model"].get("speed", 1.0) != 1.0
            or config.get("pauses_ms", {}).get("enum_pause_ms")
            or (config.get("render", {}).get("leadin") or {}).get("recovery_by_hash")):
        raise ValueError("UNSUPPORTED_R6_PROFILE")
    cap = synth.cap_params(config)
    if cap is None:
        raise ValueError("TOKEN_CAP_REQUIRED")
    check_rows(old)
    # Reconstruct the text and carrier flags in memory from the current source.
    # The temporary chunk hashes have no production-cache meaning for R5.
    current = chunker.build_manifest(units, config, pronounce_table=table)
    fields = ("id", "n", "text")
    if len(old) != len(current) or any(
        any(a.get(k) != b[k] for k in fields) for a, b in zip(old, current)
    ):
        raise ValueError("SOURCE_LAYOUT_CHANGED")
    anchors = voice_plan.source_anchors(units, current, config)
    items = []
    for legacy, row, anchor in zip(old, current, anchors, strict=True):
        prepared, carrier = synth.prepare_synth_text(
            row["text"], config, table, config["model"].get("sentinel", ""),
            synth.row_leadin(row), row["open_end"])
        seed = legacy.get("seed_override")
        if seed is None:
            seed = synth.seed_for_chunk(legacy["hash"])
        item = {"id": row["id"], "n": row["n"], "source_hash": legacy["hash"],
                "source_anchor": anchor, "input": prepared, "carrier": carrier,
                "seed": seed, "token_cap": synth.max_tokens_for_text(prepared, **cap),
                "pause_after_ms": row["pause_after_ms"], "locked": bool(legacy.get("locked"))}
        item["input_sha256"] = r6_plan.digest(r6_plan.canonical(item))
        items.append(item)
    # The source record is ephemeral. R5 reference and weights are verified on
    # Kaggle by the existing runner, not claimed to be present on this Mac.
    source = {"schema": "kaggle-chapter-plan-v1", "section": r6_plan.SECTION,
              "data_class": "private_author_material", "model": r6_plan.MODEL,
              "model_revision": r6_plan.REVISION, "reference_sha256": r6_plan.WAV_SHA,
              "transcript_sha256": r6_plan.TXT_SHA, "temperature": 1.0,
              "language": config["model"]["language"], "items": items,
              "provenance": {**provenance, "reference_check": "deferred_to_r6_runner",
                             "source_hash_kind": "legacy_manifest", "source_section_sha256": voice_plan.digest(units),
                             "config_sha256": voice_plan.digest(config),
                             "dictionary_sha256": voice_plan.digest(table)}}
    return r6_plan.select(r6_plan.canonical(source))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if os.environ.get("AUDIOBOOK_CONFIG") or os.environ.get("AUDIOBOOK_LOCK_HELD"):
        raise ValueError("RUNTIME_OVERRIDE")
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import yaml
    from audiobook import chunker, paths, pronounce
    config_path = paths.ROOT / "config.yaml"
    nn, slug = r6_plan.SECTION.split("_", 1)
    sources = [config_path, paths.TEXT / "pronounce.yaml",
               paths.TEXT / (r6_plan.SECTION + ".norm.txt"),
               paths.TEXT / "blocks" / (r6_plan.SECTION + ".blocks.json")]
    # The ё map depends on all normalized text files.
    sources.extend(sorted(paths.TEXT.glob("*.norm.txt")))
    sources = list(dict.fromkeys(sources))
    if args.manifest.is_symlink() or any(p.is_symlink() or not p.is_file() for p in sources):
        raise ValueError("INPUT_LAYOUT")
    raw = args.manifest.read_bytes()
    pins = [hashlib.sha256(p.read_bytes()).hexdigest() for p in sources]
    old = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    config = chunker.section_config(yaml.safe_load(config_path.read_text(encoding="utf-8")),
                                    r6_plan.SECTION)
    units = chunker.load_units(nn, slug)
    table = pronounce.load_table()
    provenance = {"manifest_sha256": r6_plan.digest(raw),
                  "files": {p.relative_to(paths.ROOT).as_posix(): pin for p, pin in zip(sources, pins)}}
    pilot = build_pilot(units, old, config, table, provenance)
    if args.manifest.read_bytes() != raw or pins != [hashlib.sha256(p.read_bytes()).hexdigest() for p in sources]:
        raise ValueError("INPUT_CHANGED")
    data = r6_plan.canonical(pilot)
    fd = os.open(args.output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    print("R6_PILOT_SHA256", r6_plan.digest(data), "rows", len(pilot["items"]))


if __name__ == "__main__":
    main()
