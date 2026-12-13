"""Static test design contract; no acoustic claim, no TTS."""
import json
from pathlib import Path

def test_bounded_naturalness_fixture():
    p=Path(__file__).parent/"fixtures"/"naturalness-public-v1.json"
    d=json.loads(p.read_text(encoding="utf-8"))
    assert d["render_authorized"] is False and d["quality_approved"] is False
    assert d["scope"]=="synthetic_public_text_only"
    assert d["candidate"]=={"factor":"temperature","temperature":0.8}
    assert d["baseline"]["temperature"]==1.0 and d["baseline"]["retry_count"]==0
    assert d["baseline"]["workers"]==1
    assert len(d["contexts"])==d["budget"]["temperature_pairs"]==4
    assert len({c["id"] for c in d["contexts"]})==4
    assert len({c["seed"] for c in d["contexts"]})==4
    assert d["budget"]["temperature_takes"]==2*len(d["contexts"])
    assert d["budget"]["conditional_carrier_takes"]==2*len(d["conditional_carrier"]["contexts"])
    assert set(d["conditional_carrier"]["contexts"])<={c["id"] for c in d["contexts"]}
    assert d["conditional_carrier"]["same_seed"] and d["conditional_carrier"]["other_settings_fixed"]
    assert d["review"]["automatic_acceptance"] is False
    assert d["review"]["exact_audio_sha256_required"] is True
