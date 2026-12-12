"""Real Linux dummy processes only; no TTS, models or author assets."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import pytest
from audiobook import process_guard as pg, jobqueue as jq

pytestmark=pytest.mark.skipif(sys.platform!="linux",reason="Linux parent death guard")

def test_gate_waits_for_callback(tmp_path):
    p=tmp_path/"ran"
    def persisted(pid):
        assert pid>1 and not p.exists()
    assert pg.gated_run([sys.executable,"-c",f"from pathlib import Path; Path({str(p)!r}).touch()"],
                        on_start=persisted)==0
    assert p.exists()

def test_gate_never_execs_after_callback_failure(tmp_path):
    p=tmp_path/"ran"
    def fail(pid):
        raise OSError("fixture disk error")
    with pytest.raises(RuntimeError,match="PROCESS_GUARD_START_HOLD"):
        pg.gated_run([sys.executable,"-c",f"from pathlib import Path; Path({str(p)!r}).touch()"],
                     on_start=fail)
    assert not p.exists()

def test_requires_persistence_callback():
    with pytest.raises(RuntimeError,match="PROCESS_GUARD_PID_CALLBACK_REQUIRED"):
        pg.gated_run([sys.executable,"-c","pass"],on_start=None)

def test_parent_death_stops_released_child(tmp_path):
    ready=tmp_path/"ready"
    marker=tmp_path/"late"
    # Publish PID atomically; the dummy child is bounded even if the guard fails.
    child=f"import os,time; from pathlib import Path; p=Path({str(ready)!r}); t=p.with_suffix('.part'); t.write_text(str(os.getpid())); t.replace(p); time.sleep(2); Path({str(marker)!r}).touch()"
    script=f"import sys; from audiobook.process_guard import gated_run; gated_run([sys.executable,'-c',{child!r}],on_start=lambda pid:None)"
    proc=subprocess.Popen([sys.executable,"-c",script])
    pid=None
    try:
        deadline=time.monotonic()+10
        while not ready.exists() and time.monotonic()<deadline:
            time.sleep(.02)
        pid=int(ready.read_text())
        proc.kill()
        proc.wait(timeout=5)
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            stat=Path(f"/proc/{pid}/stat")
            try:
                status=stat.read_text().rsplit(")",1)[1].split()[0]
            except FileNotFoundError:
                break
            if status=="Z":
                break
            time.sleep(.02)
        else:
            pytest.fail("guarded child still executing")
        assert not marker.exists()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        # Never signal a numeric PID obtained from a file: it may have been
        # reused. The bounded dummy child exits on its own if the guard fails.

def test_guarded_recovery_holds_even_dead_pid(tmp_path,monkeypatch):
    monkeypatch.setenv(pg.ENV,"1")
    root=tmp_path/"queue"
    job=jq.add_job(["probe","--max","1"],root)
    jq.add_job(["probe","--max","2"],root)
    path=root/"pending"/(job["id"]+".json")
    path.write_text(json.dumps({**job,"status":"running","pid":123}))
    before=path.read_bytes()
    ran=[]
    assert jq.run_worker(root,lambda *a:ran.append(a) or 0,alive=lambda pid:False,
                         requeue_interrupted=True,say=lambda s:None)==1
    assert not ran and path.read_bytes()==before

def test_guarded_runner_exception_keeps_running_marker(tmp_path,monkeypatch):
    monkeypatch.setenv(pg.ENV,"1")
    root=tmp_path/"queue"
    job=jq.add_job(["probe","--max","1"],root)
    jq.add_job(["probe","--max","2"],root)
    ran=[]
    def runner(job,log):
        ran.append(job["id"])
        raise RuntimeError("fixture")
    assert jq.run_worker(root,runner,say=lambda s:None)==1
    assert ran==[job["id"]]
    path=root/"pending"/(job["id"]+".json")
    assert json.loads(path.read_text())["status"]=="running"


def test_guarded_hold_persists_across_mode_change(tmp_path,monkeypatch):
    monkeypatch.setenv(pg.ENV,"1")
    root=tmp_path/"queue"
    job=jq.add_job(["probe","--max","1"],root)
    jq.add_job(["probe","--max","2"],root)
    ran=[]
    def runner(job,log):
        ran.append(job["id"])
        return 2
    assert jq.run_worker(root,runner,say=lambda s:None)==1
    path=root/"pending"/(job["id"]+".json")
    before=path.read_bytes()
    row=json.loads(before)
    assert row["status"]=="running" and row["process_guard_v1"] is True
    assert row["guard_exit_code"]==2
    monkeypatch.delenv(pg.ENV)
    assert jq.run_worker(root,runner,alive=lambda pid:False,requeue_interrupted=True,
                         say=lambda s:None)==1
    assert path.read_bytes()==before and ran==[job["id"]]
