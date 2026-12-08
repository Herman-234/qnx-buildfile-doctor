# Demo Video Plan — QNX Buildfile Doctor (< 3 minutes)

Status: **PLAN ONLY — not recorded yet.** Record 13–14 Dec 2026.
Target: public YouTube video, **under 3 minutes** (aim 2:55), linked
from the Devpost submission. All submission materials are in English.

## Recording rules (from the hackathon rules)

- Public YouTube link, under 3 minutes.
- No third-party trademarks, no copyrighted music. Use screen
  recording + English TTS narration only — no face on camera, no
  background music (or a royalty-free bed at low volume if one is
  added; silence is acceptable).
- Show the real tool running on the real repo — no mockups, no
  staged output. Commands below are the exact commands to run.

## Scene plan (total 2:55)

### 0:00–0:12 — Hook (12 s)
- **On screen:** `examples/broken-demo.bld` open in an editor,
  cursor on the `[uid=5] [gid=5]` line.
- **Narration:** "One typo in a buildfile can ship an OS image that
  never boots. This tool catches it before you build."
- **On-screen text:** "One typo = an image that never boots"

### 0:12–0:50 — Scene 1: `check` finds the problems (38 s)
- **On screen:** terminal, run:
  `./qnx-doctor check examples/broken-demo.bld`
- Show the real output: 5 errors, 2 warnings — `bootstrap-no-startup`,
  `bootstrap-no-procnto`, `unknown-attribute`, `world-writable`,
  `duplicate-target`, `split-attributes`, `missing-script`.
- **Narration:** "Buildfile Doctor reads the buildfile and runs
  thirty checks: syntax, boot structure, security, and size. Five
  errors, two warnings — each with a line number and a fix
  suggestion. No QNX target needed; it runs on your laptop."
- **On-screen text:** "30 checks · line numbers · fix suggestions"

### 0:50–1:20 — Scene 2: `fix` repairs what is safe to repair (30 s)
- **On screen:** terminal, run:
  `./qnx-doctor fix examples/broken-demo.bld -o /tmp/fixed.bld`
  then `./qnx-doctor check /tmp/fixed.bld`
- Show: "line 11: merged split attribute brackets into one group",
  then re-check: 5 errors, 1 warning.
- **Narration:** "The fixer repairs only what is safe to repair —
  here, the split brackets. The rest are real mistakes, so the tool
  reports them instead of guessing. After the fix: five errors, one
  warning."
- **On-screen text:** "Safe fixes only — the rest is your call"

### 1:20–2:00 — Scene 3: `visualize` dashboard (40 s)
- **On screen:** terminal, run:
  `./qnx-doctor visualize examples/aarch64-network.bld`
  then the browser at http://127.0.0.1:8765.
- Show, in order: validation report table, SVG treemap of the image
  layout, largest-files table, boot sequence list.
- **Narration:** "The dashboard shows the whole image at a glance:
  the validation report, a treemap of what goes into the image, the
  biggest files, and the boot order read from the startup script.
  Paste any buildfile into the form to analyze it without saving
  anything."
- **On-screen text:** "Validation · Treemap · Boot order"

### 2:00–2:30 — Scene 4: `init` starter buildfile (30 s)
- **On screen:** terminal, run:
  `./qnx-doctor init --target aarch64le -o aarch64.bld`
  then `./qnx-doctor check aarch64.bld`
- Show: the generated file, then "0 error(s), 0 warning(s), 0 info".
- **Narration:** "Starting from scratch? One command writes a
  minimal bootable image for x86_64, aarch64, or armv7 — and it
  validates clean."
- **On-screen text:** "`init` → clean starter in one command"

### 2:30–2:55 — Close (25 s)
- **On screen:** repo page (github.com/Herman-234/qnx-buildfile-doctor)
  + the four commands on one screen.
- **Narration:** "QNX Buildfile Doctor. Pure Python, no dependencies,
  no target hardware. It parses, validates, fixes, and visualizes
  QNX 8.0 buildfiles — and it tells you honestly what it cannot do:
  it never runs mkifs, so sizes are estimates and a clean check is
  not a boot guarantee. Free and open source, MIT licensed."
- **On-screen text:** "github.com/Herman-234/qnx-buildfile-doctor"

## Narration notes

- English TTS for the whole video (submission materials must be
  English). Keep sentences short; the timings above assume ~150
  words per minute.
- Total narration ≈ 430 words for 2:55 — fits with pauses between
  scenes.
- No "Ini Nyawang." line, no channel branding: this is a hackathon
  demo, not a Nyawang video.

## Recording checklist

1. Clean terminal (fresh shell, large font, no personal paths in
   prompt beyond the repo dir).
2. Run each command live; do not paste pre-made output. If a command
   mistypes, re-record that scene only.
3. Dashboard: use `examples/aarch64-network.bld` (richest treemap:
   networking files + links). Close other browser tabs.
4. Export 1920×1080, H.264 + AAC. Verify duration < 180 s before
   upload. Upload as **public** (unlisted is not accepted for the
   submission link — confirm at submit time).
5. Title (draft): "QNX Buildfile Doctor — catch a bad buildfile
   before it ships a dead image".
