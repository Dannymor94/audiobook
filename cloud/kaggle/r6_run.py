"""Attended Kaggle R6. No provider submission or production-cache writes."""
import hashlib
import importlib.metadata as md
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import r6_bootstrap as boot
import r6_checkpoint as checkpoint
import r6_plan as planlib

INPUT = Path("/kaggle/input")
OUTPUT = Path("/kaggle/working") / "ch1-r6"
PACKAGES = {"qwen-tts": "0.1.1", "transformers": "4.57.3", "accelerate": "1.12.0",
            "huggingface-hub": "0.36.2", "tokenizers": "0.22.2", "gradio": "6.17.3",
            "gradio-client": "2.5.0", "pillow": "12.3.0", "onnxruntime": "1.32.0",
            "sox": "1.5.0"}
BASE = {"torch": "2.11.0+cu130", "torchaudio": "2.11.0+cu130", "numpy": "2.1.3"}

def profile():
    versions = {k: md.version(k) for k in (*PACKAGES, *BASE)}
    if versions != {**PACKAGES, **BASE}:
        raise RuntimeError("RUNTIME_VERSIONS_CHANGED")
    code_sha = hashlib.sha256(b"".join((Path(__file__).parent / name).read_bytes() for name in ("r6_run.py", "r6_plan.py", "r6_checkpoint.py", "r6_bootstrap.py"))).hexdigest()
    return {"code_sha256": code_sha, "model": boot.MODEL, "revision": boot.REVISION, "model_manifest_sha256": boot.MODEL_MANIFEST_SHA,
            "reference_sha256": boot.WAV_SHA, "transcript_sha256": boot.TXT_SHA,
            "dtype": "float16", "attention": "sdpa", "clone": "icl", "gpu": "Tesla T4",
            "temperature": 1.0, "versions": versions}

def read_pilot(pin):
    files = list(INPUT.rglob("ch1-r6-pilot.json"))
    if len(files) != 1 or files[0].stat().st_size > 128 * 1024:
        raise ValueError("PILOT_DATASET_LAYOUT")
    raw = files[0].read_bytes()
    if planlib.digest(raw) != pin:
        raise ValueError("PILOT_SHA_MISMATCH")
    plan = json.loads(raw)
    planlib.validate_pilot(plan)
    return plan

def key_for(pin, runtime, item):
    return checkpoint.identity(pin, runtime, item)

def finished(root, key):
    directory = root / key
    if not directory.exists():
        return False
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("CHECKPOINT_LAYOUT")
    if set(p.name for p in directory.iterdir()) != {key + ".wav", key + ".json", "metrics.json"}:
        raise ValueError("CHECKPOINT_CONTENTS")
    if any(p.is_symlink() for p in directory.iterdir()):
        raise ValueError("CHECKPOINT_SYMLINK")
    if not checkpoint.verified(directory, key):
        raise ValueError("CHECKPOINT_MISSING")
    metrics = json.loads((directory / "metrics.json").read_text(encoding="utf-8"))
    if metrics["identity"] != key or type(metrics["gpu"]) is not int or metrics["gpu"] not in (0, 1) or metrics["frames"] != checkpoint.inspect_wav(directory / (key + ".wav")):
        raise ValueError("METRICS_IDENTITY")
    return True

def publish_chunk(root, key, source, metrics):
    if finished(root, key):
        return False
    # Stage both WAV and receipt outside the visible checkpoint namespace.
    with tempfile.TemporaryDirectory(prefix=".staging-", dir=root.parent) as temp:
        stage = Path(temp) / key
        stage.mkdir()
        checkpoint.save(stage, key, source)
        checkpoint.publish(stage / "metrics.json", checkpoint.canonical(metrics))
        # One writer per unique key, held under the parent's exclusive lock.
        stage.rename(root / key)
        fd = os.open(root, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    return True

def import_previous(root, key):
    if finished(root, key):
        return
    candidates = [p for p in INPUT.rglob(key) if p.is_dir()]
    if len(candidates) > 1:
        raise ValueError("AMBIGUOUS_RESUME")
    if candidates:
        previous = candidates[0]
        if not finished(previous.parent, key):
            raise ValueError("RESUME_MISSING")
        with tempfile.TemporaryDirectory(prefix=".resume-", dir=root.parent) as temp:
            stage = Path(temp) / key
            shutil.copytree(previous, stage)
            if not finished(stage.parent, key):
                raise ValueError("RESUME_VERIFY")
            stage.rename(root / key)

def worker(task, model_dir, reference_dir, root):
    import torch
    import numpy as np
    import soundfile as sf
    from qwen_tts import Qwen3TTSModel
    spec = json.loads(task.read_text(encoding="utf-8"))
    runtime = profile()
    if torch.cuda.device_count() != 1 or "T4" not in torch.cuda.get_device_name(0):
        raise RuntimeError("WORKER_GPU_IDENTITY")
    if runtime != spec["runtime"]:
        raise RuntimeError("WORKER_RUNTIME_IDENTITY")
    started = time.monotonic()
    model = Qwen3TTSModel.from_pretrained(str(model_dir), device_map="cuda:0", dtype=torch.float16,
                                         attn_implementation="sdpa", local_files_only=True)
    audio, rate = sf.read(reference_dir / "ref_ch1.wav", dtype="float32")
    transcript = (reference_dir / "ref_ch1.txt").read_text(encoding="utf-8-sig").strip()
    if audio.ndim != 1 or rate != 24000 or not np.isfinite(audio).all():
        raise ValueError("REFERENCE_FORMAT")
    torch.manual_seed(42)
    torch.cuda.manual_seed_all(42)
    with torch.inference_mode():
        prompt = model.create_voice_clone_prompt(ref_audio=(audio, rate), ref_text=transcript,
                                                 x_vector_only_mode=False)
    torch.cuda.synchronize()
    print("WORKER_READY", spec["gpu"], round(time.monotonic() - started, 2), flush=True)
    for item in spec["items"]:
        key = key_for(spec["pin"], runtime, item)
        if finished(root, key):
            continue
        torch.manual_seed(item["seed"])
        torch.cuda.manual_seed_all(item["seed"])
        torch.cuda.reset_peak_memory_stats()
        start = time.monotonic()
        with torch.inference_mode():
            wavs, sr = model.generate_voice_clone(text=item["input"], language="Russian",
                voice_clone_prompt=prompt, temperature=1.0, max_new_tokens=item["token_cap"])
        torch.cuda.synchronize()
        elapsed = time.monotonic() - start
        if len(wavs) != 1 or sr != 24000:
            raise ValueError("MODEL_OUTPUT")
        wav = np.asarray(wavs[0]).squeeze()
        if wav.ndim != 1 or not 0 < len(wav)/sr < item["token_cap"]/12*0.95 or not np.isfinite(wav).all() or np.max(np.abs(wav)) <= 1e-5:
            raise ValueError("AUDIO_OR_CAP")
        with tempfile.TemporaryDirectory(dir=root.parent) as temp:
            source = Path(temp) / "chunk.wav"
            sf.write(source, wav, sr, subtype="PCM_16")
            frames = checkpoint.inspect_wav(source)
            metrics = {"identity": key, "id": item["id"], "gpu": spec["gpu"], "frames": frames,
                       "generation_seconds": elapsed, "peak_reserved_gib": torch.cuda.max_memory_reserved()/2**30}
            publish_chunk(root, key, source, metrics)
        print("CHUNK_PASS", item["id"], "GPU", spec["gpu"], round(frames/sr, 2), flush=True)

def stop_processes(processes):
    for p in processes:
        if p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
    for p in processes:
        try:
            p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()

def supervise(processes, deadline):
    while any(p.poll() is None for p in processes):
        if any(p.poll() not in (None, 0) for p in processes):
            raise RuntimeError("WORKER_FAILED")
        if time.monotonic() >= deadline:
            raise TimeoutError("R6_DEADLINE")
        time.sleep(0.5)
    if any(p.returncode != 0 for p in processes):
        raise RuntimeError("WORKER_FAILED")

def launch(pin):
    import fcntl
    deadline = time.monotonic() + boot.LIMIT
    OUTPUT.mkdir(exist_ok=True)
    with (OUTPUT / ".lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _launch_locked(pin, deadline, lock.fileno())

def _launch_locked(pin, deadline, lock_fd):
    plan = read_pilot(pin)
    items = planlib.validate_pilot(plan)
    gpu = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True, timeout=15, check=True).stdout
    if gpu.count("Tesla T4") != 2 or len(gpu.splitlines()) != 2:
        raise RuntimeError("T4_X2_REQUIRED")
    print("GPU_PASS T4 x2", flush=True)
    wb, tb = boot.read_reference(INPUT)
    print("REFERENCE_READ_PASS", flush=True)
    env = dict(os.environ, PYTHONUNBUFFERED="1", TOKENIZERS_PARALLELISM="false",
               HF_HUB_DISABLE_TELEMETRY="1", HF_HUB_DISABLE_IMPLICIT_TOKEN="1", PIP_DISABLE_PIP_VERSION_CHECK="1")
    for key in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN"):
        env.pop(key, None)
    if {k: md.version(k) for k in BASE} != BASE:
        raise RuntimeError("BASE_GPU_VERSION_CHANGED")
    root = OUTPUT / "chunks"
    root.mkdir(exist_ok=True)
    scripts = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix="ch1-r6-", dir=OUTPUT.parent) as temp:
        p = Path(temp)
        model_dir = boot.verify_model_bundle(INPUT, p, deadline)
        py = boot.create_isolated_python(p / "venv", deadline, env)
        constraints = p / "constraints.txt"
        constraints.write_text("\n".join(k+"=="+v for k,v in BASE.items())+"\n", encoding="utf-8")
        boot.isolated_pip(py, ["install", "--no-input", "--retries", "0", "--timeout", "30",
                              "-c", str(constraints), *[k+"=="+v for k,v in PACKAGES.items()]], deadline, env)
        expected = {k: [md.version(k), str(md.distribution(k).locate_file(k).resolve())] for k in BASE}
        boot.run([py, "-c", "import importlib.metadata as m,json,sys; e=json.loads(sys.argv[1]); assert {k:[m.version(k),str(m.distribution(k).locate_file(k).resolve())] for k in e}==e", json.dumps(expected)], deadline, env, "GPU_PACKAGE_IDENTITY")
        env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
        runtime = json.loads(subprocess.run([py, str(scripts / "r6_run.py"), "profile"],
                             check=True, capture_output=True, text=True, env=env, timeout=20).stdout)
        (p / "ref_ch1.wav").write_bytes(wb)
        (p / "ref_ch1.txt").write_bytes(tb)
        for item in items:
            import_previous(root, key_for(pin, runtime, item))
        pending = [i for i in items if not finished(root, key_for(pin, runtime, i))]
        processes = []
        start = time.monotonic()
        try:
            for gpu_index, group in enumerate((pending[::2], pending[1::2])):
                if not group:
                    continue
                task = p / f"worker-{gpu_index}.json"
                task.write_bytes(planlib.canonical({"pin": pin, "runtime": runtime, "items": group, "gpu": gpu_index}))
                processes.append(subprocess.Popen([py, str(scripts / "r6_run.py"), "worker", str(task),
                                                   str(model_dir), str(p), str(root)],
                                                  env=dict(env, CUDA_VISIBLE_DEVICES=str(gpu_index)),
                                                  start_new_session=True, pass_fds=(lock_fd,)))
            supervise(processes, deadline)
        finally:
            # Also clean up if process creation itself fails.
            stop_processes(processes)
        records = []
        for item in items:
            key = key_for(pin, runtime, item)
            if not finished(root, key):
                raise ValueError("MISSING_RESULT")
            directory = root / key
            metrics = json.loads((directory / "metrics.json").read_text(encoding="utf-8"))
            records.append({**metrics, "sha256": planlib.digest((directory / (key+".wav")).read_bytes()),
                            "pause_after_ms": item["pause_after_ms"], "source_hash": item["source_hash"]})
        report = {"plan_sha256": pin, "runtime": runtime, "rows": records, "resumed": len(items)-len(pending),
                  "audio_seconds": sum(r["frames"] for r in records)/24000,
                  "wall_seconds_this_pass": time.monotonic()-start}
        report_path = OUTPUT / "report.json"
        tmp = OUTPUT / "report.tmp"
        tmp.write_bytes(planlib.canonical(report))
        os.replace(tmp, report_path)
        print("R6_TECHNICAL_PASS", len(records), "audio_seconds", report["audio_seconds"], flush=True)

if __name__ == "__main__":
    if sys.argv[1] == "profile":
        print(json.dumps(profile()))
    elif sys.argv[1] == "worker":
        worker(*(Path(v) for v in sys.argv[2:]))
    elif sys.argv[1] == "launch":
        try:
            launch(sys.argv[2])
        finally:
            print("DOWNLOAD ch1-r6 OUTPUTS; STOP SESSION manually even on error.", flush=True)
