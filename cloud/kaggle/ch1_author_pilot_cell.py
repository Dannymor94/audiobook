# CH1 author pilot R5 — run this single cell once, with T4 x2 + Internet.
import os, sys, time, subprocess, tempfile, shutil, signal, hashlib, zipfile, io, wave, json, re
import importlib.metadata as md
from pathlib import Path

LIMIT=600
MODEL='Qwen/Qwen3-TTS-12Hz-1.7B-Base'
REVISION='fd4b254389122332181a7c3db7f27e918eec64e3'
WAV_SHA='42e4a5433fec5d1361f001c8aaf66756c76c18e3347dbdf49c034f6270beb9e3'
TXT_SHA='16e7a8102e2daf45c5ce44dfe259ba8d773806c72c77854d63146140dcb66977'
MODEL_MANIFEST_SHA='63bb921cbdd341fb2f40db191cbc1ce8df6cb8892583e480b51f10c72ace6312'
OUT=Path('/kaggle/working')
OUTPUTS=('ch1-author-pilot.wav','ch1-author-pilot-report.json')

def read_reference(root):
    root=Path(root)
    wav_name,txt_name='ref_ch1.wav','ref_ch1.txt'
    archives=list(root.rglob('Audiobook-CH1-private-reference.zip'))
    wavs=list(root.rglob(wav_name))
    txts=list(root.rglob(txt_name))
    if len(archives)==1 and not wavs and not txts:
        with zipfile.ZipFile(archives[0]) as z:
            def exact(name,limit):
                matches=[i for i in z.infolist() if Path(i.filename).name==name and not i.is_dir()]
                if len(matches)!=1 or matches[0].file_size>limit: raise RuntimeError('ARCHIVE_LAYOUT')
                return z.read(matches[0])
            wb,tb=exact(wav_name,10*1024*1024),exact(txt_name,65536)
    elif len(wavs)==len(txts)==1 and not archives:
        if wavs[0].stat().st_size>10*1024*1024 or txts[0].stat().st_size>65536: raise RuntimeError('REFERENCE_SIZE')
        wb,tb=wavs[0].read_bytes(),txts[0].read_bytes()
    else: raise RuntimeError('REFERENCE_INPUT_AMBIGUOUS')
    if hashlib.sha256(wb).hexdigest()!=WAV_SHA or hashlib.sha256(tb).hexdigest()!=TXT_SHA:
        raise RuntimeError('REFERENCE_SHA_MISMATCH')
    with wave.open(io.BytesIO(wb),'rb') as f:
        if (f.getnchannels(),f.getsampwidth(),f.getframerate())!=(1,2,24000) or not 23.0<f.getnframes()/24000<23.3:
            raise RuntimeError('REFERENCE_FORMAT')
        if len(f.readframes(f.getnframes()))!=f.getnframes()*2: raise RuntimeError('REFERENCE_TRUNCATED')
    if not 20<len(tb.decode('utf-8-sig').strip())<2000: raise RuntimeError('TRANSCRIPT_FORMAT')
    return wb,tb

def run(args,deadline,env=None,phase='PROCESS',cap=None):
    remaining=deadline-time.monotonic()
    if cap is not None: remaining=min(remaining,cap)
    if remaining<=0: raise TimeoutError(phase+'_DEADLINE')
    p=subprocess.Popen(args,env=env,start_new_session=True)
    try:
        rc=p.wait(timeout=remaining)
        if rc: raise RuntimeError(phase+'_EXIT_'+str(rc))
    except BaseException:
        # Terminate the whole process group, not only the direct child.
        try: os.killpg(p.pid,signal.SIGTERM)
        except ProcessLookupError: pass
        try: p.wait(timeout=3)
        except subprocess.TimeoutExpired: pass
        try: os.killpg(p.pid,signal.SIGKILL)
        except ProcessLookupError: pass
        p.wait()
        raise

def require_12hz_model(model):
    # The 25Hz tokenizer uses a system SoX executable; the 12Hz numpy
    # encode/decode path is tested separately with real public weights.
    cfg=json.loads((Path(model)/'config.json').read_text())
    tok=json.loads((Path(model)/'speech_tokenizer/config.json').read_text())
    if (cfg.get('tokenizer_type')!='qwen3_tts_tokenizer_12hz'
        or cfg.get('tts_model_type')!='base'
        or tok.get('model_type')!='qwen3_tts_tokenizer_12hz'):
        raise RuntimeError('MODEL_NOT_12HZ_BASE')
    print('MODEL_12HZ_PASS SYSTEM_SOX='+('present' if shutil.which('sox') else 'absent'),flush=True)

def create_isolated_python(root,deadline,env):
    # Kaggle may lack working ensurepip. Never invoke it and never install into base.
    root=Path(root)
    if root.exists(): raise RuntimeError('VENV_ALREADY_EXISTS')
    run([sys.executable,'-m','venv','--without-pip','--system-site-packages',str(root)],deadline,env,'VENV',cap=60)
    py=str(root/'bin/python')
    run([py,'-c',"import sys,pathlib; assert pathlib.Path(sys.prefix).resolve()==pathlib.Path(sys.argv[1]).resolve() and sys.prefix!=sys.base_prefix",str(root)],deadline,env,'VENV_IDENTITY',cap=10)
    installer=installer_command(py)
    probe=installer+['list','--python',py] if installer[-1]=='pip' else installer+['--version']
    run(probe,deadline,env,'INSTALLER_TARGET',cap=20)
    print('VENV_PASS_WITHOUT_ENSUREPIP',flush=True)
    return py

def installer_command(py):
    # pip is optional in uv-created environments. uv targets the verified venv directly.
    import importlib.util
    if importlib.util.find_spec('pip') is not None:
        return [sys.executable,'-m','pip','--python',str(py)]
    uv=shutil.which('uv')
    if not uv: raise RuntimeError('NO_PIP_OR_UV')
    return [uv,'pip']

def isolated_pip(py,args,deadline,env):
    command=installer_command(py)
    if command[-1]=='pip' and command[0]!=sys.executable:
        if not args or args[0]!='install': raise RuntimeError('UV_INSTALL_ONLY')
        # uv uses its own retry/timeout controls, not pip-specific flags.
        tail=list(args[1:])
        for flag in ('--retries','--timeout'):
            if flag in tail:
                i=tail.index(flag);del tail[i:i+2]
        tail=[v for v in tail if v!='--no-input']
        env=dict(env,UV_HTTP_RETRIES='0',UV_HTTP_TIMEOUT='30')
        command+=['install','--python',str(py),*tail]
    else:
        command+=list(args)
    run(command,deadline,env,'PIP')

def verify_model_bundle(root, scratch, deadline):
    # Pinned by read-only reconciliation; hash every weight before loading.
    if not re.fullmatch(r'[0-9a-f]{64}',MODEL_MANIFEST_SHA): raise RuntimeError('MODEL_MANIFEST_NOT_PINNED')
    manifests=list(Path(root).rglob('model-manifest.json'))
    if len(manifests)!=1 or manifests[0].is_symlink() or manifests[0].stat().st_size>256*1024: raise RuntimeError('MODEL_MANIFEST_LAYOUT')
    manifest_path=manifests[0]
    raw=manifest_path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=MODEL_MANIFEST_SHA: raise RuntimeError('MODEL_MANIFEST_SHA')
    manifest=json.loads(raw)
    if manifest.get('model')!=MODEL or manifest.get('revision')!=REVISION: raise RuntimeError('MODEL_IDENTITY')
    entries=manifest.get('files')
    if not isinstance(entries,list) or not 1<=len(entries)<=128: raise RuntimeError('MODEL_MANIFEST_FILES')
    expected={}
    total=0
    for item in entries:
        name=item['path']; size=item['bytes']; sha=item['sha256']
        if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*',name) or any(v in ('.','..') for v in name.split('/')) or name in expected:
            raise RuntimeError('MODEL_PATH')
        if type(size)!=int or size<0 or not re.fullmatch(r'[0-9a-f]{64}',sha): raise RuntimeError('MODEL_FILE_RECORD')
        total+=size
        expected[name]=(size,sha)
    if total>6*1024**3 or not {'config.json','model.safetensors','speech_tokenizer/model.safetensors'}.issubset(expected): raise RuntimeError('MODEL_REQUIRED_FILES')
    def copy_and_check(source, name, target=None):
        size,sha=expected[name]; h=hashlib.sha256(); count=0
        sink=target.open('xb') if target is not None else None
        try:
            while True:
                if time.monotonic()>=deadline: raise TimeoutError('MODEL_VERIFY_DEADLINE')
                chunk=source.read(8*1024*1024)
                if not chunk: break
                count+=len(chunk)
                if count>size: raise RuntimeError('MODEL_SIZE_MISMATCH')
                h.update(chunk)
                if sink is not None: sink.write(chunk)
        finally:
            if sink is not None: sink.close()
        if count!=size or h.hexdigest()!=sha: raise RuntimeError('MODEL_FILE_SHA_MISMATCH')
    base=manifest_path.parent
    directory=base/'model'; archive=base/'model.zip'
    if directory.is_dir() and not archive.exists():
        actual={p.relative_to(directory).as_posix():p for p in directory.rglob('*') if p.is_file()}
        if set(actual)!=set(expected) or any(p.is_symlink() for p in directory.rglob('*')) or directory.is_symlink(): raise RuntimeError('MODEL_DIRECTORY_LAYOUT')
        for name,p in actual.items():
            with p.open('rb') as source: copy_and_check(source,name)
        model=directory
    elif archive.is_file() and not archive.is_symlink() and not directory.exists():
        model=Path(scratch)/'model'
        if shutil.disk_usage(scratch).free<total+1024**3: raise RuntimeError('MODEL_EXTRACTION_DISK')
        model.mkdir(exist_ok=False)
        with zipfile.ZipFile(archive) as z:
            mapping={}
            for info in z.infolist():
                if info.is_dir(): continue
                name=info.filename.removeprefix('model/')
                if name not in expected or name in mapping or info.file_size!=expected[name][0] or ((info.external_attr>>16)&0o170000)==0o120000: raise RuntimeError('MODEL_ARCHIVE_LAYOUT')
                mapping[name]=info
            if set(mapping)!=set(expected): raise RuntimeError('MODEL_ARCHIVE_MISSING')
            for name,info in mapping.items():
                target=model/name;target.parent.mkdir(parents=True,exist_ok=True)
                with z.open(info) as source: copy_and_check(source,name,target)
    else: raise RuntimeError('MODEL_DATASET_LAYOUT')
    print('MODEL_DATASET_SHA_PASS',len(expected),total,flush=True)
    return model

worker = r"""
import os,sys,json,time,hashlib,importlib.metadata as md
from pathlib import Path
import torch,numpy as np,soundfile as sf
from qwen_tts import Qwen3TTSModel
root=Path(sys.argv[1]);out=Path('/kaggle/working')
model_id='Qwen/Qwen3-TTS-12Hz-1.7B-Base'
revision='fd4b254389122332181a7c3db7f27e918eec64e3'
text='На столе лежал старый ключ. За окном тихо шумел дождь.'
assert torch.cuda.is_available() and torch.cuda.device_count()==2 and 'T4' in torch.cuda.get_device_name(0)
assert md.version('qwen-tts')=='0.1.1' and md.version('transformers')=='4.57.3' and md.version('accelerate')=='1.12.0'
for name,expected in [('ref_ch1.wav','42e4a5433fec5d1361f001c8aaf66756c76c18e3347dbdf49c034f6270beb9e3'),('ref_ch1.txt','16e7a8102e2daf45c5ce44dfe259ba8d773806c72c77854d63146140dcb66977')]:
    assert hashlib.sha256((root/name).read_bytes()).hexdigest()==expected,'REFERENCE_SHA_MISMATCH'
torch.manual_seed(42);torch.cuda.manual_seed_all(42)
t0=time.perf_counter()
model=Qwen3TTSModel.from_pretrained(str(Path(sys.argv[2])),device_map='cuda:0',dtype=torch.float16,attn_implementation='sdpa',local_files_only=True)
torch.cuda.synchronize(0)
load=time.perf_counter()-t0
print('MODEL_LOAD_PASS',round(load,2),flush=True)
audio,ref_sr=sf.read(root/'ref_ch1.wav',dtype='float32')
assert audio.ndim==1 and ref_sr==24000 and np.isfinite(audio).all()
ref_text=(root/'ref_ch1.txt').read_text(encoding='utf-8-sig').strip()
torch.cuda.reset_peak_memory_stats(0)
t0=time.perf_counter()
with torch.inference_mode():
    prompt=model.create_voice_clone_prompt(ref_audio=(audio,ref_sr),ref_text=ref_text,x_vector_only_mode=False)
    torch.cuda.synchronize(0)
    prompt_seconds=time.perf_counter()-t0
    t0=time.perf_counter()
    wavs,sr=model.generate_voice_clone(text=text,language='Russian',voice_clone_prompt=prompt,temperature=1.0,max_new_tokens=256)
torch.cuda.synchronize(0)
seconds=time.perf_counter()-t0
assert len(wavs)==1
wav=np.asarray(wavs[0]).squeeze()
assert wav.ndim==1 and sr==24000 and 0<len(wav)/sr<256/12*0.95 and np.isfinite(wav).all() and np.max(np.abs(wav))>1e-5
p=out/'ch1-author-pilot.wav';tmp=p.with_suffix('.wav.part')
sf.write(tmp,wav,sr,subtype='PCM_16',format='WAV')
info=sf.info(tmp)
assert info.frames==len(wav) and info.samplerate==sr
os.replace(tmp,p)
report=dict(model=model_id,revision=revision,voice='author_icl_unverified',reference_sha256='42e4a5433fec5d1361f001c8aaf66756c76c18e3347dbdf49c034f6270beb9e3',transcript_sha256='16e7a8102e2daf45c5ce44dfe259ba8d773806c72c77854d63146140dcb66977',dtype='float16',attention='sdpa',text=text,seed=42,device=torch.cuda.get_device_name(0),gpu_count=torch.cuda.device_count(),load_seconds=round(load,3),prompt_seconds=round(prompt_seconds,3),generation_seconds=round(seconds,3),audio_seconds=round(len(wav)/sr,3),rtf=round(seconds/(len(wav)/sr),4),peak_allocated_gib=round(torch.cuda.max_memory_allocated(0)/2**30,3),peak_reserved_gib=round(torch.cuda.max_memory_reserved(0)/2**30,3),sample_rate=sr,sha256=hashlib.sha256(p.read_bytes()).hexdigest(),versions={k:md.version(k) for k in ('qwen-tts','torch','torchaudio','numpy','transformers','accelerate')})
rp=out/'ch1-author-pilot-report.json';rtmp=rp.with_suffix('.json.part')
rtmp.write_text(json.dumps(report,ensure_ascii=False,indent=2))
os.replace(rtmp,rp)
print('CH1_AUTHOR_TECHNICAL_PASS',json.dumps(report,ensure_ascii=False),flush=True)
"""
def main():
    deadline=time.monotonic()+LIMIT
    try:
        if not shutil.which('nvidia-smi'): raise RuntimeError('GPU_REQUIRED_NO_INSTALL')
        gpu=subprocess.run(['nvidia-smi','-L'],capture_output=True,text=True,timeout=15,check=True).stdout
        if gpu.count('Tesla T4')!=2: raise RuntimeError('T4_X2_REQUIRED')
        print('GPU_PASS T4 x2',flush=True)
        if any((OUT/n).exists() or (OUT/n).with_suffix(Path(n).suffix+'.part').exists() for n in OUTPUTS): raise RuntimeError('OUTPUT_EXISTS_NO_RETRY')
        wb,tb=read_reference('/kaggle/input')
        print('REFERENCE_READ_PASS',flush=True)
        if shutil.disk_usage(OUT).free<2*1024**3: raise RuntimeError('DISK_BELOW_2_GIB')
        env=dict(os.environ,DEBIAN_FRONTEND='noninteractive',HF_HUB_DISABLE_TELEMETRY='1',HF_HUB_DISABLE_IMPLICIT_TOKEN='1',TOKENIZERS_PARALLELISM='false',PYTHONUNBUFFERED='1',PIP_DISABLE_PIP_VERSION_CHECK='1')
        for k in ('HF_TOKEN','HUGGING_FACE_HUB_TOKEN','HF_HUB_OFFLINE','TRANSFORMERS_OFFLINE'):
            env.pop(k,None)
        with tempfile.TemporaryDirectory(prefix='ch1-r5-',dir=OUT) as tmp:
            p=Path(tmp)
            model=verify_model_bundle('/kaggle/input',p,deadline)
            require_12hz_model(model)
            # Isolate pip writes; inherit Kaggle's existing GPU-enabled torch.
            py=create_isolated_python(p/'venv',deadline,env)
            constraints=p/'constraints.txt'
            constraints.write_text('\n'.join(k+'=='+md.version(k) for k in ('torch','torchaudio','numpy'))+'\n')
            print('INSTALL_START',flush=True)
            isolated_pip(py,['install','--no-input','--retries','0','--timeout','30','-c',str(constraints),'qwen-tts==0.1.1','transformers==4.57.3','accelerate==1.12.0'],deadline,env)
            # Verify CUDA packages were not replaced by pip inside the venv.
            expected={k:[md.version(k),str(md.distribution(k).locate_file(k).resolve())] for k in ('torch','torchaudio','numpy')}
            import json
            run([py,'-c',"import importlib.metadata as m,json,sys; expected=json.loads(sys.argv[1]); actual={k:[m.version(k),str(m.distribution(k).locate_file(k).resolve())] for k in expected}; assert actual==expected,'BASE_GPU_PACKAGE_CHANGED'; print('GPU_PACKAGE_IDENTITY_PASS',flush=True)",json.dumps(expected)],deadline,env,'GPU_PACKAGE_IDENTITY',cap=20)
            run([py,'-c',"import torch,torchaudio,numpy,librosa,soundfile,sox; from qwen_tts import Qwen3TTSModel; assert torch.cuda.is_available() and torch.cuda.device_count()==2; print('IMPORT_PASS',flush=True)"],deadline,env,'IMPORT')
            print('INSTALL_PASS',flush=True)
            # All weights already verified from the attached private Dataset. No HF download.
            (p/'ref_ch1.wav').write_bytes(wb);(p/'ref_ch1.txt').write_bytes(tb)
            script=p/'pilot.py';script.write_text(worker)
            env.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
            run([py,str(script),str(p),str(model)],deadline,env,'SYNTH')
        from IPython.display import display,Audio,FileLink
        display(Audio(filename=str(OUT/OUTPUTS[0])))
        for n in OUTPUTS: display(FileLink(str(OUT/n)))
        print('DOWNLOAD WAV AND JSON NOW from Output /kaggle/working, then stop session.',flush=True)
    finally:
        print('STOP SESSION after downloading outputs or immediately on error. Local deadline does not release Kaggle GPU allocation.',flush=True)

if __name__=='__main__':
    main()
