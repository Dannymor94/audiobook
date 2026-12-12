"""Read-only service gate; no real systemctl or models in CI."""
import subprocess
import pytest
from audiobook import gamebox_return as gr

def stopped(**changes):
    return dict(LoadState="loaded",ActiveState="inactive",SubState="dead",
                UnitFileState="disabled",MainPID="0",ControlPID="0",
                KillMode="control-group",ControlGroup="",**{})|changes

@pytest.fixture
def ready(monkeypatch):
    monkeypatch.setattr(gr,"require_gamebox",lambda:None)
    for k in ("AUDIOBOOK_CONFIG","AUDIOBOOK_LOCK_HELD","AUDIOBOOK_RESEARCH_PROCESS_GUARD","AUDIOBOOK_DEVICE"):
        monkeypatch.delenv(k,raising=False)
    monkeypatch.setattr(gr,"service_observation",lambda:stopped())
    monkeypatch.setattr(gr.diagnostic,"run",lambda **kw:dict(
        state="technical_review_candidate",diagnostic_complete=True,blockers=[],checks={}))

@pytest.mark.parametrize("changes,blocker",[
    ({"ActiveState":"active"},"SERVICE_NOT_STOPPED"),
    ({"UnitFileState":"enabled"},"SERVICE_AUTOSTART_NOT_DISABLED"),
    ({"MainPID":"123"},"SERVICE_PID_PRESENT"),
    ({"KillMode":"process"},"SERVICE_KILL_MODE_UNVERIFIED"),
    ({"LoadState":"not-found"},"SERVICE_INSTALLATION_UNVERIFIED")])
def test_service_holds_before_diagnostic(monkeypatch,ready,changes,blocker):
    monkeypatch.setattr(gr,"service_observation",lambda:stopped(**changes))
    monkeypatch.setattr(gr.diagnostic,"run",lambda **kw:pytest.fail("unexpected diagnostic"))
    assert blocker in gr.run()["blockers"]

def test_populated_cgroup_holds(tmp_path):
    group=tmp_path/"fixture"
    group.mkdir()
    (group/"cgroup.events").write_text("populated 1\nfrozen 0\n")
    r=gr.service_state(stopped(ControlGroup="/fixture"),cgroup_root=tmp_path)
    assert r["blockers"]==["SERVICE_CGROUP_POPULATED"]
    (group/"cgroup.events").write_text("populated 0\nfrozen 0\n")
    r=gr.service_state(stopped(ControlGroup="/fixture"),cgroup_root=tmp_path)
    assert not r["blockers"] and not r["all_processes_proven_stopped"]

def test_success_does_not_authorize(ready):
    r=gr.run()
    assert r["state"]=="local_review_candidate"
    assert not r["render_authorized"] and not r["resume_authorized"] and not r["release_authorized"]
    assert r["manual_process_review_required"]

def test_service_change_holds(monkeypatch,ready):
    values=iter([stopped(),stopped(UnitFileState="enabled")])
    monkeypatch.setattr(gr,"service_observation",lambda:next(values))
    r=gr.run()
    assert r["state"]=="hold" and "SERVICE_CHANGED_DURING_DIAGNOSTIC" in r["blockers"]

def test_host_precedes_service(monkeypatch,ready):
    def deny():
        raise RuntimeError("fixture")
    monkeypatch.setattr(gr,"require_gamebox",deny)
    monkeypatch.setattr(gr,"service_observation",lambda:pytest.fail("service"))
    assert gr.run()["blockers"]==["HOST_CHECK_FAILED"]

def test_override_holds(monkeypatch,ready):
    monkeypatch.setenv("AUDIOBOOK_LOCK_HELD","1")
    assert gr.run()["blockers"]==["UNEXPECTED_RUNTIME_OVERRIDE"]

def test_query_is_read_only(monkeypatch):
    def fake(cmd,**kw):
        assert cmd[:4]==["systemctl","--user","show",gr.UNIT]
        return subprocess.CompletedProcess(cmd,0,
            "\n".join(f"{k}={v}" for k,v in stopped().items()),"")
    monkeypatch.setattr(gr.subprocess,"run",fake)
    assert gr.service_observation()==stopped()
