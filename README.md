# video-eyes

Give **GPT Codex**, **Claude Code**, **Antigravity**, and **Gemini CLI** eyes for video files.

`video-eyes` turns any local video (screen recordings, bug repros, demos, tutorials) into timestamped keyframes, labeled contact sheets, and subtitles/transcripts — using only Python's standard library and `ffmpeg`. The coding agent inspects the contact sheets with its built-in image viewer (`view_image` in Codex, file reader in Claude Code), then zooms into specific seconds or pulls native-resolution frames to read small text or UI details.

## Why?

Coding agents are great with screenshots, yet blind to `.mp4` and `.mov` screen recordings. Instead of wiring heavy cloud APIs or Python ML packages, `video-eyes` is:
- **Zero Python dependencies** — single-file script (`scripts/video_eyes.py`), standard library only
- **Local & offline** — runs `ffmpeg` / `ffprobe` locally; never uploads your screen recordings anywhere
- **Token-budget friendly** — starts with compact `3x3` contact sheets and only zooms into windows or full-res frames when needed
- **Cross-agent `SKILL.md`** — works anywhere the Agent Skills standard is supported

## Demo

> *Coming soon: add a screenshot or GIF of an overview contact sheet + Codex answering a UI bug question with exact `[MM:SS]` timestamps.*

## Requirements

- **Python 3.10+**
- **FFmpeg & FFprobe** on `PATH`:
  - Windows: `winget install Gyan.FFmpeg`
  - macOS: `brew install ffmpeg`
  - Linux (Debian/Ubuntu): `sudo apt install ffmpeg`
- Optional:
  - `yt-dlp` on `PATH` for `http(s)://` URLs
  - `faster-whisper` or `openai-whisper` for offline speech transcription when a video has no subtitle track

## Installation

### GPT Codex

Copy this repository folder into your Codex skills directory:

- **Windows (PowerShell):**
  ```powershell
  Copy-Item -Recurse -Force . "$env:USERPROFILE\.codex\skills\video-eyes"
  ```
- **macOS / Linux:**
  ```bash
  mkdir -p ~/.codex/skills && cp -r . ~/.codex/skills/video-eyes
  ```

Restart Codex, then ask: *"Watch `bug_repro.mp4` and tell me what broke and when."*

### Claude Code / Gemini CLI / Antigravity

Copy the folder into your agent's skills directory (e.g. `~/.claude/skills/video-eyes` or `~/.gemini/antigravity/skills/video-eyes`).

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
