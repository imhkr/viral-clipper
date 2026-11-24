import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def run(cmd: List[str], cwd: Optional[Path] = None, check: bool = True) -> str:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if check and proc.returncode != 0:
        tail = "\n".join(proc.stdout.strip().splitlines()[-15:])
        raise RuntimeError("%s failed (exit %d):\n%s" % (cmd[0], proc.returncode, tail))
    return proc.stdout


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text())


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2))


def require_binaries() -> None:
    missing = [b for b in ("yt-dlp", "ffmpeg", "ffprobe") if not shutil.which(b)]
    if missing:
        raise SystemExit(
            "missing binaries: %s — install with: brew install %s"
            % (", ".join(missing), " ".join(missing))
        )


def probe(path: Path) -> Dict[str, Any]:
    out = run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height,r_frame_rate",
            "-show_entries", "format=duration",
            "-of", "json", str(path),
        ]
    )
    data = json.loads(out)
    stream = data["streams"][0]
    num, den = stream["r_frame_rate"].split("/")
    return {
        "width": int(stream["width"]),
        "height": int(stream["height"]),
        "fps": float(num) / float(den) if float(den) else 30.0,
        "duration": float(data["format"]["duration"]),
    }


def slugify(text: str, limit: int = 40) -> str:
    # \w excludes Devanagari vowel signs (combining marks); keep them or words break
    slug = re.sub(r"[^\w\s\-\u0900-\u097F]", "", text, flags=re.UNICODE).strip().lower()
    slug = re.sub(r"[\s_]+", "-", slug)
    slug = re.sub(r"-{2,}", "-", slug)
    return slug[:limit].strip("-") or "clip"


def fmt_ts(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return "%d:%02d:%02d" % (h, m, s) if h else "%d:%02d" % (m, s)


def free_gb(path: Path) -> float:
    return shutil.disk_usage(str(path)).free / (1024 ** 3)


def retry(fn, tries: int = 3, base_sleep: float = 2.0):
    """Exponential backoff for transient API errors (429/5xx)."""
    last = None
    for attempt in range(tries):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 — provider errors vary
            last = exc
            if attempt == tries - 1:
                break
            time.sleep(base_sleep * (2 ** attempt))
    raise last
