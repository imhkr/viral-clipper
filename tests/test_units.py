import json

from viral_clipper import candidates, captions, cost, score, transcript, util


def test_parse_vtt_rolling_dedupe():
    raw = """WEBVTT

00:00:01.000 --> 00:00:03.000
hello there

00:00:03.000 --> 00:00:05.000
hello there my friend

00:00:05.000 --> 00:00:07.000
how are you &amp; yours
"""
    cues = transcript.parse_vtt(raw)
    texts = [c["text"] for c in cues]
    assert texts == ["hello there my friend", "how are you & yours"]


def test_vtt_strips_inline_tags():
    raw = """WEBVTT

00:00:01.000 --> 00:00:02.000
<c.colorE5E5E5>namaste</c> doston
"""
    cues = transcript.parse_vtt(raw)
    assert cues[0]["text"] == "namaste doston"


def test_vtt_strips_all_non_speech_brackets():
    raw = """WEBVTT

00:00:01.000 --> 00:00:02.000
[screaming] what a shot [Music] [laughs]
"""
    cues = transcript.parse_vtt(raw)
    assert cues[0]["text"] == "what a shot"


def test_vtt_strips_speaker_markers_and_music_notes():
    raw = """WEBVTT

00:00:01.000 --> 00:00:02.000
>> that was perfect \u266a
"""
    cues = transcript.parse_vtt(raw)
    assert cues[0]["text"] == "that was perfect"


def test_vtt_drops_cues_that_are_only_non_speech():
    raw = """WEBVTT

00:00:01.000 --> 00:00:02.000
[screaming]
"""
    assert transcript.parse_vtt(raw) == []


def test_vtt_strips_profanity_censor_masks():
    raw = """WEBVTT

00:00:01.000 --> 00:00:02.000
unnecessary [ __ ] here and [__] there
"""
    cues = transcript.parse_vtt(raw)
    assert cues[0]["text"] == "unnecessary here and there"


def test_normalize_merges_short_gaps():
    cues = [
        {"start": 0.0, "end": 1.0, "text": "ek"},
        {"start": 1.2, "end": 2.0, "text": "do"},
        {"start": 9.0, "end": 10.0, "text": "teen"},
    ]
    segments = transcript.normalize(cues)
    assert len(segments) == 2
    assert segments[0]["text"] == "ek do"


def test_captions_chunk_respects_width_and_timing():
    text = " ".join(["word%d" % i for i in range(30)])
    cues = captions.chunk(text, 10.0, 22.0)
    assert cues
    assert all(len(c["text"]) <= captions.MAX_LINE_CHARS for c in cues)
    starts = [c["start"] for c in cues]
    assert starts == sorted(starts)
    assert abs(cues[-1]["end"] - 22.0) < 0.5
    assert cues[0]["start"] == 10.0


def test_captions_devanagari_detection():
    assert captions.DEVANAGARI.search("ये तो मस्त है")
    assert not captions.DEVANAGARI.search("ye toh mast hai")


def test_render_cues_makes_transparent_pngs(tmp_path):
    from PIL import Image

    segments = [
        {"start": 0.0, "end": 3.0, "text": "ye toh mast hai yaar"},
        {"start": 3.0, "end": 6.0, "text": "ये तो मस्त है"},
    ]
    cues = captions.render_cues(segments, 0.0, 6.0, tmp_path / "caps", "t")
    assert len(cues) >= 2
    for cue in cues:
        image = Image.open(cue["path"])
        assert image.size == captions.CANVAS
        assert image.getbbox() is not None, "caption image is blank"


def test_devanagari_and_latin_fonts_differ():
    assert captions.font_path(True) != captions.font_path(False)


def test_candidates_from_synthetic_loudness():
    segments = [{"start": float(t), "end": float(t + 3), "text": "line %d." % t}
                for t in range(0, 120, 3)]
    loudness = [float(10 + (t % 2)) for t in range(120)]
    for t in (30, 90):
        loudness[t] = 40.0
    windows = candidates.build(segments, loudness, 120.0)
    assert windows
    assert all(20 <= w["end"] - w["start"] <= 60 for w in windows)
    covered = [any(w["start"] <= p <= w["end"] for w in windows) for p in (30, 90)]
    assert all(covered)
    ids = [w["id"] for w in windows]
    assert len(ids) == len(set(ids))


def test_candidates_fallback_when_flat_energy():
    segments = [{"start": float(t), "end": float(t + 4), "text": "x"} for t in range(0, 100, 4)]
    windows = candidates.build(segments, [5.0] * 100, 100.0)
    assert 1 <= len(windows) <= candidates.MAX_CANDIDATES
    assert all(20 <= w["end"] - w["start"] <= 60 for w in windows)


def test_weighted_total_math():
    perfect = {k: 10 for k in score.CRITERIA}
    zero = {k: 0 for k in score.CRITERIA}
    assert score.weighted_total(perfect) == 10.0
    assert score.weighted_total(zero) == 0.0
    mixed = {k: 0 for k in score.CRITERIA}
    mixed["hook"] = 10
    assert 0 < score.weighted_total(mixed) < 10


def test_select_enforces_gap():
    scored = [{"id": "a", "start": 10.0, "total": 9.0},
              {"id": "b", "start": 30.0, "total": 8.9},
              {"id": "c", "start": 150.0, "total": 8.8}]
    chosen = score.select(scored, limit=8, min_gap=90)
    assert [c["id"] for c in chosen] == ["a", "c"]


def test_cost_ledger_estimate():
    class Usage:
        prompt_tokens = 1_000_000
        completion_tokens = 0

    ledger = cost.Ledger()
    ledger.add("score", "qwen3.7-flash", Usage())
    assert abs(ledger.estimate("qwen3.7-flash") - 0.03) < 1e-9
    tokens, models = ledger.summary()
    assert tokens["prompt"] == 1_000_000
    assert models[-1]["total_usd"] == 0.03


def test_slugify_keeps_devanagari_marks():
    assert util.slugify("तनिष्क नाम पर जबरदस्त") == "तनिष्क-नाम-पर-जबरदस्त"
    assert util.slugify("BBAGarbage: Roasts Audience!") == "bbagarbage-roasts-audience"
    assert util.slugify("!!!") == "clip"
    assert util.slugify("Creator - Character Moment") == "creator-character-moment"


def test_parse_tolerates_code_fences():
    raw = '```json\n{"id":"c01","hook":8}\n```'
    assert score._parse(raw)["id"] == "c01"
    assert score._parse('{"clips":[{"id":"c02"}]}')["id"] == "c02"


def test_titles_parse_and_clamp():
    from viral_clipper import titles

    meta = titles._parse('{"title":"Simeon \\u2014 Employee","description":"d",'
                         '"hashtags":["Comedy","#Kids","x","way-too-long-tag-name-here"]}')
    assert meta["title"] == "Simeon — Employee"
    assert meta["hashtags"] == ["comedy", "kids"]
    assert meta["description"] == "d"
    fenced = titles._parse('```json\n{"title":"A"}\n```')
    assert fenced["title"] == "A" and fenced["hashtags"] == []
    long_title = '{"title":"%s"}' % ("x" * 120)
    assert len(titles._parse(long_title)["title"]) == titles.MAX_LEN
