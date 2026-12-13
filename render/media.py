"""Audio (TTS), video encoding and the end-to-end reel render pipeline.

Rendering is entirely local: Pillow draws frames, ffmpeg (shipped inside the
``imageio-ffmpeg`` wheel) encodes H.264 + AAC into a real MP4. No browser, no
screenshots, no HTML animation is ever treated as a video.
"""

import asyncio
import os
import re
import shutil
import subprocess
import wave

from PIL import Image

import config
import store
from render import gfx, scene as scene_module

SAMPLE_RATE = config.TTS_SAMPLE_RATE


def _remove_if_exists(path):
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


# --------------------------------------------------------------------- ffmpeg
def ffmpeg_exe():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        found = shutil.which("ffmpeg")
        if not found:
            raise RuntimeError(
                "ffmpeg is not available. Install imageio-ffmpeg (pip install imageio-ffmpeg)."
            )
        return found


def run_ffmpeg(args):
    result = subprocess.run([ffmpeg_exe(), "-y", "-loglevel", "error"] + args,
                            capture_output=True)
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", "replace")[-600:]
        raise RuntimeError(f"ffmpeg failed: {message}")
    return result


def probe_duration(path):
    """Duration in seconds, read back from the encoded file (not assumed)."""
    result = subprocess.run([ffmpeg_exe(), "-i", path, "-f", "null", "-"],
                            capture_output=True)
    text = result.stderr.decode("utf-8", "replace")
    matches = re.findall(r"time=(\d+):(\d+):(\d+\.\d+)", text)
    if not matches:
        return 0.0
    hours, minutes, seconds = matches[-1]
    return round(int(hours) * 3600 + int(minutes) * 60 + float(seconds), 2)


# ------------------------------------------------------------------------ tts
def _edge_tts_to_mp3(text, path):
    import edge_tts

    async def _speak():
        communicate = edge_tts.Communicate(text, config.TTS_VOICE, rate=config.TTS_RATE)
        await communicate.save(path)

    asyncio.run(_speak())


def _sapi_to_wav(text, path):
    safe_text = text.replace("'", "''")
    script = (
        "Add-Type -AssemblyName System.Speech;"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        "$s.Rate = 1;"
        f"$s.SetOutputToWaveFile('{path}');"
        f"$s.Speak('{safe_text}');"
        "$s.Dispose()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", script],
                   check=True, capture_output=True)


def normalize_wav(source, target):
    """Convert any audio file to 24 kHz mono 16-bit PCM."""
    run_ffmpeg(["-i", source, "-ar", str(SAMPLE_RATE), "-ac", "1",
                "-acodec", "pcm_s16le", target])
    with wave.open(target, "rb") as handle:
        return handle.getnframes() / float(handle.getframerate())


def synthesize(text, work_dir, name):
    """Return (wav_path, duration, engine). Falls back to Windows SAPI offline."""
    os.makedirs(work_dir, exist_ok=True)
    text = gfx.sanitize(text)
    if not text:
        return None, 0.0, "none"

    target = os.path.join(work_dir, f"{name}.wav")

    if config.TTS_ENABLED:
        mp3 = os.path.join(work_dir, f"{name}.mp3")
        try:
            _edge_tts_to_mp3(text, mp3)
            duration = normalize_wav(mp3, target)
            os.remove(mp3)
            if duration > 0.2:
                return target, duration, "edge"
        except Exception as error:
            print(f"[AREEL TTS] edge-tts failed ({type(error).__name__}), using SAPI")

        raw = os.path.join(work_dir, f"{name}_sapi.wav")
        try:
            _sapi_to_wav(text, raw)
            duration = normalize_wav(raw, target)
            os.remove(raw)
            if duration > 0.2:
                return target, duration, "sapi"
        except Exception as error:
            print(f"[AREEL TTS] SAPI failed ({type(error).__name__})")

    return None, 0.0, "none"


def estimate_duration(text):
    words = max(1, len(str(text or "").split()))
    return max(1.8, words * 0.42 + 0.45)


# ---------------------------------------------------------------------- audio
def read_pcm(path):
    with wave.open(path, "rb") as handle:
        if handle.getframerate() != SAMPLE_RATE or handle.getnchannels() != 1:
            raise ValueError("Unexpected wav format")
        return handle.readframes(handle.getnframes())


def write_audio_track(parts, target):
    """``parts`` is a list of (wav_path_or_None, lead, pad) per scene."""
    silence_cache = {}

    def silence(seconds):
        frames = int(SAMPLE_RATE * seconds)
        key = frames
        if key not in silence_cache:
            silence_cache[key] = b"\x00\x00" * frames
        return silence_cache[key]

    with wave.open(target, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        for wav_path, lead, pad in parts:
            out.writeframes(silence(lead))
            if wav_path:
                out.writeframes(read_pcm(wav_path))
            out.writeframes(silence(pad))

    return probe_wav_duration(target)


def probe_wav_duration(path):
    with wave.open(path, "rb") as handle:
        return round(handle.getnframes() / float(handle.getframerate()), 3)


# --------------------------------------------------------------------- encode
def encode_video(frames, audio_path, out_path, total_frames, progress=None):
    command = [
        ffmpeg_exe(), "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{config.VIDEO_W}x{config.VIDEO_H}", "-r", str(config.FPS),
        "-i", "pipe:0",
    ]
    if audio_path and os.path.exists(audio_path):
        command += ["-i", audio_path, "-c:a", "aac", "-b:a", "160k",
                    "-ar", "44100", "-ac", "2"]
    command += [
        "-c:v", "libx264", "-preset", config.PRESET, "-crf", str(config.CRF),
        "-pix_fmt", "yuv420p", "-g", str(config.FPS * 2),
        "-movflags", "+faststart", "-shortest", out_path,
    ]

    process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    written = 0
    try:
        for frame in frames:
            process.stdin.write(frame.tobytes())
            written += 1
            if progress and written % 15 == 0:
                progress(written, total_frames)
    finally:
        if process.stdin:
            process.stdin.close()
        error = process.stderr.read().decode("utf-8", "replace") if process.stderr else ""
        code = process.wait()

    if code != 0:
        raise RuntimeError(f"Encoding failed: {error[-600:]}")
    if written != total_frames:
        raise RuntimeError(f"Frame count mismatch: wrote {written} of {total_frames}")
    return out_path


def make_poster(video_path, poster_path, at=1.4):
    run_ffmpeg(["-ss", str(at), "-i", video_path, "-frames:v", "1", "-q:v", "3", poster_path])


# ------------------------------------------------------------------- pipeline
def plan_scenes(reel, work_dir, document_id, progress=None):
    """Synthesize narration and compute an audio-accurate timeline."""
    beats = reel.get("beats") or []
    parts, durations, engines = [], [], []

    for index, beat in enumerate(beats):
        narration = beat.get("narration") or beat.get("caption") or ""
        wav_path, speech, engine = synthesize(
            narration, work_dir, f"{document_id}-{index:02d}"
        )
        if not wav_path:
            speech = estimate_duration(narration)
            engine = "silent"

        duration = max(config.SCENE_MIN, config.SCENE_LEAD + speech + config.SCENE_PAD)
        parts.append((wav_path, config.SCENE_LEAD, duration - config.SCENE_LEAD - speech))
        durations.append(round(duration, 3))
        engines.append(engine)

        if progress:
            progress(("tts", index + 1, len(beats)))

    return parts, durations, engines


def render_reel(reel, document_id, progress=None):
    """Render one reel to MP4 and return its metadata. Fully cache-aware."""
    paths = store.reel_paths(document_id, reel)
    if store.media_ready(document_id, reel):
        meta = store.read_json(paths["meta"], {}) or {}
        meta["cached"] = True
        return meta

    work_dir = os.path.join(config.TEMP_DIR, document_id, paths["hash"])
    os.makedirs(work_dir, exist_ok=True)

    palette = gfx.palette_for(reel.get("title"), reel.get("accent"))
    beats = reel.get("beats") or []

    if progress:
        progress(("audio", 0, len(beats)))

    parts, durations, engines = plan_scenes(reel, work_dir, document_id, progress)

    audio_path = paths["audio"]
    audio_duration = write_audio_track(parts, audio_path)

    backdrop = scene_module.Backdrop(palette)
    chrome = scene_module.ReelChrome(reel, palette, len(beats))

    scenes = [
        scene_module.Scene(beat, palette, backdrop, chrome, index, len(beats), durations[index])
        for index, beat in enumerate(beats)
    ]

    # Per-scene frame counts are the single source of truth: rounding each
    # scene and then summing can differ from rounding the total by one frame.
    scene_frames = [max(1, int(round(value * config.FPS))) for value in durations]
    total_frames = sum(scene_frames)
    if progress:
        progress(("video", 0, total_frames))

    def frames():
        previous_last = None
        elapsed = 0.0
        for index, current in enumerate(scenes):
            count = scene_frames[index]
            for frame_index in range(count):
                local_time = frame_index / config.FPS
                image = current.frame(local_time, elapsed + local_time)

                if previous_last is not None and local_time < config.TRANSITION:
                    amount = gfx.ease_in_out(local_time / config.TRANSITION)
                    image = Image.blend(previous_last, image, amount)

                previous_last = image
                yield image
            elapsed += durations[index]

    # Encode to a temporary suffix and swap in atomically. Without this an
    # interrupted encode leaves a truncated MP4 at the canonical path that the
    # feed would treat as playable.
    video_tmp = paths["video"] + ".tmp.mp4"
    try:
        encode_video(frames(), audio_path, video_tmp, total_frames,
                     progress=(lambda done, total: progress(("video", done, total))) if progress else None)
        os.replace(video_tmp, paths["video"])
    except BaseException:
        _remove_if_exists(video_tmp)
        raise

    make_poster(paths["video"], paths["poster"])

    actual = probe_duration(paths["video"])
    meta = {
        "hash": paths["hash"],
        "document_id": document_id,
        "title": reel.get("title"),
        "duration": actual,
        "planned_duration": round(sum(durations), 2),
        "audio_duration": audio_duration,
        "fps": config.FPS,
        "size": [config.VIDEO_W, config.VIDEO_H],
        "frames": total_frames,
        "scene_durations": durations,
        "narration_engines": engines,
        "has_audio": any(engine != "silent" for engine in engines),
        "bytes": os.path.getsize(paths["video"]),
        "style_version": config.STYLE_VERSION,
    }
    store.write_json(paths["meta"], meta)

    shutil.rmtree(work_dir, ignore_errors=True)
    return meta
