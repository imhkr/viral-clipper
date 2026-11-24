"""Assemble report.json — every clip decision, plus token and cost accounting."""
from datetime import datetime, timezone
from pathlib import Path
from typing import List

from .util import write_json


def build(video: dict, clips: List[dict], ledger, timings: dict) -> dict:
    tokens, models = ledger.summary()
    cost_block = models[-1] if models else {"total_usd": 0.0}
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "video": video,
        "clips": clips,
        "timings_seconds": timings,
        "usage": {"tokens": tokens, "models": [m for m in models if "model" in m],
                  "estimated_cost": cost_block},
    }


def write(report: dict, dest: Path) -> Path:
    write_json(dest, report)
    return dest
