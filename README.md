# video-eyes

Give Codex, Claude Code and other AI agents eyes for video.

![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)
![Dependencies: 0](https://img.shields.io/badge/dependencies-0-brightgreen.svg)
![Works with: Codex | Claude Code | Gemini CLI](https://img.shields.io/badge/works%20with-Codex%20%7C%20Claude%20Code%20%7C%20Gemini%20CLI-purple.svg)

`video-eyes` turns local video files (`.mp4`, `.mov`, `.mkv`, `.webm`, screen recordings, bug repros, tutorials) into timestamped keyframes, labeled contact sheets, and subtitles/transcripts — using only Python's standard library and `ffmpeg`.

## Demo

![video-eyes contact sheet](docs/demo-sheet.jpg)

> **User:** Watch `bug.mp4` — when does login break?
>
> **Agent:** At `[00:06]` the app throws `TypeError: Cannot read properties of undefined (reading 'token')` at `LoginForm.tsx:42`; at `[00:09]` `npm test` reports `1 failed, 23 passed`.

## How it works

1. **`probe`** — inspects duration, resolution, fps, audio, and subtitle tracks via `ffprobe`.
2. **`overview`** — detects scene changes with `ffmpeg`, burns `#N MM:SS.d` timestamps onto keyframes, and packs them into `3x3` contact sheets so the agent views the whole timeline in 1–3 images (`view_image` in Codex, file read in Claude Code).
3. **`zoom` / `frame` / `subs`** — dives into a narrow time range at higher fps (`zoom`), pulls a native-resolution frame (`frame --width 0`) to read small stack traces or code, or extracts `.srt` subtitles (`subs`, with optional offline Whisper support).

## Why?

Coding agents are great with screenshots, yet blind to `.mp4` and `.mov` screen recordings. `video-eyes` keeps things simple:
- **Zero Python dependencies** — single-file script (`scripts/video_eyes.py`), standard library only
- **Local & offline** — runs `ffmpeg` / `ffprobe` on your machine; never uploads private recordings anywhere
- **Token-budget friendly** — starts with compact contact sheets instead of flooding context with dozens of raw frames
- **Cross-agent `SKILL.md`** — follows the open Agent Skills format

## Requirements

- **Python 3.10+**
- **FFmpeg & FFprobe** on `PATH`:
  - Windows: `winget install Gyan.FFmpeg`
  - macOS: `brew install ffmpeg`
  - Linux (Debian/Ubuntu): `sudo apt install ffmpeg`
- Optional:
  - `yt-dlp` on `PATH` for `http(s)://` URL inputs
  - `faster-whisper` or `openai-whisper` for offline speech transcription when a video has no subtitle track

## Installation

### GPT Codex

- **Windows (PowerShell):**
  ```powershell
  git clone https://github.com/amirmadenov/video-eyes "$env:USERPROFILE\.codex\skills\video-eyes"
  ```
- **macOS / Linux:**
  ```bash
  git clone https://github.com/amirmadenov/video-eyes ~/.codex/skills/video-eyes
  ```

Restart Codex, then ask: *"Watch `bug_repro.mp4` and tell me what broke and when."*

### Claude Code

```bash
git clone https://github.com/amirmadenov/video-eyes ~/.claude/skills/video-eyes
```

### Antigravity / other SKILL.md agents

- **Antigravity (global):** clone into `~/.gemini/config/skills/video-eyes` (or `.agents/skills/video-eyes` per workspace).
- **Gemini CLI / other agents:** clone into your agent's skills directory.

## CLI Usage

```bash
# 1. Inspect metadata
python scripts/video_eyes.py probe recording.mp4

# 2. Scene-detect keyframes + labeled 3x3 contact sheets
python scripts/video_eyes.py overview recording.mp4

# 3. Zoom into a specific window at 2 fps
python scripts/video_eyes.py zoom recording.mp4 --start 00:12 --end 00:20 --fps 2

# 4. Pull a native-resolution frame (best for reading code/terminal/UI text)
python scripts/video_eyes.py frame recording.mp4 --at 00:14.5 --width 0

# 5. Extract embedded subtitles (or transcribe with local Whisper if installed)
python scripts/video_eyes.py subs recording.mp4
```

All outputs are saved to `<video_stem>_eyes/` (override with `--out DIR`) along with `report.json` and a compact Markdown summary printed to stdout.

## Running Tests

```bash
python -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).

Star the repo if it saved you a video upload ⭐
