"""Read-only final delivery audit against an independently pinned local inventory.

No encoding, publication, source repair or approval. M4B metadata checks cannot
prove that the decoded speech matches the source tracks.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess

from audiobook import export, paths
from audiobook.production_inventory import sha256_file

POLICY="delivery-audit-v1"
SHA=re.compile(r"[0-9a-f]{64}")
SECTION=re.compile(r"[0-9]{2}_[A-Za-z0-9_-]+")
MAX_INVENTORY=4*1024**2


def valid_text(value):
    return isinstance(value,str) and bool(value.strip()) and not any(
        ord(c)<32 or ord(c)==127 for c in value)


def checked(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size<=0:
        raise ValueError("DELIVERY_FILE_MISSING_OR_UNSAFE")
    return path


def read_inventory(path,pin):
    if not isinstance(pin,str) or not SHA.fullmatch(pin):
        raise ValueError("DELIVERY_PIN_INVALID")
    if checked(path).stat().st_size>MAX_INVENTORY:
        raise ValueError("DELIVERY_INVENTORY_TOO_LARGE")
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=pin:
        raise ValueError("DELIVERY_INVENTORY_PIN_MISMATCH")
    from audiobook.voice_plan import _unique_object
    return validate_inventory(json.loads(raw,object_pairs_hook=_unique_object))


def validate_inventory(data):
    if (data.get("policy")!=POLICY or not valid_text(data.get("title"))
            or not valid_text(data.get("author")) or type(data.get("cover")) is not bool
            or type(data.get("sample_rate")) is not int or data["sample_rate"] not in (24000,44100,48000)
            or type(data.get("channels")) is not int or data["channels"] not in (1,2)):
        raise ValueError("DELIVERY_INVENTORY_INVALID")
    tracks=data["tracks"]
    if not isinstance(tracks,list) or not tracks:
        raise ValueError("DELIVERY_TRACKS_EMPTY")
    names=[]
    for i,t in enumerate(tracks):
        name=t["name"]
        if (not isinstance(name,str) or not valid_text(t.get("title"))
                or not isinstance(t.get("sha256"),str) or not SHA.fullmatch(t["sha256"])
                or type(t.get("duration_ms")) is not int or not 0<t["duration_ms"]<=7200000):
            raise ValueError("DELIVERY_TRACK_INVALID")
        if name=="opening":
            if i!=0:
                raise ValueError("DELIVERY_CREDITS_ORDER")
        elif name=="closing":
            if i!=len(tracks)-1:
                raise ValueError("DELIVERY_CREDITS_ORDER")
        elif not SECTION.fullmatch(name):
            raise ValueError("DELIVERY_TRACK_ID_INVALID")
        names.append(name)
    sections=[n for n in names if SECTION.fullmatch(n)]
    if (not sections or len(set(names))!=len(names)
            or len({n[:2] for n in sections})!=len(sections)
            or sections!=sorted(sections)):
        raise ValueError("DELIVERY_SECTION_ORDER")
    return data


def media_probe(path):
    fp=export.ffprobe()
    if fp is None:
        raise ValueError("DELIVERY_FFPROBE_MISSING")
    p=subprocess.run([str(fp),"-v","error","-protocol_whitelist","file,pipe",
        "-show_format","-show_streams","-show_chapters","-of","json",str(checked(path))],
        capture_output=True,text=True,encoding="utf-8",timeout=60,check=True)
    return json.loads(p.stdout)


def decode_check(path):
    ff=paths.ffmpeg()
    if ff is None:
        raise ValueError("DELIVERY_FFMPEG_MISSING")
    subprocess.run([str(ff),"-nostdin","-v","error","-xerror",
        "-protocol_whitelist","file,pipe","-i",str(checked(path)),"-map","0:a:0",
        "-f","null","-"],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,
        timeout=7200,check=True)


def ms(value):
    n=float(value)*1000
    if not math.isfinite(n) or n<0:
        raise ValueError("DELIVERY_TIME_INVALID")
    return round(n)


def tags(meta):
    return {str(k).lower():v for k,v in meta.get("tags",{}).items()}


def audio_properties(meta,inventory,codec):
    streams=meta["streams"]
    audio=[s for s in streams if s["codec_type"]=="audio"]
    if (len(audio)!=1 or audio[0]["codec_name"]!=codec
            or int(audio[0]["sample_rate"])!=inventory["sample_rate"]
            or audio[0]["channels"]!=inventory["channels"]):
        raise ValueError("DELIVERY_AUDIO_FORMAT")
    video=[s for s in streams if s["codec_type"]=="video"]
    if (len(video)!=int(inventory["cover"]) or any(
            s.get("disposition",{}).get("attached_pic")!=1 for s in video)):
        raise ValueError("DELIVERY_COVER_MISMATCH")
    if any(s["codec_type"] not in ("audio","video","data") for s in streams):
        raise ValueError("DELIVERY_UNEXPECTED_STREAM")
    duration=ms(meta["format"]["duration"])
    if duration<=0:
        raise ValueError("DELIVERY_EMPTY_AUDIO")
    return duration


def audit_mp3(root,data,probe=media_probe,decode=decode_check):
    tracks=data["tracks"]
    titles=[t["title"] for t in tracks]
    durations=[t["duration_ms"]/1000 for t in tracks]
    filenames=export.track_file_names(titles)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("DELIVERY_MP3_DIRECTORY")
    expected=set(filenames)|{"playlist.m3u8"}
    if {p.name for p in root.iterdir()}!=expected:
        raise ValueError("DELIVERY_MP3_SET_MISMATCH")
    playlist=checked(root/"playlist.m3u8")
    if playlist.read_text(encoding="utf-8")!=export.m3u8_text(
            filenames,titles,durations,data["author"]):
        raise ValueError("DELIVERY_PLAYLIST_MISMATCH")
    for filename,t in zip(filenames,tracks,strict=True):
        p=checked(root/filename)
        if sha256_file(p)!=t["sha256"]:
            raise ValueError("DELIVERY_MP3_BYTES_MISMATCH")
        m=probe(p)
        if abs(audio_properties(m,data,"mp3")-t["duration_ms"])>2:
            raise ValueError("DELIVERY_MP3_DURATION")
        actual=tags(m["format"])
        if any(actual.get(k)!=v for k,v in (
                ("title",t["title"]),("album",data["title"]),("artist",data["author"]))):
            raise ValueError("DELIVERY_MP3_METADATA")
        decode(p)
        if sha256_file(p)!=t["sha256"]:
            raise ValueError("DELIVERY_MP3_CHANGED")
    if ({p.name for p in root.iterdir()}!=expected or
            playlist.read_text(encoding="utf-8")!=export.m3u8_text(
                filenames,titles,durations,data["author"])):
        raise ValueError("DELIVERY_MP3_CHANGED")
    return dict(tracks=len(tracks),duration_ms=sum(t["duration_ms"] for t in tracks),
                bytes_match_inventory=True,decoded=True)


def audit_m4b(file,data,probe=media_probe,decode=decode_check):
    before=sha256_file(checked(file))
    meta=probe(file)
    duration=audio_properties(meta,data,"aac")
    actual=tags(meta["format"])
    if actual.get("title")!=data["title"] or actual.get("artist")!=data["author"]:
        raise ValueError("DELIVERY_M4B_METADATA")
    chapters=meta.get("chapters",[])
    tracks=data["tracks"]
    if len(chapters)!=len(tracks):
        raise ValueError("DELIVERY_M4B_CHAPTER_COUNT")
    expected_start=0
    for ch,t in zip(chapters,tracks,strict=True):
        start,end=ms(ch["start_time"]),ms(ch["end_time"])
        expected_end=expected_start+t["duration_ms"]
        if (tags(ch).get("title")!=t["title"] or end<=start
                or abs(start-expected_start)>3 or abs(end-expected_end)>3):
            raise ValueError("DELIVERY_M4B_CHAPTER_TIMELINE")
        expected_start=expected_end
    # Advisory bound for codec/container padding, not content equivalence.
    if abs(duration-expected_start)>250+50*len(tracks):
        raise ValueError("DELIVERY_M4B_DURATION")
    decode(file)
    if sha256_file(file)!=before:
        raise ValueError("DELIVERY_M4B_CHANGED")
    return dict(tracks=len(tracks),duration_ms=duration,decoded=True,
                chapter_metadata_matches=True,source_audio_equivalence_proven=False)


def run(inventory,*,mp3=None,m4b=None):
    data=validate_inventory(inventory)
    if mp3 is None and m4b is None:
        raise ValueError("DELIVERY_FORMAT_REQUIRED")
    report=dict(policy=POLICY,state="technical_checks_only",checks={},
                assembly_provenance_proven=False,quality_approved=False,
                release_authorized=False)
    if mp3 is not None:
        report["checks"]["mp3"]=audit_mp3(mp3,data)
    if m4b is not None:
        report["checks"]["m4b"]=audit_m4b(m4b,data)
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory",required=True,type=Path)
    parser.add_argument("--inventory-sha256",required=True)
    parser.add_argument("--mp3",type=Path)
    parser.add_argument("--m4b",type=Path)
    args=parser.parse_args()
    try:
        # Owner-local, stopped writers. Do not output private paths/titles.
        from audiobook.gamebox import require_gamebox
        from audiobook.gamebox_diagnostic import diagnostic_lock
        require_gamebox()
        with diagnostic_lock(paths.OUT):
            report=run(read_inventory(args.inventory,args.inventory_sha256),
                       mp3=args.mp3,m4b=args.m4b)
    except (Exception,SystemExit):
        print(json.dumps(dict(state="hold",reason="DELIVERY_AUDIT_FAILED",release_authorized=False)))
        return 2
    print(json.dumps(report,indent=2))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
