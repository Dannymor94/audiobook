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

def test_sox_installed():
    with patch.object(m.shutil,'which',return_value='/usr/bin/sox'),patch.object(m,'run') as r:
        m.install_sox(time.monotonic()+10,{})
        assert r.call_count==1 and r.call_args.args[0]==['sox','--version']

def test_sox_missing():
    with patch.object(m.shutil,'which',side_effect=[None,'/usr/bin/sox']),patch.object(m,'run') as r:
        m.install_sox(time.monotonic()+10,{})
        assert [c.args[0][0] for c in r.call_args_list]==['apt-get','apt-get','sox']

def test_deadline_before_launch():
    with patch.object(m.subprocess,'Popen') as p:
        with pytest.raises(TimeoutError): m.run(['echo','x'],time.monotonic()-1)
        p.assert_not_called()

def test_worker_and_notebook_syntax():
    ast.parse(src.read_text());ast.parse(m.worker)
