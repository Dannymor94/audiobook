# CH1 R6 bounded dual-GPU pilot.
import os, sys, time, subprocess, tempfile, shutil, signal, hashlib, zipfile, io, wave, json, re
import importlib.metadata as md
from pathlib import Path

LIMIT=900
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

