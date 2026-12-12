"""Read-only Gamebox return gate; no queue activation or synthesis."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess

from audiobook import book_readiness as br, gamebox_diagnostic as diagnostic, paths
from audiobook.gamebox import require_gamebox

UNIT="audiobook-queue.service"
PROPERTIES=("LoadState","ActiveState","SubState","UnitFileState","MainPID",
            "ControlPID","KillMode","ControlGroup")


def service_observation():
    """Read the actual installed user unit; never invoke start/stop/enable."""
    command=["systemctl","--user","show",UNIT,*("--property="+p for p in PROPERTIES)]
    r=subprocess.run(command,capture_output=True,text=True,encoding="utf-8",
                     timeout=10,check=False)
    if r.returncode!=0:
        raise ValueError("SERVICE_QUERY_FAILED")
    result={}
    for line in r.stdout.splitlines():
        key,sep,value=line.partition("=")
        if not sep or key not in PROPERTIES or key in result:
            raise ValueError("SERVICE_QUERY_INVALID")
        result[key]=value
    if set(result)!=set(PROPERTIES):
        raise ValueError("SERVICE_QUERY_INCOMPLETE")
    return result


def service_state(observed,*,cgroup_root=Path("/sys/fs/cgroup")):
    blockers=[]
    load=observed["LoadState"]
    if load!="loaded":
        blockers.append("SERVICE_INSTALLATION_UNVERIFIED")
    if observed["ActiveState"]!="inactive" or observed["SubState"]!="dead":
        blockers.append("SERVICE_NOT_STOPPED")
    if observed["UnitFileState"] not in ("disabled","masked"):
        blockers.append("SERVICE_AUTOSTART_NOT_DISABLED")
    if observed["MainPID"]!="0" or observed["ControlPID"]!="0":
        blockers.append("SERVICE_PID_PRESENT")
    if observed["KillMode"]!="control-group":
        blockers.append("SERVICE_KILL_MODE_UNVERIFIED")
    cgroup=observed["ControlGroup"]
    population="not_reported"
    if cgroup:
        try:
            if not cgroup.startswith("/") or cgroup=="/":
                raise ValueError("CGROUP_PATH_INVALID")
            group=(cgroup_root/cgroup.lstrip("/")).resolve()
            if group==cgroup_root.resolve() or not group.is_relative_to(cgroup_root.resolve()):
                raise ValueError("CGROUP_PATH_INVALID")
            events=group/"cgroup.events"
            if not group.exists():
                population="reported_group_absent"
            else:
                pairs=[line.split() for line in events.read_text(encoding="utf-8").splitlines()]
                values=[v[1] for v in pairs if len(v)==2 and v[0]=="populated"]
                if values==["0"]:
                    population="reported_group_empty"
                elif values==["1"]:
                    population="reported_group_populated"
                    blockers.append("SERVICE_CGROUP_POPULATED")
                else:
                    raise ValueError("CGROUP_POPULATION_UNKNOWN")
        except (OSError,ValueError):
            population="unknown"
            blockers.append("SERVICE_CGROUP_UNVERIFIED")
    return dict(blockers=blockers,active=observed["ActiveState"]=="active",
                autostart_disabled=observed["UnitFileState"] in ("disabled","masked"),
                control_group_population=population,
                all_processes_proven_stopped=False)


def run(*,expected_sections=None,remaining_audio_bytes=None):
    report=dict(policy="gamebox-return-v1",state="hold",blockers=[],checks={},
                render_authorized=False,resume_authorized=False,release_authorized=False,
                manual_process_review_required=True,owner_listening_required=True,
                local_benchmark_required=True)
    stage="host"
    try:
        require_gamebox()
        report["checks"]["host"]="approved_hostname"
        stage="environment"
        # This is intentionally the main local CPU configuration, not an A/B
        # environment or an inherited queue-lock authorization.
        if (os.environ.get("AUDIOBOOK_CONFIG") or os.environ.get("AUDIOBOOK_LOCK_HELD")
                or os.environ.get("AUDIOBOOK_RESEARCH_PROCESS_GUARD")
                or os.environ.get("AUDIOBOOK_DEVICE","cpu")!="cpu"):
            report["blockers"].append("UNEXPECTED_RUNTIME_OVERRIDE")
            return report
        stage="service"
        before=service_observation()
        service=service_state(before)
        report["checks"]["service"]=service
        report["blockers"].extend(service["blockers"])
        if report["blockers"]:
            return report
        stage="diagnostic"
        result=diagnostic.run(workers=1,expected_sections=expected_sections,
                              remaining_audio_bytes=remaining_audio_bytes)
        # Keep the report aggregate-only. No model context hash or raw paths.
        checks=result.get("checks",{})
        summary={"state":result["state"],"diagnostic_complete":result["diagnostic_complete"]}
        for key in ("queue","resources","ffmpeg_available","transaction_evidence","pilot_recovery"):
            if key in checks:
                summary[key]=checks[key]
        if "book" in checks:
            summary["book"]={k:checks["book"][k] for k in (
                "sections","active_sections","counted_sections","known_chunks",
                "known_technical_candidates","known_missing_render_candidates",
                "chunk_denominator_complete","section_states")}
        if "context" in checks:
            summary["model_revision"]=checks["context"]["model_revision"]
        report["checks"]["diagnostic"]=summary
        report["blockers"].extend(result["blockers"])
        stage="service_recheck"
        after=service_observation()
        if after!=before or service_state(after)["blockers"]:
            report["blockers"].append("SERVICE_CHANGED_DURING_DIAGNOSTIC")
        if result["state"]!="technical_review_candidate" and not report["blockers"]:
            report["blockers"].append("DIAGNOSTIC_INCOMPLETE")
        if not report["blockers"]:
            report["state"]="local_review_candidate"
    except (Exception,SystemExit):
        report["blockers"].append(stage.upper()+"_CHECK_FAILED")
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-sections-file",type=Path)
    parser.add_argument("--expected-sections-sha256")
    parser.add_argument("--remaining-audio-bytes",type=int)
    args=parser.parse_args()
    if (args.expected_sections_file is None)!=(args.expected_sections_sha256 is None):
        parser.error("EXPECTED_SECTIONS_FILE_AND_PIN_REQUIRED")
    if args.remaining_audio_bytes is not None and args.remaining_audio_bytes<0:
        parser.error("INVALID_REMAINING_AUDIO_BYTES")
    try:
        require_gamebox()
        expected=None if args.expected_sections_file is None else br.read_expected_sections(
            args.expected_sections_file,args.expected_sections_sha256)
    except (Exception,SystemExit):
        print(json.dumps({"state":"hold","blockers":["HOST_OR_INVENTORY_CHECK_FAILED"],
                          "render_authorized":False,"resume_authorized":False}))
        return 2
    result=run(expected_sections=expected,remaining_audio_bytes=args.remaining_audio_bytes)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result["state"]=="local_review_candidate" else 2


if __name__=="__main__":
    raise SystemExit(main())
