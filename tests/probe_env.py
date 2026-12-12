"""One-off environment probe: ffmpeg, edge-tts, SAPI fallback.

Run:  py tests\\probe_env.py
Writes nothing outside tests\\_probe_*.
"""

import asyncio
import os
import subprocess
import sys
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "tests")
SENTENCE = "Sedimentation is the process where suspended particles settle under gravity."


def ffmpeg_exe():
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def wav_duration(path):
    with wave.open(path, "rb") as handle:
        frames = handle.getnframes()
        rate = handle.getframerate()
    return round(frames / float(rate), 2)


def mp3_to_wav(mp3, wav):
    subprocess.run(
        [ffmpeg_exe(), "-y", "-loglevel", "error", "-i", mp3, "-ar", "24000", "-ac", "1", wav],
        check=True,
    )


async def edge_tts_to_mp3(text, path):
    import edge_tts
    communicate = edge_tts.Communicate(text, "en-US-AriaNeural", rate="+8%")
    await communicate.save(path)


def sapi_to_wav(text, path):
    script = (
        "Add-Type -AssemblyName System.Speech;"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        f"$s.SetOutputToWaveFile('{path}');"
        f"$s.Speak('{text}');"
        "$s.Dispose()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True)


def main():
    print("python:", sys.version.split()[0])

    exe = ffmpeg_exe()
    print("ffmpeg:", exe)
    version = subprocess.run([exe, "-version"], capture_output=True, text=True).stdout
    print("ffmpeg version line:", version.splitlines()[0][:80] if version else "NONE")

    mp3 = os.path.join(OUT, "_probe_edge.mp3")
    wav = os.path.join(OUT, "_probe_edge.wav")

    try:
        asyncio.run(edge_tts_to_mp3(SENTENCE, mp3))
        print("edge-tts mp3 bytes:", os.path.getsize(mp3))
        mp3_to_wav(mp3, wav)
        print("edge-tts duration:", wav_duration(wav), "s")
        print("EDGE_TTS=OK")
    except Exception as error:
        print("EDGE_TTS=FAIL", type(error).__name__, str(error)[:200])

    sapi_wav = os.path.join(OUT, "_probe_sapi.wav")
    try:
        sapi_to_wav(SENTENCE, sapi_wav)
        print("sapi duration:", wav_duration(sapi_wav), "s")
        print("SAPI=OK")
    except Exception as error:
        print("SAPI=FAIL", type(error).__name__, str(error)[:200])


if __name__ == "__main__":
    main()
