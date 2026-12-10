from audiobook.cloud_gate import (
    inspect_frozen_gate, github_read, BASE, REPO, REF, BRANCH,
    IMMUTABLE_ID, WRITERS_ID, ANCHOR_COMMIT, ANCHOR_BLOB,
)
from audiobook.cloud_controller import AdmissionBlocked
import json
from pathlib import Path
import base64
import hashlib
import pytest


def fixture_api(change=None):
    raw=(Path(__file__).resolve().parents[1]/"cloud/ledger/gpu-events.jsonl").read_bytes()
    blob=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
    assert blob==ANCHOR_BLOB
    calls=[]
    def get(method,path,body=None):
        calls.append((method,path))
        assert method=="GET" and body is None
        if "/rulesets/" in path:
            immutable=path.endswith(str(IMMUTABLE_ID))
            rule={"id":IMMUTABLE_ID if immutable else WRITERS_ID,"source":REPO,
                  "source_type":"Repository","target":"branch","enforcement":"active",
                  "name":"gpu-ledger-immutable" if immutable else "gpu-ledger-writers",
                  "conditions":{"ref_name":{"include":[REF],"exclude":[]}},"bypass_actors":[],
                  "rules":[{"type":t} for t in (["deletion","non_fast_forward"] if immutable else ["update"])]}
            if change:change(rule)
            return rule
        assert ("ref=ops%2Fgpu-ledger" in path or "ref="+ANCHOR_COMMIT in path)
        return {"sha":blob,"encoding":"base64","content":base64.b64encode(raw).decode()}
    return get,calls


def test_frozen_operational_gate_never_authorizes():
    get,calls=fixture_api()
    result=inspect_frozen_gate(get)
    assert result["rules_verified"] and result["ledger_blob"]==ANCHOR_BLOB
    assert result["active_jobs"]==["legacy-46019695614"]
    assert not result["execution_enabled"] and not result["writer_configured"]
    assert len(calls)==4 and all(method=="GET" for method,_ in calls)


@pytest.mark.parametrize("change",[
    lambda r:r.update(enforcement="disabled"),
    lambda r:r.update(bypass_actors=[{"actor_id":1}]),
    lambda r:r.update(conditions={"ref_name":{"include":["~ALL"],"exclude":[]}}),
    lambda r:r.update(rules=[]),
    lambda r:r.update(source="wrong/repo"),
])
def test_rule_drift_blocks_before_reading_ledger(change):
    get,calls=fixture_api(change)
    with pytest.raises(AdmissionBlocked,match="RULESET_MISMATCH"):
        inspect_frozen_gate(get)
    assert len(calls)==1


def test_live_transport_refuses_mutations():
    with pytest.raises(AdmissionBlocked,match="READ_ONLY_TRANSPORT"):
        github_read("PUT",BASE+"/contents/cloud/ledger/gpu-events.jsonl",{})


def test_public_observation_never_treats_hidden_bypass_as_empty():
    get,_=fixture_api(lambda r:r.pop("bypass_actors"))
    with pytest.raises(AdmissionBlocked,match="RULESET_MISMATCH"):
        inspect_frozen_gate(get)
    result=inspect_frozen_gate(get,public_observation=True)
    assert result["public_rule_shape_verified"] and not result["rules_verified"]
    assert not result["execution_enabled"]
    assert "RULESET_BYPASS_VISIBILITY_REQUIRED" in result["blockers"]


def test_public_observation_rejects_visible_bypass():
    get,_=fixture_api(lambda r:r.update(bypass_actors=[{"actor_id":1}]))
    with pytest.raises(AdmissionBlocked,match="RULESET_MISMATCH"):
        inspect_frozen_gate(get,public_observation=True)


def test_exact_dedicated_writer_is_still_read_only():
    def dedicated(rule):
        if rule["id"] == WRITERS_ID:
            rule["bypass_actors"] = [{"actor_id":6148101,"actor_type":"Integration","bypass_mode":"always"}]
    get,calls=fixture_api(dedicated)
    result=inspect_frozen_gate(get,dedicated_writer=True)
    assert result["writer_configured"] and not result["execution_enabled"]
    assert "LIVE_PROVIDER_ADAPTER_DISABLED" in result["blockers"]
    assert all(method=="GET" for method,_ in calls)
    with pytest.raises(AdmissionBlocked,match="RULESET_MISMATCH"):
        inspect_frozen_gate(get)


def test_dedicated_writer_rejects_any_extra_bypass():
    def extra(rule):
        if rule["id"] == WRITERS_ID:
            rule["bypass_actors"] = [
                {"actor_id":6148101,"actor_type":"Integration","bypass_mode":"always"},
                {"actor_id":1,"actor_type":"RepositoryRole","bypass_mode":"always"}]
    get,_=fixture_api(extra)
    with pytest.raises(AdmissionBlocked,match="RULESET_MISMATCH"):
        inspect_frozen_gate(get,dedicated_writer=True)


def test_hidden_dedicated_writer_is_not_verified():
    get,_=fixture_api(lambda r:r.pop("bypass_actors"))
    result=inspect_frozen_gate(get,dedicated_writer=True,public_observation=True)
    assert not result["writer_configured"] and not result["rules_verified"]
    assert not result["execution_enabled"]
