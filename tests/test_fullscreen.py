"""Fullscreen feature tests for the AREEL reel player.

Part 1 renders /watch/<doc_id> through the Flask test client and checks the
markup, CSS and script that ship to the browser.
Part 2 extracts the fullscreen block from the *rendered* page and executes it
in headless Edge against stubs, so the enter/exit/Escape state machine is
actually run rather than eyeballed.

Usage:  py tests\\test_fullscreen.py [doc_id]
"""

import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import app as areel  # noqa: E402

EDGE_PATHS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]

DEFAULT_DOC = "c5d010b1ad565a99"

passed = 0
failed = 0


def check(name, condition, detail=""):
    global passed, failed
    if condition:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}" + (f"  -> {detail}" if detail else ""))


def render_page(doc_id):
    client = areel.app.test_client()
    response = client.get(f"/watch/{doc_id}")
    return response.status_code, response.get_data(as_text=True)


def pick_doc_with_reels(preferred):
    """The default doc's cached MP4s may be invalidated by a STYLE_VERSION
    bump; fall back to any stored document that currently has ready reels."""
    import store

    candidates = [preferred] + [doc["id"] for doc in store.list_documents(20)]
    seen = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        status, html = render_page(candidate)
        if status == 200 and '<video class="reel-video"' in html:
            return candidate, status, html

    # No stored document has a currently-valid render (e.g. right after a
    # STYLE_VERSION bump): synthesize one in a temp store with a dummy MP4.
    import config
    import store
    from tests.fixture_reel import FIXTURE_REEL

    tmp = tempfile.mkdtemp(prefix="areel-fs-test-")
    config.DOCUMENT_DIR = os.path.join(tmp, "documents")
    config.MEDIA_DIR = os.path.join(tmp, "media")
    os.makedirs(config.DOCUMENT_DIR, exist_ok=True)

    doc_id = "fs0123456789abcd"
    reel = dict(FIXTURE_REEL)
    reel["id"] = "fixture-reel-1"
    document = {
        "id": doc_id,
        "filename": "fixture.pdf",
        "created_at": "test",
        "total_pages": 3,
        "readable_pages": 3,
        "unreadable_pages": [],
        "reels": [reel],
        "coverage": {},
        "pipeline": {"name": "video"},
    }
    store.save_document(document)
    paths = store.reel_paths(doc_id, reel)
    with open(paths["video"], "wb") as handle:
        # Must exceed the 4096-byte readiness floor used by store.media_ready.
        handle.write(b"\x00" * 8192)
    store.write_json(paths["meta"], {
        "duration": 12.0,
        "has_audio": True,
        "scene_durations": [2.0] * len(reel["beats"]),
    })
    status, html = render_page(doc_id)
    return doc_id, status, html


# ----------------------------------------------------------------- part 1 --

def test_markup(html, doc_id):
    print("\n[1] rendered markup")

    videos = html.count('<video class="reel-video"')
    stages = html.count('<div class="reel-stage">')
    buttons = html.count('class="fs-btn js-fullscreen"')

    check("watch page has at least one rendered reel", videos >= 1, f"videos={videos}")
    check("every video sits inside a 9:16 stage", stages == videos, f"stages={stages} videos={videos}")
    check("every rendered reel has a fullscreen button", buttons == videos, f"buttons={buttons} videos={videos}")

    check("button carries enter/exit SVG icons",
          html.count('class="icon-enter"') == buttons and html.count('class="icon-exit"') == buttons)
    check("every rendered reel has a play/pause button", html.count('class="js-playpause"') == videos)
    check("accessible label starts as 'Enter fullscreen'",
          html.count('aria-label="Enter fullscreen"') == buttons)
    check("button exposes pressed state", html.count('aria-pressed="false"') == buttons)
    check("button is a real button element", 'class="fs-btn js-fullscreen"\n' in html)

    # The stage must contain the video, the overlay and the progress bar.
    blocks = re.findall(r'<div class="reel-stage">(.*?)<div class="video-progress">', html, re.S)
    check("stage wraps video + overlay + progress", len(blocks) == videos, f"blocks={len(blocks)}")
    check("stage keeps the video and overlay together",
          all("<video" in b and "reel-overlay" in b for b in blocks))

    # Existing controls must survive the wrapper change.
    check("mute control still present", html.count('class="js-mute"') == videos)
    check("replay control still present", html.count('class="js-replay"') == videos)
    check("download control still present", html.count('download aria-label="Download MP4"') == videos)
    check("page reference still shown", html.count("PDF p.") == videos)
    check("progress bar still present", html.count('class="video-progress"') == videos)

    # Structure sanity: no unbalanced divs introduced by the new wrapper.
    check("div tags balanced", html.count("<div") == html.count("</div>"),
          f"open={html.count('<div')} close={html.count('</div>')}")


def test_css(html):
    print("\n[2] fullscreen css")
    compact = re.sub(r"\s+", "", html)

    check("base stage rule exists", ".reel-stage{position:absolute;inset:0;}" in compact)
    check("expanded mode targets the player container", "body.fs-mode.feed{" in compact)
    check("expanded feed is pinned to the viewport", "position:fixed;" in compact)
    check("stage is sized 9:16 from the viewport",
          "width:min(100vw,calc(100vh*9/16))" in compact
          and "height:min(100vh,calc(100vw*16/9))" in compact)
    check("dynamic viewport units are handled", "@supports(height:100dvh)" in compact)
    check("reel centres the stage", "body.fs-mode.reel{display:flex;align-items:center;justify-content:center;" in compact)
    check("page scroll locked while expanded", "body.fs-mode{overflow:hidden;}" in compact)
    check("video is never stretched",
          "object-fit:cover;" in compact and "object-fit:fill" not in compact)
    check("scene dots exist for beats", 'class="scene-dot' in html or 'scene-dot ' in html)


def test_script(html):
    print("\n[3] fullscreen script")

    check("enter function defined", "function enterFullscreen(" in html)
    check("exit function defined", "function exitFullscreen(" in html)
    check("native API requested on the active slide",
          "target.requestFullscreen ||" in html)
    check("vendor prefixes handled", "webkitRequestFullscreen" in html and "msRequestFullscreen" in html)
    check("fullscreenchange keeps ui in sync", '"fullscreenchange", "webkitfullscreenchange"' in html)
    check("labels swap on exit", '"Exit fullscreen" : "Enter fullscreen"' in html)
    check("Escape handled for the css fallback", 'event.key === "Escape"' in html)

    block = extract_block(html)
    check("fullscreen block extracted", bool(block), "markers not found")
    check("never touches playback position",
          "currentTime" not in block and ".src =" not in block and "load()" not in block)


def extract_block(html):
    script_start = html.find("const DOC_ID")
    start = html.find("/* FULLSCREEN */", script_start if script_start >= 0 else 0)
    end = html.find("/* RENDERING */", start if start >= 0 else 0)
    if start < 0 or end < 0 or end <= start:
        return ""
    return html[start:end]


# ----------------------------------------------------------------- part 2 --

HARNESS = """<!DOCTYPE html>
<html><head><meta charset="utf-8"></head><body>
<div id="feed"></div>
<button class="js-fullscreen" type="button" aria-label="Enter fullscreen"
        aria-pressed="false" title="Enter fullscreen">&#x26F6;</button>
<pre id="out">pending</pre>
<script>
const log = [];
const feed = document.getElementById("feed");
/* Stubs for page-scope helpers the fullscreen block calls into. */
const slides = [];
function activeSlide() { return null; }
function pokeUi() {}
let nativeElement = null;

feed.requestFullscreen = function () { log.push("request"); return Promise.resolve(); };
/* A real browser clears fullscreenElement and fires the change event. */
document.exitFullscreen = function () {
  log.push("exit");
  nativeElement = null;
  fireFullscreenChange();
  return Promise.resolve();
};

Object.defineProperty(document, "fullscreenElement", {
  configurable: true,
  get: function () { return nativeElement; }
});

function fireFullscreenChange() {
  document.dispatchEvent(new Event("fullscreenchange"));
}
</script>
<script>
__BLOCK__
</script>
<script>
const results = [];
const button = document.querySelector(".js-fullscreen");

function record(name) {
  results.push({
    name: name,
    label: button.getAttribute("aria-label"),
    title: button.getAttribute("title"),
    glyph: button.textContent,
    pressed: button.getAttribute("aria-pressed"),
    fsMode: document.body.classList.contains("fs-mode"),
    requests: log.filter(entry => entry === "request").length,
    exits: log.filter(entry => entry === "exit").length
  });
}

record("initial");

button.click();
record("after_enter_click");

nativeElement = feed;
fireFullscreenChange();
record("after_native_enter");

nativeElement = null;
fireFullscreenChange();
record("after_native_escape");

/* Browser without the Fullscreen API: CSS expanded mode must still work. */
feed.requestFullscreen = undefined;
document.exitFullscreen = undefined;
button.click();
record("fallback_enter");

document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
record("fallback_escape");

/* An API that throws synchronously must not break the fallback. */
feed.requestFullscreen = function () { throw new Error("blocked"); };
button.click();
record("throwing_api_enter");
button.click();
record("button_exit");

/* The API that resolves must still let the button leave native fullscreen. */
nativeElement = null;
feed.requestFullscreen = function () { log.push("request"); return Promise.resolve(); };
/* A real browser clears fullscreenElement and fires the change event. */
document.exitFullscreen = function () {
  log.push("exit");
  nativeElement = null;
  fireFullscreenChange();
  return Promise.resolve();
};
button.click();
nativeElement = feed;
fireFullscreenChange();
button.click();
record("native_button_exit");

document.getElementById("out").textContent = JSON.stringify(results);
</script>
</body></html>
"""


def find_edge():
    for path in EDGE_PATHS:
        if os.path.exists(path):
            return path
    return None


def run_harness(block):
    edge = find_edge()
    if not edge:
        print("  SKIP  headless Edge not found")
        return None

    with tempfile.TemporaryDirectory() as tmp:
        harness = os.path.join(tmp, "harness.html")
        with open(harness, "w", encoding="utf-8") as handle:
            handle.write(HARNESS.replace("__BLOCK__", block))

        profile = os.path.join(tmp, "profile")
        command = [
            edge,
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            f"--user-data-dir={profile}",
            "--virtual-time-budget=4000",
            "--dump-dom",
            "file:///" + harness.replace("\\", "/"),
        ]

        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )

    match = re.search(r'<pre id="out">(.*?)</pre>', completed.stdout, re.S)
    if not match:
        print("  FAIL  harness produced no result", completed.stdout[-400:])
        return None
    return json.loads(match.group(1).replace("&quot;", '"').replace("&amp;", "&"))


def test_behavior(block):
    print("\n[4] behaviour in headless Edge")
    results = run_harness(block)
    if results is None:
        return

    rows = {row["name"]: row for row in results}

    initial = rows["initial"]
    check("starts collapsed", initial["fsMode"] is False and initial["label"] == "Enter fullscreen")

    entered = rows["after_enter_click"]
    check("button enters fullscreen", entered["fsMode"] is True)
    check("native fullscreen requested", entered["requests"] == 1)
    check("label becomes 'Exit fullscreen'", entered["label"] == "Exit fullscreen")
    check("title and pressed state follow", entered["title"] == "Exit fullscreen" and entered["pressed"] == "true")

    native = rows["after_native_enter"]
    check("native fullscreen keeps expanded layout", native["fsMode"] is True)

    escaped = rows["after_native_escape"]
    check("browser Escape restores the page", escaped["fsMode"] is False)
    check("browser Escape restores the label", escaped["label"] == "Enter fullscreen")

    fallback = rows["fallback_enter"]
    check("css fallback expands without the API", fallback["fsMode"] is True)
    check("css fallback still requests nothing", fallback["requests"] == 1)

    fallback_exit = rows["fallback_escape"]
    check("Escape exits the css fallback", fallback_exit["fsMode"] is False)
    check("css fallback Escape restores the label", fallback_exit["label"] == "Enter fullscreen")

    throwing = rows["throwing_api_enter"]
    check("throwing API still expands", throwing["fsMode"] is True)

    button_exit = rows["button_exit"]
    check("button exits the fallback", button_exit["fsMode"] is False)

    native_exit = rows["native_button_exit"]
    check("button exits native fullscreen", native_exit["fsMode"] is False, json.dumps(native_exit))
    check("native exit called", native_exit["exits"] == 1, json.dumps(native_exit))


# -------------------------------------------------------------------- main --

def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    doc_id = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_DOC
    doc_id, status, html = pick_doc_with_reels(doc_id)
    print(f"GET /watch/{doc_id} -> {status}")
    if status != 200:
        print("cannot test: document not found")
        return 1

    test_markup(html, doc_id)
    test_css(html)
    test_script(html)
    test_behavior(extract_block(html))

    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
