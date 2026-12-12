"""Cross-module regression: manual operations cannot race unresolved queue work."""
import json
from contextlib import contextmanager
import pytest
from audiobook import __main__ as cli, jobqueue as jq, paths, reviewed_stage as rs


@pytest.mark.parametrize("args",[
    ["assemble","--section","01_fixture"],
    ["master","--section","01_fixture"],
    ["export","--format","mp3"],
    ["export-sample","--section","01_fixture"],
    ["decisions","apply","fixture.json"],
])
def test_mutating_commands_take_shared_lock(monkeypatch,args):
    events=[]
    monkeypatch.delenv("AUDIOBOOK_CONFIG",raising=False)
    @contextmanager
    def lock(name):
        events.append("enter")
        yield
        events.append("exit")
    monkeypatch.setattr(jq,"heavy_command_lock",lock)
    monkeypatch.setattr(cli,"_dispatch",lambda a:events.append(a.cmd) or 0)
    assert cli.main(args)==0
    assert events==["enter",args[0],"exit"]


@pytest.mark.parametrize("guarded",[True,False])
def test_manual_hold_even_with_free_lock(tmp_path,monkeypatch,guarded):
    monkeypatch.delenv(jq.LOCK_HELD_ENV,raising=False)
    monkeypatch.setattr(paths,"OUT",tmp_path)
    root=jq.queue_root()
    job=jq.add_job(["probe","--max","1"],root)
    record=root/"pending"/(job["id"]+".json")
    record.write_text(json.dumps({**job,"status":"running","process_guard_v1":guarded}),encoding="utf-8")
    before=record.read_bytes()
    with pytest.raises(SystemExit,match="MANUAL_QUEUE_RECOVERY_HOLD"):
        with jq.heavy_command_lock("assemble"):
            pytest.fail("unresolved running marker bypassed")
    assert record.read_bytes()==before


def test_normal_manual_lock(tmp_path,monkeypatch):
    monkeypatch.delenv(jq.LOCK_HELD_ENV,raising=False)
    monkeypatch.setattr(paths,"OUT",tmp_path)
    with jq.heavy_command_lock("assemble"):
        pass


def test_legacy_stage_refuses_transaction_directory(tmp_path,monkeypatch):
    monkeypatch.setattr(paths,"OUT",tmp_path)
    monkeypatch.setattr(rs.chunker,"load_units",lambda *a:[])
    sec=tmp_path/"sections"/"01_fixture"
    (sec/"chunks"/".render-transactions-v1").mkdir(parents=True)
    (sec/"manifest.jsonl").write_text(json.dumps({"id":"0001"}),encoding="utf-8")
    with pytest.raises(ValueError,match="TRANSACTION_LEGACY_MUTATION_HOLD"):
        rs.stage_section("01_fixture","test",{}, {},{}, {})
    assert not (tmp_path/"reviewed_stage").exists()
