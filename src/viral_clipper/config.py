import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


def _load_env(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def _required(name: str) -> str:
    val = os.environ.get(name, "").strip()
    if not val:
        raise SystemExit(
            "missing required env var %s — copy .env.example to .env and fill it in" % name
        )
    return val


@dataclass(frozen=True)
class Config:
    base_url: str
    api_key: str
    score_model: str
    fallback_model: str
    vision_model: str
    audio_model: str

    def client(self):
        from openai import OpenAI

        return OpenAI(
            base_url=self.base_url, api_key=self.api_key, timeout=180, max_retries=0
        )


def load(repo_root: Optional[Path] = None) -> Config:
    root = Path(repo_root) if repo_root else Path(__file__).resolve().parents[2]
    _load_env(root / ".env")
    return Config(
        base_url=_required("TOKENHARBOR_BASE_URL"),
        api_key=_required("TOKENHARBOR_API_KEY"),
        score_model=os.environ.get("SCORE_MODEL", "qwen3.7-flash"),
        fallback_model=os.environ.get("FALLBACK_MODEL", "deepseek-v4.1-flash-1017"),
        vision_model=os.environ.get("VISION_MODEL", "minimax-m3.1-flash"),
        audio_model=os.environ.get("AUDIO_MODEL", "gemini-3.8-flash"),
    )
