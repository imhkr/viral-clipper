"""ffmpeg render: cut → 9:16 blurred background → overlay caption PNGs → loudnorm."""
import json
from pathlib import Path

from . import captions
from .util import log, probe, run


def has_audio(source: Path) -> bool:
    out = run(["ffprobe", "-v", "error", "-select_streams", "a:0",
               "-show_entries", "stream=index", "-of", "json", str(source)])
    return bool(json.loads(out).get("streams"))


def _video_graph(vertical: bool) -> str:
    if vertical:
        return ("[0:v]scale=1080:1920:force_original_aspect_ratio=increase,"
                "crop=1080:1920[base]")
    return ("[0:v]split=2[bg][fg];"
            "[bg]scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,gblur=sigma=20[bgb];"
            "[fg]scale=1080:-2[fgs];"
            "[bgb][fgs]overlay=(W-w)/2:(H-h)/2[base]")


def render_clip(source: Path, vdir: Path, item: dict, segments, out_path: Path,
                with_captions: bool = True) -> dict:
    start, end = item["final_start"], item["final_end"]
    duration = end - start
    dimensions = probe(source)
    vertical = dimensions["height"] > dimensions["width"]

    cue_images = []
    if with_captions and segments:
        cue_images = captions.render_cues(
            segments, start, end, vdir / "caps", out_path.stem)

    graph = _video_graph(vertical)
    label = "base"
    for index, cue in enumerate(cue_images, start=1):
        target = "cap%d" % index
        graph += (";[%s][%d:v]overlay=0:0:enable=between(t\\,%.2f\\,%.2f)[%s]"
                  % (label, index, cue["start"], cue["end"], target))
        label = target

    audio_in = has_audio(source)
    if audio_in:
        graph += ";[0:a]loudnorm=I=-14:TP=-1.5:LRA=11[aout]"

    command = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-ss", "%.2f" % start, "-i", source.name,
    ]
    for cue in cue_images:
        command += ["-i", str(cue["path"].relative_to(vdir))]
    command += [
        "-t", "%.2f" % duration,
        "-filter_complex", graph,
        "-map", "[%s]" % label,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
    ]
    if audio_in:
        command += ["-map", "[aout]", "-c:a", "aac", "-b:a", "128k"]
    command += ["-movflags", "+faststart", str(out_path.resolve())]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    log("[render] %s (%.1fs, %d cues) → %s" % (
        item["id"], duration, len(cue_images), out_path.name))
    run(command, cwd=vdir)

    for cue in cue_images:
        cue["path"].unlink(missing_ok=True)
    return {"cues": len(cue_images), "duration": round(duration, 2)}
