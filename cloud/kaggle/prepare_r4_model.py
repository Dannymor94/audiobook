"""CPU-only public model preparation. No private source or voice read."""
import os, json, hashlib, re, shutil
from pathlib import Path
from huggingface_hub import snapshot_download, HfApi

MODEL='Qwen/Qwen3-TTS-12Hz-1.7B-Base'
REV='fd4b254389122332181a7c3db7f27e918eec64e3'
MAX_BYTES=6*1024**3

def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for chunk in iter(lambda:f.read(8*1024*1024),b''): h.update(chunk)
    return h.hexdigest()

def main():
    if os.environ.get('GITHUB_RUN_ATTEMPT')!='1': raise RuntimeError('NO_RETRY')
    run=os.environ['GITHUB_RUN_ID']
    if not re.fullmatch(r'[0-9]{6,20}',run): raise RuntimeError('RUN_ID')
    root=Path(os.environ['RUNNER_TEMP'])/'r4-public-model'
    root.mkdir(exist_ok=False)
    if shutil.disk_usage(root).free<12*1024**3: raise RuntimeError('DISK_BELOW_12_GIB')
    info=HfApi().model_info(MODEL,revision=REV,files_metadata=True,token=False)
    if info.sha!=REV: raise RuntimeError('REVISION_MISMATCH')
    files={s.rfilename:s.size for s in info.siblings if s.rfilename.endswith(('.json','.txt','.safetensors','.model','.tiktoken','.jinja'))}
    if not files or any(not isinstance(n,int) or n<0 for n in files.values()) or sum(files.values())>MAX_BYTES: raise RuntimeError('MODEL_SIZE')
    if 'model.safetensors' not in files or 'speech_tokenizer/model.safetensors' not in files: raise RuntimeError('MODEL_LAYOUT')
    print('PUBLIC_MODEL_DOWNLOAD_START',REV,sum(files.values()),flush=True)
    model=root/'model'
    snapshot_download(MODEL,revision=REV,local_dir=model,allow_patterns=sorted(files),token=False,max_workers=4)
    shutil.rmtree(model/'.cache',ignore_errors=True)
    actual={p.relative_to(model).as_posix():p for p in model.rglob('*') if p.is_file()}
    if set(actual)!=set(files) or any(p.is_symlink() or p.stat().st_size!=files[n] for n,p in actual.items()): raise RuntimeError('MODEL_LAYOUT_OR_SIZE_MISMATCH')
    manifest={'model':MODEL,'revision':REV,'files':[{'path':n,'bytes':files[n],'sha256':digest(actual[n])} for n in sorted(files)]}
    (root/'model-manifest.json').write_text(json.dumps(manifest,sort_keys=True,indent=2)+'\n')
    slug='audiobook-ch1-model-r4-'+run
    (root/'dataset-metadata.json').write_text(json.dumps({'title':'Audiobook CH1 model R4 '+run,'id':'dannymorozov/'+slug,'licenses':[{'name':'Apache 2.0'}]}))
    print('PUBLIC_MODEL_READY',slug,len(files),sum(files.values()),flush=True)

if __name__=='__main__': main()
