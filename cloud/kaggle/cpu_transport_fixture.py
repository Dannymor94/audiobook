"""CPU-only public transport fixture, no network, no model, no private input."""
import hashlib,json,os,wave,zipfile,tempfile
from pathlib import Path
assert not Path("/dev/nvidia0").exists(),"UNEXPECTED_GPU"
assert not any(Path("/kaggle/input").iterdir()),"UNEXPECTED_INPUT"
out=Path("/kaggle/working")
with tempfile.TemporaryDirectory() as d:
    p=Path(d)/"fixture.wav"
    with wave.open(str(p),"wb") as w:
        w.setparams((1,2,24000,2400,"NONE","none"))
        w.writeframes(b"\x01\x00"*2400)
    h=hashlib.sha256(p.read_bytes()).hexdigest()
    archive=out/"transport.zip"
    with zipfile.ZipFile(archive,"x",compression=zipfile.ZIP_DEFLATED) as z:z.write(p,"fixture.wav")
    receipt={"schema":1,"scope":"synthetic_public_fixture","gpu":False,"archive_sha256":hashlib.sha256(archive.read_bytes()).hexdigest(),"wav_sha256":h,"frames":2400}
    with (out/"transport-receipt.json").open("x") as f:json.dump(receipt,f,sort_keys=True)
    print("CPU_TRANSPORT_READY",receipt["archive_sha256"],flush=True)
