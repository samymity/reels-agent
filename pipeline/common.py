"""Shared helpers: config, reel folder paths, story parsing, SRT read/write."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent


class StepError(Exception):
    """A pipeline step failed. Message says which tool failed, why, and the fix."""


# ---------- config ----------

def _deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config() -> dict:
    """config.example.yaml gives defaults; config.yaml (gitignored) overrides them."""
    example = REPO_ROOT / "config.example.yaml"
    real = REPO_ROOT / "config.yaml"
    config = yaml.safe_load(example.read_text(encoding="utf-8")) or {}
    if real.exists():
        config = _deep_merge(config, yaml.safe_load(real.read_text(encoding="utf-8")) or {})
    else:
        log("config", "config.yaml not found, using config.example.yaml defaults")
    return config


def load_env() -> None:
    """Load .env if python-dotenv is installed. Silent if not."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(REPO_ROOT / ".env")


# ---------- reel folder ----------

@dataclass(frozen=True)
class Reel:
    root: Path

    @property
    def raw(self) -> Path:
        return self.root / "raw"

    @property
    def processing(self) -> Path:
        return self.root / "processing"

    @property
    def output(self) -> Path:
        return self.root / "output"

    @property
    def story(self) -> Path:
        return self.raw / "story.md"

    @property
    def voice(self) -> Path:
        return self.processing / "voice.mp3"

    @property
    def captions_srt(self) -> Path:
        return self.processing / "captions.srt"

    @property
    def captions_ass(self) -> Path:
        return self.processing / "captions.ass"

    @property
    def clips(self) -> Path:
        return self.processing / "clips"

    @property
    def final(self) -> Path:
        return self.output / "final.mp4"


def reel_from_args(argv: list[str], usage: str) -> Reel:
    if len(argv) != 2:
        print(f"usage: {usage}", file=sys.stderr)
        sys.exit(2)
    root = Path(argv[1]).resolve()
    if not root.is_dir():
        raise StepError(f"reel folder not found: {argv[1]}")
    return Reel(root)


# ---------- story.md ----------

def read_narration(story_path: Path) -> str:
    """Return the text under '## Narration' (up to the next '## ' heading)."""
    if not story_path.exists():
        raise StepError(f"story not found: {story_path}")
    text = story_path.read_text(encoding="utf-8")
    match = re.search(r"^##\s+Narration\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S)
    if not match or not match.group(1).strip():
        raise StepError(
            f"{story_path} has no '## Narration' section. "
            "Fix: add one; only that text is spoken (see prompts/style-guide.md)."
        )
    paragraphs = [" ".join(p.split()) for p in match.group(1).strip().split("\n\n")]
    return "\n\n".join(p for p in paragraphs if p)


# ---------- SRT ----------

@dataclass
class Cue:
    start: float  # seconds
    end: float
    text: str


def _fmt_srt_time(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def _parse_srt_time(value: str) -> float:
    h, m, rest = value.strip().split(":")
    s, ms = rest.replace(".", ",").split(",")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def write_srt(cues: list[Cue], path: Path) -> None:
    blocks = [
        f"{i}\n{_fmt_srt_time(c.start)} --> {_fmt_srt_time(c.end)}\n{c.text}\n"
        for i, c in enumerate(cues, start=1)
    ]
    path.write_text("\n".join(blocks), encoding="utf-8")


def read_srt(path: Path) -> list[Cue]:
    cues = []
    for block in re.split(r"\n\s*\n", path.read_text(encoding="utf-8").strip()):
        lines = block.strip().splitlines()
        if len(lines) < 3 or "-->" not in lines[1]:
            continue
        start, end = lines[1].split("-->")
        cues.append(Cue(_parse_srt_time(start), _parse_srt_time(end), " ".join(lines[2:])))
    return cues


def log(step: str, message: str) -> None:
    print(f"[{step}] {message}", flush=True)


def run_step(main) -> None:
    """Run a module's main(); turn StepError into a clean message + exit code 1."""
    try:
        main()
    except StepError as err:
        print(f"\nFAILED: {err}", file=sys.stderr)
        sys.exit(1)
