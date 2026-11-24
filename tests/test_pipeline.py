import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from viral_clipper import cost, pipeline, score
from viral_clipper.util import probe

DURATION = 150.0

SENTENCES = [
    "aaj hum baat karenge ek amazing cheez ki.",
    "aur maine socha nahi tha ki ye itna funny hoga.",
    "dekho ye kaise kaam karta hai doston.",
    "ab ye sabse important part hai iska.",
    "ये तो मज़ेदार है, सच में.",
    "so this is how it ends, pretty wild right.",
    "phir maine socha chalo ek aur baar try karein.",
    "aur usne kaha bhai ye toh impossible hai.",
    "हमने फिर भी कोशिश की और हो गया.",
    "and then everyone started laughing so hard.",
    "maine bola chalo ab ghar chalte hain.",
    "that was the moment everything changed.",
]


def _fmt(seconds: float) -> str:
    minutes, secs = divmod(seconds, 60)
    return "%02d:%06.3f" % (int(minutes), secs)


def build_vtt(duration: float = DURATION) -> str:
    lines = ["WEBVTT", ""]
    at, index = 0.0, 0
    while at < duration - 2:
        end = min(at + 4.5, duration)
        lines += ["%s --> %s" % (_fmt(at), _fmt(end)),
                  SENTENCES[index % len(SENTENCES)], ""]
        at, index = end, index + 1
    return "\n".join(lines)


def make_video(path: Path) -> None:
    """150 s test clip whose audio is loud only around 45-60 s and 110-125 s."""
    import subprocess
    audio = ("aevalsrc=0.03*sin(440*2*PI*t)"
             "*(1+25*(between(t\\,45\\,60)+between(t\\,110\\,125))):d=%d" % int(DURATION))
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=%d" % int(DURATION),
         "-f", "lavfi", "-i", audio,
         "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-shortest", str(path)],
        check=True,
    )


class Fakes:
    def __init__(self):
        self.score_calls = 0
        self.verify_calls = 0
        self.title_calls = 0
        self.downloads = 0

    def download(self, url, vdir):
        vdir.mkdir(parents=True, exist_ok=True)
        source = vdir / "source.mp4"
        if not source.exists():
            self.downloads += 1
            make_video(source)
        vtt = vdir / "source.hi.vtt"
        if not vtt.exists():
            vtt.write_text(build_vtt())
        return {"title": "Test Video", "uploader": "tester", "duration": DURATION,
                "subtitle": str(vtt)}

    def score(self, client, cfg, windows, title, ledger, profile="general"):
        self.score_calls += 1
        assert windows, "funnel produced no candidates"
        out = []
        for index, window in enumerate(windows):
            item = {k: 7.0 + (index % 2) for k in score.CRITERIA}
            item.update({"id": window["id"], "start": window["start"], "end": window["end"],
                         "text": window["text"], "energy_z": window.get("energy_z"),
                         "hook_line": "hook", "title": "Clip %s" % window["id"],
                         "reason": "test", "model": "fake"})
            item["total"] = score.weighted_total(item)
            out.append(item)
        return sorted(out, key=lambda r: -r["total"])

    def verify(self, client, cfg, items, source, vdir, ledger):
        self.verify_calls += 1
        for item in items:
            item.update({"keep": True, "visual_supports": True, "crop_safe": True,
                         "start_adjust_s": 0, "visual_note": "fake"})
        return items

    def titles(self, client, cfg, items, creator, video_title, ledger, source_url=""):
        self.title_calls += 1
        for item in items:
            item["rubric_title"] = item.get("title")
            item["title"] = "%s — %s" % (creator or "creator", item.get("id"))
            item["description"] = "desc"
            item["hashtags"] = ["kids", "shorts"]
        return items


def run(tmp_path, fakes, opts=None, ledger=None):
    cfg = SimpleNamespace(score_model="qwen3.7-flash", fallback_model="x",
                          vision_model="minimax-m3.1-flash")
    opts = opts or SimpleNamespace(clips=2, refresh=False, no_captions=False,
                                   keep_source=True, allow_long=False)
    return pipeline.process(
        cfg, "https://www.youtube.com/watch?v=abcdefghijk",
        tmp_path / "work", tmp_path / "out", opts,
        ledger or cost.Ledger(),
        deps={"download": fakes.download, "score": fakes.score,
              "verify": fakes.verify, "titles": fakes.titles, "client": object()},
    )


def test_pipeline_produces_valid_vertical_clips(tmp_path):
    fakes = Fakes()
    ledger = cost.Ledger()

    class Usage:
        prompt_tokens = 1200
        completion_tokens = 300

    ledger.add("score", "qwen3.7-flash", Usage())
    data = run(tmp_path, fakes, ledger=ledger)

    assert len(data["clips"]) == 2
    for record in data["clips"]:
        path = Path(record["file"])
        assert path.exists()
        info = probe(path)
        assert (info["width"], info["height"]) == (1080, 1920)
        assert 20 <= record["duration"] <= 60
        assert abs(info["duration"] - record["duration"]) < 1.0
        assert 20 <= info["duration"] <= 60
    assert data["usage"]["estimated_cost"]["total_usd"] > 0
    assert all(record["title"].startswith("tester") for record in data["clips"])
    report_path = tmp_path / "out" / "abcdefghijk" / "report.json"
    assert report_path.exists()
    report = json.loads(report_path.read_text())
    assert report["clips"][0]["scores"]["hook"] in (7.0, 8.0)


def test_resume_skips_scoring_and_verification(tmp_path):
    fakes = Fakes()
    run(tmp_path, fakes)
    assert fakes.score_calls == 1
    assert fakes.verify_calls == 1
    first_clip = next((tmp_path / "out" / "abcdefghijk").glob("*.mp4"))
    mtime = first_clip.stat().st_mtime

    data = run(tmp_path, fakes)
    assert len(data["clips"]) == 2
    assert fakes.score_calls == 1, "scoring re-ran despite cached scores"
    assert fakes.verify_calls == 1, "vision re-ran despite cached verdicts"
    assert fakes.title_calls == 1, "titles re-ran despite cache"
    assert first_clip.stat().st_mtime == mtime, "render was redone"


def test_no_subtitles_degrades_without_captions(tmp_path):
    fakes = Fakes()
    base_download = fakes.download

    def no_sub_titles(url, vdir):
        meta = base_download(url, vdir)
        meta["subtitle"] = None
        return meta

    cfg = SimpleNamespace(score_model="qwen3.7-flash", fallback_model="x",
                          vision_model="minimax-m3.1-flash")
    opts = SimpleNamespace(clips=1, refresh=False, no_captions=False,
                           profile="kids", prune_source=False, allow_long=False)

    data = pipeline.process(cfg, "https://youtu.be/abcdefghijk", tmp_path / "work",
                            tmp_path / "out", opts, cost.Ledger(),
                            deps={"download": no_sub_titles, "score": fakes.score,
                                  "verify": fakes.verify, "titles": fakes.titles,
                                  "client": object()})
    assert data["clips"], "expected at least one clip without captions"
    assert data["video"]["transcript_estimated"] is False
    assert data["video"]["profile"] == "kids"
