from pathlib import Path

from viral_clipper import discovery


def test_load_channels_skips_comments_and_blanks(tmp_path):
    path = tmp_path / "channels.txt"
    path.write_text("# comment\nCarryMinati\n\n  @Mythpat  \nBBKiVines # trailing\n")
    assert discovery.load_channels(path) == ["CarryMinati", "@Mythpat", "BBKiVines"]


def test_channel_url_forms():
    assert discovery.channel_url("CarryMinati") == "https://www.youtube.com/@CarryMinati/videos"
    assert discovery.channel_url("@Mythpat") == "https://www.youtube.com/@Mythpat/videos"
    assert discovery.channel_url("https://x/y") == "https://x/y"


def _lister(videos):
    def list_fn(channel, fetch=12):
        return videos.get(channel, [])
    return list_fn


def test_pick_filters_duration_and_seen():
    videos = {
        "A": [
            {"channel": "A", "id": "short1", "duration": 120.0, "title": "clip"},
            {"channel": "A", "id": "good1", "duration": 700.0, "title": "podcast"},
            {"channel": "A", "id": "good2", "duration": 900.0, "title": "vlog"},
        ],
        "B": [
            {"channel": "B", "id": "seen1", "duration": 800.0, "title": "seen"},
            {"channel": "B", "id": "long1", "duration": 7200.0, "title": "stream"},
        ],
        "C": [
            {"channel": "C", "id": "c1", "duration": 1000.0, "title": "roast"},
        ],
    }
    picks = discovery.pick(["A", "B", "C"], {"seen1": "x"}, limit=2,
                           list_fn=_lister(videos))
    assert [p["id"] for p in picks] == ["good1", "c1"]
    assert picks[0]["url"] == "https://youtu.be/good1"


def test_pick_respects_limit_and_order():
    videos = {"A": [{"channel": "A", "id": "a1", "duration": 600.0, "title": ""}],
              "B": [{"channel": "B", "id": "b1", "duration": 600.0, "title": ""}]}
    picks = discovery.pick(["A", "B"], {}, limit=1, list_fn=_lister(videos))
    assert [p["id"] for p in picks] == ["a1"]


def test_seen_roundtrip(tmp_path):
    path = tmp_path / "seen.json"
    discovery.mark_seen(path, "abc", "title")
    seen = discovery.load_seen(path)
    assert "abc" in seen and seen["abc"]["title"] == "title"
