"""Real 12Hz public tokenizer smoke test, no author data, no GPU, no apt/SoX."""
import os,sys,hashlib,json,shutil,tempfile,subprocess
from pathlib import Path
from reconcile_r4_model import expected_manifest,MODEL,REV
from ch1_author_pilot_cell import MODEL_MANIFEST_SHA,require_12hz_model
from huggingface_hub import hf_hub_download

def main():
    if os.environ.get('GITHUB_RUN_ATTEMPT')!='1': raise RuntimeError('NO_RETRY')
    if shutil.which('sox'): raise RuntimeError('CPU_PROOF_REQUIRES_NO_SYSTEM_SOX')
    raw=expected_manifest()
    if hashlib.sha256(raw).hexdigest()!=MODEL_MANIFEST_SHA: raise RuntimeError('MANIFEST_SHA')
    files=[v for v in json.loads(raw)['files'] if v['path']=='config.json' or v['path'].startswith('speech_tokenizer/')]
    if len(files)!=5 or sum(v['bytes'] for v in files)>2*1024**3: raise RuntimeError('TOKENIZER_FILE_SET')
    with tempfile.TemporaryDirectory(prefix='r5-codec-') as tmp:
        root=Path(tmp)/'model';root.mkdir()
        for v in files:
            p=Path(hf_hub_download(MODEL,v['path'],revision=REV,token=False))
            h=hashlib.sha256()
            with p.open('rb') as f:
                for chunk in iter(lambda:f.read(8*1024*1024),b''): h.update(chunk)
            if p.stat().st_size!=v['bytes'] or h.hexdigest()!=v['sha256']: raise RuntimeError('TOKENIZER_SHA')
            target=root/v['path'];target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(p,target)
        require_12hz_model(root)
        print('R5_TOKENIZER_PUBLIC_BYTES_PASS',len(files),sum(v['bytes'] for v in files),flush=True)
        env=dict(os.environ,HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',CUDA_VISIBLE_DEVICES='',OMP_NUM_THREADS='2',MKL_NUM_THREADS='2')
        subprocess.run([sys.executable,'-c','''
import sys,shutil,importlib.metadata as md
import numpy as np,torch,sox
from qwen_tts import Qwen3TTSModel
from qwen_tts.inference.qwen3_tts_tokenizer import Qwen3TTSTokenizer
assert not shutil.which("sox") and not torch.cuda.is_available()
assert md.version("qwen-tts")=="0.1.1"
assert md.version("transformers")=="4.57.3" and md.version("accelerate")=="1.12.0"
torch.set_num_threads(2)
codec=Qwen3TTSTokenizer.from_pretrained(sys.argv[1],device_map="cpu",dtype=torch.float32,attn_implementation="sdpa",local_files_only=True)
t=np.arange(24000,dtype=np.float32)/24000
audio=(0.05*np.sin(2*np.pi*220*t)).astype(np.float32)
with torch.inference_mode():
    codes=codec.encode(audio,sr=24000)
    assert len(codes.audio_codes)==1 and codes.audio_codes[0].ndim==2 and codes.audio_codes[0].shape[0]>0
    wavs,sr=codec.decode(codes)
assert len(wavs)==1 and sr==24000 and np.asarray(wavs[0]).size>0 and np.isfinite(wavs[0]).all()
print("R5_REAL_12HZ_NO_SYSTEM_SOX_PASS",sr,len(wavs[0]),flush=True)
''',str(root/'speech_tokenizer')],env=env,check=True,timeout=180)

if __name__=='__main__': main()
