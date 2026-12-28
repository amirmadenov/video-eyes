---
name: video-eyes
description: Watch and understand video files (mp4, mov, webm, mkv, screen recordings, bug repro videos, tutorials) by extracting timestamped keyframes, contact sheets and subtitles, then viewing them as images. Use when the user gives a video or asks what happens in a video, to find a moment, read on-screen text/code, or debug a UI from a screen recording.
---

# video-eyes

Inspect video files using `ffmpeg` and your built-in image viewer. You cannot hear audio directly except through `subs`.

## Requirements

- `python` (3.10+) and `ffmpeg` / `ffprobe` on `PATH`
- Optional: `yt-dlp` for URL inputs, `faster-whisper` or `openai-whisper` for offline speech transcription when no subtitle track exists

## Workflow

1. **Probe metadata first:**
   ```bash
   python <skill_dir>/scripts/video_eyes.py probe "<video>"
   ```
2. **Generate an overview** (scene-change keyframes + labeled contact sheets):
   ```bash
   python <skill_dir>/scripts/video_eyes.py overview "<video>"
   ```
3. **Open the contact sheets** listed in the output using your image tool (Codex: `view_image`; Claude Code / Antigravity: read the image file). View contact sheets first, not individual frames.
4. **Zoom into interesting intervals** when you need frame-by-frame motion or missed details:
   ```bash
   python <skill_dir>/scripts/video_eyes.py zoom "<video>" --start 00:12 --end 00:20 --fps 2
   ```
5. **Extract a native-resolution frame** when you need to read small UI labels, terminal output, or code:
   ```bash
   python <skill_dir>/scripts/video_eyes.py frame "<video>" --at 00:14.5 --width 0
   ```
6. **Check speech / dialogue** if audio matters:
   ```bash
   python <skill_dir>/scripts/video_eyes.py subs "<video>"
   ```
7. **Answer the user** citing exact timestamps like `[00:14]` or `[01:22.5]`.

## Image Budget Rules

- Start with **at most 3 contact sheets** (default `--max-frames 24` with `3x3` gives up to 3 sheets).
- Never open every extracted frame in `frames/` one by one; scan contact sheets first.
- For long videos, keep `--max-frames` modest and use `zoom` on relevant windows instead of raising `--max-frames` across the whole file.
