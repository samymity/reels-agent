"""Voice step (v0): raw/story.md → processing/voice.mp3 + processing/captions.srt

Uses Edge-TTS (free Microsoft neural voices). Edge-TTS reports where each sentence
starts and ends, so we also write a first-pass captions.srt, split into short chunks.
The later Whisper captions step will replace it with word-accurate timing.

    python -m pipeline.voice reels/001-sample
"""

from __future__ import annotations

import asyncio
import sys

from pipeline.common import Cue, Reel, StepError, load_config, log, read_narration, reel_from_args, run_step, write_srt

TICKS_PER_SECOND = 10_000_000  # Edge-TTS offsets are in 100-nanosecond units


async def synthesize(text: str, voice_cfg: dict, reel: Reel) -> list[Cue]:
    """Stream audio to voice.mp3, return one Cue per spoken sentence."""
    try:
        import edge_tts
    except ImportError as err:
        raise StepError("edge-tts is not installed. Fix: pip install -r requirements.txt") from err

    communicate = edge_tts.Communicate(
        text,
        voice_cfg["name"],
        rate=voice_cfg.get("rate", "+0%"),
        pitch=voice_cfg.get("pitch", "+0Hz"),
        boundary="SentenceBoundary",
    )
    sentences: list[Cue] = []
    try:
        with reel.voice.open("wb") as audio:
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    audio.write(chunk["data"])
                elif chunk["type"] == "SentenceBoundary":
                    start = chunk["offset"] / TICKS_PER_SECOND
                    end = start + chunk["duration"] / TICKS_PER_SECOND
                    sentences.append(Cue(start, end, chunk["text"]))
    except edge_tts.exceptions.NoAudioReceived as err:
        raise StepError(
            f"Edge-TTS returned no audio for voice '{voice_cfg['name']}'. "
            "Fix: check the voice name (edge-tts --list-voices | grep hi-IN)."
        ) from err
    except Exception as err:  # network errors come in many shapes (aiohttp, websockets)
        raise StepError(
            f"Edge-TTS failed: {type(err).__name__}: {err}. "
            "It needs internet access to speech.platform.bing.com. Fix: check your connection/VPN and retry; "
            "if it persists, upgrade: pip install -U edge-tts"
        ) from err
    return sentences


def split_into_chunks(sentences: list[Cue], max_words: int) -> list[Cue]:
    """Split each sentence into ≤max_words chunks; share its time by character length."""
    chunks: list[Cue] = []
    for sentence in sentences:
        words = sentence.text.split()
        if not words:
            continue
        groups = [" ".join(words[i:i + max_words]) for i in range(0, len(words), max_words)]
        total_chars = sum(len(g) for g in groups)
        cursor = sentence.start
        for group in groups:
            length = (sentence.end - sentence.start) * len(group) / total_chars
            chunks.append(Cue(cursor, cursor + length, group))
            cursor += length
    return chunks


def main() -> None:
    reel = reel_from_args(sys.argv, "python -m pipeline.voice reels/NNN-slug")
    config = load_config()
    voice_cfg = config["voice"]

    if voice_cfg.get("provider", "edge") != "edge":
        raise StepError(f"voice provider '{voice_cfg['provider']}' is not built yet in v0. Fix: set voice.provider: edge")

    text = read_narration(reel.story)
    words = len(text.split())
    log("voice", f"{words} words, voice={voice_cfg['name']} rate={voice_cfg.get('rate')}")
    if not 100 <= words <= 170:
        log("voice", "warning: style guide aims for 120–150 words (~45 s)")

    reel.processing.mkdir(parents=True, exist_ok=True)
    sentences = asyncio.run(synthesize(text, voice_cfg, reel))
    if not sentences:
        raise StepError("Edge-TTS gave audio but no sentence timings, so no captions. Fix: pip install -U edge-tts")

    cues = split_into_chunks(sentences, int(config["captions"]["max_words_per_line"]))
    write_srt(cues, reel.captions_srt)

    log("voice", f"wrote {reel.voice.relative_to(reel.root)} (~{sentences[-1].end:.1f}s)")
    log("voice", f"wrote {reel.captions_srt.relative_to(reel.root)} ({len(cues)} cues)")


if __name__ == "__main__":
    run_step(main)
