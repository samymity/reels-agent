# reels-agent

Turns a short spiritual/philosophical story into a finished Instagram Reel (MP4, 9:16, 30–60 s).

```
Topic → Script → hook check → [Voice → Captions] + [Visuals + Music] → Edit → Review → Publish
```

Each reel folder is the shared state. Every step reads from it and writes back to it, so any step can be re-run on its own.

```
reels/NNN-slug/
├── raw/          story.md, notes.md          (committed)
├── processing/   voice.mp3, captions.srt, clips/   (gitignored)
└── output/       final.mp4                   (gitignored)
```

## Status (v0)

| Step     | Module               | Tool        | Status |
|----------|----------------------|-------------|--------|
| Voice    | `pipeline.voice`     | Edge-TTS    | ✅ also writes rough `captions.srt` |
| Captions | `pipeline.captions`  | Whisper     | later (word-level timing) |
| Visuals  | `pipeline.visuals`   | Pexels API  | later; for now drop a clip in `processing/clips/` |
| Edit     | `pipeline.edit`      | FFmpeg      | ✅ 1080x1920, burned captions, optional music |
| Script   | `pipeline.script`    | Claude      | v2 |
| Publish  | `pipeline.publish`   | IG Graph API| v3 |

## Setup (Mac)

### 1. FFmpeg with subtitle support

The default Homebrew `ffmpeg` is built **without libass**, so it can't burn captions. Install the full build:

```bash
brew install ffmpeg-full
ffmpeg -hide_banner -filters | grep subtitles   # must print a line
```

If `ffmpeg` still points to the old build, either `brew unlink ffmpeg && brew link ffmpeg-full`, or set the full path in `config.yaml` → `edit.ffmpeg_bin` (find it with `brew --prefix ffmpeg-full`).

### 2. Python venv

Python 3.10+ (`brew install python` if needed).

```bash
cd reels-agent
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

`venv` is Python's per-project dependency sandbox, like a project-local Maven repo. Activate it in every new terminal.

### 3. Config and keys

```bash
cp config.example.yaml config.yaml   # voice, sizes, flags
cp .env.example .env                 # API keys (none needed for v0)
```

| Key | Needed for | Where |
|-----|------------|-------|
| `PEXELS_API_KEY` | stock clips (later) | pexels.com/api, free |
| `ANTHROPIC_API_KEY` | script writing (v2) | console.anthropic.com |
| `ELEVENLABS_API_KEY` | paid voice, only with `flags.use_elevenlabs` | elevenlabs.io |

Both `config.yaml` and `.env` are gitignored.

## Make a reel by hand (v0)

```bash
# 1. Voice: raw/story.md → processing/voice.mp3 + processing/captions.srt
python -m pipeline.voice reels/001-sample

# 2. (optional) put a vertical stock clip in reels/001-sample/processing/clips/
#    and a track in assets/music/. Without a clip, a calm dark background is used.

# 3. Edit: → output/final.mp4
python -m pipeline.edit reels/001-sample
open reels/001-sample/output/final.mp4
```

## Writing a story

See `prompts/style-guide.md`. `story.md` needs a `## Narration` section: only that text is spoken and captioned. Everything else (title, notes, visuals ideas) is for you.

New reel: copy `reels/001-sample/raw/` to `reels/002-your-slug/raw/` and edit.

## Rules

- Never commit media (mp3, mp4, wav, clips) or secrets (`.env`, keys). `.gitignore` enforces it.
- Original stories only. Ancient texts (Shiv Sutra, Upanishads) are fine to draw from; never copy copyrighted text or recordings.
- Free tools by default. Paid tools only behind a flag in `config.yaml`.
