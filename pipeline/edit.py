"""Edit step (v0): voice + captions + stock clip (+ music) → output/final.mp4

Inputs (all in the reel folder):
    processing/voice.mp3       required  (from pipeline.voice)
    processing/captions.srt    optional  burned in if present
    processing/clips/*.mp4     optional  first clip (alphabetical), looped and cropped to 9:16;
                                         without one, a calm dark background is used
    assets/music/*             optional  mixed quietly under the voice

Output:
    processing/captions.ass    styled captions for 1080x1920 (regenerated each run)
    output/final.mp4           H.264 + AAC, 1080x1920, ready for Instagram

    python -m pipeline.edit reels/001-sample
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from pipeline.common import REPO_ROOT, Cue, Reel, StepError, load_config, log, read_srt, reel_from_args, run_step

VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm"}
AUDIO_EXTS = {".mp3", ".m4a", ".wav", ".aac", ".ogg"}
BACKGROUND_COLOR = "0x0b0d17"  # deep night blue


# ---------- tool checks ----------

def check_ffmpeg(ffmpeg: str) -> str:
    path = shutil.which(ffmpeg)
    if not path:
        raise StepError(f"FFmpeg not found ('{ffmpeg}'). Fix: brew install ffmpeg-full")
    filters = subprocess.run([path, "-hide_banner", "-filters"], capture_output=True, text=True).stdout
    if " ass " not in filters:
        raise StepError(
            "FFmpeg was built without libass, so it can't burn captions. "
            "Fix: brew install ffmpeg-full, then set edit.ffmpeg_bin in config.yaml to "
            "$(brew --prefix ffmpeg-full)/bin/ffmpeg"
        )
    return path


def probe_duration(ffmpeg_path: str, media: Path) -> float:
    ffprobe = str(Path(ffmpeg_path).with_name("ffprobe"))
    if not Path(ffprobe).exists():
        ffprobe = shutil.which("ffprobe") or "ffprobe"
    result = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(media)],
        capture_output=True, text=True,
    )
    try:
        return float(result.stdout.strip())
    except ValueError as err:
        raise StepError(f"ffprobe couldn't read {media.name}: {result.stderr.strip()[-300:]}") from err


# ---------- inputs ----------

def first_file(folder: Path, exts: set[str]) -> Path | None:
    if not folder.is_dir():
        return None
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in exts)
    return files[0] if files else None


def pick_music(edit_cfg: dict) -> Path | None:
    choice = str(edit_cfg.get("music_file") or "").strip()
    if choice.lower() == "none":
        return None
    if choice:
        path = Path(choice) if Path(choice).is_absolute() else REPO_ROOT / choice
        if not path.exists():
            raise StepError(f"edit.music_file not found: {choice}")
        return path
    return first_file(REPO_ROOT / "assets" / "music", AUDIO_EXTS)


# ---------- captions: SRT → ASS styled for 1080x1920 ----------

def _ass_time(seconds: float) -> str:
    cs = int(round(seconds * 100))
    h, cs = divmod(cs, 360_000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02}:{s:02}.{cs:02}"


def write_ass(cues: list[Cue], path: Path, video_cfg: dict, edit_cfg: dict) -> None:
    """ASS lets us set the canvas to 1080x1920 so font size and margins are in real pixels."""
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {video_cfg['width']}
PlayResY: {video_cfg['height']}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{edit_cfg['font']},{edit_cfg['font_size']},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,5,2,2,80,80,{edit_cfg['caption_margin_bottom']},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [
        f"Dialogue: 0,{_ass_time(c.start)},{_ass_time(c.end)},Caption,,0,0,0,,{c.text.replace(chr(10), ' ')}"
        for c in cues
    ]
    path.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")


# ---------- ffmpeg command ----------

def build_command(ffmpeg: str, reel: Reel, clip: Path | None, music: Path | None,
                  has_captions: bool, duration: float, config: dict) -> list[str]:
    video_cfg, edit_cfg = config["video"], config["edit"]
    w, h, fps = video_cfg["width"], video_cfg["height"], video_cfg["fps"]
    fade_out_at = max(duration - 1.0, 0)

    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-stats"]

    # input 0: background video
    if clip:
        cmd += ["-stream_loop", "-1", "-i", str(clip)]
    else:
        cmd += ["-f", "lavfi", "-i", f"color=c={BACKGROUND_COLOR}:s={w}x{h}:r={fps}"]
    # input 1: voice
    cmd += ["-i", str(reel.voice)]
    # input 2: music (optional)
    if music:
        cmd += ["-stream_loop", "-1", "-i", str(music)]

    video = (
        f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,fps={fps},"
        f"eq=brightness=-0.06"  # slightly darker so white captions pop
    )
    if has_captions:
        video += f",ass={reel.captions_ass.name}"  # relative: ffmpeg runs with cwd=processing/
    video += f",fade=t=in:d=0.6,fade=t=out:st={fade_out_at:.2f}:d=1[v]"

    voice = "[1:a]aresample=48000,apad[voice]"
    if music:
        audio = (
            f"{voice};[2:a]aresample=48000,volume={edit_cfg['music_volume']}[music];"
            f"[voice][music]amix=inputs=2:duration=first:normalize=0,"
            f"afade=t=out:st={fade_out_at:.2f}:d=1[a]"
        )
    else:
        audio = f"{voice};[voice]afade=t=out:st={fade_out_at:.2f}:d=1[a]"

    cmd += [
        "-filter_complex", f"{video};{audio}",
        "-map", "[v]", "-map", "[a]",
        "-t", f"{duration:.2f}",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        str(reel.final),
    ]
    return cmd


def main() -> None:
    reel = reel_from_args(sys.argv, "python -m pipeline.edit reels/NNN-slug")
    config = load_config()
    video_cfg, edit_cfg = config["video"], config["edit"]
    ffmpeg = check_ffmpeg(edit_cfg.get("ffmpeg_bin", "ffmpeg"))

    if not reel.voice.exists():
        raise StepError(f"{reel.voice.relative_to(reel.root)} missing. Fix: python -m pipeline.voice {reel.root.name}")

    voice_seconds = probe_duration(ffmpeg, reel.voice)
    duration = voice_seconds + float(video_cfg["tail_seconds"])
    if not video_cfg["min_seconds"] <= duration <= video_cfg["max_seconds"]:
        log("edit", f"warning: {duration:.1f}s is outside {video_cfg['min_seconds']}–{video_cfg['max_seconds']}s; "
                    "trim or extend the story")

    clip = first_file(reel.clips, VIDEO_EXTS)
    music = pick_music(edit_cfg)

    has_captions = reel.captions_srt.exists()
    if has_captions:
        write_ass(read_srt(reel.captions_srt), reel.captions_ass, video_cfg, edit_cfg)

    log("edit", f"voice {voice_seconds:.1f}s → video {duration:.1f}s")
    log("edit", f"clip:     {clip.name if clip else 'none (dark background)'}")
    log("edit", f"music:    {music.name if music else 'none'}")
    log("edit", f"captions: {'yes, font ' + edit_cfg['font'] if has_captions else 'none'}")

    reel.output.mkdir(parents=True, exist_ok=True)
    cmd = build_command(ffmpeg, reel, clip, music, has_captions, duration, config)
    result = subprocess.run(cmd, cwd=reel.processing, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        raise StepError(
            f"FFmpeg failed (exit {result.returncode}):\n{result.stderr.strip()[-1500:]}\n"
            "Fix: check the clip/music file plays, and that the caption font is installed."
        )
    size_mb = reel.final.stat().st_size / 1_000_000
    log("edit", f"wrote {reel.final.relative_to(reel.root)} ({size_mb:.1f} MB)")


if __name__ == "__main__":
    run_step(main)
