# Run only after manually enabling T4 x2 and Internet in the Kaggle editor.
import os, sys, time, subprocess, tempfile, shutil, importlib.metadata as md
from pathlib import Path
from IPython.display import display, Audio
start = time.monotonic()
limit = 600
out = Path('/kaggle/working')
worker = r"""
import json, time, hashlib, importlib.metadata as md
from pathlib import Path
import zipfile, io
import torch, numpy as np, soundfile as sf
from huggingface_hub import HfApi
from qwen_tts import Qwen3TTSModel
out=Path('/kaggle/working')
model_id='Qwen/Qwen3-TTS-12Hz-1.7B-Base'
text='На столе лежал старый ключ. За окном тихо шумел дождь.'
assert torch.cuda.is_available() and 'T4' in torch.cuda.get_device_name(0)
torch.manual_seed(42)
torch.cuda.manual_seed_all(42)
revision=HfApi().model_info(model_id, token=False).sha
assert revision and len(revision)==40
print('MODEL_REVISION',revision,flush=True)
root=Path('/kaggle/input')
wav_name='ref_ch1.wav'
txt_name='ref_ch1.txt'
archives=list(root.rglob('Audiobook-CH1-private-reference.zip'))
wavs_in=list(root.rglob(wav_name))
txts_in=list(root.rglob(txt_name))
if len(archives)==1 and not wavs_in and not txts_in:
    with zipfile.ZipFile(archives[0]) as z:
        def read_exact(name,limit):
            matches=[i for i in z.infolist() if Path(i.filename).name==name and not i.is_dir()]
            assert len(matches)==1 and matches[0].file_size<=limit
            return z.read(matches[0])
        wav_bytes=read_exact(wav_name,10*1024*1024)
        txt_bytes=read_exact(txt_name,65536)
elif len(wavs_in)==len(txts_in)==1 and not archives:
    assert wavs_in[0].stat().st_size<=10*1024*1024 and txts_in[0].stat().st_size<=65536
    wav_bytes=wavs_in[0].read_bytes()
    txt_bytes=txts_in[0].read_bytes()
else: raise RuntimeError('REFERENCE_INPUT_AMBIGUOUS')
assert hashlib.sha256(wav_bytes).hexdigest()=='42e4a5433fec5d1361f001c8aaf66756c76c18e3347dbdf49c034f6270beb9e3', 'REFERENCE_SHA_MISMATCH'
assert hashlib.sha256(txt_bytes).hexdigest()=='16e7a8102e2daf45c5ce44dfe259ba8d773806c72c77854d63146140dcb66977', 'TRANSCRIPT_SHA_MISMATCH'
audio,ref_sr=sf.read(io.BytesIO(wav_bytes),dtype='float32')
assert audio.ndim==1 and ref_sr==24000 and 23.0<len(audio)/ref_sr<23.3 and np.isfinite(audio).all()
ref_text=txt_bytes.decode('utf-8-sig').strip()
assert 20<len(ref_text)<2000
print('REFERENCE_READ_PASS',hashlib.sha256(wav_bytes).hexdigest(),hashlib.sha256(txt_bytes).hexdigest(),flush=True)
t0=time.perf_counter()
model=Qwen3TTSModel.from_pretrained(model_id,revision=revision,device_map='cuda:0',dtype=torch.float16,attn_implementation='sdpa')
torch.cuda.synchronize(0)
load=time.perf_counter()-t0
print('MODEL_LOAD_PASS',round(load,2),flush=True)
torch.cuda.reset_peak_memory_stats(0)
t0=time.perf_counter()
with torch.inference_mode():
    prompt=model.create_voice_clone_prompt(ref_audio=(audio,ref_sr),ref_text=ref_text,x_vector_only_mode=False)
    wavs,sr=model.generate_voice_clone(text=text,language='Russian',voice_clone_prompt=prompt,temperature=1.0,max_new_tokens=256)
torch.cuda.synchronize(0)
seconds=time.perf_counter()-t0
assert len(wavs)==1
wav=np.asarray(wavs[0]).squeeze()
assert wav.ndim==1 and sr>0 and 0<len(wav)/sr<256/12*0.95 and np.isfinite(wav).all() and np.max(np.abs(wav))>1e-5
p=out/'ch1-author-pilot.wav'
sf.write(p,wav,sr,subtype='PCM_16')
info=sf.info(p)
assert info.frames==len(wav) and info.samplerate==sr
report=dict(model=model_id,revision=revision,voice='author_icl_unverified',reference_sha256=hashlib.sha256(wav_bytes).hexdigest(),transcript_sha256=hashlib.sha256(txt_bytes).hexdigest(),dtype='float16',attention='sdpa',text=text,seed=42,device=torch.cuda.get_device_name(0),gpu_count=torch.cuda.device_count(),load_seconds=round(load,3),generation_seconds=round(seconds,3),audio_seconds=round(len(wav)/sr,3),rtf=round(seconds/(len(wav)/sr),4),peak_allocated_gib=round(torch.cuda.max_memory_allocated(0)/2**30,3),sample_rate=sr,sha256=hashlib.sha256(p.read_bytes()).hexdigest(),versions={k:md.version(k) for k in ('qwen-tts','torch','transformers','accelerate')})
(out/'ch1-author-pilot-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
print('CH1_AUTHOR_TECHNICAL_PASS',json.dumps(report,ensure_ascii=False),flush=True)
"""
def run(args,env=None):
    remaining=limit-(time.monotonic()-start)
    if remaining<=0: raise TimeoutError('Local time limit reached')
    subprocess.run(args,check=True,timeout=remaining,env=env)
try:
    # CPU-safe even if provider unexpectedly executes QUICK_SAVE.
    if not shutil.which('nvidia-smi'):
        raise RuntimeError('No GPU: no install or download performed')
    gpu=subprocess.run(['nvidia-smi','-L'],capture_output=True,text=True,timeout=15,check=True).stdout
    assert gpu.count('Tesla T4')==2, 'Expected exactly two Tesla T4'
    print(gpu,flush=True)
    assert not any((out/n).exists() for n in ('ch1-author-pilot.wav','ch1-author-pilot-report.json')), 'Existing author pilot output; do not retry'
    if not shutil.which('sox'): raise RuntimeError('SoX missing; stop session')
    with tempfile.TemporaryDirectory(prefix='k4-') as tmp:
        p=Path(tmp)
        constraints=p/'constraints.txt'
        constraints.write_text('\n'.join(k+'=='+md.version(k) for k in ('torch','torchaudio','numpy'))+'\n')
        print('INSTALL_START',flush=True)
        run([sys.executable,'-m','pip','install','--disable-pip-version-check','--no-input','--retries','0','--timeout','30','-c',str(constraints),'qwen-tts==0.1.1'])
        print('INSTALL_PASS',flush=True)
        script=p/'pilot.py'
        script.write_text(worker)
        env=dict(os.environ,HF_HUB_DISABLE_TELEMETRY='1',HF_HUB_DISABLE_IMPLICIT_TOKEN='1',TOKENIZERS_PARALLELISM='false',PYTHONUNBUFFERED='1')
        env.pop('HF_TOKEN',None)
        run([sys.executable,str(script)],env)
    display(Audio(filename=str(out/'ch1-author-pilot.wav')))
finally:
    print('STOP SESSION NOW — local execution ending does not release Kaggle GPU allocation.',flush=True)
