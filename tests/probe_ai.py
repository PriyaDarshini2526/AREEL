"""One-off probe: is the Adaption model reachable and does it return clean JSON?

Run:  py tests\\probe_ai.py
Makes exactly ONE small API call. Prints no keys.
"""

import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ai_service import client, MODEL_NAME  # noqa: E402

PROMPT = """Return JSON only, no markdown:
{"concepts":[{"title":"...","key_points":["...","..."]}]}

From this text, extract at most 2 concepts:
Sedimentation is the process by which suspended solid particles settle down
from a liquid due to gravity. It is used in water treatment after coagulation.
"""


def main():
    print("model:", MODEL_NAME)
    started = time.time()
    try:
        response = client.responses.create(
            model=MODEL_NAME,
            instructions="You are a precise academic extractor. Return valid JSON only.",
            input=PROMPT,
            max_output_tokens=600,
        )
        elapsed = round(time.time() - started, 2)
        text = (response.output_text or "").strip()
        print("elapsed_s:", elapsed)
        print("chars:", len(text))
        usage = getattr(response, "usage", None)
        print("usage:", usage)
        print("preview:", text[:220].replace("\n", " "))
        try:
            data = json.loads(text[text.find("{"): text.rfind("}") + 1])
            print("JSON_OK concepts:", len(data.get("concepts", [])))
            print("ADAPTION=OK")
        except Exception as error:
            print("JSON_FAIL", type(error).__name__, str(error)[:160])
            print("ADAPTION=TEXT_ONLY")
    except Exception as error:
        print("elapsed_s:", round(time.time() - started, 2))
        print("ADAPTION=FAIL", type(error).__name__, str(error)[:300])


if __name__ == "__main__":
    main()
