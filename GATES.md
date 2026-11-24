# GATES: viral-clipper Phase 1 (local, manual URL)

Scope: `viral-clipper clip <youtube-url>` downloads, runs the audio→text→vision funnel, renders 5 vertical clips with burned captions, writes report.json.

- [x] G1 Unit tests pass
  CHECK: .venv/bin/python -m pytest -q tests/test_units.py
  EXPECT: exit 0
  EVIDENCE: 14 passed in 0.12s (slug/audio/transcript/candidates/cost units)

- [x] G2 Fixture pipeline (mocked LLM) renders valid vertical clips
  CHECK: .venv/bin/python -m pytest -q tests/test_pipeline.py -k "vertical or resume"
  EXPECT: exit 0
  EVIDENCE: asserts 1080x1920, 20-60s, report.json, caption PNGs — 2 passed

- [x] G3 Resume skips completed stages
  CHECK: .venv/bin/python -m pytest -q tests/test_pipeline.py -k resume
  EXPECT: exit 0
  EVIDENCE: score_calls==1, verify_calls==1, clip mtime unchanged on second run

- [x] G4 Real run on public YouTube video produces 1+ clips, 20-60s, 1080x1920
  EVIDENCE: youtu.be/dytUxaBbrRA → 3 clips at 2:26, 5:07, 8:01; ffprobe 1080x1920, 36.9/36.8/28.9 s; exit 0

- [x] G5 API key appears nowhere under work/ or out/
  CHECK: grep -rl "thk_live" work out 2>/dev/null | wc -l
  EXPECT: 0
  EVIDENCE: 0

- [x] G6 report.json records token usage and estimated cost
  EVIDENCE: report.json usage = 17539 in / 43309 out, total_usd 0.011784

- [x] G7 Captions render legibly (Devanagari + Latin) — hand-checked screenshot
  EVIDENCE: Latin in-clip frame /tmp/final-dev.jpg ("bus hogai teri ajki.."), Devanagari render /tmp/devcap_preview.jpg ("ये तो मज़ेदार है, सच में") — both legible; Devanagari shaping approximate (no libraqm), stated in README

ABANDON format: `ABANDON: <gate id> <reason>` (only for genuinely impossible gates, stated in the report).
