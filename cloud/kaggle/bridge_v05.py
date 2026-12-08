"""Cross-repository integration with actual pinned public candidate code.

The store/provider are synthetic. No network submission or author materials.
"""
import sys
import tempfile
from pathlib import Path
import hashlib

from audiobook.cloud_bridge import reservation_view,verify_reservation_view
from audiobook.cloud_controller import GitHubLedger,reserve_intent,AdmissionBlocked
from audiobook.cloud_quota import append_event,replay
from test_cloud_quota_v04 import FakeLedgerAPI,controller_args


def main(root):
    sys.path.insert(0,str(root))
    from build_script import build
    from core import canon,digest,read_json
    from api_plan import prepare_candidate
    spec={"scope":"public_fixture","account":"demo","slug":"audiobook-public-v04-bridge",
          "runtime":{"dataset":"demo/runtime","mount":"runtime","manifest_sha256":"a"*64},
          "resume":None,"expected_plan_sha256":"b"*64,"model_receipt_sha256":"c"*64}
    code=build(root,spec).encode("utf-8")
    store=GitHubLedger(FakeLedgerAPI(),branch="canonical")
    args=controller_args(key="bridge-1",slug=spec["slug"],plan=canon(spec),code=code,
                         model_digest=spec["model_receipt_sha256"])
    reserve_intent(store,**args)
    reservation=reservation_view(store,"bridge-1")
    assert reservation["plan_sha256"]==digest(spec)
    assert reservation["code_sha256"]==hashlib.sha256(code).hexdigest()
    verify=lambda row:verify_reservation_view(store,"bridge-1",row)
    with tempfile.TemporaryDirectory() as d:
        path=Path(d)/"candidate"
        result=prepare_candidate(path,spec,reservation,root,verify)
        assert not result["execution_enabled"]
        assert (path/"pilot.py").read_bytes()==code
        assert read_json(path/"kernel-metadata.json")["dataset_sources"]==["demo/runtime"]
        assert not verify(dict(reservation,ledger_tip="f"*64))
        snap=store.read();_,tip=replay(snap.events)
        changed=append_event(snap.events,dict(at=args["clock"](),key="bridge-1",state="UNKNOWN"),expected_tip=tip)
        store.cas(snap,changed)
        assert not verify(reservation)
        try:
            prepare_candidate(Path(d)/"stale",spec,reservation,root,verify)
        except ValueError as exc:
            assert "RESERVATION_UNVERIFIED" in str(exc)
        else:
            raise AssertionError("stale reservation accepted")
        assert not (Path(d)/"stale").exists()
    print("CROSS_REPO_CANDIDATE_CAS_PASS execution_enabled=false",flush=True)


if __name__=="__main__":
    main(Path(sys.argv[1]).resolve())
