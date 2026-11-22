"""Assemble slides, voice, SFX and music into a polished MP4 with ffmpeg.

A video is a list of Segments. A segment is either one still image or an
animated frame sequence, shown for `seconds`, with optional voice and one
optional sound effect at its start. VFX per segment: fade-in from black,
slow Ken-Burns zoom. Every segment is encoded with identical settings, joined
losslessly, then background music is mixed under the whole video and ducked
automatically whenever the voice speaks.
"""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from . import log
from .utils import run

LOG = log.get("video")
FPS = 30


@dataclass
class Segment:
    image: Path | None = None        # still image ...
    frames: Path | None = None       # ... or a folder of 0000.jpg, 0001.jpg ... (animation)
    frames_fps: int = 10
    audio: Path | None = None        # voice wav (None = silent)
    seconds: float = 1.0
    sfx: Path | None = None          # effect played at segment start
    fade_in: float = 0.0             # VFX: fade from black
    zoom: bool = False               # VFX: slow push-in (title cards)


def _encode(seg: Segment, out: Path, size: tuple[int, int]) -> None:
    w, h = size
    dur = f"{seg.seconds:.3f}"
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    if seg.frames:
        cmd += ["-framerate", str(seg.frames_fps), "-i", str(seg.frames / "%04d.jpg")]
    else:
        cmd += ["-loop", "1", "-framerate", str(FPS), "-i", str(seg.image)]
    cmd += ["-i", str(seg.audio)] if seg.audio else ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    if seg.sfx:
        cmd += ["-i", str(seg.sfx)]

    vf = []
    if seg.zoom:
        frames = int(seg.seconds * FPS) + 1
        vf.append(f"scale={w * 2}:{h * 2},zoompan=z='min(1+0.0008*on,1.06)':d={frames}"
                  f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={w}x{h}:fps={FPS}")
    vf.append(f"fps={FPS},format=yuv420p")
    if seg.fade_in:
        vf.append(f"fade=t=in:st=0:d={seg.fade_in}")
    # audio: voice (padded to length) + optional effect
    af = "[1:a]aresample=48000,aformat=channel_layouts=stereo,apad[v]"
    if seg.sfx:
        af += ";[2:a]aresample=48000,aformat=channel_layouts=stereo[s];[v][s]amix=inputs=2:duration=first:normalize=0[a]"
    else:
        af += ";[v]anull[a]"
    cmd += [
        "-filter_complex", f"[0:v]{','.join(vf)}[vo];{af}",
        "-map", "[vo]", "-map", "[a]", "-t", dur,
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
        str(out),
    ]
    run(cmd)


def build(segments: list[Segment], out: Path, workdir: Path, size: tuple[int, int],
          music: Path | None = None) -> Path:
    parts = workdir / "parts"
    shutil.rmtree(parts, ignore_errors=True)
    parts.mkdir(parents=True)
    listing = []
    for i, seg in enumerate(segments):
        part = parts / f"{i:04d}.mp4"
        _encode(seg, part, size)
        listing.append(f"file '{part.resolve()}'")
    concat = workdir / "concat.txt"
    concat.write_text("\n".join(listing), encoding="utf-8")
    joined = workdir / "joined.mp4"
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(concat), "-c", "copy", str(joined)])

    if music:
        # music loops under everything, ducks under the voice, fades out at the end
        total = sum(s.seconds for s in segments)
        fc = (f"[0:a]asplit=2[voice][key];"
              f"[1:a]volume=0.22,afade=t=out:st={max(0, total - 2):.2f}:d=2[m];"
              f"[m][key]sidechaincompress=threshold=0.03:ratio=10:attack=15:release=350[duck];"
              f"[voice][duck]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]")
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(joined), "-stream_loop", "-1", "-i", str(music),
             "-filter_complex", fc, "-map", "0:v", "-map", "[a]", "-c:v", "copy",
             "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest", str(out)])
    else:
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(joined), "-c", "copy", "-movflags", "+faststart", str(out)])
    LOG.info("Video ready: %s (%.1f MB, %.0f s)", out.name, out.stat().st_size / 1e6, sum(s.seconds for s in segments))
    return out
