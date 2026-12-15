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
if __name__=="__main__":main()
