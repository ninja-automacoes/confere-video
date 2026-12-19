import json
import subprocess
import sys
from pathlib import Path

import pytest

import confere_video as cv

SCRIPT = Path(cv.__file__)


def status(video, **kw):
    kw.setdefault("ocr", False)
    return {r[0]: r for r in cv.confere(video, **kw)}


def failed(video, **kw):
    return {k for k, r in status(video, **kw).items() if r[1] is False}


def test_good_video_passes_everything(vids):
    assert failed(vids["good"]) == set()


def test_black_video_fails_black_frame(vids):
    r = status(vids["black"])["black-frame"]
    assert r[1] is False and r[3][0] == 0.0


def test_frozen_picture_is_found_where_it_starts(vids):
    r = status(vids["frozen"])["frozen-frame"]
    assert r[1] is False and 1.0 <= r[3][0] <= 2.2
    assert status(vids["good"])["frozen-frame"][1] is True


def test_silence_in_the_middle_fails_and_says_where(vids):
    r = status(vids["silent_gap"])["silence"]
    assert r[1] is False and 0.5 <= r[3][0] <= 1.6


def test_fully_muted_audio_fails(vids):
    assert "silence" in failed(vids["mute"])


def test_clipped_audio_fails_loudness_on_peak(vids):
    r = status(vids["clipped"])["loudness"]
    assert r[1] is False and "peak" in r[2]


def test_too_quiet_audio_fails_loudness(vids):
    assert "loudness" in failed(vids["quiet"])


def test_no_audio_track_fails_unless_allowed(vids):
    assert "audio" in failed(vids["no_audio"])
    assert status(vids["no_audio"], no_audio_ok=True)["audio"][1] is None


def test_wrong_proportions_fail_format_for_a_vertical_profile(vids):
    assert "format" in failed(vids["wide"], profile="reels-9x16")
    assert "format" not in failed(vids["wide"], profile="youtube-16x9")


def test_profiles_carry_our_numbers():
    z = cv.PROFILES["reels-9x16"]["zone"]
    assert (z[1], z[3]) == (150, 1500) and cv.PROFILES["reels-9x16"]["frame"] == (1080, 1920)
    assert cv.PROFILES["youtube-16x9"]["frame"] == (1920, 1080)
    assert set(cv.PROFILES) == {"reels-9x16", "shorts", "youtube-16x9"}


# ---- the gate: exit code, lines, frames ----------------------------------------------------------------------------------------------

def cli(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True, encoding="utf-8")


def test_exit_0_and_ok_lines_for_a_good_video(vids):
    r = cli(vids["good"], "--no-ocr")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "OK      black-frame" in r.stdout and "FAILED" not in r.stdout and "RESULT: all checks passed" in r.stdout


def test_exit_1_one_line_per_item_and_a_frame_only_for_the_failure(vids, tmp_path):
    r = cli(vids["black"], "--no-ocr", "--out", tmp_path)
    assert r.returncode == 1
    assert any(l.startswith("FAILED  black-frame") for l in r.stdout.splitlines())
    assert [p.suffix for p in tmp_path.iterdir()] == [".jpg"]


def test_good_video_saves_no_frames(vids, tmp_path):
    cli(vids["good"], "--no-ocr", "--out", tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_at_most_three_frames(vids, tmp_path):
    cli(vids["black"], "--no-ocr", "--out", tmp_path)
    assert len(list(tmp_path.iterdir())) <= 3


def test_json_output_and_strict(vids):
    r = cli(vids["no_audio"], "--no-ocr", "--no-audio-ok", "--json")
    d = json.loads(r.stdout)
    assert r.returncode == 0 and d["failed"] == 0 and d["skipped"] == 1
    assert cli(vids["no_audio"], "--no-ocr", "--no-audio-ok", "--strict").returncode == 1


def test_unreadable_file_exits_2(tmp_path):
    (tmp_path / "x.mp4").write_text("not a video")
    assert cli(tmp_path / "x.mp4", "--no-ocr").returncode == 2
    assert cli(tmp_path / "missing.mp4", "--no-ocr").returncode == 2


# ---- optional OCR ----------------------------------------------------------------------------------------------------------------------

def test_tesseract_tsv_is_grouped_by_line_and_low_confidence_dropped():
    tsv = "level\tpage\tblock\tpar\tline\tword\tleft\ttop\twidth\theight\tconf\ttext\n" + "\n".join([
        "5\t1\t1\t1\t1\t1\t100\t1600\t200\t60\t96\tHELLO",
        "5\t1\t1\t1\t1\t2\t320\t1600\t200\t60\t91\tWORLD",
        "5\t1\t1\t1\t2\t1\t100\t100\t50\t50\t12\tnoise"])
    d = cv.tsv_boxes(tsv, (1000, 2000))
    assert d["t"] == ["HELLO WORLD"] and d["c"] == [[0.1, 0.8, 0.52, 0.83]]


def test_text_below_the_zone_fails_and_inside_passes():
    prof = cv.PROFILES["reels-9x16"]
    low = [(1.0, [[0.2, 0.86, 0.8, 0.92]], [])]      # bottom at y 1766 of 1920
    ok = [(1.0, [[0.2, 0.70, 0.8, 0.76]], [])]       # bottom at y 1459
    edge = [(1.0, [[0.0, 0.70, 0.5, 0.76]], [])]
    assert cv.check_text(low, prof, "captions")[0][1] is False
    assert cv.check_text(ok, prof, "captions")[0][1] is True
    assert cv.check_text(edge, prof, "captions")[1][1] is False
    top = [(1.0, [[0.2, 0.03, 0.8, 0.09]], [])]      # y 58: above our 150 top, but not in the caption band
    assert cv.check_text(top, prof, "captions")[0][1] is True and cv.check_text(top, prof, "all")[0][1] is False


def test_face_lost_and_text_on_face():
    have = [(i / 2, [], [[0.3, 0.3, 0.6, 0.5]]) for i in range(4)]
    gone = [(2 + i / 2, [], []) for i in range(4)]
    r = {x[0]: x for x in cv.check_faces(have + gone + [(4.0, [], [[0.3, 0.3, 0.6, 0.5]])], 2.0)}
    assert r["face-present"][1] is False
    cover = [(0.0, [[0.2, 0.35, 0.7, 0.45]], [[0.3, 0.3, 0.6, 0.5]])] * 3
    assert {x[0]: x for x in cv.check_faces(cover, 2.0)}["text-on-face"][1] is False


@pytest.mark.skipif(cv.backend(False)[0] is None, reason="no OCR backend here")
def test_ocr_end_to_end_reads_text_below_the_zone(tmp_path):
    from conftest import make
    drawtext = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True).stdout
    if " drawtext " not in drawtext:
        pytest.skip("ffmpeg without drawtext")
    try:
        v = make(tmp_path / "t.mp4", d=3, video="color=c=#202020:size=1080x1920:rate=10:duration={d}",
                 vf="drawtext=text='HELLO WORLD':fontsize=110:fontcolor=white:x=(w-text_w)/2:y=1700")
    except AssertionError:
        pytest.skip("drawtext has no usable font here")
    assert "text-safe-zone" in failed(v, ocr=True)
