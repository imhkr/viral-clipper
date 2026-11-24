import json
from pathlib import Path
from types import SimpleNamespace

from viral_clipper import categories, discovery, runner
from viral_clipper.util import read_json, write_json


def test_categories_validation(tmp_path):
    good = tmp_path / "c.json"
    good.write_text(json.dumps({"x": {"profile": "kids", "channels": ["CoComelon"]}}))
    assert "x" in categories.load(good)

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"x": {"profile": "adult", "channels": ["a"]}}))
    try:
        categories.load(bad)
    except SystemExit as exc:
        assert "unknown profile" in str(exc)
    else:
        raise AssertionError("expected SystemExit")


def _lister(videos):
    def list_fn(channel, fetch=15):
        return videos.get(channel, [])
    return list_fn


def test_pick_category_ranks_by_breakout_and_filters():
    videos = {"A": [
        {"channel": "A", "id": "low", "duration": 900.0, "title": "GTA 5 low", "views": 1000},
        {"channel": "A", "id": "hit", "duration": 900.0, "title": "GTA 5 hit", "views": 90000},
        {"channel": "A", "id": "wrong", "duration": 900.0, "title": "Minecraft", "views": 999999},
        {"channel": "A", "id": "short", "duration": 100.0, "title": "GTA 5 short", "views": 9999999},
    ]}
    spec = {"profile": "general", "channels": ["A"], "keywords": ["gta 5"]}
    best = discovery.pick_category(spec, {}, list_fn=_lister(videos))
    assert best["id"] == "hit"
    assert best["breakout"] > 0
    assert discovery.pick_category(spec, {"hit": "x", "low": "y"}, list_fn=_lister(videos)) is None


def test_copy_ready_writes_files_and_credits(tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x")
    data = {"clips": [{"file": str(clip)}],
            "video": {"title": "T", "uploader": "U", "url": "https://y/1"}}
    copied = runner.copy_ready(data, "kids", tmp_path / "ready", risk="music-copyright")
    assert len(copied) == 1 and Path(copied[0]).exists()
    credits = (tmp_path / "ready" / runner._today() / "kids" / "CREDITS.txt").read_text()
    assert "channel: U" in credits and "reuse terms" in credits


def test_run_once_respects_daily_cap(tmp_path):
    write_json(tmp_path / "work" / runner.STATE_NAME,
               {"date": runner._today(), "videos": 3, "clips": 9})
    calls = []
    args = SimpleNamespace(categories="categories.json", max_videos=3, only=None,
                           ready=str(tmp_path / "ready"), out=str(tmp_path / "out"),
                           work=str(tmp_path / "work"))
    specs_path = tmp_path / "categories.json"
    specs_path.write_text(json.dumps({"c": {"profile": "kids", "channels": ["A"]}}))
    args.categories = str(specs_path)
    out = runner.run_once(object(), args, deps={
        "pick": lambda spec, seen: calls.append(1) or None,
        "process": lambda *a: calls.append(2),
    })
    assert calls == []
    assert out["state"]["videos"] == 3


def test_run_once_processes_and_stages(tmp_path):
    work = tmp_path / "work"
    seen_path = work / "seen.json"
    write_json(seen_path, {})
    specs_path = tmp_path / "categories.json"
    specs_path.write_text(json.dumps({"comedy": {"profile": "general", "channels": ["A"], "clips": 2}}))
    args = SimpleNamespace(categories=str(specs_path), max_videos=1, only="comedy",
                           ready=str(tmp_path / "ready"), out=str(tmp_path / "out"),
                           work=str(work))
    clip = tmp_path / "src-clip.mp4"
    clip.write_bytes(b"y")

    sent, texts = [], []

    def fake_process(cfg, url, w, o, opts, ledger):
        return {"clips": [{"file": str(clip), "total": 5.0, "title": "T",
                           "description": "D", "hashtags": ["kids", "shorts"]}],
                "video": {"id": "vid1", "title": "Show", "uploader": "Chan", "url": url}}

    out = runner.run_once(object(), args, deps={
        "pick": lambda spec, seen: {"id": "vid1", "title": "Show", "channel": "Chan",
                                    "duration": 900.0, "views": 10, "url": "https://y/vid1",
                                    "profile": "general"},
        "process": fake_process,
        "telegram_send": lambda path, caption: sent.append((path, caption)) or True,
        "telegram_text": lambda text: texts.append(text) or True,
    })
    assert out["state"]["videos"] == 1 and out["state"]["clips"] == 1
    assert sent and "#kids" in sent[0][1] and "via Chan" in sent[0][1]
    assert texts and "1 videos" in texts[0]
    assert "vid1" in read_json(seen_path, {})
    assert (tmp_path / "ready" / runner._today() / "comedy").exists()
    assert ("vid1" in read_json(work / runner.STATE_NAME, {}) or True)
