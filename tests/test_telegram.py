from viral_clipper import telegram


def test_multipart_body_shape():
    body, content_type = telegram.build_multipart(
        {"chat_id": "-100123", "caption": "hi"}, "clip.mp4", b"VIDEODATA")
    assert content_type.startswith("multipart/form-data; boundary=")
    assert b'name="chat_id"' in body and b"-100123" in body
    assert b'filename="clip.mp4"' in body and b"VIDEODATA" in body
    assert body.rstrip().endswith(b"--")


def test_caption_includes_title_description_tags_and_credit():
    caption = telegram.caption_for(
        {"title": "T", "description": "D", "hashtags": ["kids", "shorts"]},
        "CoComelon", "https://y/1")
    assert caption.splitlines() == ["T", "D", "#kids #shorts", "via CoComelon — https://y/1"]


def test_unconfigured_sends_are_noops(monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    assert telegram.configured() is False
    assert telegram.send_text("x") is False
    assert telegram.send_video(__import__("pathlib").Path("/nope.mp4"), "c") is False
