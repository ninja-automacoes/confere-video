"""Synthetic videos made with ffmpeg only. Nothing is downloaded and no real footage is needed."""
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

VIDEO = "testsrc2=size=540x960:rate=25:duration={d}"          # moving picture with detail (1080x1920 proportions)
AUDIO = "sine=frequency=440:duration={d}"                     # -18 dBFS sine: about -21 LUFS, inside the default range


def ffmpeg(out: Path, *args: str) -> Path:
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", *args, "-pix_fmt", "yuv420p", "-c:a", "aac", str(out)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return out


def make(out: Path, *, d: int = 5, vf: str | None = None, af: str | None = None, video: str | None = None, audio: str | None = None,
         no_audio: bool = False) -> Path:
    args = ["-f", "lavfi", "-i", (video or VIDEO).format(d=d)]
    if not no_audio:
        args += ["-f", "lavfi", "-i", (audio or AUDIO).format(d=d)]
    if vf:
        args += ["-vf", vf]
    if af:
        args += ["-af", af]
    return ffmpeg(out, *args, "-shortest")


@pytest.fixture(scope="session")
def vids(tmp_path_factory):
    d = tmp_path_factory.mktemp("vids")
    return {
        "good": make(d / "good.mp4"),
        "black": make(d / "black.mp4", video="color=c=black:size=540x960:rate=25:duration={d}"),
        "frozen": make(d / "frozen.mp4", d=2, audio="sine=frequency=440:duration=5", vf="tpad=stop_mode=clone:stop_duration=3"),
        "silent_gap": make(d / "gap.mp4", d=5, audio="sine=frequency=440:duration=1", af="apad=pad_dur=4"),
        "mute": make(d / "mute.mp4", audio="anullsrc=r=44100:cl=mono:duration={d}"),
        "clipped": make(d / "clipped.mp4", af="volume=12,aformat=sample_fmts=s16"),
        "quiet": make(d / "quiet.mp4", af="volume=0.1"),
        "no_audio": make(d / "no_audio.mp4", no_audio=True),
        "wide": make(d / "wide.mp4", video="testsrc2=size=960x540:rate=25:duration={d}"),
    }
