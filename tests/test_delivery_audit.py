"""Synthetic media metadata and pinned bytes; no TTS or private assets."""
import hashlib
import json
import pytest
from audiobook import delivery_audit as da, export

def fixture(tmp_path):
    root=tmp_path/"mp3"
    root.mkdir()
    data=dict(policy=da.POLICY,title="Fixture book",author="Fixture author",
              cover=False,sample_rate=44100,channels=1,tracks=[])
    for i,title in enumerate(("One","Two"),1):
        content=f"fixture-{i}".encode()
        data["tracks"].append(dict(name=f"{i:02d}_test",title=title,
            duration_ms=1000,sha256=hashlib.sha256(content).hexdigest()))
    names=export.track_file_names(["One","Two"])
    for i,n in enumerate(names,1):
        (root/n).write_bytes(f"fixture-{i}".encode())
    (root/"playlist.m3u8").write_text(export.m3u8_text(names,["One","Two"],[1,1],data["author"]),encoding="utf-8")
    return root,data,names

def meta(data,codec,title,duration):
    return dict(streams=[dict(codec_type="audio",codec_name=codec,
                        sample_rate="44100",channels=1)],
                format=dict(duration=str(duration),tags=dict(
                    title=title,album=data["title"],artist=data["author"])))

def test_mp3_exact_bytes_and_metadata(tmp_path):
    root,data,names=fixture(tmp_path)
    seen=[]
    def probe(p):
        return meta(data,"mp3",data["tracks"][names.index(p.name)]["title"],1)
    r=da.audit_mp3(root,data,probe=probe,decode=seen.append)
    assert r["tracks"]==2 and r["bytes_match_inventory"] and len(seen)==2

def test_missing_or_unexpected_mp3(tmp_path):
    root,data,names=fixture(tmp_path)
    (root/"extra.mp3").write_bytes(b"fixture")
    with pytest.raises(ValueError,match="DELIVERY_MP3_SET_MISMATCH"):
        da.audit_mp3(root,data)

def test_replaced_mp3_and_playlist(tmp_path):
    root,data,names=fixture(tmp_path)
    (root/names[0]).write_bytes(b"replacement")
    with pytest.raises(ValueError,match="DELIVERY_MP3_BYTES_MISMATCH"):
        da.audit_mp3(root,data)
    (root/"playlist.m3u8").write_text("wrong")
    with pytest.raises(ValueError,match="DELIVERY_PLAYLIST_MISMATCH"):
        da.audit_mp3(root,data)

def test_m4b_chapters_and_timing(tmp_path):
    root,data,names=fixture(tmp_path)
    f=tmp_path/"book.m4b"
    f.write_bytes(b"fixture")
    m=meta(data,"aac",data["title"],2)
    m["chapters"]=[dict(start_time=str(i),end_time=str(i+1),tags={"title":t["title"]})
                   for i,t in enumerate(data["tracks"])]
    r=da.audit_m4b(f,data,probe=lambda p:m,decode=lambda p:None)
    assert r["chapter_metadata_matches"] and not r["source_audio_equivalence_proven"]
    m["chapters"].reverse()
    with pytest.raises(ValueError,match="DELIVERY_M4B_CHAPTER_TIMELINE"):
        da.audit_m4b(f,data,probe=lambda p:m,decode=lambda p:None)
    m["chapters"].pop()
    with pytest.raises(ValueError,match="DELIVERY_M4B_CHAPTER_COUNT"):
        da.audit_m4b(f,data,probe=lambda p:m,decode=lambda p:None)

def test_m4b_decode_failure_and_no_cover(tmp_path):
    root,data,names=fixture(tmp_path)
    f=tmp_path/"book.m4b"
    f.write_bytes(b"fixture")
    m=meta(data,"aac",data["title"],2)
    m["chapters"]=[dict(start_time=str(i),end_time=str(i+1),tags={"title":t["title"]})
                   for i,t in enumerate(data["tracks"])]
    def fail(p):
        raise OSError("fixture")
    with pytest.raises(OSError):
        da.audit_m4b(f,data,probe=lambda p:m,decode=fail)
    data["cover"]=True
    with pytest.raises(ValueError,match="DELIVERY_COVER_MISMATCH"):
        da.audit_m4b(f,data,probe=lambda p:m,decode=lambda p:None)

def test_inventory_pin_and_order(tmp_path):
    root,data,names=fixture(tmp_path)
    p=tmp_path/"inventory.json"
    raw=json.dumps(data).encode()
    p.write_bytes(raw)
    assert da.read_inventory(p,hashlib.sha256(raw).hexdigest())==data
    with pytest.raises(ValueError,match="DELIVERY_INVENTORY_PIN_MISMATCH"):
        da.read_inventory(p,"f"*64)
    data["tracks"].reverse()
    with pytest.raises(ValueError,match="DELIVERY_SECTION_ORDER"):
        da.validate_inventory(data)
