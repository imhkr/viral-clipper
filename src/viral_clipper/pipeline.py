"""Stage orchestration. Injectable deps keep tests offline."""
import hashlib
import time
from pathlib import Path

from . import (audio, candidates, cost, download, render, report, score, state,
               titles, transcript, verify)
from .util import log, read_json, slugify, write_json


def _timed(label: str, timings: dict, fn, *args, **kwargs):
    started = time.time()
    result = fn(*args, **kwargs)
    timings[label] = round(time.time() - started, 1)
    if timings[label] > 2:
        log("[%s] %.1fs" % (label, timings[label]))
    return result


def process(cfg, url: str, work_root: Path, out_root: Path, opts, ledger=None, deps=None) -> dict:
    deps = deps or {}
    ledger = ledger or cost.Ledger()
    client = deps.get("client") or cfg.client()
    download_fn = deps.get("download", download.download)
    score_fn = deps.get("score", score.score_windows)
    verify_fn = deps.get("verify", verify.verify)
    refresh = getattr(opts, "refresh", False)
    with_captions = not getattr(opts, "no_captions", False)
    timings = {}

    video_id = download.video_id_from_url(url)
    vdir = work_root / video_id
    odir = out_root / video_id
    vdir.mkdir(parents=True, exist_ok=True)
    if refresh:
        manifest_path = vdir / "manifest.json"
        if manifest_path.exists():
            manifest_path.unlink()
    else:
        # cached stages make no API calls; carry their usage into this report
        manifest = read_json(vdir / "manifest.json", {}) or {}
        ledger.calls.extend(manifest.get("_usage", []))

    meta = _timed("download", timings, download_fn, url, vdir)
    duration = meta["duration"] or audio_probe_duration(vdir / "source.mp4")
    meta["duration"] = duration
    meta["id"] = video_id
    meta["url"] = url
    write_json(vdir / "video.json", meta)

    if duration > 3 * 3600 and not getattr(opts, "allow_long", False):
        raise SystemExit("video is %.1fh — pass --allow-long to process it anyway" % (duration / 3600))
    if duration < 8 * 60:
        log("[warn] video is short (%.1f min); fewer than %d clips may be produced"
            % (duration / 60, getattr(opts, "clips", 5)))

    source = vdir / "source.mp4"

    # transcripts — the only stage that may call a model before scoring
    transcript_inputs = {"subtitle": meta.get("subtitle"), "captions": with_captions, "v": 4}
    if state.is_done(vdir, "transcript", transcript_inputs) and not refresh:
        segments = read_json(vdir / "transcript.json")["segments"]
    else:
        if not with_captions or not meta.get("subtitle"):
            segments = []
            if with_captions:
                log("[transcript] no subtitles — continuing without captions; "
                    "scoring uses audio energy + frames only")
        else:
            segments = transcript.from_vtt(Path(meta["subtitle"]))
        write_json(vdir / "transcript.json", {"segments": segments})
        state.mark_done(vdir, "transcript", transcript_inputs,
                        meta={"count": len(segments),
                              "estimated": any(s.get("estimated") for s in segments)})

    # local audio signals
    audio_inputs = {"source_mtime": source.stat().st_mtime, "duration": duration}
    if state.is_done(vdir, "audio", audio_inputs) and not refresh:
        audio_data = read_json(vdir / "audio.json")
    else:
        audio_data = _timed("audio_analysis", timings, lambda: _analyze_audio(source, duration))
        write_json(vdir / "audio.json", audio_data)
        state.mark_done(vdir, "audio", audio_inputs)

    cand_inputs = {"segments": hashlib.sha1(
        " ".join(s["text"] for s in segments).encode()).hexdigest()[:16],
        "loudness": hashlib.sha1(
            ",".join("%.1f" % v for v in audio_data["loudness"]).encode()).hexdigest()[:16],
        "v": candidates.VERSION}
    if state.is_done(vdir, "candidates", cand_inputs) and not refresh:
        cands = read_json(vdir / "candidates.json")
    else:
        cands = _timed("candidates", timings, candidates.build,
                       segments, audio_data["loudness"], duration)
        write_json(vdir / "candidates.json", cands)
        state.mark_done(vdir, "candidates", cand_inputs, meta={"count": len(cands)})
    log("[candidates] %d windows" % len(cands))

    score_inputs = {"windows": hashlib.sha1(
        ",".join("%s:%.1f" % (c["id"], c["start"]) for c in cands).encode()).hexdigest()[:16],
        "model": cfg.score_model, "profile": getattr(opts, "profile", "general")}
    if state.is_done(vdir, "score", score_inputs) and not refresh:
        scored = read_json(vdir / "scores.json")
    else:
        scored = _timed("score", timings, score_fn,
                        client, cfg, cands, meta.get("title", ""), ledger,
                        profile=getattr(opts, "profile", "general"))
        write_json(vdir / "scores.json", scored)
        state.mark_done(vdir, "score", score_inputs, meta={"count": len(scored)})
    selected = score.select(scored, limit=8,
                            min_gap=min(90.0, max(30.0, duration / 10.0)))

    verify_inputs = {"selected": [s["id"] for s in selected], "model": cfg.vision_model}
    if state.is_done(vdir, "verify", verify_inputs) and not refresh:
        verified = read_json(vdir / "verified.json")
    else:
        verified = _timed("verify", timings, verify_fn,
                          client, cfg, selected, source, vdir, ledger)
        write_json(vdir / "verified.json", verified)
        state.mark_done(vdir, "verify", verify_inputs)

    finals = verify.final(verified, limit=getattr(opts, "clips", 5), total_duration=duration)
    titles_fn = deps.get("titles", titles.generate)
    titles_inputs = {"ids": [f["id"] for f in finals], "model": cfg.score_model, "v": 2}
    if state.is_done(vdir, "titles", titles_inputs) and not refresh:
        cached_titles = {t["id"]: t for t in read_json(vdir / "titles.json", [])}
        for item in finals:
            cached_title = cached_titles.get(item["id"])
            if cached_title:
                item["rubric_title"] = cached_title.get("rubric_title")
                item["title"] = cached_title["title"]
                item["description"] = cached_title.get("description")
                item["hashtags"] = cached_title.get("hashtags")
    else:
        finals = _timed("titles", timings, titles_fn, client, cfg, finals,
                        meta.get("uploader", ""), meta.get("title", ""), ledger,
                        source_url=url)
        write_json(vdir / "titles.json", [
            {"id": f["id"], "title": f["title"], "rubric_title": f.get("rubric_title"),
             "description": f.get("description"), "hashtags": f.get("hashtags")}
            for f in finals])
        state.mark_done(vdir, "titles", titles_inputs)

    planned = set()
    for index, item in enumerate(finals, start=1):
        planned.add("clip-%02d-%s.mp4" % (index, slugify(item.get("title") or item["id"])))
    odir.mkdir(parents=True, exist_ok=True)
    for stale in odir.glob("*.mp4"):
        if stale.name not in planned:
            stale.unlink()

    clip_records = []
    for index, item in enumerate(finals, start=1):
        name = "clip-%02d-%s" % (index, slugify(item.get("title") or item["id"]))
        out_path = odir / (name + ".mp4")
        if out_path.exists() and not refresh:
            log("[render] reuse %s" % out_path.name)
        else:
            render.render_clip(source, vdir, item, segments, out_path, with_captions)
        write_sidecar(out_path, item, url, meta)
        clip_records.append({
            "file": str(out_path),
            "start": round(item["final_start"], 2),
            "end": round(item["final_end"], 2),
            "duration": round(item["final_end"] - item["final_start"], 2),
            "title": item.get("title", ""),
            "description": item.get("description", ""),
            "hashtags": item.get("hashtags") or [],
            "hook_line": item.get("hook_line", ""),
            "reason": item.get("reason", ""),
            "scores": {k: item.get(k) for k in score.CRITERIA},
            "total": item.get("total"),
            "energy_z": item.get("energy_z"),
            "vision": {"keep": item.get("keep"), "visual_supports": item.get("visual_supports"),
                       "crop_safe": item.get("crop_safe"),
                       "subjects": item.get("visual_subjects"),
                       "note": item.get("visual_note")},
        })

    video_block = {"id": video_id, "url": url, "title": meta.get("title"),
                   "uploader": meta.get("uploader"), "duration": round(duration, 1),
                   "profile": getattr(opts, "profile", "general"),
                   "transcript_estimated": any(s.get("estimated") for s in segments),
                   "candidates": len(cands), "scored": len(scored)}
    report_data = report.build(video_block, clip_records, ledger, timings)
    report.write(report_data, odir / "report.json")

    manifest = read_json(vdir / "manifest.json", {}) or {}
    manifest["_usage"] = ledger.calls
    write_json(vdir / "manifest.json", manifest)

    if getattr(opts, "prune_source", False):
        source.unlink(missing_ok=True)
        for leftover in vdir.glob("audio*.mp3"):
            leftover.unlink(missing_ok=True)
    return report_data


def write_sidecar(clip_path: Path, item: dict, url: str, meta: dict) -> None:
    tags = " ".join("#" + tag for tag in (item.get("hashtags") or []))
    text = "Title: %s\n\nDescription:\n%s\n\nHashtags:\n%s\n\nSource: %s\nChannel: %s\n" % (
        item.get("title", ""), item.get("description", ""), tags, url,
        meta.get("uploader", ""))
    clip_path.with_suffix(".txt").write_text(text, encoding="utf-8")


def audio_probe_duration(source: Path) -> float:
    from .util import probe as ffprobe
    return ffprobe(source)["duration"]


def _analyze_audio(source: Path, duration: float) -> dict:
    loudness = audio.per_second_loudness(source, duration)
    return {"loudness": loudness, "silences": audio.silences(loudness)}
