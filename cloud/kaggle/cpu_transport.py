"""One bounded CPU-only job. Exact slug; no blind retry; no GPU ledger change."""
import os,subprocess,json,time,re,tempfile,hashlib,zipfile,wave,io
from pathlib import Path
OWNER="dannymorozov"
def cli(*args):
    return subprocess.run(["kaggle",*args],capture_output=True,text=True,timeout=45)
def main():
    assert os.environ["GITHUB_RUN_ATTEMPT"]=="1"
    run=os.environ["GITHUB_RUN_ID"];assert run.isdecimal()
    slug="audiobook-cpu-transport-"+run
    ref=OWNER+"/"+slug+"/1"
    folder=Path(os.environ["RUNNER_TEMP"])/"cpu-transport";folder.mkdir()
    script=Path(__file__).with_name("cpu_transport_fixture.py")
    (folder/"fixture.py").write_bytes(script.read_bytes())
    meta={"id":OWNER+"/"+slug,"title":slug,"code_file":"fixture.py","language":"python","kernel_type":"script","is_private":True,"enable_gpu":False,"enable_tpu":False,"enable_internet":False,"dataset_sources":[],"competition_sources":[],"kernel_sources":[],"model_sources":[]}
    (folder/"kernel-metadata.json").write_text(json.dumps(meta))
    # A fresh unique job; this workflow never reruns a submission.
    pre=cli("kernels","status",ref)
    if pre.returncode==0:raise RuntimeError("EXACT_VERSION_ALREADY_EXISTS")
    print("CPU_SUBMISSION_INTENT",ref,flush=True)
    r=cli("kernels","push","-p",str(folder),"--timeout","120")
    if r.returncode!=0:
        print("CPU_SUBMISSION_UNKNOWN_NO_RETRY",ref,flush=True);return
    print("CPU_SUBMISSION_ACCEPTED",ref,flush=True)
    for _ in range(6):
        r=cli("kernels","status",ref)
        m=re.search(r'has status "([^"]+)"',r.stdout) if r.returncode==0 else None
        state=m[1].split(".")[-1].lower() if m else "unknown"
        print("CPU_STATUS",state,flush=True)
        if state=="complete":break
        if state in ("error","cancelacknowledged"):return
        time.sleep(8)
    else:
        print("CPU_TRANSPORT_PENDING",ref,flush=True);return
    dest=Path(os.environ["RUNNER_TEMP"])/"cpu-output";dest.mkdir()
    r=cli("kernels","output",ref,"-p",str(dest),"--file-pattern",r"^transport(-receipt\.json|\.zip)$")
    if r.returncode!=0:print("CPU_OUTPUT_PENDING",ref,flush=True);return
    receipt=json.loads((dest/"transport-receipt.json").read_text())
    a=dest/"transport.zip";assert a.stat().st_size<65536
    assert receipt["scope"]=="synthetic_public_fixture" and receipt["gpu"] is False
    assert hashlib.sha256(a.read_bytes()).hexdigest()==receipt["archive_sha256"]
    with zipfile.ZipFile(a) as z:
        assert z.namelist()==["fixture.wav"] and z.infolist()[0].file_size<65536
        wav=z.read("fixture.wav")
    assert hashlib.sha256(wav).hexdigest()==receipt["wav_sha256"]
    with wave.open(io.BytesIO(wav)) as w:assert (w.getnchannels(),w.getsampwidth(),w.getframerate(),w.getnframes())==(1,2,24000,2400)
    print("KAGGLE_CPU_ROUNDTRIP_PASS",ref,receipt["archive_sha256"],flush=True)
if __name__=="__main__":main()
