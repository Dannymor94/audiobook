"""Read-only reconciliation of exactly the previously submitted public model dataset."""
import hashlib, json, os, re, subprocess, tempfile, zipfile
from pathlib import Path
from huggingface_hub import HfApi, hf_hub_download

REF='dannymorozov/audiobook-ch1-model-r4-49878192575'
MODEL='Qwen/Qwen3-TTS-12Hz-1.7B-Base'
REV='fd4b254389122332181a7c3db7f27e918eec64e3'
SUFFIXES=('.json','.txt','.safetensors','.model','.tiktoken','.jinja')

def expected_manifest():
    info=HfApi().model_info(MODEL,revision=REV,files_metadata=True,token=False)
    if info.sha!=REV: raise RuntimeError('HF_REVISION')
    files=[]
    for s in sorted(info.siblings,key=lambda s:s.rfilename):
        if not s.rfilename.endswith(SUFFIXES): continue
        if not isinstance(s.size,int) or s.size<0: raise RuntimeError('HF_SIZE')
        if s.lfs:
            sha=s.lfs.sha256
        else:
            if s.size>16*1024**2: raise RuntimeError('HF_NON_LFS_LIMIT')
            p=Path(hf_hub_download(MODEL,s.rfilename,revision=REV,token=False))
            data=p.read_bytes()
            if len(data)!=s.size: raise RuntimeError('HF_SMALL_FILE_SIZE')
            sha=hashlib.sha256(data).hexdigest()
        if not isinstance(sha,str) or not re.fullmatch(r'[0-9a-f]{64}',sha): raise RuntimeError('HF_DIGEST')
        files.append({'path':s.rfilename,'bytes':s.size,'sha256':sha})
    if len(files)!=11 or sum(v['bytes'] for v in files)!=4544170364: raise RuntimeError('UPSTREAM_FILE_SET_CHANGED')
    obj={'model':MODEL,'revision':REV,'files':files}
    return (json.dumps(obj,sort_keys=True,indent=2)+'\n').encode()

def read_manifest(root):
    p=root/'model-manifest.json'
    z=root/'model-manifest.json.zip'
    if p.is_file() and not z.exists():
        if p.stat().st_size>256*1024: raise RuntimeError('MANIFEST_SIZE')
        return p.read_bytes()
    if z.is_file() and not p.exists() and z.stat().st_size<256*1024:
        with zipfile.ZipFile(z) as f:
            entries=f.infolist()
            if len(entries)!=1 or entries[0].filename!='model-manifest.json' or entries[0].file_size>256*1024: raise RuntimeError('MANIFEST_ZIP_LAYOUT')
            return f.read(entries[0])
    raise RuntimeError('MANIFEST_DOWNLOAD_LAYOUT')

def main():
    from kaggle.api.kaggle_api_extended import KaggleApi
    from kagglesdk.datasets.types.dataset_api_service import ApiGetDatasetRequest
    if os.environ.get('GITHUB_RUN_ATTEMPT')!='1': raise RuntimeError('NO_RETRY')
    # No credential sent to Hugging Face; metadata and small public files only.
    expected=expected_manifest()
    print('UPSTREAM_MANIFEST_SHA',hashlib.sha256(expected).hexdigest(),flush=True)
    api=KaggleApi();api.authenticate()
    if api.get_config_value('username')!='dannymorozov': raise RuntimeError('ACCOUNT_MISMATCH')
    req=ApiGetDatasetRequest();req.owner_slug,req.dataset_slug=REF.split('/')
    with api.build_kaggle_client() as client:
        meta=client.datasets.dataset_api_client.get_dataset(req).to_dict()
    if meta.get('ref')!=REF or meta.get('isPrivate') is not True or meta.get('currentVersionNumber')!=1: raise RuntimeError('DATASET_METADATA_UNVERIFIED')
    print('MODEL_DATASET_PRIVATE_METADATA_PASS',REF+'/1',flush=True)
    fl=api.dataset_list_files(REF+'/1')
    if fl.error_message or fl.next_page_token or not fl.files: raise RuntimeError('DATASET_FILES_UNVERIFIED')
    names=sorted(f.name for f in fl.files)
    print('MODEL_DATASET_FILES',json.dumps(names),flush=True)
    declared=json.loads(expected)['files']
    layouts=[{'model-manifest.json','model.zip'}, {'model-manifest.json'}|{'model/'+v['path'] for v in declared}]
    if len(names)!=len(set(names)) or set(names) not in layouts: raise RuntimeError('DATASET_LAYOUT_REQUIRES_REVIEW')
    with tempfile.TemporaryDirectory(prefix='r4-manifest-') as tmp:
        subprocess.run(['kaggle','datasets','download','-d',REF+'/1','-f','model-manifest.json','-p',tmp,'-q'],check=True,timeout=60)
        actual=read_manifest(Path(tmp))
    if actual!=expected: raise RuntimeError('MODEL_MANIFEST_UPSTREAM_MISMATCH')
    print('MODEL_DATASET_MANIFEST_PASS',REF+'/1',hashlib.sha256(actual).hexdigest(),len(declared),4544170364,flush=True)
    # This proves the pinned manifest and file list, not the contents of the large weights.
    # Actual bytes must be hashed against this manifest in the GPU notebook before imports.

if __name__=='__main__': main()
