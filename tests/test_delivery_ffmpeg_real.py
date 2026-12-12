"""Actual local FFmpeg integration, synthetic tones only, no TTS or owner data."""
import subprocess

import numpy as np
import pytest

from audiobook import delivery_audit as da, export, paths
from audiobook.production_inventory import sha256_file


def ff_run(*args):
    return subprocess.run([str(paths.ffmpeg()), "-hide_banner", "-loglevel", "error",
                           "-nostdin", *map(str, args)], check=True,
                          capture_output=True, timeout=30).stdout


@pytest.mark.skipif(paths.ffmpeg() is None or export.ffprobe() is None,
                    reason="local ffmpeg/ffprobe unavailable")
@pytest.mark.parametrize("with_cover", [False, True])
def test_real_delivery_roundtrip(tmp_path, monkeypatch, with_cover):
    monkeypatch.setattr(paths, "ROOT", tmp_path)
    title, author = "Тестовая книга", "Автор теста"
    titles = ["Вступление", "Глава 1 — тест", "Глава 2; тест", "Концовка"]
    names = ["opening", "01_fixture", "02_fixture", "closing"]
    freqs = [330, 440, 660, 880]
    lengths = [.71, 1.31, 1.73, .91]
    config = {"book": {"title": title, "author": author},
              "master": {"sample_rate": 44100}}
    cover = None
    if with_cover:
        ppm = tmp_path / "cover.ppm"
        ppm.write_bytes(b"P6\n32 32\n255\n" + bytes([20, 100, 150]) * 1024)
        cover = tmp_path / "cover.jpg"
        ff_run("-i", ppm, "-frames:v", "1", cover)
        config["book"]["cover"] = cover.name
    tracks, durations = [], []
    for i, (name, label, freq, seconds) in enumerate(zip(names, titles, freqs, lengths, strict=True)):
        source = tmp_path / f"source-{i}.mp3"
        cmd = ["-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=44100:duration={seconds}"]
        if cover is not None:
            cmd += ["-i", str(cover), "-map", "0:a", "-map", "1:v",
                    "-c:v", "copy", "-disposition:v", "attached_pic"]
        cmd += ["-c:a", "libmp3lame", "-b:a", "192k", "-id3v2_version", "3",
                "-metadata", f"title={label}", "-metadata", f"album={title}",
                "-metadata", f"artist={author}", str(source)]
        ff_run(*cmd)
        tracks.append(export.Track(source, label, "credits" if name in ("opening", "closing") else "section", name))
        durations.append(export.probe_duration(source))
    inventory = dict(policy=da.POLICY, title=title, author=author, cover=with_cover,
                     sample_rate=44100, channels=1,
                     tracks=[dict(name=t.name, title=t.title, duration_ms=round(d*1000),
                                  sha256=sha256_file(t.src))
                             for t, d in zip(tracks, durations, strict=True)])
    dest = tmp_path / "delivery"
    dest.mkdir()
    mp3 = export._export_mp3(config, tracks, durations, dest)
    m4b = export._export_m4b(config, tracks, durations, dest)
    report = da.run(inventory, mp3=mp3, m4b=m4b)
    assert report["checks"]["mp3"]["tracks"] == 4
    assert report["checks"]["m4b"]["tracks"] == 4
    assert report["checks"]["mp3"]["bytes_match_inventory"]
    assert report["checks"]["m4b"]["chapter_metadata_matches"]
    assert not report["release_authorized"]
    # Independent acoustic content check for these distinct synthetic signals.
    # Unlike chapter names, actual decoded samples identify the fixture order.
    pcm = np.frombuffer(ff_run("-xerror", "-i", m4b, "-map", "0:a:0",
                               "-f", "f32le", "-ac", "1", "-ar", "44100", "-"), dtype="<f4")
    observed = []
    for start, end in export.chapter_times(durations):
        mid = (start + end) / 2000
        win = pcm[int((mid-.15)*44100):int((mid+.15)*44100)]
        assert len(win) >= 10000 and np.max(np.abs(win)) > .01
        spectrum = np.abs(np.fft.rfft(win * np.hanning(len(win))))
        observed.append(np.argmax(spectrum) * 44100 / len(win))
    assert all(abs(a-b) < 5 for a,b in zip(observed, freqs, strict=True))
    assert all(sha256_file(t.src) == r["sha256"]
               for t,r in zip(tracks, inventory["tracks"], strict=True))
    # Reversed/changed bytes must never pass MP3 audit with the same inventory.
    names = export.track_file_names(titles)
    (mp3 / names[0]).write_bytes((mp3 / names[1]).read_bytes())
    with pytest.raises(ValueError, match="DELIVERY_MP3_BYTES_MISMATCH"):
        da.audit_mp3(mp3, inventory)
