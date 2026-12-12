"""Visual check of the fullscreen player at different screen sizes.

Renders /watch/<doc_id>, points the videos at the real local MP4s, clicks the
real fullscreen button in headless Edge, and screenshots the result. Native
fullscreen is unavailable to a scripted click, so this exercises the CSS
expanded path - which is the same `body.fs-mode` layout the native path uses.

Usage:  py tests\\fs_screenshot.py [doc_id]
Writes: tests\\_shots\\fullscreen_<width>x<height>.png
"""

import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import app as areel  # noqa: E402

EDGE_PATHS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]

DEFAULT_DOC = "c5d010b1ad565a99"

# Headless Edge enforces a ~496px minimum window width, so a true 390px phone
# cannot be requested with --window-size; use --measure to verify that geometry.
SIZES = [
    (1440, 900),   # desktop, wider than 9:16 -> letterboxed sides
    (500, 950),    # narrow window (Edge minimum) -> stage fills the width
]


def find_edge():
    for path in EDGE_PATHS:
        if os.path.exists(path):
            return path
    return None


def build_page(doc_id, click=True):
    client = areel.app.test_client()
    response = client.get(f"/watch/{doc_id}")
    if response.status_code != 200:
        raise SystemExit(f"GET /watch/{doc_id} -> {response.status_code}")

    html = response.get_data(as_text=True)
    media_root = os.path.join(ROOT, "media").replace("\\", "/")

    # Point the player at the real files so a genuine frame is on screen.
    html = re.sub(
        r'(src|poster)="/media/([a-f0-9]+)/([^"]+)"',
        lambda m: f'{m.group(1)}="file:///{media_root}/{m.group(2)}/{m.group(3)}"',
        html,
    )

    # Drive the shipped button, not a hand-set class.
    if click:
        html = html.replace(
            "</body>",
            "<script>"
            "var b=document.querySelector('.js-fullscreen');"
            "if(b){b.click();}"
            "</script></body>",
        )
    return html


MEASURE_JS = """
<script>
(function () {
  var feed = document.getElementById("feed");
  var button = document.querySelector(".js-fullscreen");

  /* Force the CSS expanded path so the geometry is deterministic. */
  if (feed) feed.requestFullscreen = undefined;
  if (button) button.click();

  setTimeout(function () {
    var stage = document.querySelector(".reel-stage");
    var rect = stage ? stage.getBoundingClientRect() : {};
    var style = stage ? getComputedStyle(stage) : {};

    var result = {
      innerWidth: window.innerWidth,
      innerHeight: window.innerHeight,
      fsMode: document.body.classList.contains("fs-mode"),
      feedWidth: feed ? Math.round(feed.getBoundingClientRect().width) : null,
      stageWidth: Math.round(rect.width || 0),
      stageHeight: Math.round(rect.height || 0),
      stageLeft: Math.round(rect.left || 0),
      stageTop: Math.round(rect.top || 0),
      ratio: rect.height ? Number((rect.width / rect.height).toFixed(4)) : 0,
      cssWidth: style.width,
      cssHeight: style.height
    };

    var pre = document.createElement("pre");
    pre.id = "measure";
    pre.textContent = JSON.stringify(result);
    document.body.appendChild(pre);
  }, 900);
})();
</script>
"""


def measure(page_path):
    edge = find_edge()
    if not edge:
        raise SystemExit("headless Edge not found")

    shots = os.path.dirname(page_path)
    url = "file:///" + page_path.replace("\\", "/")

    for width, height in SIZES:
        command = [
            edge,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--no-first-run",
            f"--user-data-dir={os.path.join(shots, 'profile_measure')}",
            "--virtual-time-budget=6000",
            f"--window-size={width},{height}",
            "--dump-dom",
            url,
        ]
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
        match = re.search(r'<pre id="measure">(.*?)</pre>', completed.stdout, re.S)
        print(f"requested {width}x{height} -> {match.group(1) if match else 'NO RESULT'}")


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    edge = find_edge()
    if not edge:
        raise SystemExit("headless Edge not found")

    args = [item for item in sys.argv[1:] if not item.startswith("--")]
    doc_id = args[0] if args else DEFAULT_DOC
    measuring = "--measure" in sys.argv

    shots = os.path.join(ROOT, "tests", "_shots")
    os.makedirs(shots, exist_ok=True)

    page = os.path.join(shots, "_fullscreen_page.html")
    html = build_page(doc_id, click=not measuring)
    if measuring:
        html = html.replace("</body>", MEASURE_JS + "</body>")
    with open(page, "w", encoding="utf-8") as handle:
        handle.write(html)

    if measuring:
        measure(page)
        return

    url = "file:///" + page.replace("\\", "/")

    for width, height in SIZES:
        out = os.path.join(shots, f"fullscreen_{width}x{height}.png")
        command = [
            edge,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--no-first-run",
            f"--user-data-dir={os.path.join(shots, 'profile')}",
            "--virtual-time-budget=8000",
            f"--window-size={width},{height}",
            f"--screenshot={out}",
            url,
        ]
        subprocess.run(command, capture_output=True, text=True, timeout=180)
        size = os.path.getsize(out) if os.path.exists(out) else 0
        print(f"{width}x{height} -> {out} ({size} bytes)")


if __name__ == "__main__":
    main()
