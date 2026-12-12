"""Local version selection and exact-byte verification, synthetic data only."""
import hashlib
import json
import pytest
from audiobook import book_versions as bv, delivery_audit as da, render_transaction as rt, chapter_stage as cs

def put(p,raw):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()

def fixture(root,tag):
    folder=root/tag
    folder.mkdir(parents=True)
    data=dict(policy=da.POLICY,title="Fixture",author="Author",cover=False,
              sample_rate=44100,channels=1,tracks=[dict(name="01_fixture",title="One",
              duration_ms=1000,sha256="a"*64)])
    inv=put(folder/"inventory.json",rt.canonical(data))
    src=put(folder/"sources.json",b'{}')
    for rel in bv.expected_files(data)-{"inventory.json","sources.json"}:
        put(folder/rel,(tag+rel).encode())
    receipt=dict(policy=bv.POLICY,tag=tag,inventory_sha256=inv,sources_sha256=src,
                 files=bv.files_inventory(folder),quality_approved=False,release_authorized=False)
    return put(folder/"READY.json",rt.canonical(receipt))

def test_switch_and_rollback_preserve_versions(tmp_path):
    a=fixture(tmp_path,"v1")
    b=fixture(tmp_path,"v2")
    first=bv.select(tmp_path,"v1",a,None,approved=True)
    second=bv.select(tmp_path,"v2",b,first,approved=True)
    third=bv.select(tmp_path,"v1",a,second,approved=True)
    assert bv.current_pin(tmp_path)==third
    assert json.loads((tmp_path/"current.json").read_bytes())["tag"]=="v1"
    assert (tmp_path/"selection_history"/(first+".json")).is_file()
    assert bv.verify_version(tmp_path,"v2",b)["tag"]=="v2"

def test_no_approval_and_stale_pointer(tmp_path):
    a=fixture(tmp_path,"v1")
    with pytest.raises(ValueError,match="VERSION_SELECTION_APPROVAL_REQUIRED"):
        bv.select(tmp_path,"v1",a,None,approved=False)
    first=bv.select(tmp_path,"v1",a,None,approved=True)
    with pytest.raises(ValueError,match="VERSION_SELECTION_CONFLICT"):
        bv.select(tmp_path,"v1",a,None,approved=True)
    assert bv.current_pin(tmp_path)==first

def test_changed_bytes_and_incomplete(tmp_path):
    a=fixture(tmp_path,"v1")
    (tmp_path/"v1"/"m4b_set"/"Fixture.m4b").write_bytes(b"changed")
    with pytest.raises(ValueError,match="VERSION_OUTPUT_CHANGED"):
        bv.select(tmp_path,"v1",a,None,approved=True)
    (tmp_path/"v2").mkdir()
    with pytest.raises(ValueError):
        bv.select(tmp_path,"v2","a"*64,None,approved=True)
    assert bv.current_pin(tmp_path) is None

def test_chapter_receipt_pins(tmp_path):
    stage=tmp_path/"chapter_stage"/"chapter01"
    wav=put(stage/"section.wav",b"fixture wav")
    idx=put(stage/"section.index.tsv",b"fixture index")
    mp3=put(stage/"section.mp3",b"fixture mp3")
    r=dict(policy=cs.POLICY,section="01_fixture",mp3_sha256=mp3,mp3_duration_ms=1000,
           wav_sha256=wav,index_sha256=idx,quality_approved=False,
           production_authorized=False,release_authorized=False)
    pin=put(stage/"READY.json",rt.canonical(r))
    data=dict(policy=da.POLICY,title="Fixture",author="Author",cover=False,sample_rate=44100,
              channels=1,tracks=[dict(name="01_fixture",title="One",duration_ms=1000,sha256=mp3)])
    src=dict(policy=bv.SOURCE_POLICY,tracks=[dict(name="01_fixture",tag="chapter01",ready_sha256=pin)])
    assert bv.resolve_sources(tmp_path,data,src)[0].src==stage/"section.mp3"
    (stage/"section.wav").write_bytes(b"changed")
    with pytest.raises(ValueError,match="VERSION_BYTES_CHANGED"):
        bv.resolve_sources(tmp_path,data,src)
