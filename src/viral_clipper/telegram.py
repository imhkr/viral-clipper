"""Telegram delivery: clip videos + summary to a channel, stdlib only."""
import json
import os
import urllib.request
import uuid
from pathlib import Path
from typing import Optional

from .util import log

MAX_UPLOAD = 50 * 1024 * 1024  # Bot API cap for a single file


def configured() -> bool:
    return bool(os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
                and os.environ.get("TELEGRAM_CHAT_ID", "").strip())


def _url(method: str) -> str:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    return "https://api.telegram.org/bot%s/%s" % (token, method)


def _post(method: str, body: bytes, content_type: str) -> bool:
    request = urllib.request.Request(_url(method), data=body,
                                     headers={"Content-Type": content_type})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return response.status == 200
    except Exception as exc:  # noqa: BLE001 — delivery must never kill a run
        log("[telegram] %s failed: %s" % (method, str(exc)[:200]))
        return False


def build_multipart(fields: dict, filename: str, payload: bytes,
                    content_type: str = "video/mp4"):
    """Minimal multipart/form-data encoder (no httpx/requests dependency)."""
    boundary = "----viralclipper" + uuid.uuid4().hex
    parts = []
    for key, value in fields.items():
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                      % (boundary, key, value)).encode())
    parts.append(("--%s\r\nContent-Disposition: form-data; name=\"video\"; "
                  "filename=\"%s\"\r\nContent-Type: %s\r\n\r\n"
                  % (boundary, filename, content_type)).encode())
    parts.append(payload)
    parts.append(("\r\n--%s--\r\n" % boundary).encode())
    return b"".join(parts), "multipart/form-data; boundary=" + boundary


def send_text(text: str) -> bool:
    if not configured():
        return False
    body = json.dumps({"chat_id": os.environ["TELEGRAM_CHAT_ID"].strip(),
                       "text": text[:3900],
                       "disable_web_page_preview": True}).encode()
    return _post("sendMessage", body, "application/json")


def send_video(path: Path, caption: str) -> bool:
    if not configured():
        return False
    if not path.exists():
        return False
    size = path.stat().st_size
    if size > MAX_UPLOAD:
        log("[telegram] %s is %.0f MB (>50 MB) — sending a note instead"
            % (path.name, size / 1024 / 1024))
        return send_text("%s\n(too large for Telegram: %.0f MB)" % (caption, size / 1024 / 1024))
    body, content_type = build_multipart({
        "chat_id": os.environ["TELEGRAM_CHAT_ID"].strip(),
        "caption": caption[:1000],
        "supports_streaming": "true",
    }, path.name, path.read_bytes())
    return _post("sendVideo", body, content_type)


def caption_for(clip: dict, channel: str, source_url: str) -> str:
    lines = [clip.get("title", "")]
    if clip.get("description"):
        lines.append(clip["description"])
    tags = clip.get("hashtags") or []
    if tags:
        lines.append(" ".join("#" + tag for tag in tags))
    lines.append("via %s — %s" % (channel, source_url))
    return "\n".join(line for line in lines if line)[:1000]
