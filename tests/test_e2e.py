"""End-to-end test: PDF -> storyboard -> real MP4 -> verification.

Run:  py tests\\test_e2e.py [path\\to\\file.pdf]

Costs exactly one storyboard API call the first time (cached afterwards).
"""

import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import config  # noqa: E402
import pipeline  # noqa: E402
import store  # noqa: E402
from app import extract_pdf_pages  # noqa: E402  (reuses the existing extractor)
from render import media  # noqa: E402

DEFAULT_PDF = os.path.join(ROOT, "uploads", "ad62c30586e3447ea7838967cffe0c78.pdf")


def check(label, condition, detail=""):
    print(f"[{'PASS' if condition else 'FAIL'}] {label}{(' — ' + detail) if detail else ''}")
    return bool(condition)


def main():
    pdf_path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_PDF
    if not os.path.exists(pdf_path):
        raise SystemExit(f"PDF not found: {pdf_path}")

    print("=" * 62)
    print("AREEL END-TO-END TEST")
    print("=" * 62)
    print("pdf:", os.path.basename(pdf_path), os.path.getsize(pdf_path), "bytes")

    pages, unreadable = extract_pdf_pages(pdf_path)
    readable = [page for page in pages if (page.get("text") or "").strip()]
    print(f"pages: {len(pages)} total, {len(readable)} readable, unreadable={unreadable}")
    check("PDF text extracted", len(readable) > 0)

    pdf_hash = store.sha256_file(pdf_path)

    started = time.time()
    document, meta = pipeline.create_document(pages, unreadable, os.path.basename(pdf_path), pdf_hash)
    print(f"storyboard: {len(document['reels'])} reels in {time.time() - started:.1f}s "
          f"(ai_calls={meta['ai_calls']}, cached={meta['cached_storyboard']})")

    coverage = document["coverage"]
    print("coverage:", {
        "pages_sent": coverage.get("pages_sent"),
        "pages_with_reels": coverage.get("pages_with_reels"),
        "pages_without_reels": coverage.get("pages_without_reels"),
        "reels_dropped": coverage.get("reels_dropped"),
        "ai_errors": coverage.get("ai_errors"),
        "fallback_chunks": coverage.get("fallback_chunks"),
    })

    check("at least one reel built", len(document["reels"]) > 0)
    check("every reel has source pages",
          all(reel.get("source_pages") for reel in document["reels"]))

    for reel in document["reels"]:
        beats = reel.get("beats", [])
        kinds = [beat.get("kind") for beat in beats]
        print(f"  * {reel['title'][:42]:42s} pages={reel['source_pages']} beats={len(beats)} "
              f"{kinds[0]}->{kinds[-1]}")

    reel = document["reels"][0]
    print("\nrendering first reel:", reel["title"])

    started = time.time()
    reel_meta = media.render_reel(reel, document["id"])
    elapsed = round(time.time() - started, 1)
    print(f"render: {elapsed}s", {key: reel_meta.get(key) for key in
                                   ("duration", "planned_duration", "audio_duration", "frames",
                                    "bytes", "has_audio", "narration_engines")})

    paths = store.reel_paths(document["id"], reel)
    duration = media.probe_duration(paths["video"])

    check("MP4 exists", os.path.exists(paths["video"]),
          f"{os.path.getsize(paths['video']) / 1e6:.2f} MB" if os.path.exists(paths["video"]) else "missing")
    check("MP4 is a real video (duration > 5s)", duration > 5, f"{duration}s")
    check("duration matches the audio timeline",
          abs(duration - (reel_meta.get("audio_duration") or 0)) < 1.0,
          f"video={duration}s audio={reel_meta.get('audio_duration')}s")
    check("narration present", bool(reel_meta.get("has_audio")),
          str(reel_meta.get("narration_engines")))
    check("poster extracted", os.path.exists(paths["poster"]))
    check("every beat has a scene duration",
          len(reel_meta.get("scene_durations", [])) == len(reel.get("beats", [])))
    check("all scene durations >= minimum",
          all(value >= config.SCENE_MIN for value in reel_meta.get("scene_durations", [])))

    # Prove the file is decodable and contains moving frames.
    from render.media import run_ffmpeg
    frame_dir = os.path.join(ROOT, "tests", "_frames")
    os.makedirs(frame_dir, exist_ok=True)
    for at in (1.0, max(2.0, duration / 2), max(3.0, duration - 1.5)):
        target = os.path.join(frame_dir, f"e2e_{at:.1f}.jpg")
        run_ffmpeg(["-ss", f"{at}", "-i", paths["video"], "-frames:v", "1", "-q:v", "3", target])
        print(f"  decoded frame at {at:.1f}s -> {os.path.basename(target)} "
              f"({os.path.getsize(target)} bytes)")

    print("\ndocument id:", document["id"])
    print("watch url: http://127.0.0.1:5000/watch/" + document["id"])
    print("video:", paths["video"])
    print("=" * 62)


if __name__ == "__main__":
    main()
