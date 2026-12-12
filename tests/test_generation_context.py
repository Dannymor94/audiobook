from audiobook.generation_context import build_identity,digest,snapshot_inventory,resources,GIB
import pytest


def identity(**changes):
    values=dict(config={"model":{"temperature":1}},worker=dict(device="cpu",variant="1.7B",
        quantize="none",temperature=1,language="ru",num_workers=1,cpu_threads=4,cap=None,
        latents_path="/local/a"),model={"revision":"a"*40},reference={"latents":"b"*64},
        source={"norm":"c"*64},code={"synth":"d"*64},dependencies={"torch":"2.8"},
        runtime={"torch_threads":4})
    values.update(changes)
    return build_identity(**values)


def test_same_content_different_latents_path():
    a=identity()
    assert digest(a)==digest(identity(worker={**a["worker"],"latents_path":"/other/local"}))


@pytest.mark.parametrize("key,value",[("reference",{"latents":"e"*64}),
    ("model",{"revision":"f"*40}),("runtime",{"torch_threads":8}),
    ("dependencies",{"torch":"2.9"}),("source",{"norm":"a"*64})])
def test_changed_context_changes_digest(key,value):
    assert digest(identity())!=digest(identity(**{key:value}))


def test_non_cpu_rejected():
    with pytest.raises(ValueError,match="CPU_CONTEXT_REQUIRED"):
        identity(worker={**identity()["worker"],"device":"cuda"})


def test_snapshot_hashes_bytes(tmp_path):
    hub=tmp_path/"hub";snap=hub/"snapshots"/("a"*40);snap.mkdir(parents=True)
    (snap/"config.json").write_text("{}")
    p=snap/"model.safetensors";p.write_bytes(b"fixture")
    a=snapshot_inventory(snap,hub)
    p.write_bytes(b"changed")
    assert digest(a)!=digest(snapshot_inventory(snap,hub))


def test_missing_weights_rejected(tmp_path):
    hub=tmp_path/"hub";snap=hub/"snapshots"/("a"*40);snap.mkdir(parents=True)
    (snap/"config.json").write_text("{}")
    with pytest.raises(ValueError,match="MODEL_FILES_INCOMPLETE"):snapshot_inventory(snap,hub)


def test_resources_no_automatic_authorization():
    a=resources(30*GIB,20*GIB,2,4*GIB)
    assert a["ram_state"]=="within_estimate" and a["disk_state"]=="within_estimate"
    assert not a["render_authorized"] and a["benchmark_required"]
    assert resources(15*GIB,None,1)["ram_state"]=="below_estimate"
    assert resources(None,20*GIB,1)["disk_state"]=="unknown"
