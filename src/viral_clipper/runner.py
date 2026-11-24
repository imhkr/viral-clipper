"""One command: discover per category, clip, stage for manual upload, notify."""
import json
import os
import shutil
import subprocess
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, List, Optional

from . import categories, cost, discovery, pipeline, telegram
from .util import log, read_json, write_json

STATE_NAME = "run-state.json"


def _today() -> str:
    return date.today().isoformat()


def load_state(work: Path) -> Dict:
    state = read_json(work / STATE_NAME, {}) or {}
    if state.get("date") != _today():
        state = {"date": _today(), "videos": 0, "clips": 0}
    return state


def save_state(work: Path, state: Dict) -> None:
    write_json(work / STATE_NAME, state)


def copy_ready(data: Dict, category: str, ready_root: Path,
               risk: Optional[str] = None) -> List[str]:
    dest = ready_root / _today() / category
    dest.mkdir(parents=True, exist_ok=True)
    copied = []
    for clip in data["clips"]:
        source = Path(clip["file"])
        if not source.exists():
            continue
        target = dest / source.name
        shutil.copy2(source, target)
        copied.append(str(target))
        sidecar = source.with_suffix(".txt")
        if sidecar.exists():
            shutil.copy2(sidecar, dest / sidecar.name)
    if copied:
        with (dest / "CREDITS.txt").open("a", encoding="utf-8") as handle:
            video = data["video"]
            handle.write("%s\n  channel: %s\n  source: %s\n  clipped: %s\n"
                         % (video["title"], video["uploader"], video["url"], _today()))
            if risk:
                handle.write("  licence: check the source channel's reuse terms before publishing\n")
    return copied


def prune_ready(ready_root: Path, keep: int = 80) -> int:
    """Keep the newest `keep` files; upload folders otherwise fill a 50 GB disk."""
    files = sorted((f for f in ready_root.rglob("*") if f.is_file()),
                   key=lambda f: f.stat().st_mtime, reverse=True)
    removed = 0
    for stale in files[keep:]:
        try:
            stale.unlink()
            removed += 1
        except OSError:
            continue
    return removed


def _mac_notify(text: str) -> None:
    script = 'display notification %s with title "viral-clipper"' % json.dumps(text[:220])
    try:
        subprocess.run(["osascript", "-e", script], check=False,
                       capture_output=True, timeout=10)
    except (FileNotFoundError, subprocess.SubprocessError):
        pass


def _telegram(text: str) -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not (token and chat):
        return
    payload = urllib.parse.urlencode({"chat_id": chat, "text": text[:3900]}).encode()
    try:
        urllib.request.urlopen(
            "https://api.telegram.org/bot%s/sendMessage" % token, payload, timeout=15)
    except Exception as exc:  # noqa: BLE001 — notification must never fail the run
        log("[notify] telegram failed: %s" % str(exc)[:120])


def _summary_text(results: List[Dict], state: Dict) -> str:
    if not results:
        return "viral-clipper: no clips produced today (videos=%d)" % state["videos"]
    lines = ["viral-clipper: %d videos → %d clips" % (state["videos"], state["clips"])]
    for item in results:
        lines.append("- [%s] %s (%s) — %d clips, score %s" % (
            item["category"], item["title"][:60], item["channel"],
            item["clips"], ", ".join("%.1f" % s for s in item["scores"])))
    lines.append("folder: %s" % results[0]["ready_dir"])
    return "\n".join(lines)


def run_once(cfg, args, deps: Optional[Dict] = None) -> Dict:
    deps = deps or {}
    pick_fn = deps.get("pick", discovery.pick_category)
    process_fn = deps.get("process", pipeline.process)
    work = Path(args.work).resolve()
    out = Path(args.out).resolve()
    ready = Path(getattr(args, "ready", "ready")).resolve()
    work.mkdir(parents=True, exist_ok=True)

    specs = categories.load(Path(args.categories))
    if getattr(args, "only", None):
        if args.only not in specs:
            raise SystemExit("unknown category %r (choose from %s)"
                             % (args.only, ", ".join(specs)))
        specs = {args.only: specs[args.only]}

    seen_path = work / "seen.json"
    seen = discovery.load_seen(seen_path)
    state = load_state(work)
    results = []

    for name, spec in specs.items():
        if state["videos"] >= args.max_videos:
            break
        entry = pick_fn(spec, seen)
        if not entry:
            log("[run] %s: nothing eligible right now" % name)
            continue
        print("\n=== %s — %s (%s, %.0fs, %s views)"
              % (name, entry["title"][:70], entry["channel"], entry["duration"],
                 entry.get("views", "?")))
        opts = SimpleNamespace(
            clips=spec.get("clips", 2), refresh=False, no_captions=False,
            prune_source=True, allow_long=False, profile=entry.get("profile", "general"),
        )
        try:
            data = process_fn(cfg, entry["url"], work, out, opts, cost.Ledger())
        except (SystemExit, Exception) as exc:  # noqa: BLE001 — keep the loop alive
            log("[run] %s failed: %s" % (name, str(exc)[:300]))
            continue
        discovery.mark_seen(seen_path, entry["id"], entry["title"])
        if not data["clips"]:
            log("[run] %s: no clip met the quality floor" % name)
            continue
        copied = copy_ready(data, name, ready, spec.get("risk"))
        state["videos"] += 1
        state["clips"] += len(copied)
        save_state(work, state)
        send_fn = deps.get("telegram_send", telegram.send_video)
        for clip, path in zip(data["clips"], copied):
            send_fn(Path(path), telegram.caption_for(
                clip, data["video"].get("uploader", ""), data["video"].get("url", "")))
        results.append({
            "category": name, "title": data["video"]["title"],
            "channel": data["video"]["uploader"], "clips": len(copied),
            "scores": [c["total"] or 0 for c in data["clips"]],
            "ready_dir": str(ready / _today() / name),
        })

    summary = _summary_text(results, state)
    (ready / _today()).mkdir(parents=True, exist_ok=True)
    (ready / _today() / "SUMMARY.txt").write_text(summary + "\n", encoding="utf-8")
    print("\n" + summary)
    _mac_notify(summary)
    summary_fn = deps.get("telegram_text", telegram.send_text)
    summary_fn(summary)
    prune_ready(ready, keep=80)
    return {"results": results, "state": state, "summary": summary}
