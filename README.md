# confere-video

[Português](README.pt-BR.md)

A free agent skill that checks a finished video before you post it. One command, one line per item, exit code 1 if anything fails. Your agent stops "looking at the video" and starts testing it.

It catches what makes a Reel look broken on a phone:

| item | how |
|---|---|
| black or single-color stretch | ffmpeg `signalstats` |
| frozen picture (1.5 s+) | ffmpeg `freezedetect` |
| silence in the middle, muted audio, no audio track | ffmpeg `silencedetect` |
| loudness (LUFS) and true peak | ffmpeg `loudnorm` |
| text outside the platform safe zone, text cut at the edge | OCR (optional) |
| face that disappears, text over a face | face detection (optional, macOS) |

Only what failed gets a frame (1 to 3 JPGs), so the agent opens an image only when there is something to see.

## Real output

Run on one of our own published Reels (`reel.mp4`, 1080x1920, 15 s):

```text
$ python scripts/confere_video.py reel.mp4 --faces --out frames
OK      format: 1080x1920, 15.4s
OK      black-frame: no black or single-color stretch
FAILED  frozen-frame: picture frozen at 9.9s to the end
OK      silence: no silence of 1.5s or more
OK      loudness: -16.3 LUFS, peak -1.4 dBTP
OK      text-safe-zone: all text read is inside the zone (zone x 110-970, y 150-1500 of 1080x1920)
OK      text-cut: no text on the edge
OK      face-present: face present
OK      text-on-face: no text over a face
RESULT: 1 failed. Look only at these frames: frames/reel_9.9s.jpg
$ echo $?
1
```

The failed item is a real finding: the end card holds for 5 s. That is on purpose here, which is why the skill tells the agent to report it instead of "fixing" it. The saved frame:

<img src="assets/example-failed-frame.jpg" width="240" alt="Frame saved at 9.9s">

## Install

As an agent skill, copy the folder into your skills directory (for Claude Code: `~/.claude/skills/confere-video`). The agent reads `SKILL.md` and knows when and how to run it.

Standalone:

```bash
python scripts/confere_video.py video.mp4 --profile reels-9x16
```

Requirements: Python 3.9+ and `ffmpeg`/`ffprobe` on PATH. No pip packages. Works on macOS, Linux and Windows.

## Profiles

| profile | frame | text zone | for |
|---|---|---|---|
| `reels-9x16` (default) | 1080x1920 | x 110-970, y 150-1500 | Instagram Reels, TikTok |
| `shorts` | 1080x1920 | x 110-970, y 150-1500 | YouTube Shorts |
| `youtube-16x9` | 1920x1080 | x 65-1855, y 60-1020 | YouTube long |

The zone scales to the real resolution. A video with the wrong proportions for the profile fails the `format` item.

## Options and exit codes

`--faces`, `--no-ocr`, `--all-text`, `--no-audio-ok`, `--lufs MIN MAX`, `--peak-max`, `--out DIR`, `--strict`, `--json`. See `--help`.

`0` nothing failed. `1` something failed. `2` ffmpeg missing or file unreadable. Items that could not run are printed as `SKIPPED` and never count as passed; `--strict` makes them exit 1.

## OCR and faces are optional

- macOS: Apple Vision, compiled once with `swiftc` (Xcode command line tools). Gives text and faces.
- Linux/Windows: text with `tesseract` if it is on PATH. No face detection.
- Neither: those items are `SKIPPED` with a clear warning. The audio and picture checks still run.

By default only caption-looking text is checked (lower half, 1 to 3 boxes), so screen recordings and screenshots do not trigger false alarms. Use `--all-text` to check everything.

## Tests

```bash
pip install pytest
pytest tests
```

The tests generate their own videos with ffmpeg (black, frozen, silent, clipped, too quiet).

## Made by

[@ninja.automacoes](https://instagram.com/ninja.automacoes). We build agent workflows that edit videos. If you want the whole editing pipeline, not only the checker, see [Fábrica de Conteúdo](https://fabrica.ninjadasautomacoes.com.br/?utm_source=github&utm_campaign=confere-video).

MIT license.
