"""Synthetic data only; no model or original audio required."""
import hashlib
import json

import pytest

from audiobook import adaptive_qc, qc


def fixture(tmp_path):
    root = tmp_path / "section"
    chunks = root / "chunks"
    chunks.mkdir(parents=True)
    rows = []
    for i in range(1, 7):
        row = {"id": f"{i:04d}", "hash": "a" * 40, "text": "На столе мука.",
               "status": "done", "seed": 42}
        if i == 3:
            row["locked"] = True
        if i == 4:
            row["reused_from"] = "0001"
        if i == 5:
            row["status"] = "pending"
        if i != 6:
            (chunks / f"{i:04d}.wav").write_bytes(f"synthetic-{i}".encode())
        rows.append(row)
    (root / "manifest.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    return root


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in root.rglob("*") if p.is_file()}


def test_read_only_plan_preserves_exact_and_skips_protected(tmp_path):
    root = fixture(tmp_path)
    before = snapshot(root)
    seen = []

    def measure(p, text):
        seen.append(p.stem)
        return text if p.stem == "0001" else "На столе."

    plan = adaptive_qc.build_plan(root, measure)
    assert seen == ["0001", "0002"]
    assert [r["id"] for r in plan["preserved"]] == ["0001"]
    assert plan["repairs"][0]["id"] == "0002"
    assert plan["repairs"][0]["candidate_seeds"] == [43, 44]
    assert plan["max_new_takes"] == 2
    assert {r["reason"] for r in plan["skipped"]} == {
        "HUMAN_LOCKED", "REUSE_FOLLOWER", "NOT_RENDERED", "MISSING_OR_UNSAFE_WAV"}
    assert plan["preserved"][0]["wav_sha256"] == hashlib.sha256(before["chunks/0001.wav"]).hexdigest()
    assert not plan["execution_enabled"] and not plan["stress_verified"]
    assert snapshot(root) == before


def test_modified_wav_rejected(tmp_path):
    root = fixture(tmp_path)

    def measure(p, text):
        p.write_bytes(b"changed")
        return text

    with pytest.raises(ValueError, match="WAV changed"):
        adaptive_qc.build_plan(root, measure)


def test_manifest_changed_rejected(tmp_path):
    root = fixture(tmp_path)

    def measure(p, text):
        (root / "manifest.jsonl").write_bytes(b"changed")
        return text

    with pytest.raises(ValueError, match="manifest changed"):
        adaptive_qc.build_plan(root, measure)


def test_opt_in_and_dispatch(monkeypatch):
    assert not adaptive_qc.enabled({})
    assert not adaptive_qc.enabled({"qc": {"adaptive_plan_only": False}})
    with pytest.raises(ValueError):
        adaptive_qc.enabled({"qc": {"adaptive_plan_only": "false"}})
    calls = []
    monkeypatch.setattr(adaptive_qc, "run", lambda config, section: calls.append(section) or 0)
    assert qc.run({"qc": {"adaptive_plan_only": True}}, "demo") == 0
    assert calls == ["demo"]


def test_duplicate_ids_rejected(tmp_path):
    root = fixture(tmp_path)
    p = root / "manifest.jsonl"
    lines = p.read_text().splitlines()
    p.write_text("\n".join(lines + [lines[0]]))
    with pytest.raises(ValueError, match="duplicate"):
        adaptive_qc.build_plan(root, lambda p, t: t)
