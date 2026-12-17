"""R6 checkpoint primitives. Private durable directory supplied by operator.
No GPU launch, no network, no automatic adoption of legacy files.
Single writer per chunk required; receipts published last.
"""
import hashlib
import json
import os
import tempfile
import wave
from pathlib import Path

def digest(data):
    return hashlib.sha256(data).hexdigest()

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()

def identity(plan_sha, profile, item):
    return digest(canonical({"plan": plan_sha, "profile": profile, "item": item}))

def inspect_wav(path):
    with wave.open(str(path), "rb") as w:
        n, rate = w.getnframes(), w.getframerate()
        if rate != 24000 or w.getnchannels() != 1 or w.getsampwidth() != 2 or n <= 0:
            raise ValueError("WAV_FORMAT")
        if len(w.readframes(n)) != n * 2:
            raise ValueError("WAV_TRUNCATED")
    return n

def publish(path, data):
    path = Path(path)
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.link(temp, path)  # exclusive publication, never overwrite
        d = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(d)
        finally:
            os.close(d)
    finally:
        os.unlink(temp)

def paths(root, key):
    if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
        raise ValueError("IDENTITY")
    root = Path(root)
    return root / (key + ".wav"), root / (key + ".json")

def verified(root, key):
    wav, receipt = paths(root, key)
    if not wav.exists() and not receipt.exists():
        return False
    if not wav.is_file() or not receipt.is_file():
        raise ValueError("INCOMPLETE_CHECKPOINT")
    expected = {"identity": key, "sha256": digest(wav.read_bytes()), "frames": inspect_wav(wav)}
    if json.loads(receipt.read_text()) != expected:
        raise ValueError("CHECKPOINT_MISMATCH")
    return True

def save(root, key, source):
    wav, receipt = paths(root, key)
    if verified(root, key):
        return False
    data = Path(source).read_bytes()
    frames = inspect_wav(source)
    publish(wav, data)
    publish(receipt, canonical({"identity": key, "sha256": digest(data), "frames": frames}))
    return True

def partition(items):
    if not 1 <= len(items) <= 12:
        raise ValueError("PILOT_LIMIT")
    ids = [i["id"] for i in items]
    if len(set(ids)) != len(ids) or any(i.get("locked") for i in items):
        raise ValueError("PILOT_IDENTITY")
    if sum(len(i["input"]) for i in items) > 1200:
        raise ValueError("CHAR_LIMIT")
    return items[::2], items[1::2]
