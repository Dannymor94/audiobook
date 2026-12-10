"""Read-only post-stop evidence for the exact disposable test notebook."""
import json, os, subprocess
from datetime import datetime, timezone
from urllib.error import HTTPError
from lifecycle_smoke import kcall, quota, ACCOUNT
from kagglesdk.kernels.types.kernels_api_service import ApiGetKernelRequest, ApiGetKernelSessionStatusRequest
from kaggle.api.kaggle_api_extended import KaggleApi

def main():
    api=KaggleApi()
    api.authenticate()
    if api.get_config_value("username")!=ACCOUNT:
        raise RuntimeError("ACCOUNT_MISMATCH")
    slug="audiobook-gpu-stop-48532221601"
    ref=f"{ACCOUNT}/{slug}/1"
    result={"ref":ref,"observed_at":datetime.now(timezone.utc).isoformat(),"quota":quota()}
    for method,cls in [("GetKernel",ApiGetKernelRequest),("GetKernelSessionStatus",ApiGetKernelSessionStatusRequest)]:
        req=cls()
        req.user_name=ACCOUNT
        req.kernel_slug=slug
        req.version_label=api._kernel_version_label("1")
        try:
            raw=kcall(method,req.to_dict())
        except HTTPError as exc:
            result[method]={"http_status":exc.code}
        except Exception as exc:
            result[method]={"error_type":type(exc).__name__}
        else:
            result[method]={"http_status":200,"status_present":"status" in raw,
                            "status":raw.get("status"),"metadata_present":bool(raw.get("metadata"))}
    p=subprocess.run(["kaggle","kernels","status",ref],capture_output=True,timeout=25,text=True)
    result["cli_status_exit_code"]=p.returncode
    # Existing CPU notebook is a positive control for the same status route.
    # No new notebook, execution, deletion or credential output.
    from kagglesdk.kernels.types.kernels_api_service import ApiGetKernelSessionStatusResponse
    control_ref=f"{ACCOUNT}/notebook8d772c45a8/1"
    req=ApiGetKernelSessionStatusRequest()
    req.user_name=ACCOUNT
    req.kernel_slug="notebook8d772c45a8"
    req.version_label=api._kernel_version_label("1")
    control={}
    try:
        raw=kcall("GetKernelSessionStatus",req.to_dict())
        control["http_status"]=200
        control["status_present"]="status" in raw
        control["known_fields_present"]=[k for k in ("status","failureMessage","failure_message","kernelSessionId","kernel_session_id") if k in raw]
        control["wire_status_type"]=type(raw.get("status")).__name__
        try:
            state=str(ApiGetKernelSessionStatusResponse.from_dict(raw).status).split(".")[-1].lower().replace("_","")
            control["parsed_state"]=state if state in {"queued","running","complete","error","cancelacknowledged","cancelrequested","unknown"} else "unrecognized"
        except Exception as exc:
            control["parse_error"]=type(exc).__name__
    except HTTPError as exc:
        control["http_status"]=exc.code
    except Exception as exc:
        control["error_type"]=type(exc).__name__
    try:
        state=str(api.kernels_status(control_ref).status).split(".")[-1].lower().replace("_","")
        control["sdk_state"]=state if state in {"queued","running","complete","error","cancelacknowledged","cancelrequested","unknown"} else "unrecognized"
    except Exception as exc:
        control["sdk_error"]=type(exc).__name__
    result["cpu_status_control"]=control
    # Redact raw response; never expose tokens or private details.
    print("POST_STOP_EVIDENCE",json.dumps(result,sort_keys=True),flush=True)

if __name__=="__main__":
    main()
