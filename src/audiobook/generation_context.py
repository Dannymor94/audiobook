"""Read-only local generation-context and conservative Gamebox resource assessment.

No synthesis, model loading, downloads, uploads or automatic authorization.
Only a digest and non-private aggregate metadata are printed.
"""
from __future__ import annotations

import argparse
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import re
import shutil
import sys

from audiobook.production_inventory import sha256_file

POLICY="generation-context-v1"
GIB=1024**3
HEX40=re.compile(r"[0-9a-f]{40}")
PACKAGES=("torch","torchaudio","qwen-tts","transformers","numpy","soundfile",
          "faster-whisper","ctranslate2","huggingface-hub","pyyaml","safetensors")


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
        separators=(",",":"),allow_nan=False).encode("utf-8")).hexdigest()


def file_record(path, *, allowed_root=None):
    if allowed_root is None and path.is_symlink():
        raise ValueError("SYMLINK_INPUT")
    target=path.resolve(strict=True)
    if allowed_root is not None and not target.is_relative_to(allowed_root.resolve(strict=True)):
        raise ValueError("ASSET_OUTSIDE_ALLOWED_ROOT")
    if not target.is_file():
        raise ValueError("INVALID_ASSET")
    before=target.stat()
    d=sha256_file(target)
    after=target.stat()
    if (before.st_size,before.st_mtime_ns,before.st_ino)!=(after.st_size,after.st_mtime_ns,after.st_ino) or path.resolve(strict=True)!=target:
        raise ValueError("ASSET_CHANGED")
    return dict(size=after.st_size,sha256=d)


def inventory(root, *, allowed_root=None, suffix=None):
    if root.is_symlink() or not root.is_dir():
        raise ValueError("INVALID_ASSET_DIRECTORY")
    files={}
    for p in sorted(root.rglob("*")):
        if p.is_symlink() and (p.is_dir() or not p.exists()):
            raise ValueError("INVALID_ASSET_LINK")
        if p.is_dir():
            continue
        if suffix and p.suffix!=suffix:
            continue
        files[p.relative_to(root).as_posix()]=file_record(p,allowed_root=allowed_root)
    if not files:
        raise ValueError("EMPTY_ASSET_INVENTORY")
    return files


def snapshot_inventory(snapshot, hub):
    if not HEX40.fullmatch(snapshot.name) or snapshot.parent.resolve()!= (hub/"snapshots").resolve():
        raise ValueError("INVALID_MODEL_SNAPSHOT")
    files=inventory(snapshot,allowed_root=hub)
    if ("config.json" not in files
            or not any(name.endswith(".safetensors") and "/" not in name for name in files)):
        raise ValueError("MODEL_FILES_INCOMPLETE")
    return dict(revision=snapshot.name,files=files)


def build_identity(*,config,worker,model,reference,source,code,dependencies,runtime):
    """Fingerprint exact observed inputs; not proof of package authenticity."""
    required={"device","variant","quantize","temperature","language","num_workers","cpu_threads","cap"}
    if not required<=set(worker) or worker["device"]!="cpu":
        raise ValueError("CPU_CONTEXT_REQUIRED")
    if not all((model,reference,source,code,dependencies,runtime)):
        raise ValueError("INCOMPLETE_GENERATION_CONTEXT")
    worker=dict(worker)
    worker.pop("latents_path",None)
    return dict(policy=POLICY,config=config,worker=worker,model=model,
                reference=reference,source=source,code=code,
                dependencies=dependencies,runtime=runtime)


def available_memory():
    """Linux host estimate, constrained by cgroup v2 when discoverable."""
    if sys.platform!="linux":
        return None
    entries={}
    for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
        k,_,v=line.partition(":")
        if k in ("MemAvailable","MemTotal"):
            entries[k]=int(v.split()[0])*1024
    avail=entries.get("MemAvailable")
    if avail is None:
        return None
    for line in Path("/proc/self/cgroup").read_text(encoding="utf-8").splitlines():
        if line.startswith("0::"):
            relative=line[3:].lstrip("/")
            root=Path("/sys/fs/cgroup")
            group=(root/relative).resolve()
            if not group.is_relative_to(root):
                return None
            for d in (group,*group.parents):
                if not d.is_relative_to(root):
                    break
                limit,current=d/"memory.max",d/"memory.current"
                if limit.is_file() and current.is_file():
                    m=limit.read_text(encoding="utf-8").strip()
                    if m!="max":
                        avail=min(avail,max(0,int(m)-int(current.read_text(encoding="utf-8").strip())))
            break
    return avail


def resources(memory_bytes,free_bytes,workers,remaining_audio_bytes=None):
    """Advisory budget for 1.7B FP32 only.

    Existing synth.py records ~11.6 GB/worker on old Gamebox. Use 12 GiB
    per worker plus 4 GiB spare as an explicit conservative planning assumption,
    not a verified requirement on the restored machine.
    """
    if type(workers) is not int or workers not in (1,2):
        raise ValueError("WORKERS_1_OR_2")
    if any(v is not None and (type(v) is not int or v<0)
           for v in (memory_bytes,free_bytes,remaining_audio_bytes)):
        raise ValueError("INVALID_RESOURCE_INPUT")
    need_ram=(12*workers+4)*GIB
    # Stage + final WAV copies, then an extra equal-sized assembly workspace.
    # Additional MP3, backups and existing scratch still need verification.
    need_disk=None if remaining_audio_bytes is None else 3*remaining_audio_bytes+2*GIB
    return dict(workers=workers,available_ram_bytes=memory_bytes,
                estimated_ram_budget_bytes=need_ram,
                ram_state="unknown" if memory_bytes is None else
                "within_estimate" if memory_bytes>=need_ram else "below_estimate",
                free_disk_bytes=free_bytes,estimated_disk_budget_bytes=need_disk,
                disk_state="unknown" if free_bytes is None or need_disk is None else
                "within_estimate" if free_bytes>=need_disk else "below_estimate",
                benchmark_required=True,render_authorized=False)


def capture(config,workers, *, actual_worker=None, snapshot=None):
    from audiobook import paths,synth,voicecfg
    from audiobook.device import threads_per_worker
    from audiobook.gamebox import require_gamebox
    require_gamebox()
    if voicecfg.variant(config)!="1.7B" or voicecfg.quantize(config)!="none":
        raise ValueError("ONLY_1_7B_FP32_PROFILE")
    worker=synth.worker_config(config,workers)
    if actual_worker is not None and actual_worker!=worker:
        raise ValueError("WORKER_CONFIG_MISMATCH")
    if worker["device"]!="cpu":
        raise ValueError("CPU_CONTEXT_REQUIRED")
    snap=synth._local_snapshot(voicecfg.variant(config))
    if snapshot is not None and snap.resolve(strict=True)!=snapshot.resolve(strict=True):
        raise ValueError("WORKER_SNAPSHOT_MISMATCH")
    model=snapshot_inventory(snap,voicecfg.hub_dir(voicecfg.variant(config)))
    ref=config["reference"]
    reference={
        "wav":file_record(paths.ROOT/ref["path"]),
        "transcript":file_record(paths.ROOT/ref["ref_text_path"]),
        "latents":file_record(voicecfg.latents_path(config)),
    }
    # Conservative whole normalized source inventory because yo.restore derives
    # its mapping from every section. Any edit forces a fresh context receipt.
    source={p.name:file_record(p) for p in sorted(paths.TEXT.glob("*.norm.txt"))}
    for name in ("pronounce.yaml","custom_dict.yaml","read_rules.yaml"):
        p=paths.TEXT/name
        source[name]=file_record(p) if p.exists() else None
    code=inventory(paths.ROOT/"src"/"audiobook",suffix=".py")
    dependencies={name:version(name) for name in PACKAGES}
    runtime=dict(python=sys.version,system=platform.system(),machine=platform.machine(),
        processor=platform.processor(),kernel=platform.release(),
        logical_cpus=os.cpu_count(),torch_threads=threads_per_worker(workers,worker["cpu_threads"]),
        blas_threads=worker["cpu_threads"] or os.cpu_count() or 4)
    if Path("/proc/cpuinfo").is_file():
        # CPU feature/model identifiers, not per-core changing frequency.
        features=[line for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines()
                  if line.partition(":")[0].strip() in ("model name","flags","microcode")]
        runtime["cpu_features_sha256"]=digest(sorted(set(features)))
    ident=build_identity(config=config,worker=worker,model=model,reference=reference,
                         source=source,code=code,dependencies=dependencies,runtime=runtime)
    return dict(policy=POLICY,context_sha256=digest(ident),model_revision=model["revision"],
                model_files=len(model["files"]),source_files=len(source),code_files=len(code),
                workers=workers,device="cpu",render_authorized=False,
                context_attestation=False)


def bind_worker(config, worker, expected):
    """Opt-in, private in-process transport; never include this in public logs."""
    import copy
    if not isinstance(expected,str) or not re.fullmatch(r"[0-9a-f]{64}",expected):
        raise ValueError("INVALID_WORKER_CONTEXT_PIN")
    if "context_pin" in worker or "context_config" in worker:
        raise ValueError("WORKER_ALREADY_BOUND")
    return dict(copy.deepcopy(worker),context_pin=expected,context_config=copy.deepcopy(config))


def verify_worker(cfg, snapshot):
    """Re-observe selected bytes and effective settings in the actual child."""
    from audiobook.device import threads_per_worker
    import torch
    pin=cfg["context_pin"]
    actual={k:v for k,v in cfg.items() if k not in ("context_pin","context_config")}
    workers=actual["num_workers"]
    if torch.get_num_threads()!=threads_per_worker(workers,actual["cpu_threads"]):
        raise ValueError("WORKER_THREADS_MISMATCH")
    n=str(actual["cpu_threads"] or os.cpu_count() or 4)
    for var in ("OMP_NUM_THREADS","VECLIB_MAXIMUM_THREADS","MKL_NUM_THREADS",
                "OPENBLAS_NUM_THREADS","NUMEXPR_NUM_THREADS"):
        if os.environ.get(var)!=n:
            raise ValueError("WORKER_BLAS_ENV_MISMATCH")
    observed=capture(cfg["context_config"],workers,actual_worker=actual,snapshot=snapshot)
    if observed["context_sha256"]!=pin:
        raise ValueError("WORKER_CONTEXT_MISMATCH")
    return pin


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers",type=int,choices=(1,2),default=1)
    parser.add_argument("--remaining-audio-bytes",type=int)
    args=parser.parse_args()
    from audiobook import paths
    from audiobook.__main__ import load_config
    result=capture(load_config(),args.workers)
    root=paths.OUT
    while not root.exists():
        root=root.parent
    result["resources"]=resources(available_memory(),shutil.disk_usage(root).free,
                                  args.workers,args.remaining_audio_bytes)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
