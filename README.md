# Serbina Clipper

A local tool for turning roadshow footage (vertical iPhone clips, English + Mandarin) into short TikTok clips,
then handing them to CapCut desktop for finishing.

Only the code lives here. Footage, proxies, transcripts, clip plans, renders and CapCut backups are kept local.

## What it does

- **Transcribe** each clip in both English and Mandarin with word timestamps (faster-whisper).
- **Plan clips** in a browser app: pick segments, add b-roll cutaways, hook text and captions, and preview on a phone-shaped player.
- **Render** rough cuts (1080×1920 MP4 + .srt) with ffmpeg.
- **Export to CapCut** as a new project with the cuts, muted b-roll and text already on the timeline.
- **Fix CapCut auto captions**: keep CapCut's timing, correct the text, translate Mandarin, and split into 3–4 word captions.

## Requirements

Windows, Python 3.12, and:

```
pip install faster-whisper av imageio-ffmpeg pillow numpy
```

## Usage

| Step | Command |
|---|---|
| Probe footage → `clips.json` | `python tools/probe.py "<footage folder>" clips.json` |
| Transcribe (en + zh) → `transcripts_v2/` | `python tools/transcribe.py` |
| Browser proxies → `proxies/` | `python tools/proxies.py` |
| Contact sheets → `sheets/` | `python tools/sheets.py` |
| Clip planner app (http://localhost:8765) | `python server.py` or `Start Serbina Clipper.bat` |
| Render a clip | `python tools/render.py <clip id> [--burn]` |
| New CapCut project from a plan | `python tools/capcut_export.py <clip id>` |
| Rewrite CapCut auto captions | `python tools/capcut_autocap.py <clip id>` |

The CapCut tools need CapCut closed. They only create new projects or edit the clip projects they made, and back up the project first.
`align_words.py` and `capcut_words.py` are earlier caption approaches (forced alignment, one word at a time), kept for reference.
