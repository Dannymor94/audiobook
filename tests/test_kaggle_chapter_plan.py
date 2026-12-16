import importlib.util
from pathlib import Path
import pytest

p=Path(__file__).resolve().parents[1]/"cloud"/"kaggle"/"prepare_chapter_plan.py"
spec=importlib.util.spec_from_file_location("ch_plan",p)
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

def row(n=1,**kwargs):
    return dict(id=f"{n:04d}",n=n,hash="a"*40,pause_after_ms=350,seed_override=None)|kwargs

def test_order():
    m.check_rows([row(),row(2)])
    with pytest.raises(ValueError): m.check_rows([row(2),row()])
    with pytest.raises(ValueError): m.check_rows([row(),row()])
    with pytest.raises(ValueError): m.check_rows([])

@pytest.mark.parametrize("kwargs",[{"pause_after_ms":True},{"pause_after_ms":-1},{"seed_override":True},{"seed_override":2**32},{"hash":"bad"}])
def test_bad_row(kwargs):
    with pytest.raises(ValueError): m.check_rows([row(**kwargs)])

def test_canonical_unicode():
    assert m.encode({"z":"тест","a":1})==m.encode({"a":1,"z":"тест"})
