import ast, importlib.util, hashlib, io, wave, zipfile, time
from pathlib import Path
import pytest
from unittest.mock import patch, Mock

src=Path(__file__).resolve().parents[1]/'cloud/kaggle/ch1_author_pilot_cell.py'
spec=importlib.util.spec_from_file_location('author_pilot',src)
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

def make_input(root,monkeypatch):
    b=io.BytesIO()
    with wave.open(b,'wb') as f:
        f.setnchannels(1);f.setsampwidth(2);f.setframerate(24000)
        f.writeframes(b'\0\0'*555720)
    wav=b.getvalue();txt='synthetic local unit test reference'.encode()
    monkeypatch.setattr(m,'WAV_SHA',hashlib.sha256(wav).hexdigest())
    monkeypatch.setattr(m,'TXT_SHA',hashlib.sha256(txt).hexdigest())
    return wav,txt

def test_reference_extracted(tmp_path,monkeypatch):
    w,t=make_input(tmp_path,monkeypatch)
    (tmp_path/'ref_ch1.wav').write_bytes(w);(tmp_path/'ref_ch1.txt').write_bytes(t)
    assert m.read_reference(tmp_path)==(w,t)
    (tmp_path/'ref_ch1.txt').write_bytes(t+b'!')
    with pytest.raises(RuntimeError,match='SHA_MISMATCH'): m.read_reference(tmp_path)

def test_reference_archive(tmp_path,monkeypatch):
    w,t=make_input(tmp_path,monkeypatch)
    with zipfile.ZipFile(tmp_path/'Audiobook-CH1-private-reference.zip','w') as z:
        z.writestr('ref_ch1.wav',w);z.writestr('ref_ch1.txt',t)
    assert m.read_reference(tmp_path)==(w,t)
    (tmp_path/'ref_ch1.wav').write_bytes(w)
    with pytest.raises(RuntimeError,match='AMBIGUOUS'): m.read_reference(tmp_path)

def test_missing_gpu_does_not_install():
    with patch.object(m.shutil,'which',return_value=None),patch.object(m,'run') as r:
        with pytest.raises(RuntimeError,match='GPU_REQUIRED'): m.main()
        r.assert_not_called()

def test_12hz_model_does_not_require_sox(tmp_path):
    import json
    (tmp_path/'speech_tokenizer').mkdir()
    (tmp_path/'config.json').write_text(json.dumps({'tokenizer_type':'qwen3_tts_tokenizer_12hz','tts_model_type':'base'}))
    (tmp_path/'speech_tokenizer/config.json').write_text(json.dumps({'model_type':'qwen3_tts_tokenizer_12hz'}))
    with patch.object(m.shutil,'which',return_value=None),patch.object(m,'run') as r:
        m.require_12hz_model(tmp_path)
        r.assert_not_called()
    (tmp_path/'speech_tokenizer/config.json').write_text(json.dumps({'model_type':'qwen3_tts_tokenizer_25hz'}))
    with pytest.raises(RuntimeError,match='MODEL_NOT_12HZ_BASE'):
        m.require_12hz_model(tmp_path)

def test_no_apt_in_gpu_notebook():
    assert 'apt-get' not in src.read_text()
    assert 'install_sox' not in src.read_text()

def test_deadline_before_launch():
    with patch.object(m.subprocess,'Popen') as p:
        with pytest.raises(TimeoutError): m.run(['echo','x'],time.monotonic()-1)
        p.assert_not_called()

def test_worker_and_notebook_syntax():
    ast.parse(src.read_text());ast.parse(m.worker)

def test_venv_without_ensurepip_real_install(tmp_path,monkeypatch):
    # Real external pip installation from an offline minimal wheel, not a mock.
    import os, sys, json, subprocess
    package='audio_r3_bootstrap_probe'
    wheel=tmp_path/(package+'-1.0-py3-none-any.whl')
    info=package+'-1.0.dist-info/'
    with zipfile.ZipFile(wheel,'w') as z:
        z.writestr(package+'.py','VALUE = 731\n')
        z.writestr(info+'METADATA','Metadata-Version: 2.1\nName: audio-r3-bootstrap-probe\nVersion: 1.0\n')
        z.writestr(info+'WHEEL','Wheel-Version: 1.0\nGenerator: synthetic-test\nRoot-Is-Purelib: true\nTag: py3-none-any\n')
        z.writestr(info+'RECORD','')
    root=tmp_path/'venv'
    env=dict(os.environ,PIP_NO_INDEX='1',PIP_DISABLE_PIP_VERSION_CHECK='1')
    deadline=time.monotonic()+60
    py=m.create_isolated_python(root,deadline,env)
    m.isolated_pip(py,['install','--no-index','--no-deps',str(wheel)],deadline,env)
    raw=subprocess.check_output([py,'-c','import '+package+' as p; import json,sys; print(json.dumps([p.VALUE,p.__file__,sys.prefix]))'],text=True,timeout=10)
    value,module,prefix=json.loads(raw)
    assert value==731 and Path(module).resolve().is_relative_to(root.resolve())
    assert Path(prefix).resolve()==root.resolve()
    # Synthetic package must not have been installed to the original interpreter.
    assert subprocess.run([sys.executable,'-c','import '+package],capture_output=True,timeout=10).returncode!=0

def test_bootstrap_no_ensurepip_command(tmp_path):
    with patch.object(m,'run') as r:
        m.create_isolated_python(tmp_path/'venv',time.monotonic()+60,{})
        commands=[c.args[0] for c in r.call_args_list]
        assert '--without-pip' in commands[0] and '--system-site-packages' in commands[0]
        assert commands[2][-1]=='--version' or commands[2][-3:-1]==['list','--python']
        assert all('ensurepip' not in cmd for cmd in commands)

def test_uv_fallback_command(monkeypatch):
    import importlib.util
    monkeypatch.setattr(importlib.util,'find_spec',lambda name: None)
    monkeypatch.setattr(m.shutil,'which',lambda name: '/usr/bin/uv' if name=='uv' else None)
    with patch.object(m,'run') as r:
        m.isolated_pip('/tmp/isolated/bin/python',['install','--no-input','--retries','0','--timeout','30','--no-deps','fixture.whl'],time.monotonic()+60,{})
        assert r.call_args.args[0]==['/usr/bin/uv','pip','install','--python','/tmp/isolated/bin/python','--no-deps','fixture.whl']
        assert r.call_args.args[2]['UV_HTTP_RETRIES']=='0'

def fixture_model(tmp_path,monkeypatch,archive=False):
    import json
    base=tmp_path/'dataset';base.mkdir()
    entries={'config.json':b'{}','model.safetensors':b'model','speech_tokenizer/model.safetensors':b'tokenizer'}
    manifest={'model':m.MODEL,'revision':m.REVISION,'files':[{'path':n,'bytes':len(v),'sha256':hashlib.sha256(v).hexdigest()} for n,v in entries.items()]}
    raw=json.dumps(manifest).encode()
    (base/'model-manifest.json').write_bytes(raw)
    monkeypatch.setattr(m,'MODEL_MANIFEST_SHA',hashlib.sha256(raw).hexdigest())
    if archive:
        with zipfile.ZipFile(base/'model.zip','w') as z:
            for n,v in entries.items(): z.writestr('model/'+n,v)
    else:
        for n,v in entries.items():
            p=base/'model'/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(v)
    scratch=tmp_path/'scratch';scratch.mkdir()
    return base,scratch

@pytest.mark.parametrize('archive',[False,True])
def test_model_dataset_verified(tmp_path,monkeypatch,archive):
    base,scratch=fixture_model(tmp_path,monkeypatch,archive)
    p=m.verify_model_bundle(base,scratch,time.monotonic()+10)
    assert (p/'model.safetensors').read_bytes()==b'model'

def test_model_dataset_rejects_bad_weight(tmp_path,monkeypatch):
    base,scratch=fixture_model(tmp_path,monkeypatch)
    (base/'model/model.safetensors').write_bytes(b'wrong')
    with pytest.raises(RuntimeError,match='SHA_MISMATCH'):
        m.verify_model_bundle(base,scratch,time.monotonic()+10)

def test_model_dataset_rejects_manifest_mismatch(tmp_path,monkeypatch):
    base,scratch=fixture_model(tmp_path,monkeypatch)
    (base/'model-manifest.json').write_bytes(b'{}')
    with pytest.raises(RuntimeError,match='MANIFEST_SHA'):
        m.verify_model_bundle(base,scratch,time.monotonic()+10)

def test_model_dataset_rejects_archive_extra(tmp_path,monkeypatch):
    base,scratch=fixture_model(tmp_path,monkeypatch,True)
    with zipfile.ZipFile(base/'model.zip','a') as z: z.writestr('../outside','bad')
    with pytest.raises(RuntimeError,match='ARCHIVE_LAYOUT'):
        m.verify_model_bundle(base,scratch,time.monotonic()+10)
    assert not (scratch/'outside').exists()

def test_model_dataset_requires_verified_pin(tmp_path,monkeypatch):
    monkeypatch.setattr(m,'MODEL_MANIFEST_SHA','UNVERIFIED_DATASET_MANIFEST')
    with pytest.raises(RuntimeError,match='NOT_PINNED'):
        m.verify_model_bundle(tmp_path,tmp_path,time.monotonic()+10)

def test_stage_and_notebook_share_verified_pin():
    stage=src.with_name('stage_ch1_author.py').read_text()
    parsed=ast.parse(stage)
    def assigned(name):
        return [ast.literal_eval(n.value) for n in parsed.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id==name for t in n.targets)]
    assert assigned('MODEL_MANIFEST_SHA')==[m.MODEL_MANIFEST_SHA]
    assert m.MODEL_MANIFEST_SHA=='63bb921cbdd341fb2f40db191cbc1ce8df6cb8892583e480b51f10c72ace6312'
    assert assigned('MODEL_DATASET')==['dannymorozov/audiobook-ch1-model-r4-49878192575']
    # Execute only pure attachment validation without importing SDK or accessing network.
    func=next(n for n in parsed.body if isinstance(n,ast.FunctionDef) and n.name=='attachment_readback_ok')
    ns={};exec(compile(ast.Module(body=[func],type_ignores=[]),'stage-helper','exec'),ns)
    check=ns['attachment_readback_ok']
    expected=['owner/reference/1','owner/model/1']
    assert check(expected,expected)
    assert check(['owner/model','owner/reference'],expected)
    assert not check(['owner/model/2','owner/reference'],expected)
    assert not check(['owner/model','owner/model/1'],expected)
    assert not check(['owner/reference'],expected)
