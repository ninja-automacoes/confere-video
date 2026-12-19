#!/usr/bin/env python3
"""confere-video: check a finished video with a script before you post it (or spend tokens opening frames).

    python confere_video.py video.mp4 [--profile reels-9x16|shorts|youtube-16x9] [--faces] [--no-ocr] [--out DIR] [--strict] [--json]

One line per item: OK, FAILED (with where), or SKIPPED (with why). Frames are saved only for what failed (1 to 3).
Exit code 0 = nothing failed. 1 = at least one item failed. 2 = ffmpeg/ffprobe missing or unreadable file.
Needs only Python 3.9+ and ffmpeg/ffprobe on PATH. OCR and face detection are optional (Apple Vision on macOS, tesseract elsewhere
for text); when no backend exists those items are SKIPPED with a warning, never silently passed.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = Path.home() / ".cache" / "confere-video"

# Safe zones: [x0, y0, x1, y1] in pixels of the reference frame. Outside it the app UI (buttons, caption, title, progress bar)
# covers the letters. Numbers are measured on real Reels: organic text stops at y 1500 of 1920 and may start at y 150.
PROFILES = {
    "reels-9x16": {"frame": (1080, 1920), "zone": (110, 150, 970, 1500), "about": "Instagram Reels / TikTok, organic"},
    "shorts": {"frame": (1080, 1920), "zone": (110, 150, 970, 1500), "about": "YouTube Shorts (same numbers as reels-9x16 for now)"},
    "youtube-16x9": {"frame": (1920, 1080), "zone": (65, 60, 1855, 1020), "about": "YouTube long, player bar at the bottom"},
}
BLACK_MIN = 0.5          # s of black or single-color frames
FREEZE_MIN = 1.5         # s without the picture changing
SILENCE_MIN = 1.5        # s of silence in a row
SILENCE_DB = -45
LUFS_MIN, LUFS_MAX = -24.0, -8.0
PEAK_MAX = -0.3          # dBTP, measured after AAC (encoders add ~0.7 dB over a -1.0 target)
EDGE = 0.004             # fraction of the frame: text touching it is cut off
TOLERANCE_PX = 12        # OCR boxes are drawn a bit wide
TEXT_MIN = 0.025         # fraction of frame height: smaller text (watermarks, UI crumbs) does not count
FACE_LOST_S = 1.0        # s without a face, in a video that has a face most of the time
CAPTION_BOXES = 3        # caption scope: more boxes than this in a frame is a screenshot or collage, not a caption
CAPTION_HEIGHT = 0.15    # caption scope: text block taller than this fraction is a screenshot, not a caption


def run(cmd: list, binary: bool = False) -> subprocess.CompletedProcess:
    kw = {} if binary else {"text": True, "encoding": "utf-8", "errors": "replace"}
    return subprocess.run([str(c) for c in cmd], capture_output=True, **kw)


def probe(video: Path) -> dict:
    r = run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration", "-of", "json", video])
    if r.returncode != 0:
        raise ValueError((r.stderr or "ffprobe failed").strip())
    d = json.loads(r.stdout)
    v = next((s for s in d.get("streams", []) if s["codec_type"] == "video"), None)
    if v is None:
        raise ValueError("no video stream")
    return {"w": int(v["width"]), "h": int(v["height"]), "dur": float(d["format"].get("duration") or 0),
            "audio": any(s["codec_type"] == "audio" for s in d["streams"])}


def spans(ts: list[float]) -> str:
    """Loose seconds become ranges: 3,4,5,9 -> 3-5s, 9s."""
    out: list[list[int]] = []
    for t in sorted({round(t) for t in ts}):
        if out and t - out[-1][1] <= 1:
            out[-1][1] = t
        else:
            out.append([t, t])
    f = [f"{a}-{b}s" if b > a else f"{a}s" for a, b in out]
    return ", ".join(f[:4]) + (f" (+{len(f) - 4})" if len(f) > 4 else "")


# ---- picture and sound, ffmpeg only ------------------------------------------------------------------------------------------------

def check_format(info: dict, prof: dict) -> tuple:
    fw, fh = prof["frame"]
    ratio_ok = abs(info["w"] / info["h"] / (fw / fh) - 1) <= 0.02
    ok = info["dur"] > 0.5 and min(info["w"], info["h"]) >= 480 and ratio_ok
    why = "" if ratio_ok else f" (profile wants {fw}x{fh} proportions)"
    return ("format", ok, f"{info['w']}x{info['h']}, {info['dur']:.1f}s{why}", [])


def frame_stats(video: Path) -> list[tuple[float, float, float, float]]:
    """(t, YMIN, YAVG, YMAX) per frame on a tiny picture."""
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", video, "-an", "-vf", "scale=96:-2,signalstats,metadata=print:file=-",
             "-f", "null", "-"])
    out, t, cur = [], 0.0, {}
    for line in (r.stdout or "").splitlines():
        if line.startswith("frame:"):
            if cur:
                out.append((t, cur["YMIN"], cur["YAVG"], cur["YMAX"]))
            m = re.search(r"pts_time:([\d.]+)", line)
            t, cur = (float(m.group(1)) if m else t), {}
        else:
            m = re.match(r"lavfi\.signalstats\.(YMIN|YAVG|YMAX)=([\d.]+)", line)
            if m:
                cur[m.group(1)] = float(m.group(2))
    if cur:
        out.append((t, cur["YMIN"], cur["YAVG"], cur["YMAX"]))
    return out


def check_black(video: Path) -> tuple:
    st = frame_stats(video)
    runs, ini = [], None
    for i, s in enumerate(st + [(0, 0, 0, 255)]):
        flat = s[3] - s[1] <= 10
        if flat and ini is None:
            ini = i
        elif not flat and ini is not None:
            step = (st[1][0] - st[0][0]) if len(st) > 1 else 0
            a, b = st[ini][0], st[min(i, len(st) - 1)][0] + step
            if b - a >= BLACK_MIN:
                runs.append((a, b, "black" if st[ini][2] < 24 else "single color"))
            ini = None
    if runs:
        return ("black-frame", False, "; ".join(f"{a:.1f}-{b:.1f}s {k}" for a, b, k in runs[:4]), [a for a, _, _ in runs[:8]])
    return ("black-frame", True, "no black or single-color stretch", [])


def check_freeze(video: Path) -> tuple:
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", video, "-an", "-vf", f"scale=192:-2,freezedetect=n=-55dB:d={FREEZE_MIN}",
             "-f", "null", "-"])
    ini = [float(x) for x in re.findall(r"freeze_start: ([\d.]+)", r.stderr or "")]
    fim = [float(x) for x in re.findall(r"freeze_end: ([\d.]+)", r.stderr or "")]
    if not ini:
        return ("frozen-frame", True, f"nothing frozen for {FREEZE_MIN}s or more", [])
    found = [(a, fim[i] if i < len(fim) else None) for i, a in enumerate(ini)]
    msg = "; ".join((f"{a:.1f}-{b:.1f}s" if b is not None else f"{a:.1f}s to the end") for a, b in found[:4])
    return ("frozen-frame", False, f"picture frozen at {msg}", [a for a, _ in found[:8]])


def check_audio(video: Path, info: dict, no_audio_ok: bool, lufs: tuple[float, float], peak_max: float) -> list[tuple]:
    if not info["audio"]:
        if no_audio_ok:
            return [("audio", None, "no audio track (allowed by --no-audio-ok)", [])]
        return [("audio", False, "no audio track", [])]
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", video, "-vn", "-af", f"silencedetect=n={SILENCE_DB}dB:d={SILENCE_MIN}",
             "-f", "null", "-"])
    ini = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r.stderr or "")]
    fim = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr or "")]
    sp = [(a, fim[i] if i < len(fim) else info["dur"]) for i, a in enumerate(ini)]
    if sp and sp[0][0] <= 0.1 and sp[0][1] >= info["dur"] - 0.1:
        return [("silence", False, "audio is silent from start to end", [0.0])]
    out = [("silence", not sp, ("silence at " + "; ".join(f"{a:.1f}-{b:.1f}s" for a, b in sp[:4])) if sp
            else f"no silence of {SILENCE_MIN}s or more", [a for a, _ in sp[:3]])]
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", video, "-vn", "-af", "loudnorm=print_format=json", "-f", "null", "-"])
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr or "", re.S)
    if not m:
        return out + [("loudness", None, "could not measure loudness", [])]
    d = json.loads(m.group(0))
    i, tp = float(d["input_i"]), float(d["input_tp"])
    ok = math.isfinite(i) and lufs[0] <= i <= lufs[1] and tp <= peak_max
    note = "" if ok else f" (want {lufs[0]:.0f} to {lufs[1]:.0f} LUFS and peak at most {peak_max} dBTP)"
    return out + [("loudness", ok, f"{i:.1f} LUFS, peak {tp:.1f} dBTP{note}", [])]


# ---- text and faces, optional --------------------------------------------------------------------------------------------------------

def backend(faces: bool) -> tuple[str | None, str]:
    """('vision' | 'tesseract' | None, why not)."""
    if sys.platform == "darwin" and shutil.which("swiftc"):
        return "vision", ""
    if shutil.which("tesseract") and not faces:
        return "tesseract", ""
    why = "no OCR backend (macOS Vision needs swiftc; elsewhere install tesseract)"
    if faces and shutil.which("tesseract"):
        why = "face detection needs macOS Vision; tesseract reads text only"
    return None, why


def _vision_bin() -> Path:
    src, exe = HERE / "vision.swift", CACHE / "vision"
    if not exe.exists() or exe.stat().st_mtime < src.stat().st_mtime:
        CACHE.mkdir(parents=True, exist_ok=True)
        subprocess.run(["swiftc", "-O", str(src), "-o", str(exe)], check=True, capture_output=True)
    return exe


def _tesseract(folder: Path) -> list[dict]:
    """Same shape as vision.swift, built from tesseract TSV: words grouped by line, confidence >= 50."""
    res = []
    for img in sorted(folder.glob("*.jpg")):
        r = run(["tesseract", img, "stdout", "--psm", "11", "tsv"])
        res.append({"f": img.name, **tsv_boxes(r.stdout or "", jpeg_size(img))})
    return res


def jpeg_size(p: Path) -> tuple[int, int]:
    d = p.read_bytes()
    i = 2
    while i < len(d):
        if d[i] != 0xFF:
            i += 1
            continue
        mk = d[i + 1]
        if 0xC0 <= mk <= 0xCF and mk not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(d[i + 7:i + 9], "big"), int.from_bytes(d[i + 5:i + 7], "big")
        i += 2 + int.from_bytes(d[i + 2:i + 4], "big")
    raise ValueError("not a jpeg")


def tsv_boxes(tsv: str, size: tuple[int, int]) -> dict:
    W, H = size
    lines: dict[tuple, list] = {}
    for row in tsv.splitlines()[1:]:
        c = row.split("\t")
        if len(c) < 12 or not c[11].strip() or float(c[10]) < 50:
            continue
        x, y, w, h = (int(v) for v in c[6:10])
        lines.setdefault(tuple(c[2:5]), []).append((x, y, x + w, y + h, c[11].strip()))
    boxes, texts = [], []
    for ws in lines.values():
        t = " ".join(w[4] for w in ws)
        if len(t) >= 2:
            boxes.append([min(w[0] for w in ws) / W, min(w[1] for w in ws) / H, max(w[2] for w in ws) / W, max(w[3] for w in ws) / H])
            texts.append(t)
    return {"c": boxes, "t": texts, "r": []}


def read_frames(video: Path, kind: str, fps: float) -> list[tuple[float, list, list]]:
    """(t, text boxes, face boxes) every 1/fps s."""
    with tempfile.TemporaryDirectory() as tmp:
        r = run(["ffmpeg", "-y", "-v", "error", "-i", video, "-an", "-vf", f"fps={fps},scale=1080:-2", "-q:v", "3", Path(tmp) / "q%05d.jpg"])
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip())
        if kind == "vision":
            out = run([_vision_bin(), tmp]).stdout
            rows = [json.loads(x) for x in out.splitlines()]
        else:
            rows = _tesseract(Path(tmp))
    return [((int(x["f"][1:6]) - 1) / fps, x["c"], x["r"]) for x in rows]


def _caption_boxes(boxes: list) -> list:
    """No plan of the video: only what looks like our caption (lower half, 1 to 3 boxes, not a tall block)."""
    boxes = [b for b in boxes if (b[1] + b[3]) / 2 >= 0.5]
    if len(boxes) > CAPTION_BOXES or (boxes and max(b[3] for b in boxes) - min(b[1] for b in boxes) > CAPTION_HEIGHT):
        return []
    return boxes


def check_text(frames: list, prof: dict, scope: str) -> list[tuple]:
    fw, fh = prof["frame"]
    x0, y0, x1, y1 = prof["zone"]
    tol_x, tol_y = TOLERANCE_PX / fw, TOLERANCE_PX / fh
    out_t, cut_t = [], []
    for t, boxes, _ in frames:
        boxes = [b for b in boxes if b[3] - b[1] >= TEXT_MIN]
        if scope == "captions":
            boxes = _caption_boxes(boxes)
        for a, b, c, d in boxes:
            if a <= EDGE or b <= EDGE or c >= 1 - EDGE or d >= 1 - EDGE:
                cut_t.append(t)
            elif d > y1 / fh + tol_y or b < y0 / fh - tol_y or a < x0 / fw - tol_x or c > x1 / fw + tol_x:
                out_t.append(t)
    zone = f"zone x {x0}-{x1}, y {y0}-{y1} of {fw}x{fh}"
    return [("text-safe-zone", not out_t, f"text outside the zone at {spans(out_t)} ({zone})" if out_t else f"all text read is inside the zone ({zone})", out_t),
            ("text-cut", not cut_t, f"text touching the frame edge at {spans(cut_t)}" if cut_t else "no text on the edge", cut_t)]


def check_faces(frames: list, fps: float) -> list[tuple]:
    have = [bool(f) for _, _, f in frames]
    if not frames or sum(have) <= 0.5 * len(have):
        return [("face-present", None, "video has little or no face: skipped", [])]
    lost, ini = [], None
    for (t, _, f) in frames + [(frames[-1][0] + 1 / fps, [], [1])]:
        if not f and ini is None:
            ini = t
        elif f and ini is not None:
            if t - ini >= FACE_LOST_S:
                lost.append(ini)
            ini = None
    out = [("face-present", not lost, f"face gone for {FACE_LOST_S:.0f}s or more at {spans(lost)}" if lost else "face present", lost)]
    on_face = []
    for t, boxes, faces in frames:
        for b in boxes:
            if b[3] - b[1] >= TEXT_MIN and any(b[0] <= (f[0] + f[2]) / 2 <= b[2] and b[1] <= (f[1] + f[3]) / 2 <= b[3] for f in faces):
                on_face.append(t)
                break
    return out + [("text-on-face", not on_face, f"text over a face at {spans(on_face)}" if on_face else "no text over a face", on_face)]


# ---- run and report --------------------------------------------------------------------------------------------------------------------------

def confere(video: Path, profile: str = "reels-9x16", *, faces: bool = False, ocr: bool = True, scope: str = "captions", ocr_fps: float = 2.0,
            no_audio_ok: bool = False, lufs: tuple[float, float] = (LUFS_MIN, LUFS_MAX), peak_max: float = PEAK_MAX) -> list[tuple]:
    prof, info = PROFILES[profile], probe(video)
    rows = [check_format(info, prof), check_black(video), check_freeze(video)] + check_audio(video, info, no_audio_ok, lufs, peak_max)
    if ocr or faces:
        kind, why = backend(faces)
        if kind is None:
            rows.append(("text-safe-zone", None, f"SKIPPED: {why}. Text and face checks did not run, so this video is NOT cleared on them.", []))
        else:
            try:
                frames = read_frames(video, kind, ocr_fps)
                rows += check_text(frames, prof, scope) if ocr else []
                if faces:
                    rows += check_faces(frames, ocr_fps)
            except (OSError, RuntimeError, subprocess.CalledProcessError, ValueError) as e:
                rows.append(("text-safe-zone", None, f"SKIPPED: {kind} failed ({str(e)[:80]})", []))
    return rows


def save_frames(video: Path, rows: list, out: Path, dur: float) -> list[Path]:
    """Up to 3 frames, one per failed item that says where."""
    ts = sorted({round(min(r[3][0], max(dur - 0.1, 0)), 1) for r in rows if r[1] is False and r[3]})[:3]
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for t in ts:
        p = out / f"{video.stem}_{t:.1f}s.jpg"
        if run(["ffmpeg", "-y", "-v", "error", "-ss", t, "-i", video, "-frames:v", "1", "-vf", "scale=540:-2", "-q:v", "4", p]).returncode == 0:
            paths.append(p)
    return paths


def main(argv: list[str] | None = None) -> int:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video", type=Path)
    ap.add_argument("--profile", default="reels-9x16", choices=sorted(PROFILES), help="safe zone and proportions (default reels-9x16)")
    ap.add_argument("--faces", action="store_true", help="also check face present and text over face (macOS Vision only)")
    ap.add_argument("--no-ocr", action="store_true", help="skip text checks (faster)")
    ap.add_argument("--all-text", action="store_true", help="check every text box, not only caption-looking ones (screen recordings will trip it)")
    ap.add_argument("--ocr-fps", type=float, default=2.0, help="frames per second read for text and faces (default 2)")
    ap.add_argument("--no-audio-ok", action="store_true", help="a video with no audio track is fine")
    ap.add_argument("--lufs", nargs=2, type=float, metavar=("MIN", "MAX"), default=[LUFS_MIN, LUFS_MAX])
    ap.add_argument("--peak-max", type=float, default=PEAK_MAX, help="dBTP")
    ap.add_argument("--out", type=Path, default=Path(tempfile.gettempdir()) / "confere-video", help="where failed frames go")
    ap.add_argument("--strict", action="store_true", help="SKIPPED items also make the exit code 1 (use when the gate must be complete)")
    ap.add_argument("--json", action="store_true", help="print the result as JSON")
    a = ap.parse_args(argv)
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        print("ffmpeg and ffprobe are required and were not found on PATH", file=sys.stderr)
        return 2
    try:
        info = probe(a.video)
        rows = confere(a.video, a.profile, faces=a.faces, ocr=not a.no_ocr, scope="all" if a.all_text else "captions", ocr_fps=a.ocr_fps,
                       no_audio_ok=a.no_audio_ok, lufs=tuple(a.lufs), peak_max=a.peak_max)
    except (ValueError, OSError) as e:
        print(f"cannot read {a.video}: {e}", file=sys.stderr)
        return 2
    failed = [r for r in rows if r[1] is False]
    skipped = [r for r in rows if r[1] is None]
    frames = save_frames(a.video, rows, a.out, info["dur"]) if failed else []
    if a.json:
        print(json.dumps({"failed": len(failed), "skipped": len(skipped), "frames": [str(p) for p in frames],
                          "items": [{"id": i, "status": "ok" if ok else "failed" if ok is False else "skipped", "detail": m, "at": q} for i, ok, m, q in rows]}, indent=2))
    else:
        for i, ok, m, _ in rows:
            print(f"{'OK     ' if ok else 'FAILED ' if ok is False else 'SKIPPED'} {i}: {m}")
        if failed:
            print(f"RESULT: {len(failed)} failed. Look only at these frames: " + " ".join(map(str, frames)))
        else:
            print("RESULT: all checks passed" + (f" ({len(skipped)} skipped)" if skipped else "") + ". No need to open frames.")
    return 1 if failed or (a.strict and skipped) else 0


if __name__ == "__main__":
    sys.exit(main())
