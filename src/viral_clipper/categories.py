"""Category definitions for the local runner (categories.json)."""
import json
from pathlib import Path
from typing import Dict

PROFILES = ("general", "kids")
REQUIRED = ("profile", "channels")


def load(path: Path) -> Dict[str, Dict]:
    if not path.exists():
        raise SystemExit("categories file not found: %s" % path)
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or not data:
        raise SystemExit("categories file must be a non-empty object: %s" % path)
    for name, spec in data.items():
        missing = [key for key in REQUIRED if key not in spec]
        if missing:
            raise SystemExit("category %r is missing %s" % (name, ", ".join(missing)))
        if spec["profile"] not in PROFILES:
            raise SystemExit("category %r has unknown profile %r" % (name, spec["profile"]))
        if not isinstance(spec["channels"], list) or not spec["channels"]:
            raise SystemExit("category %r needs a non-empty channels list" % name)
        if not isinstance(spec.get("clips", 2), int) or spec.get("clips", 2) < 1:
            raise SystemExit("category %r needs a positive integer clips value" % name)
    return data
