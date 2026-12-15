"""Read-only account probes. Never submits, cancels, deletes or exports private files."""
import json,re,subprocess,os
from datetime import datetime,timezone

REFS={"legacy":"dannymorozov/audiobook-public-smoke-46019695614/1",
      "second_gpu_test":"dannymorozov/audiobook-gpu-stop-48532221601/1",
      "cpu_saved":"dannymorozov/notebook8d772c45a8/1"}
ERRORS={}
def call(*args):
    try:
        p=subprocess.run(["kaggle",*args],capture_output=True,text=True,timeout=45)
        if p.returncode==0:return p.stdout
        # Classify only; never output raw response, credentials, or traceback.
        s=(p.stdout+" "+p.stderr).lower()
        kind="OTHER_CLI_FAILURE"
        for pattern,label in ((r"\b401\b|unauthenticated|unauthorized|invalid.token|expired.token","AUTHENTICATION"),(r"\b403\b|forbidden|permission.denied","PERMISSION"),(r"\b404\b|not.found","NOT_FOUND"),(r"unrecognized.arguments|invalid.choice|no.such.option","CLI_SYNTAX"),(r"\b429\b|rate.limit","RATE_LIMIT"),(r"\b50[0234]\b","PROVIDER_ERROR"),(r"connection|timed.out|name.resolution","NETWORK")):
            if re.search(pattern,s):kind=label;break
        if "modulenotfounderror: no module named 'six'" in s:kind="MISSING_SIX"
        ERRORS[" ".join(args[:2])+(":"+args[2] if args[:2]==("kernels","status") else "")]=kind
        return None
    except subprocess.TimeoutExpired:
        ERRORS[" ".join(args[:2])]="TIMEOUT";return None
def main():
    if not os.environ.get("KAGGLE_API_TOKEN"):
        print("PROBE_BLOCKED_TOKEN_MISSING");return
    raw=call("quota","--format","json")
    result={"observed_at":datetime.now(timezone.utc).isoformat(),"quota":None,"status":{},"cpu_output_file_count":None,"read_only":True}
    if raw:
        try:
            rows=[r for r in json.loads(raw) if r["resource"]=="GPU"]
            if len(rows)==1:result["quota"]={k:rows[0].get(k) for k in ("used","remaining","total","refreshAt")}
        except (ValueError,TypeError,KeyError):pass
    for name,ref in REFS.items():
        raw=call("kernels","status",ref)
        match=re.search(r'has status "([^"]+)"',raw or "")
        result["status"][name]=match[1] if match and re.fullmatch(r"[A-Za-z0-9_.]+",match[1]) else "UNKNOWN"
    # Count only files, no private paths or file contents in logs.
    raw=call("kernels","files",REFS["cpu_saved"],"-v","--page-size","1")
    if raw:
        import csv,io
        try:result["cpu_output_first_page_rows"]=len(list(csv.DictReader(io.StringIO(raw))))
        except csv.Error:pass
    result["legacy_terminal_proven"]=result["status"]["legacy"].split(".")[-1].lower() in ("complete","error","cancelacknowledged")
    # Provider status alone does not release the accounting reservation.
    result["second_terminal_observed"]=result["status"]["second_gpu_test"].split(".")[-1].lower() in ("complete","error","cancelacknowledged")
    result["admission_ready"]=False
    result["classified_errors"]=ERRORS
    print("READ_ONLY_EVIDENCE",json.dumps(result,sort_keys=True),flush=True)

def raw_status_probe():
    """Exact read-only RPC, no retries, no response bodies or tokens in logs."""
    import urllib.request, urllib.error
    from kagglesdk.kernels.types.kernels_api_service import (
        ApiGetKernelSessionStatusRequest, ApiGetKernelRequest,
        ApiCancelKernelSessionRequest, ApiSaveKernelRequest)
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            raise RuntimeError("REDIRECT_REFUSED")
    opener=urllib.request.build_opener(NoRedirect())
    def observe(method, request):
        body=json.dumps(request.to_dict()).encode()
        req=urllib.request.Request(
            "https://api.kaggle.com/v1/kernels.KernelsApiService/"+method,
            data=body,headers={"Authorization":"Bearer "+os.environ["KAGGLE_API_TOKEN"],
            "Content-Type":"application/json","Accept":"application/json"},method="POST")
        try:
            with opener.open(req,timeout=12) as res:
                code=res.status
                data=res.read(2*1024*1024+1)
            if len(data)>2*1024*1024:
                return {"http":code,"error":"RESPONSE_SIZE"}
            obj=json.loads(data)
            if not isinstance(obj,dict):
                return {"http":code,"error":"INVALID_SHAPE"}
            status=obj.get("status")
            known={"complete","error","cancelacknowledged","cancelrequested","queued","running"}
            normalized=status.lower().replace("_","") if isinstance(status,str) else None
            sid=obj.get("kernelSessionId",obj.get("kernel_session_id"))
            return {"http":code,"status_present":"status" in obj,
                    "status":normalized if normalized in known else "UNKNOWN",
                    "session_id_present":type(sid) is int and sid>1,
                    "logical_error":bool(obj.get("error") or obj.get("errorMessage") or obj.get("error_message"))}
        except urllib.error.HTTPError as e:
            return {"http":e.code}
        except Exception as e:
            return {"error":type(e).__name__}
    from kaggle.api.kaggle_api_extended import KaggleApi
    api=KaggleApi()
    out={}
    for key,ref in REFS.items():
        owner,slug,version=ref.split("/")
        row={}
        for method,cls in (("GetKernelSessionStatus",ApiGetKernelSessionStatusRequest),
                           ("GetKernel",ApiGetKernelRequest)):
            req=cls()
            req.user_name=owner
            req.kernel_slug=slug
            req.version_label=api._kernel_version_label(version)
            row[method]=observe(method,req)
        out[key]=row
    stop=ApiCancelKernelSessionRequest()
    stop.kernel_session_id=123456
    save=ApiSaveKernelRequest()
    save.session_timeout_seconds=120
    print("RAW_STATUS_EVIDENCE",json.dumps({"versions":out,
        "cancel_wire_fields":sorted(stop.to_dict()),
        "timeout_wire_fields":[k for k in save.to_dict() if "timeout" in k.lower()],
        "read_only":True,"admission_ready":False},sort_keys=True),flush=True)

if __name__=="__main__":
    main()
    if os.environ.get("KAGGLE_API_TOKEN"):
        raw_status_probe()

