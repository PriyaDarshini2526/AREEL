# AREEL — Your PDF. Reimagined.

Upload an academic PDF and get back **real, playable vertical MP4 reels**: one per concept,
with a hook, narrated explanation, word-synced captions, animated subject-specific visuals,
source-page references and smooth scene transitions.

AREEL renders video locally. Nothing is a screenshot of an HTML animation and nothing is a
placeholder file: Pillow composes every frame at 1080×1920 and ffmpeg encodes H.264 + AAC.

---

## Quick start

```bat
py -m pip install -r requirements.txt
py app.py
```

Open <http://127.0.0.1:5000>, upload a PDF, then press **Render all videos**.

The first render of a reel takes roughly 60–90 seconds of CPU (about 1.7× the video length).
After that the MP4 is cached by content hash and is served instantly.

### Requirements

* Python 3.10+
* `ADAPTION_API_KEY` in `.env` (content generation only)
* Windows fonts (Segoe UI / Consolas) — already present on Windows

`edge-tts` needs internet for the natural voice; if it is unavailable AREEL falls back to the
offline Windows SAPI voice, and if that fails too the reel is rendered silent and the fact is
recorded in the reel metadata.

---

## How it works

```
PDF ──► extract text per page (PyMuPDF)
     ──► storyboard: 1 Adaption call per 4 pages, 3 concepts  → cached by PDF hash
     ──► normalize: 4–8 beats per reel, validated visuals, page references
     ──► narration: edge-tts per beat, measured durations
     ──► frames: Pillow, 1080×1920 @30fps, entrances + camera zoom + crossfades
     ──► encode: ffmpeg (imageio-ffmpeg) → H.264 yuv420p + AAC, faststart
     ──► feed: scroll-snap player with play/pause/replay/mute/download
```

Cost control: the storyboard is cached by **PDF content hash** and each MP4 by
**reel content hash + style version**, so re-uploading, reloading or re-rendering never
repeats an API call or an encode.

### Beat types the renderer understands

`hook` (kinetic typography) · `definition` · `process` · `cycle` · `compare` · `formula`
· `cards` · `stat` · `takeaway`

Each has its own animated layout. The model chooses the type per beat, so a process gets a
numbered flow, a formula gets a glowing equation panel, a comparison gets two columns.

---

## Routes

| Route | Purpose |
|---|---|
| `GET /` | upload page + recent PDFs |
| `POST /upload` | extract, build storyboard, redirect to the feed |
| `GET /watch/<document_id>` | vertical reels feed |
| `POST /render/<document_id>[?index=N]` | start a background render job |
| `GET /render/<document_id>/status` | progress, current reel, errors |
| `GET /media/<document_id>/<file>` | MP4 / poster with HTTP range support |
| `GET /dashboard/<document_id>` | legacy deep-dive view (legacy pipeline only) |

Set `AREEL_PIPELINE=legacy` to run the original exhaustive two-pass pipeline
(`process_document` in `app.py`) instead of the video pipeline.

---

## Tests

```bat
py tests\probe_env.py                          :: ffmpeg + TTS availability
py tests\test_render.py                        :: renders the hand-written fixture reel
py tests\test_e2e.py uploads\<file>.pdf        :: PDF -> storyboard -> MP4 -> verification
py tests\render_all.py <document_id>           :: render every reel of a stored document
py tests\test_api.py <document_id> [index]     :: HTTP render flow (server must be running)
```

`test_e2e.py` prints PASS/FAIL for: text extraction, reel construction, MP4 existence,
real duration, audio/video timeline match, narration presence, poster extraction and scene
durations. It also decodes three frames out of the finished MP4 to prove the file plays.

---

## Honest coverage reporting

The feed shows pages that produced a reel, pages that did not, unreadable (scanned) pages,
and how many chunks fell back to the offline extractor. Coverage is measured as
"this page produced at least one reel" — it is **not** a claim that every figure, table or
equation on that page was taught, because text extraction cannot see them.

---

## Configuration (`config.py`)

| Setting | Default | Meaning |
|---|---|---|
| `PAGES_PER_AI_CALL` | 4 | pages sent per storyboard request |
| `CONCEPTS_PER_AI_CALL` | 3 | reels requested per call |
| `VIDEO_W` / `VIDEO_H` / `FPS` | 1080 / 1920 / 30 | output format |
| `CRF` / `PRESET` | 23 / veryfast | x264 quality/speed |
| `TTS_VOICE` / `TTS_RATE` | en-US-AriaNeural / +10% | narration voice |
| `STYLE_VERSION` | `areel-video-4` | bump to invalidate every cached MP4 |

Environment overrides: `AREEL_PIPELINE`, `AREEL_FPS`, `AREEL_CRF`, `AREEL_PRESET`,
`AREEL_VOICE`, `AREEL_TTS=0`, `AREEL_PAGES_PER_CALL`, `AREEL_CONCEPTS_PER_CALL`.
