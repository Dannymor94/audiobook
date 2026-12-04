import gc
import hashlib
import html
import json
import os
from pathlib import Path
import resource
import sys
import time

# Public synthetic fixture only; no author or book data.
OUT = Path("result")
OUT.mkdir(exist_ok=True)
CASES = {
    "01": "На холм+е сто+ял з+амок. На дв+ери вис+ел зам+ок.",
    "02": "На холм+е сто+ял зам+ок. На дв+ери вис+ел з+амок.",
}
REF = "Сег+одня т+ихое +утро. Мы см+отрим на р+еку. "
SEED = 42
STEPS = 16
report = {"scope": "public synthetic reference; pronunciation research only", "seed": SEED,
          "steps": STEPS, "model_revision": "f582b6e5897fe8a5835059405a8439d13bdf7684",
          "status": "STARTED", "acoustic_verified": False, "cases": []}

def digest(p):
    with open(p, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def persist():
    tmp = OUT / "report.tmp"
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(OUT / "report.json")
    cards = []
    for c in report["cases"]:
        key = c["id"]
        cards.append(f'''<section><div class="eyebrow">ESpeech RL-V2 · CPU-STRESS-01</div><h2>Образец {key}</h2><p>На холме стоял замок. На двери висел замок.</p><audio controls preload="none" src="{key}.wav"></audio><div class="fields">
<label>Первый замок<select data-case="{key}" data-word="first"><option value="">Не оценено</option><option value="1">зАмок</option><option value="2">замОк</option><option value="?">Не уверен</option></select></label>
<label>Второй замок<select data-case="{key}" data-word="second"><option value="">Не оценено</option><option value="1">зАмок</option><option value="2">замОк</option><option value="?">Не уверен</option></select></label></div>
<p class="muted">{c["seconds"]:.1f} с · исследовательская запись</p><a href="{key}.wav" download>Сохранить WAV</a></section>''')
    page = '''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Audiobook Lab</title><style>
:root{color-scheme:light dark;--line:#89919a66;--accent:#3779bc}*{box-sizing:border-box}body{font:16px/1.5 system-ui,sans-serif;max-width:760px;margin:0 auto;padding:24px 18px 48px}h1{font-size:clamp(28px,6vw,42px);margin:8px 0}h2{font-size:21px;margin:8px 0}.eyebrow,.muted{opacity:.72;font-size:13px}section{border:1px solid var(--line);border-radius:16px;padding:20px;margin:16px 0}audio{width:100%;margin:12px 0}.fields{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}label{display:block;font-size:14px}select,button{width:100%;font:inherit;padding:12px;border:1px solid var(--line);border-radius:10px;margin-top:6px}button{background:var(--accent);color:white;cursor:pointer}button:disabled{opacity:.45;cursor:default}a{color:inherit} @media(max-width:400px){.fields{grid-template-columns:1fr}}
</style></head><body><header><div class="eyebrow">Лаборатория синтеза речи · публичные тестовые фразы</div><h1>Audiobook Lab</h1><p>ESpeech — проверка ударений. Синтетический референс, не голос автора. Оцениваем услышанное, а не тембр.</p></header>'''
    page += '<p class="muted">Статус: ' + html.escape(report["status"]) + '</p>'
    if not cards:
        page += '<section>Аудио пока не сохранено. Не оценивайте пустую страницу.</section>'
    page += "".join(cards)
    if cards:
        page += '<button id="export" disabled>Сохранить оценки (JSON)</button><p class="muted">Оценки остаются в браузере до экспорта. Ключ ожидаемых ударений — в закрытом отчёте эксперимента.</p>'
    page += '''<script>
const fields=Array.from(document.querySelectorAll("select[data-case]"));
const button=document.getElementById("export");
const key="audiobook-cpu-stress-01-"+''' + json.dumps("-".join(c["sha256"] for c in report["cases"])) + ''';
let saved={};try{saved=JSON.parse(localStorage.getItem(key)||"{}")}catch(e){}
function collect(){let r={};for(const f of fields){(r[f.dataset.case]??={})[f.dataset.word]=f.value}return r}
function sync(){if(button)button.disabled=!fields.length||fields.some(f=>!f.value);try{localStorage.setItem(key,JSON.stringify(collect()))}catch(e){}}
for(const f of fields){f.value=saved[f.dataset.case]?.[f.dataset.word]||"";f.addEventListener("change",sync)}sync();
if(button)button.onclick=()=>{const blob=new Blob([JSON.stringify({test:"CPU-STRESS-01",sample_identity:key,heard:collect()},null,2)],{type:"application/json"});const url=URL.createObjectURL(blob);const a=document.createElement("a");a.href=url;a.download="cpu-stress-01-ratings.json";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)};
</script></body></html>'''
    for name in ("review.html", "index.html"):
        (OUT / name).write_text(page, encoding="utf-8")

def report_failure(kind, value, tb):
    report["status"] = "FAILED_PARTIAL" if report["cases"] else "FAILED_NO_AUDIO"
    report["error"] = kind.__name__ + ": " + str(value)
    try:
        persist()
    finally:
        sys.__excepthook__(kind, value, tb)

sys.excepthook = report_failure

persist()
assert CASES["01"].replace("+", "") == CASES["02"].replace("+", "")
assert len(CASES["01"]) == len(CASES["02"])
import torch
import torchaudio
import soundfile as sf
from f5_tts.model import CFM, DiT
from f5_tts.model.utils import get_tokenizer, convert_char_to_pinyin, list_str_to_idx
from vocos import Vocos
import numpy as np

assert not torch.cuda.is_available()
torch.set_num_threads(2)
torch.set_num_interop_threads(1)
torch.manual_seed(SEED)
assets = Path(os.environ["ASSETS"])
vocab, size = get_tokenizer(str(assets / "vocab.txt"), "custom")
assert "+" in vocab and vocab["+"] != 0
tokens = {}
for key, text in CASES.items():
    inp = REF + text
    chars = convert_char_to_pinyin([inp])[0]
    assert "".join(chars) == inp, repr(chars)
    assert all(c in vocab for c in chars), set(chars) - vocab.keys()
    ids = list_str_to_idx([chars], vocab)[0].tolist()
    assert ids.count(vocab["+"]) == inp.count("+")
    tokens[key] = ids
assert tokens["01"] != tokens["02"]
report["token_gate"] = "PASS"
report["vocab_sha256"] = digest(assets / "vocab.txt")
report["marker_id"] = vocab["+"]
report["input_token_ids"] = tokens
persist()
print("TOKEN_GATE_PASS", vocab["+"], flush=True)

checkpoint = assets / "espeech_tts_rlv2.pt"
report["model_sha256"] = digest(checkpoint)
assert report["model_sha256"] == "2422df03cd4e939411edae06ab063b89340f70a6dee8cdeab812c4add1bdaa6c"
vocoder_path = assets / "vocos"
assert digest(vocoder_path / "pytorch_model.bin") == "97ec976ad1fd67a33ab2682d29c0ac7df85234fae875aefcc5fb215681a91b2a"
report["reference_sha256"] = digest(assets / "reference.wav")
audio, sr = sf.read(assets / "reference.wav", dtype="float32")
assert audio.ndim == 1 and 1 <= len(audio) / sr <= 10
audio = torch.from_numpy(audio).unsqueeze(0)
if sr != 24000:
    audio = torchaudio.functional.resample(audio, sr, 24000)
rms = audio.square().mean().sqrt().item()
assert rms > 0.001
gain = max(1.0, 0.1 / rms)
audio *= gain
ref_frames = audio.shape[-1] // 256

start = time.monotonic()
model = CFM(transformer=DiT(dim=1024, depth=22, heads=16, ff_mult=2, text_dim=512,
                           conv_layers=4, text_num_embeds=size, mel_dim=100),
            mel_spec_kwargs={"n_fft": 1024, "hop_length": 256, "win_length": 1024,
                             "n_mel_channels": 100, "target_sample_rate": 24000,
                             "mel_spec_type": "vocos"},
            odeint_kwargs={"method": "euler"}, vocab_char_map=vocab)
ckpt = torch.load(str(checkpoint), map_location="cpu", weights_only=True, mmap=True)
state = {k.removeprefix("ema_model."): v for k,v in ckpt["ema_model_state_dict"].items() if k not in ("initted", "step")}
for k in ("mel_spec.mel_stft.mel_scale.fb", "mel_spec.mel_stft.spectrogram.window"):
    state.pop(k, None)
model.load_state_dict(state, strict=True)
del ckpt, state
gc.collect()
model.eval()
vocoder = Vocos.from_hparams(str(vocoder_path / "config.yaml"))
vocoder.load_state_dict(torch.load(vocoder_path / "pytorch_model.bin", map_location="cpu", weights_only=True), strict=True)
vocoder.eval()
report["load_seconds"] = round(time.monotonic() - start, 3)
persist()
print("MODEL_LOAD_PASS", report["load_seconds"], flush=True)
for key, text in CASES.items():
    start = time.monotonic()
    duration = ref_frames + int(ref_frames * len(text.encode("utf-8")) / len(REF.encode("utf-8")))
    assert ref_frames < duration <= 1800
    with torch.inference_mode():
        generated, trajectory = model.sample(cond=audio, text=torch.tensor([tokens[key]], dtype=torch.long),
                       duration=duration, steps=STEPS, cfg_strength=2.0, sway_sampling_coef=-1.0, seed=SEED)
        del trajectory
        mel = generated[:, ref_frames:, :].float().permute(0, 2, 1)
        wave = vocoder.decode(mel).squeeze().cpu().numpy() / gain
    assert wave.ndim == 1 and 0.5 < len(wave) / 24000 < 20
    assert np.isfinite(wave).all() and np.sqrt(np.mean(wave**2)) > 0.001
    raw_peak = float(np.max(np.abs(wave)))
    listen_gain = min(1.0, 0.95 / raw_peak)
    wave = wave * listen_gain
    assert np.isfinite(wave).all() and np.max(np.abs(wave)) <= 0.951
    assert float(np.sqrt(np.mean(wave**2))) > 0.0001, "INAUDIBLE_AFTER_GAIN"
    print("LEVEL", key, raw_peak, listen_gain, flush=True)
    path = OUT / (key + ".wav")
    sf.write(path, wave, 24000, subtype="PCM_16")
    data, rate = sf.read(path)
    assert rate == 24000 and data.shape == wave.shape
    report["cases"].append({"id": key, "input": text, "expected_stressed_syllables": [1,2] if key=="01" else [2,1],
                            "raw_peak": raw_peak, "listen_gain": listen_gain,
                            "seconds": len(wave)/24000, "elapsed": round(time.monotonic()-start,3),
                            "sha256": digest(path)})
    report["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    report["status"] = "PARTIAL"
    persist()
    print("WAV_READY", key, report["cases"][-1], flush=True)
report["status"] = "GENERATED_UNRATED"
persist()
