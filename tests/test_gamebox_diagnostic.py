"""Real lock and synthetic diagnostic tests, no model or author data."""
import os
import sys
import pytest
from audiobook import gamebox_diagnostic as d

pytestmark=pytest.mark.skipif(sys.platform!="linux",reason="Gamebox is Linux")

def setup(tmp_path,monkeypatch):
    out=tmp_path/"out"
    q=out/"queue"
    q.mkdir(parents=True)
    (q/"heavy.lock").write_bytes(b"keep")
    monkeypatch.setattr(d.paths,"OUT",out)
    monkeypatch.setattr(d,"require_gamebox",lambda:None)
    return out

def test_missing_lock_no_creation(tmp_path,monkeypatch):
    out=setup(tmp_path,monkeypatch)
    lock=out/"queue"/"heavy.lock"
    lock.unlink()
    r=d.run()
    assert r["blockers"]==["EXISTING_LOCK_UNAVAILABLE"] and not lock.exists()

def test_busy_lock_no_scan_even_with_bypass(tmp_path,monkeypatch):
    out=setup(tmp_path,monkeypatch)
    monkeypatch.setenv("AUDIOBOOK_LOCK_HELD","1")
    monkeypatch.setattr(d,"queue_audit",lambda *a:pytest.fail("scan"))
    with d.diagnostic_lock(out):
        r=d.run()
    assert r["blockers"]==["HEAVY_LOCK_BUSY"]
    assert (out/"queue"/"heavy.lock").read_bytes()==b"keep"

def test_pending_or_orphan_holds(tmp_path,monkeypatch):
    setup(tmp_path,monkeypatch)
    for state in ("pending","running_pid_unknown","interrupted","invalid_job"):
        monkeypatch.setattr(d,"queue_audit",lambda *a:{state:1})
        r=d.run()
        assert r["blockers"]==["QUEUE_REVIEW_REQUIRED"]
        assert "book" not in r["checks"] and "context" not in r["checks"]

def test_host_guard_precedes_lock(tmp_path,monkeypatch):
    setup(tmp_path,monkeypatch)
    def denied():
        raise RuntimeError("private path")
    monkeypatch.setattr(d,"require_gamebox",denied)
    r=d.run()
    assert r["blockers"]==["HOST_CHECK_FAILED"] and not r["checks"]

def test_lock_replacement_detected(tmp_path,monkeypatch):
    out=setup(tmp_path,monkeypatch)
    lock=out/"queue"/"heavy.lock"
    with pytest.raises(d.Hold,match="LOCK_IDENTITY_CHANGED"):
        with d.diagnostic_lock(out):
            lock.rename(lock.with_suffix(".old"))
            lock.touch()

def stub_checks(monkeypatch):
    from audiobook import __main__ as cli
    monkeypatch.setattr(cli,"load_config",lambda:{"fixture":True})
    monkeypatch.setattr(d,"queue_audit",lambda *a:{})
    monkeypatch.setattr(d.gc,"available_memory",lambda:64*d.gc.GIB)
    monkeypatch.setattr(d.gc,"resources",lambda *a:{"ram_state":"within_estimate","disk_state":"within_estimate"})
    monkeypatch.setattr(d.paths,"ffmpeg",lambda:True)
    monkeypatch.setattr(d.br,"run",lambda *a,**kw:dict(
        chunk_denominator_complete=kw["expected_sections"] is not None,
        orphan_output_directories=0,unknown_skip_entries=0,
        rows=[{"state":"render_candidate"}],
        transaction_storage={"state":"observed","unsafe_entries":0}))
    monkeypatch.setattr(d.gc,"capture",lambda *a:{"context_sha256":"a"*64})

def test_complete_diagnostic_never_authorizes(tmp_path,monkeypatch):
    out=setup(tmp_path,monkeypatch)
    stub_checks(monkeypatch)
    r=d.run(expected_sections=["01_fixture"])
    assert r["state"]=="technical_review_candidate" and r["diagnostic_complete"]
    assert not r["render_authorized"] and not r["resume_authorized"] and not r["release_authorized"]
    assert r["local_benchmark_required"] and r["owner_listening_required"]
    assert (out/"queue"/"heavy.lock").read_bytes()==b"keep"

def test_no_expected_inventory_keeps_hold(tmp_path,monkeypatch):
    setup(tmp_path,monkeypatch)
    stub_checks(monkeypatch)
    r=d.run()
    assert r["state"]=="hold" and "BOOK_DENOMINATOR_UNVERIFIED" in r["blockers"]

def test_queue_change_disallows_complete_report(tmp_path,monkeypatch):
    setup(tmp_path,monkeypatch)
    stub_checks(monkeypatch)
    observations=iter([{},{},{"pending":1}])
    monkeypatch.setattr(d,"queue_audit",lambda *a:next(observations))
    r=d.run(expected_sections=["01_fixture"])
    assert "QUEUE_CHANGED_DURING_DIAGNOSTIC" in r["blockers"]
    assert not r["diagnostic_complete"]


def test_lock_change_on_exit_never_completes(tmp_path,monkeypatch):
    setup(tmp_path,monkeypatch)
    stub_checks(monkeypatch)
    from contextlib import contextmanager
    @contextmanager
    def changed(out):
        yield lambda:None
        raise d.Hold("LOCK_IDENTITY_CHANGED")
    monkeypatch.setattr(d,"diagnostic_lock",changed)
    r=d.run(expected_sections=["01_fixture"])
    assert "LOCK_IDENTITY_CHANGED" in r["blockers"]
    assert not r["diagnostic_complete"] and r["state"]=="hold"


def test_queue_same_count_content_change_holds(tmp_path,monkeypatch):
    out=setup(tmp_path,monkeypatch)
    stub_checks(monkeypatch)
    done=out/"queue"/"done"
    done.mkdir()
    job=done/"a.json"
    job.write_text('{"status":"done","exit_code":0}')
    def mutate(*a):
        job.write_text('{"status":"done","exit_code":1}')
        return {"context_sha256":"a"*64}
    monkeypatch.setattr(d.gc,"capture",mutate)
    r=d.run(expected_sections=["01_fixture"])
    assert "QUEUE_CHANGED_DURING_DIAGNOSTIC" in r["blockers"]
    assert not r["diagnostic_complete"]


def test_transaction_review_blocks_candidate(tmp_path,monkeypatch):
    setup(tmp_path,monkeypatch)
    stub_checks(monkeypatch)
    from audiobook import render_transaction as rt
    monkeypatch.setattr(rt,"evidence_audit",lambda *a:{"review_required":True})
    r=d.run(expected_sections=["01_fixture"])
    assert "TRANSACTION_EVIDENCE_REVIEW" in r["blockers"] and r["state"]=="hold"
