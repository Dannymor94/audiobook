"""The local pilot exporter never needs a local model or author reference."""
import sys
from pathlib import Path

import pytest

from audiobook import chunker, synth

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cloud" / "kaggle"))
import r6_prepare_local
import r6_plan


def fixture():
    units = [
        {"type": "paragraph", "text": "Первая тестовая фраза."},
        {"type": "paragraph", "text": "Вторая тестовая фраза."},
        {"type": "paragraph", "text": "Третья тестовая фраза."},
    ]
    config = {
        "model": {"name": "qwen3_tts", "variant": "1.7B", "seed": 42,
                  "language": "ru", "temperature": 1.0, "sentinel": " ."},
        "reference": {"path": "ref/unused.wav"},
        "render": {"cap_ms_per_char": 100},
    }
    rows = chunker.build_manifest(units, config)
    rows[0]["locked"] = True
    rows[1]["seed_override"] = 123
    return units, rows, config


def test_local_export_keeps_existing_input_and_seed():
    units, rows, config = fixture()
    table = {"тестовая": "тЕстовая"}
    pilot = r6_prepare_local.build_pilot(units, rows, config, table, {})
    assert pilot["reference_sha256"] == r6_plan.WAV_SHA
    assert [r["id"] for r in pilot["items"]] == ["0002", "0003"]
    expected, _ = synth.prepare_synth_text(rows[1]["text"], config, table, " .",
                                          None, rows[1]["open_end"])
    assert pilot["items"][0]["input"] == expected
    assert pilot["items"][0]["seed"] == 123
    assert pilot["items"][0]["source_hash"] == rows[1]["hash"]
    assert r6_plan.validate_pilot(pilot) == pilot["items"]


def test_changed_source_layout_blocks():
    units, rows, config = fixture()
    rows[1]["text"] = "Другой текст."
    with pytest.raises(ValueError, match="SOURCE_LAYOUT_CHANGED"):
        r6_prepare_local.build_pilot(units, rows, config, {}, {})


def test_legacy_hash_does_not_require_local_latents():
    units, rows, config = fixture()
    rows[1]["hash"] = "a" * 40
    pilot = r6_prepare_local.build_pilot(units, rows, config, {}, {})
    assert pilot["items"][0]["source_hash"] == "a" * 40
