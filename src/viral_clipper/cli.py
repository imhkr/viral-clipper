"""CLI: viral-clipper clip <url> | viral-clipper auto [options]"""
import argparse
import sys
from pathlib import Path

from . import config, cost, discovery, pipeline, runner
from .util import fmt_ts, free_gb, log, require_binaries


def _pipeline_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--clips", type=int, default=5, help="clips to produce (default 5)")
    parser.add_argument("--out", default="out", help="output directory (default ./out)")
    parser.add_argument("--work", default="work", help="cache directory (default ./work)")
    parser.add_argument("--refresh", action="store_true", help="re-run every stage")
    parser.add_argument("--no-captions", action="store_true", help="skip subtitles")
    parser.add_argument("--prune-source", action="store_true",
                        help="delete the downloaded video after rendering")
    parser.add_argument("--allow-long", action="store_true", help="allow videos over 3 hours")
    parser.add_argument("--profile", choices=["general", "kids"], default="general",
                        help="scoring profile (kids = toddler attention rubric)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="viral-clipper",
        description="Cut viral-worthy vertical clips from a YouTube video.",
    )
    sub = parser.add_subparsers(dest="command")

    clip = sub.add_parser("clip", help="process one YouTube URL")
    clip.add_argument("url", help="YouTube video URL")
    _pipeline_args(clip)

    auto = sub.add_parser("auto", help="pick recent uploads from preferred channels")
    auto.add_argument("--channels", default="channels.txt", help="channel list file")
    auto.add_argument("--limit", type=int, default=3, help="videos to process (default 3)")
    auto.add_argument("--only", help="single channel handle, ignores the list")
    auto.add_argument("--dry-run", action="store_true", help="only show what would be clipped")
    _pipeline_args(auto)

    run = sub.add_parser("run", help="pick per category, clip, stage in ready/ for upload")
    run.add_argument("--categories", default="categories.json")
    run.add_argument("--max-videos", type=int, default=3,
                     help="videos to process this run (default 3)")
    run.add_argument("--only", help="single category from categories.json")
    run.add_argument("--ready", default="ready", help="folder for upload-ready clips")
    run.add_argument("--out", default="out")
    run.add_argument("--work", default="work")
    return parser


def _summarize(data: dict, out_root: Path) -> None:
    print("")
    for record in data["clips"]:
        print("%-58s %8s  score %4.1f  %s" % (
            Path(record["file"]).name,
            "%s-%s" % (fmt_ts(record["start"]), fmt_ts(record["end"])),
            record["total"] or 0, record["title"]))
    usage = data["usage"]
    usd = usage.get("estimated_cost", {}).get("total_usd")
    print("\ntokens: %d in / %d out — estimated cost: %s" % (
        usage["tokens"]["prompt"], usage["tokens"]["completion"],
        "$%.4f" % usd if usd is not None else "unknown"))
    print("report: %s" % (out_root / data["video"]["id"] / "report.json"))


def _run_auto(args, cfg, work_root: Path, out_root: Path) -> int:
    if args.only:
        channels = [{"handle": args.only, "profile": args.profile}]
    else:
        channels = discovery.load_channels(Path(args.channels))
    seen_path = work_root / "seen.json"
    seen = discovery.load_seen(seen_path)
    picks = discovery.pick(channels, seen, limit=args.limit)
    if not picks:
        log("[auto] nothing eligible — every recent upload was seen or out of range")
        return 0
    for entry in picks:
        print("%-28s %5.0fs  %-6s %s" % (entry["channel"][:28], entry["duration"],
                                         entry["profile"], entry["title"][:56]))
    if args.dry_run:
        return 0

    failures = 0
    for entry in picks:
        print("\n=== %s — %s" % (entry["channel"], entry["title"][:70]))
        args.profile = entry["profile"]
        try:
            data = pipeline.process(cfg, entry["url"], work_root, out_root, args, cost.Ledger())
        except (SystemExit, Exception) as exc:  # noqa: BLE001 — one bad video must not stop the batch
            failures += 1
            log("[auto] skipped %s: %s" % (entry["id"], str(exc)[:300]))
            continue
        discovery.mark_seen(seen_path, entry["id"], entry["title"])
        _summarize(data, out_root)
    return 1 if failures == len(picks) else 0


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command not in ("clip", "auto", "run"):
        parser.print_help()
        return 2

    require_binaries()
    cfg = config.load()
    work_root = Path(args.work).resolve()
    out_root = Path(args.out).resolve()
    probe_dir = work_root if work_root.exists() else Path.cwd()
    if free_gb(probe_dir) < 5:
        raise SystemExit("less than 5 GB free disk — refusing to start")

    if args.command == "auto":
        return _run_auto(args, cfg, work_root, out_root)

    if args.command == "run":
        runner.run_once(cfg, args)
        return 0

    data = pipeline.process(cfg, args.url, work_root, out_root, args, cost.Ledger())
    _summarize(data, out_root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
