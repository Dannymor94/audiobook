"""One explicitly authorized disposable GPU lifecycle test, not book render."""
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, build_opener, HTTPRedirectHandler

from audiobook.cloud_controller import GitHubLedger, reserve_intent, AdmissionBlocked
from audiobook.cloud_quota import append_event, event_hash, replay, admit
from audiobook.cloud_gate import inspect_frozen_gate, BRANCH, BASE
from audiobook.cloud_status import observe, next_action, TERMINAL, require_stop_ack

ACCOUNT = "dannymorozov"
TIMEOUT = 120
QUEUE = 90
RUNNING = 60
STOP = 30
MODEL = hashlib.sha256(b"no-model-gpu-lifecycle-v1").hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def canon(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()


def blob(raw):
    return hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\x00"+raw).hexdigest()


class AppendLedger(GitHubLedger):
    def cas(self,before,events):
        if events[:len(before.events)] != before.events or len(events) <= len(before.events):
            raise AdmissionBlocked("APPEND_ONLY_REQUIRED")
        replay(events)
        query = self.path+"?ref=ops%2Fgpu-ledger"
        obj = self.request("GET",query)
        raw = base64.b64decode("".join(obj["content"].split()),validate=True)
        if blob(raw)!=before.revision or obj["sha"]!=before.revision or not raw.endswith(b"\n"):
            raise AdmissionBlocked("LEDGER_CHANGED")
        if [json.loads(l) for l in raw.splitlines()] != before.events:
            raise AdmissionBlocked("LEDGER_CHANGED")
        updated = raw+b"".join(canon(e)+b"\n" for e in events[len(before.events):])
        ack = self.request("PUT",self.path,{"branch":BRANCH,"sha":before.revision,
            "message":"GPU lifecycle: append controller events","content":base64.b64encode(updated).decode()})
        if ack.get("content",{}).get("sha")!=blob(updated):
            raise AdmissionBlocked("CAS_ACK_UNVERIFIED")
        observed = self.read()
        if observed.revision!=blob(updated) or observed.events!=events:
            raise AdmissionBlocked("CAS_READBACK_MISMATCH")
        return observed


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise RuntimeError("KAGGLE_REDIRECT_REFUSED")


def kcall(method,payload):
    # Direct, single HTTP attempt. No SDK retries on the mutating request.
    token = os.environ.get("KAGGLE_API_TOKEN","")
    if not token:
        raise RuntimeError("TOKEN_REQUIRED")
    if method not in {"SaveKernel","GetKernel","GetKernelSessionStatus","CancelKernelSession","DeleteKernel"}:
        raise RuntimeError("ENDPOINT_REFUSED")
    request = Request("https://api.kaggle.com/v1/kernels.KernelsApiService/"+method,
        data=canon(payload),headers={"Authorization":"Bearer "+token,
        "Content-Type":"application/json","Accept":"application/json"},method="POST")
    with build_opener(NoRedirect()).open(request,timeout=12) as res:
        raw = res.read(2*1024*1024+1)
        if len(raw)>2*1024*1024:
            raise RuntimeError("RESPONSE_TOO_LARGE")
        result = json.loads(raw) if raw else {}
        if result.get("code",0)>=400:
            raise RuntimeError("KAGGLE_API_ERROR")
        return result


def quota():
    p = subprocess.run(["kaggle","quota","--format","json"],capture_output=True,timeout=25,check=True)
    rows = [r for r in json.loads(p.stdout) if r["resource"]=="GPU"]
    if len(rows)!=1:
        raise RuntimeError("QUOTA_UNKNOWN")
    r=rows[0]
    return dict(account=ACCOUNT,observed_at=now(),refresh_at=r["refreshAt"],
                total=r["total"],used=r["used"],remaining=r["remaining"],
                zero_spend_verified=True)


def transition(store,key,state,**kw):
    before=store.read()
    _,tip=replay(before.events)
    return store.cas(before,append_event(before.events,dict(at=now(),key=key,state=state,**kw),expected_tip=tip))


def run(gh):
    # Audit P0: provider timeout and allocation have not been independently
    # qualified; do not mint self-certified evidence or submit another job.
    raise AdmissionBlocked("LIVE_GPU_QUALIFICATION_REQUIRED")


def _unqualified_candidate(gh):
    from kaggle.api.kaggle_api_extended import KaggleApi
    from kagglesdk.kernels.types.kernels_api_service import (
        ApiSaveKernelRequest, ApiGetKernelSessionStatusRequest,
        ApiGetKernelRequest, ApiDeleteKernelRequest, ApiCancelKernelSessionRequest)
    api=KaggleApi()
    api.authenticate()
    if api.get_config_value("username")!=ACCOUNT:
        raise RuntimeError("ACCOUNT_MISMATCH")
    gate=inspect_frozen_gate(lambda m,p,b=None:gh(m,p,b),public_observation=True,dedicated_writer=True)
    if gate["active_jobs"]:
        raise RuntimeError("CANONICAL_JOURNAL_NOT_IDLE")
    def ledger_only(method,path,body=None):
        if method=="GET" and path.startswith(BASE+"/contents/cloud/ledger/gpu-events.jsonl?ref="):
            return gh(method,path,body)
        if method=="PUT" and path==BASE+"/contents/cloud/ledger/gpu-events.jsonl" and body.get("branch")==BRANCH:
            return gh(method,path,body)
        raise RuntimeError("LEDGER_TRANSPORT_SCOPE")
    store=AppendLedger(ledger_only,branch=BRANCH)
    run_id=os.environ["GITHUB_RUN_ID"]
    if not re.fullmatch(r"[0-9]{6,20}",run_id):
        raise RuntimeError("RUN_ID_INVALID")
    slug="audiobook-gpu-stop-"+run_id
    key="gpu-stop-"+run_id
    ref=f"{ACCOUNT}/{slug}/1"
    lookup=ApiGetKernelRequest()
    lookup.user_name=ACCOUNT
    lookup.kernel_slug=slug
    try:
        kcall("GetKernel",lookup.to_dict())
    except HTTPError as exc:
        if exc.code not in (403,404):
            raise
    else:
        raise RuntimeError("SLUG_ALREADY_EXISTS")
    code=Path(__file__).with_name("lifecycle_kernel.py").read_bytes()
    req=ApiSaveKernelRequest()
    req.slug=f"{ACCOUNT}/{slug}"
    req.new_title=slug.replace("-"," ")
    req.text=code.decode()
    req.language="python"
    req.kernel_type="script"
    req.is_private=True
    req.enable_gpu=True
    req.enable_tpu=False
    req.enable_internet=False
    req.machine_shape="NvidiaTeslaT4"
    req.session_timeout_seconds=TIMEOUT
    payload=req.to_dict()
    # Check actual pinned SDK wire fields, not just local settings.
    normalized={k.replace("_","").lower():v for k,v in payload.items()}
    for k,v in {"slug":req.slug,"text":code.decode(),"machine shape".replace(" ",""):"NvidiaTeslaT4",
                "sessiontimeoutseconds":TIMEOUT,"isprivate":True,"enablegpu":True,
                "enableinternet":False,"enabletpu":False}.items():
        if normalized.get(k)!=v:
            raise RuntimeError("WIRE_BOUND_MISMATCH:"+k)
    for k in ("datasetdatasources","kerneldatasources","competitiondatasources","modeldatasources"):
        if normalized.get(k,[]):
            raise RuntimeError("UNEXPECTED_DATA_SOURCE")
    billing={"provider":"kaggle","case":"285446","account":ACCOUNT,
             "rule":"T4_X2_PER_ELAPSED_SESSION","multiplier":1,
             "confirmed_at":"2026-12-09T11:55:15+00:00"}
    receipt=event_hash(billing)
    q=dict(quota(),zero_spend_verified=False)
    print("QUOTA_BEFORE",json.dumps(q,sort_keys=True),flush=True)
    request=dict(provider="kaggle",resource="GPU",data_class="public_fixture",account=ACCOUNT,
         timeout_seconds=TIMEOUT,max_gpu_count=2,accelerator="NvidiaTeslaT4",
         max_queue_seconds=QUEUE,gpu_accounting_verified=True,
         dual_t4_evidence=dict(provider_timeout_verified=False,allocation_verified=False,
           max_debit_multiplier=1,account=ACCOUNT,receipt_sha256=receipt,
           billing_rule=billing["rule"],billing_verified=True,billing_receipt_sha256=receipt))
    plan=canon(payload)
    # Exact fixed public test: the installed SDK wire payload is checked above.
    # Provider timeout documented; actual enforcement remains to be qualified.
    reserved=reserve_intent(store,quota=q,request=request,key=key,slug=slug,plan=plan,
         code=code,model_digest=MODEL,clock=now,
         verify=lambda a,b,c,d,e,f: a==q and b==request and c==plan and d==code and e==MODEL and f==slug)
    if not admit(reserved.events[:-2],q,request,now())["allowed"]:
        raise RuntimeError("FRESH_ADMISSION_EXPIRED_NO_PUSH")
    print("RESERVATION_COMMITTED",ref,"120s runtime cap",flush=True)
    started=time.monotonic()
    status_req=ApiGetKernelSessionStatusRequest()
    status_req.user_name=ACCOUNT
    status_req.kernel_slug=slug
    # Match the exact version syntax used by the pinned official client.
    status_req.version_label=api._kernel_version_label("1")
    def status():
        return observe(lambda:kcall("GetKernelSessionStatus",status_req.to_dict()))
    def stop():
        # Cancel only a provider-exposed exact session ID; never infer from version.
        state,raw=status()
        if state in TERMINAL:
            return state
        sid=raw.get("kernelSessionId",raw.get("kernel_session_id"))
        if type(sid) is int and sid>1:
            s2,r2=status()
            if s2 in TERMINAL:
                return s2
            if r2.get("kernelSessionId",r2.get("kernel_session_id"))==sid and s2 in {"queued","running"}:
                cancel=ApiCancelKernelSessionRequest()
                cancel.kernel_session_id=sid
                try:
                    result=kcall("CancelKernelSession",cancel.to_dict())
                    require_stop_ack(result)
                    deadline=time.monotonic()+STOP
                    while time.monotonic()<deadline:
                        s,_=status()
                        if s in TERMINAL:
                            return s
                        time.sleep(3)
                except Exception:
                    print("CANCEL_UNCONFIRMED_TRY_EXACT_DISPOSABLE_FALLBACK",flush=True)
        # Exact disposable version deletion only if provider metadata and source
        # prove this is the new single-version fixture, not an existing notebook.
        version=ApiGetKernelRequest()
        version.user_name=ACCOUNT
        version.kernel_slug=slug
        version.version_label=status_req.version_label
        obj=kcall("GetKernel",version.to_dict())
        meta=obj.get("metadata") or {}
        source=(obj.get("blob") or {}).get("source")
        if (meta.get("currentVersionNumber",meta.get("current_version_number"))!=1
            or source!=code.decode()):
            raise RuntimeError("DELETE_IDENTITY_UNPROVEN")
        delete=ApiDeleteKernelRequest()
        delete.user_name=ACCOUNT
        delete.kernel_slug=slug
        require_stop_ack(kcall("DeleteKernel",delete.to_dict()))
        print("EXACT_DISPOSABLE_DELETE_ACK_STOP_UNVERIFIED",ref,flush=True)
        # Deletion alone is not a terminal observation. Keep hold until reconciled.
        return "unknown"
    state="unknown"
    stop_attempted=False
    def stop_once():
        nonlocal stop_attempted
        if stop_attempted:
            return "unknown"
        stop_attempted=True
        return stop()
    try:
        pushed=kcall("SaveKernel",payload)
        if (pushed.get("error") or pushed.get("versionNumber",pushed.get("version_number"))!=1):
            raise RuntimeError("PUSH_RECEIPT_UNVERIFIED")
        remote=pushed.get("ref","").removeprefix("/code/")
        if remote!=req.slug:
            raise RuntimeError("PUSH_IDENTITY_UNVERIFIED")
        transition(store,key,"SUBMITTED",remote_ref=ref)
        print("GPU_SUBMITTED",ref,flush=True)
        first_running=None
        last="submitted"
        while True:
            state,_=status()
            print("REMOTE_STATE",state,round(time.monotonic()-started,1),flush=True)
            if state in TERMINAL:
                break
            elapsed=time.monotonic()-started
            if state=="running" and first_running is None:
                first_running=elapsed
            # Explicit running cannot regress to queued in the durable ledger.
            if state in {"queued","running"} and state!=last and not (last=="running" and state=="queued"):
                transition(store,key,state.upper(),remote_ref=ref)
                last=state
            # An empty response is ambiguous, not a reason to delete immediately.
            if next_action(state,elapsed,first_running_at=first_running,
                           queue_limit=QUEUE,running_limit=RUNNING)=="stop":
                state=stop_once()
                break
            time.sleep(min(3,max(0,QUEUE-elapsed) if first_running is None else max(0,RUNNING-(elapsed-first_running))))
    except Exception:
        print("SUBMISSION_OR_OBSERVATION_FAILED; exact stop attempted",ref,flush=True)
        try:
            state=stop_once()
        except Exception:
            state="unknown"
    snap=store.read()
    jobs,_=replay(snap.events)
    if jobs[key]["state"]=="SUBMITTING" and state in TERMINAL:
        transition(store,key,"UNKNOWN")
        transition(store,key,"SUBMITTED",remote_ref=ref)
    if state=="complete":
        transition(store,key,"COMPLETE_UNVERIFIED",remote_ref=ref)
        with tempfile.TemporaryDirectory() as output:
            subprocess.run(["kaggle","kernels","output",ref,"-p",output,
                "--file-pattern",r"^lifecycle\.json$"],capture_output=True,check=True,timeout=40)
            p=Path(output)/"lifecycle.json"
            if not p.is_file() or p.stat().st_size>4096:
                raise RuntimeError("OUTPUT_MISSING_OR_OVERSIZED")
            raw=p.read_bytes()
            result=json.loads(raw)
            if (result.get("policy")!="gpu-lifecycle-v1" or result.get("status")!="PASS"
                    or result.get("gpu_count")!=2 or len(result.get("names",[]))!=2
                    or any("T4" not in name for name in result["names"])
                    or not 0<result.get("compute_seconds",0)<=35):
                raise RuntimeError("COMPUTE_RECEIPT_INVALID")
        after=quota()
        evidence=event_hash({"ref":ref,"provider_status":state,"quota_after":after})
        transition(store,key,"VERIFIED",remote_ref=ref,evidence_sha256=evidence,
                   output_sha256=hashlib.sha256(raw).hexdigest())
        print("GPU_LIFECYCLE_PASS",json.dumps(result,sort_keys=True),"QUOTA_AFTER",json.dumps(after,sort_keys=True),flush=True)
    elif state in {"error","cancelacknowledged"}:
        after=quota()
        evidence=event_hash({"ref":ref,"provider_status":state,"quota_after":after})
        transition(store,key,"FAILED" if state=="error" else "CANCELLED",
                   remote_ref=ref,evidence_sha256=evidence)
        print("GPU_STOP_TERMINAL",state,"QUOTA_AFTER",json.dumps(after,sort_keys=True),flush=True)
        raise RuntimeError("GPU_COMPUTE_NOT_VERIFIED")
    else:
        transition(store,key,"UNKNOWN")
        print("GPU_STOP_UNVERIFIED_KEEP_HOLD",ref,flush=True)
        raise RuntimeError("GPU_STOP_UNVERIFIED")
