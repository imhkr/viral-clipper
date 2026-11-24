"""Stage manifest: lets a rerun skip finished stages when inputs are unchanged."""
import hashlib
import json
from pathlib import Path
from typing import Any, Dict


def _manifest_path(vdir: Path) -> Path:
    return vdir / "manifest.json"


def _load(vdir: Path) -> Dict[str, Any]:
    path = _manifest_path(vdir)
    return json.loads(path.read_text()) if path.exists() else {}


def _hash(inputs: Dict[str, Any]) -> str:
    return hashlib.sha1(
        json.dumps(inputs, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def is_done(vdir: Path, stage: str, inputs: Dict[str, Any]) -> bool:
    entry = _load(vdir).get(stage)
    return bool(entry) and entry.get("hash") == _hash(inputs)


def mark_done(vdir: Path, stage: str, inputs: Dict[str, Any], files=None, meta=None) -> None:
    data = _load(vdir)
    data[stage] = {
        "hash": _hash(inputs),
        "files": [str(f) for f in (files or [])],
        "meta": meta or {},
    }
    _manifest_path(vdir).parent.mkdir(parents=True, exist_ok=True)
    _manifest_path(vdir).write_text(json.dumps(data, indent=2))
