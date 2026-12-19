---
name: confere-video
description: Check a finished vertical or horizontal video before posting it. Use this skill whenever the user asks to review, QA, verify or "check before posting" a Reel, TikTok, YouTube Short or YouTube video file (.mp4/.mov), or right after you rendered or edited a video. It runs one command that tests for black frames, frozen picture, text outside the platform safe zone, text cut at the edge, text over a face, a face that disappears, long silence, and loudness/true-peak, prints one OK/FAILED line per item with the second where it fails, saves 1 to 3 frames of only what failed, and exits non-zero if anything failed, so it works as a gate before publishing.
license: MIT
---

# confere-video

Run the script first. Open a frame only for the item it points at. Do not scrub through the whole video by eye.

## When to use

- After you render, export or edit a video, before telling the user it is done.
- When the user says "check this video", "is it safe to post", "does the caption fit the Reels UI".
- As a gate in a posting flow: do not publish while the exit code is not 0.

## How to run

```bash
python scripts/confere_video.py VIDEO.mp4 --profile reels-9x16
```

Needs Python 3.9+ and `ffmpeg`/`ffprobe` on PATH. Nothing to pip install.

Profiles (safe zones, pixels of the reference frame; the zone is scaled to the real resolution):

| profile | frame | text zone (x0, y0, x1, y1) | for |
|---|---|---|---|
| `reels-9x16` (default) | 1080x1920 | 110, 150, 970, 1500 | Instagram Reels, TikTok |
| `shorts` | 1080x1920 | 110, 150, 970, 1500 | YouTube Shorts |
| `youtube-16x9` | 1920x1080 | 65, 60, 1855, 1020 | YouTube long |

Useful flags: `--faces` (face present, text over face; macOS Vision only), `--no-ocr` (skip text, faster), `--all-text` (check every text box, not only caption-looking ones), `--no-audio-ok`, `--lufs MIN MAX` (default -24 -8), `--peak-max` (default -0.3 dBTP), `--out DIR` (where failed frames go), `--strict` (SKIPPED also exits 1), `--json`.

## Reading the result

Each line starts with `OK`, `FAILED` or `SKIPPED`:

```
OK      black-frame: no black or single-color stretch
FAILED  frozen-frame: picture frozen at 9.9s to the end
SKIPPED text-safe-zone: SKIPPED: no OCR backend (...). Text and face checks did not run, so this video is NOT cleared on them.
RESULT: 1 failed. Look only at these frames: frames/reel_9.9s.jpg
```

Exit code: `0` nothing failed, `1` something failed, `2` ffmpeg missing or file unreadable.

What to do:

1. Exit 1: read the FAILED lines, open only the listed frames, fix that item, run again. Repeat until exit 0.
2. SKIPPED lines are not passes. Tell the user which checks did not run (usually text/face because there is no OCR backend). Use `--strict` if the gate must be complete.
3. A freeze or silence that is on purpose (end card, beat of silence) is a real finding of the tool but not a bug: tell the user instead of "fixing" it.

## Optional backends

- Text: Apple Vision on macOS (compiled once from `scripts/vision.swift` with `swiftc`, cached in `~/.cache/confere-video`), or `tesseract` on PATH on Linux/Windows.
- Faces: Apple Vision only. Without it the face items are SKIPPED with a warning.

## Tests

```bash
pip install pytest
pytest tests
```
Tests build their own videos with ffmpeg (black, frozen, silent, clipped, quiet).
