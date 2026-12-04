import gc
import hashlib
import html
import json
import os
from pathlib import Path
import resource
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
        cards.append('<section><h2>Образец ' + c["id"] + '</h2><p>На холме стоял замок. На двери висел замок.</p><audio controls preload="none" src="' + c["id"] + '.wav"></audio><p>Услышанное ударение: первый замок ___, второй замок ___.</p></section>')
    (OUT / "review.html").write_text('<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ESpeech — тест ударений</title><style>body{font:18px system-ui;max-width:680px;margin:2rem auto;padding:0 1rem}section{border:1px solid #999;border-radius:12px;padding:1rem;margin:1rem 0}audio{width:100%}</style><h1>ESpeech — тест ударений</h1><p>Синтетический референс, не голос автора. Оцениваем услышанные ударения, не тембр. Ключ в report.json. Статус: ' + html.escape(report["status"]) + '</p>' + "".join(cards) + '</html>', encoding="utf-8")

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
    assert np.max(np.abs(wave)) <= 1.0, "CLIPPING_RISK"
    path = OUT / (key + ".wav")
    sf.write(path, wave, 24000, subtype="PCM_16")
    data, rate = sf.read(path)
    assert rate == 24000 and data.shape == wave.shape
    report["cases"].append({"id": key, "input": text, "expected_stressed_syllables": [1,2] if key=="01" else [2,1],
                            "seconds": len(wave)/24000, "elapsed": round(time.monotonic()-start,3),
                            "sha256": digest(path)})
    report["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    report["status"] = "PARTIAL"
    persist()
    print("WAV_READY", key, report["cases"][-1], flush=True)
report["status"] = "GENERATED_UNRATED"
persist()
