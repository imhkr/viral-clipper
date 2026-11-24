"""CLI: viral-clipper clip <youtube-url> [options]"""
import argparse
import sys
from pathlib import Path

from . import config, cost, pipeline
from .util import fmt_ts, free_gb, log, require_binaries


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="viral-clipper",
        description="Cut viral-worthy vertical clips from a YouTube video.",
    )
    sub = parser.add_subparsers(dest="command")
    clip = sub.add_parser("clip", help="process one YouTube URL")
    clip.add_argument("url", help="YouTube video URL")
    clip.add_argument("--clips", type=int, default=5, help="clips to produce (default 5)")
    clip.add_argument("--out", default="out", help="output directory (default ./out)")
    clip.add_argument("--work", default="work", help="cache directory (default ./work)")
    clip.add_argument("--refresh", action="store_true", help="re-run every stage")
    clip.add_argument("--no-captions", action="store_true", help="skip subtitles")
    clip.add_argument("--prune-source", action="store_true",
                      help="delete the downloaded video after rendering")
    clip.add_argument("--allow-long", action="store_true", help="allow videos over 3 hours")
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command != "clip":
        parser.print_help()
        return 2

    require_binaries()
    cfg = config.load()
    work_root = Path(args.work).resolve()
    out_root = Path(args.out).resolve()
    probe_dir = work_root if work_root.exists() else Path.cwd()
    if free_gb(probe_dir) < 5:
        raise SystemExit("less than 5 GB free disk — refusing to start")

    ledger = cost.Ledger()
    data = pipeline.process(cfg, args.url, work_root, out_root, args, ledger)

    print("")
    for record in data["clips"]:
        print("%-58s %8s  score %4.1f  %s" % (
            Path(record["file"]).name,
            "%s-%s" % (fmt_ts(record["start"]), fmt_ts(record["end"])),
            record["total"] or 0,
            record["title"],
        ))
    usage = data["usage"]
    cost_usd = usage.get("estimated_cost", {}).get("total_usd")
    print("\ntokens: %d in / %d out — estimated cost: %s" % (
        usage["tokens"]["prompt"], usage["tokens"]["completion"],
        "$%.4f" % cost_usd if cost_usd is not None else "unknown"))
    print("report: %s" % (out_root / data["video"]["id"] / "report.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
