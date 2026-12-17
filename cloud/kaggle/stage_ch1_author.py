"""One-time owner-authorized CPU-disabled QUICK_SAVE; never a GPU submission."""
import ast, json, os, re, hashlib, urllib.request, urllib.error, subprocess, tempfile, zipfile
from pathlib import Path
from kagglesdk.kernels.types.kernels_api_service import ApiSaveKernelRequest, ApiGetKernelRequest
from kagglesdk.kernels.types.kernels_enums import KernelExecutionType

MODEL_DATASET="dannymorozov/audiobook-ch1-model-r4-49878192575"
MODEL_MANIFEST_SHA="63bb921cbdd341fb2f40db191cbc1ce8df6cb8892583e480b51f10c72ace6312"

def verify_private_model(api):
    from kagglesdk.datasets.types.dataset_api_service import ApiGetDatasetRequest
    req=ApiGetDatasetRequest()
    req.owner_slug,req.dataset_slug=MODEL_DATASET.split("/")
    with api.build_kaggle_client() as client:
        meta=client.datasets.dataset_api_client.get_dataset(req).to_dict()
    if meta.get("ref")!=MODEL_DATASET or meta.get("isPrivate") is not True or meta.get("currentVersionNumber")!=1:
        raise RuntimeError("MODEL_DATASET_METADATA_UNVERIFIED")
    fl=api.dataset_list_files(MODEL_DATASET+"/1")
    if fl.error_message or fl.next_page_token or not fl.files:
        raise RuntimeError("MODEL_DATASET_FILES_UNVERIFIED")
    names=[f.name for f in fl.files]
    with tempfile.TemporaryDirectory(prefix="stage-r4-manifest-") as tmp:
        subprocess.run(["kaggle","datasets","download","-d",MODEL_DATASET+"/1","-f","model-manifest.json","-p",tmp,"-q"],check=True,timeout=60)
        p=Path(tmp)/"model-manifest.json"
        z=Path(tmp)/"model-manifest.json.zip"
        if p.is_file() and not z.exists() and p.stat().st_size<=256*1024:
            raw=p.read_bytes()
        elif z.is_file() and not p.exists() and z.stat().st_size<=256*1024:
            with zipfile.ZipFile(z) as f:
                entries=f.infolist()
                if len(entries)!=1 or entries[0].filename!="model-manifest.json" or entries[0].file_size>256*1024:
                    raise RuntimeError("MODEL_MANIFEST_ZIP_LAYOUT")
                raw=f.read(entries[0])
        else: raise RuntimeError("MODEL_MANIFEST_LAYOUT")
    if hashlib.sha256(raw).hexdigest()!=MODEL_MANIFEST_SHA: raise RuntimeError("MODEL_MANIFEST_SHA")
    files=json.loads(raw)["files"]
    if len(files)!=11 or sum(v["bytes"] for v in files)!=4544170364:
        raise RuntimeError("MODEL_MANIFEST_COUNT")
    expected={"model-manifest.json"}|{"model/"+v["path"] for v in files}
    if set(names)!=expected or len(names)!=len(expected):
        raise RuntimeError("MODEL_DATASET_LAYOUT")
    print("PRIVATE_MODEL_DATASET_PASS",MODEL_DATASET+"/1",MODEL_MANIFEST_SHA,flush=True)

def attachment_readback_ok(value, expected):
    # Kaggle may omit version labels in GetKernel metadata; current v1 was verified
    # immediately before saving version-qualified data sources.
    return (isinstance(value,list) and len(value)==len(expected)
        and all(isinstance(v,str) for v in value)
        and {v.removesuffix("/1") for v in value}=={v.removesuffix("/1") for v in expected}
        and all(v in expected or v+"/1" in expected for v in value))

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise RuntimeError("REDIRECT_REFUSED")

def rpc(method,payload):
    if method not in {"SaveKernel","GetKernel"}: raise RuntimeError("METHOD_REFUSED")
    request=urllib.request.Request("https://api.kaggle.com/v1/kernels.KernelsApiService/"+method,
        data=json.dumps(payload).encode(),headers={"Authorization":"Bearer "+os.environ["KAGGLE_API_TOKEN"],
        "Content-Type":"application/json","Accept":"application/json"},method="POST")
    try:
        with urllib.request.build_opener(NoRedirect()).open(request,timeout=20) as res:
            data=res.read(2*1024*1024+1)
            if len(data)>2*1024*1024: raise RuntimeError("RESPONSE_SIZE")
            obj=json.loads(data)
            if not isinstance(obj,dict): raise RuntimeError("RESPONSE_SHAPE")
            return obj
    except urllib.error.HTTPError as e:
        raise RuntimeError("HTTP_"+str(e.code)) from None

def main():
    if os.environ.get("GITHUB_RUN_ATTEMPT")!="1": raise RuntimeError("NO_RETRY")
    run=os.environ["GITHUB_RUN_ID"]
    if not re.fullmatch(r"[0-9]{6,20}",run): raise RuntimeError("RUN_ID")
    slug="audiobook-ch1-author-r5-"+run
    ref="dannymorozov/"+slug
    from kaggle.api.kaggle_api_extended import KaggleApi
    api=KaggleApi();api.authenticate()
    if api.get_config_value("username")!="dannymorozov": raise RuntimeError("ACCOUNT_MISMATCH")
    dataset="dannymorozov/audiobook-ch1-reference"
    from kagglesdk.datasets.types.dataset_api_service import ApiGetDatasetRequest
    dr=ApiGetDatasetRequest()
    dr.owner_slug="dannymorozov"
    dr.dataset_slug="audiobook-ch1-reference"
    with api.build_kaggle_client() as client:
        ds=client.datasets.dataset_api_client.get_dataset(dr)
        meta=ds.to_dict()
    if meta.get("ref")!=dataset or meta.get("isPrivate") is not True or meta.get("currentVersionNumber")!=1:
        raise RuntimeError("PRIVATE_DATASET_IDENTITY_UNVERIFIED")
    fl=api.dataset_list_files(dataset+"/1")
    if fl.error_message or fl.next_page_token or not fl.files:
        raise RuntimeError("DATASET_FILES_UNVERIFIED")
    names=sorted(f.name for f in fl.files)
    # Exact expected archive layout, or Kaggle-extracted layout; no arbitrary dataset files.
    allowed={"Audiobook-CH1-private-reference.zip","ref_ch1.wav","ref_ch1.txt","reference-receipt.json"}
    if any(n not in allowed for n in names) or len(names)!=len(set(names)):
        raise RuntimeError("DATASET_CONTENTS_UNVERIFIED")
    if set(names) not in ({"Audiobook-CH1-private-reference.zip"},{"ref_ch1.wav","ref_ch1.txt","reference-receipt.json"}):
        raise RuntimeError("DATASET_LAYOUT_UNVERIFIED")
    print("PRIVATE_REFERENCE_DATASET_PASS",dataset,1,len(names),flush=True)
    verify_private_model(api)
    sources=[dataset+"/1",MODEL_DATASET+"/1"]
    source=Path(__file__).with_name("ch1_author_pilot_cell.py").read_text()
    parsed=ast.parse(source)
    pins=[ast.literal_eval(n.value) for n in parsed.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="MODEL_MANIFEST_SHA" for t in n.targets)]
    if pins!=[MODEL_MANIFEST_SHA]: raise RuntimeError("SOURCE_MODEL_PIN_MISMATCH")
    for n in parsed.body:
        if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="worker" for t in n.targets):
            ast.parse(ast.literal_eval(n.value))
            break
    else: raise RuntimeError("WORKER_MISSING")
    notebook={"nbformat":4,"nbformat_minor":5,"metadata":{"kernelspec":{"display_name":"Python 3","language":"python","name":"python3"}},"cells":[
        {"id":"k4-note","cell_type":"markdown","metadata":{},"source":["# Audiobook CH1 — author pilot R5\n","Private author voice test with synthetic text only. Manually enable GPU T4 x2 and Internet, run the single code cell once. Weights are attached and verified locally; no Hugging Face model download. No system SoX or apt installation; Python dependencies install automatically. Download WAV and JSON from Output before stopping after PASS; stop immediately on error or 10 minutes. Local timeout is not provider timeout. Do not publish or share."]},
        {"id":"k4-code","cell_type":"code","metadata":{},"execution_count":None,"outputs":[],"source":source.splitlines(keepends=True)}]}
    req=ApiSaveKernelRequest()
    req.slug=ref
    req.new_title=slug.replace("-"," ")
    req.text=json.dumps(notebook,ensure_ascii=False)
    req.language="python"
    req.kernel_type="notebook"
    req.is_private=True
    req.enable_gpu=False
    req.enable_tpu=False
    req.enable_internet=False
    req.dataset_data_sources=sources
    req.kernel_execution_type=KernelExecutionType.QUICK_SAVE
    payload=req.to_dict()
    norm={k.replace("_","").lower():v for k,v in payload.items()}
    for k,v in {"slug":ref,"isprivate":True,"enablegpu":False,"enabletpu":False,"enableinternet":False,"kerneltype":"notebook"}.items():
        if k not in norm or type(norm[k])!=type(v) or norm[k]!=v: raise RuntimeError("WIRE_MISMATCH_"+k)
    if norm.get("kernelexecutiontype") not in ("QUICK_SAVE",3): raise RuntimeError("QUICK_SAVE_NOT_SERIALIZED")
    if norm.get("datasetdatasources") != sources or norm.get("machineshape") or any(norm.get(k) for k in ("kerneldatasources","competitiondatasources","modeldatasources")):
        raise RuntimeError("UNEXPECTED_RESOURCE")
    print("CH1_STAGE_INTENT",ref,"QUICK_SAVE GPU=false TPU=false Internet=false",flush=True)
    # Unique run-specific slug, no overwrite or retry. A lookup error never certifies absence.
    lookup=ApiGetKernelRequest();lookup.user_name="dannymorozov";lookup.kernel_slug=slug
    try: rpc("GetKernel",lookup.to_dict())
    except RuntimeError as e:
        if str(e) not in ("HTTP_403","HTTP_404"): raise
    else: raise RuntimeError("SLUG_EXISTS")
    result=rpc("SaveKernel",payload)
    if result.get("error") or result.get("ref","").removeprefix("/code/")!=ref or result.get("versionNumber",result.get("version_number"))!=1:
        raise RuntimeError("SAVE_RECEIPT_UNVERIFIED_NO_RETRY")
    print("CH1_SAVE_ACCEPTED",ref,1,hashlib.sha256(req.text.encode()).hexdigest(),flush=True)
    lookup.version_label=api._kernel_version_label("1")
    obj=rpc("GetKernel",lookup.to_dict())
    meta=obj.get("metadata") or {}
    raw=(obj.get("blob") or {}).get("source")
    normalized={k.replace("_","").lower():v for k,v in meta.items()}
    if normalized.get("currentversionnumber")!=1 or normalized.get("isprivate") is not True:
        raise RuntimeError("SAVED_METADATA_UNVERIFIED")
    if any(normalized.get(k,False) is not False for k in ("enablegpu","enabletpu","enableinternet")):
        raise RuntimeError("UNEXPECTED_ACCELERATOR_OR_NETWORK")
    if not attachment_readback_ok(normalized.get("datasetdatasources"),sources): raise RuntimeError("ATTACHMENT_UNVERIFIED")
    if any(normalized.get(k) for k in ("kerneldatasources","competitiondatasources","modeldatasources")):
        raise RuntimeError("UNEXPECTED_SAVED_RESOURCE")
    if not isinstance(raw,str): raise RuntimeError("SOURCE_READBACK_MISSING")
    received=json.loads(raw)
    if len(received.get("cells",[]))!=2 or "".join(received["cells"][1]["source"])!=source:
        raise RuntimeError("SOURCE_READBACK_MISMATCH")
    print("CH1_STAGE_PASS","https://www.kaggle.com/code/"+ref,flush=True)

if __name__=="__main__":
    try: main()
    except Exception as e:
        # Never log raw API body, token, or provider exceptions.
        print("CH1_STAGE_HOLD",str(e) if isinstance(e,RuntimeError) and re.fullmatch(r"[A-Z0-9_a-z]+",str(e)) else type(e).__name__,flush=True)
        raise SystemExit(1)
