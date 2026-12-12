"""HTTP smoke test against a running AREEL server.

Run:  py tests\\test_api.py <document_id> [reel_index]
"""

import sys
import time

import requests

BASE = "http://127.0.0.1:5000"


def main():
    document_id = sys.argv[1] if len(sys.argv) > 1 else "c5d010b1ad565a99"
    index = int(sys.argv[2]) if len(sys.argv) > 2 else 0

    print("GET / ->", requests.get(f"{BASE}/", timeout=20).status_code)
    watch = requests.get(f"{BASE}/watch/{document_id}", timeout=20)
    print("GET /watch/<id> ->", watch.status_code, f"({len(watch.content)} bytes)")
    assert "reel-" in watch.text, "watch page did not render any reels"

    response = requests.post(f"{BASE}/render/{document_id}?index={index}", timeout=30)
    print("POST /render ->", response.status_code, response.json())
    assert response.status_code == 200, response.text

    started = time.time()
    while True:
        status = requests.get(f"{BASE}/render/{document_id}/status", timeout=20).json()
        print(f"  {status.get('status'):10s} {status.get('percent', 0):3d}%  "
              f"{status.get('current_title') or ''}")
        if status.get("status") in ("done", "failed"):
            print("final:", status.get("status"), "error:", status.get("error"))
            print("results:", status.get("results"))
            break
        if time.time() - started > 420:
            print("timeout waiting for render")
            break
        time.sleep(5)

    print("elapsed:", round(time.time() - started, 1), "s")

    page = requests.get(f"{BASE}/watch/{document_id}", timeout=20).text
    print("video tag present:", "<video" in page)
    print("download link present:", "download" in page)


if __name__ == "__main__":
    main()
