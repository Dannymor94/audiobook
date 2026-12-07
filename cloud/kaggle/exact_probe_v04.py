"""Read-only exact version probe. No raw exception text or user content in logs."""
import os,json,subprocess
from datetime import datetime,timezone
from kaggle.api.kaggle_api_extended import KaggleApi
from requests.exceptions import HTTPError
REFS={"legacy":"dannymorozov/audiobook-public-smoke-46019695614/1","cpu":"dannymorozov/notebook8d772c45a8/1"}
def main():
    api=KaggleApi();api.authenticate()
    result={"observed_at":datetime.now(timezone.utc).isoformat(),"versions":{},"gpu_quota":None}
    for key,ref in REFS.items():
        try:
            r=api.kernels_status(ref)
            result["versions"][key]={"status":str(r.status).split(".")[-1],"session_id_present":bool(getattr(r,"kernel_session_id",None))}
        except HTTPError as e:
            result["versions"][key]={"error":"HTTPError","http_status":e.response.status_code if e.response is not None else None}
        except Exception as e:
            result["versions"][key]={"error":type(e).__name__,"value_error":isinstance(e,ValueError)}
    r=subprocess.run(["kaggle","quota","--format","json"],capture_output=True,text=True,timeout=30)
    if r.returncode==0:
        q=[x for x in json.loads(r.stdout) if x["resource"]=="GPU"]
        if len(q)==1:result["gpu_quota"]={k:q[0].get(k) for k in ("used","remaining","total","refreshAt")}
    # Exact output listing, only counts and presence of expected public filenames.
    r=subprocess.run(["kaggle","kernels","files",REFS["cpu"],"-v","--page-size","100"],capture_output=True,text=True,timeout=30)
    if r.returncode==0:
        import csv,io
        rows=list(csv.DictReader(io.StringIO(r.stdout)))
        result["cpu_files_first_page"]=len(rows)
        result["cpu_manifest_listed"]=any("public-bundle-v03/bundle.json" in str(v) for row in rows for v in row.values())
    result["legacy_hold_released"]=False
    print("EXACT_PROVIDER_EVIDENCE",json.dumps(result,sort_keys=True),flush=True)
if __name__=="__main__":main()
