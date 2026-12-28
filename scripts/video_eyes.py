#!/usr/bin/env python3
"""video-eyes: Let AI coding agents inspect videos via timestamped frames, contact sheets, and subtitles."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

EXIT_OK = 0
EXIT_BAD_ARGS = 2
EXIT_TOOL_ERROR = 3

FONT_CANDIDATES = [
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/consola.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
]

PTS_TIME_RE = re.compile(r"pts_time:([0-9]+(?:\.[0-9]+)?)")
SRT_TIME_RE = re.compile(
    r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
)


class VideoEyesError(Exception):
    """Structured error carrying process exit code."""

    def __init__(self, message: str, code: int = EXIT_TOOL_ERROR) -> None:
        super().__init__(message)
        self.code = code


def parse_timestamp(value: str) -> float:
    """Parse SS, MM:SS, or HH:MM:SS(.ms) into seconds."""
    text = value.strip()
    if not text:
        raise VideoEyesError("Empty timestamp.", EXIT_BAD_ARGS)
    parts = text.split(":")
    if len(parts) > 3:
        raise VideoEyesError(f"Invalid timestamp '{value}'. Use SS, MM:SS, or HH:MM:SS.", EXIT_BAD_ARGS)
    try:
        nums = [float(p) for p in parts]
    except ValueError as exc:
        raise VideoEyesError(f"Invalid timestamp '{value}'.", EXIT_BAD_ARGS) from exc
    if any(n < 0 for n in nums):
        raise VideoEyesError(f"Timestamp must be non-negative: '{value}'.", EXIT_BAD_ARGS)
    if len(nums) == 1:
        return nums[0]
    if len(nums) == 2:
        minutes, seconds = nums
        if seconds >= 60:
            raise VideoEyesError(f"Seconds out of range in '{value}'.", EXIT_BAD_ARGS)
        return minutes * 60.0 + seconds
    hours, minutes, seconds = nums
    if minutes >= 60 or seconds >= 60:
        raise VideoEyesError(f"Minutes or seconds out of range in '{value}'.", EXIT_BAD_ARGS)
    return hours * 3600.0 + minutes * 60.0 + seconds


def format_ts(seconds: float, include_ms: bool = False) -> str:
    """Format seconds as MM:SS or HH:MM:SS (optionally with .d)."""
    seconds = max(0.0, seconds)
    total_ms = int(round(seconds * 1000))
    hrs, rem_ms = divmod(total_ms, 3_600_000)
    mins, rem_ms = divmod(rem_ms, 60_000)
    secs, ms = divmod(rem_ms, 1000)
    base = f"{hrs:02d}:{mins:02d}:{secs:02d}" if hrs > 0 else f"{mins:02d}:{secs:02d}"
    if include_ms:
        return f"{base}.{ms // 100}"
    return base


def parse_sheet_spec(spec: str) -> tuple[int, int]:
    """Parse CxR grid specification (e.g. '3x3') into (cols, rows)."""
    match = re.fullmatch(r"\s*(\d+)\s*[xX]\s*(\d+)\s*", spec)
    if not match:
        raise VideoEyesError(f"Invalid sheet layout '{spec}'. Expected CxR like 3x3.", EXIT_BAD_ARGS)
    cols, rows = int(match.group(1)), int(match.group(2))
    if cols < 1 or rows < 1 or cols * rows > 64:
        raise VideoEyesError(f"Sheet dimensions out of range in '{spec}'.", EXIT_BAD_ARGS)
    return cols, rows


def require_ffmpeg() -> tuple[str, str]:
    """Verify ffmpeg and ffprobe are on PATH and return their executable paths."""
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        missing = [name for name, path in (("ffmpeg", ffmpeg), ("ffprobe", ffprobe)) if not path]
        raise VideoEyesError(
            f"Missing required tool(s): {', '.join(missing)}. "
            "Install FFmpeg (Windows: `winget install Gyan.FFmpeg`, macOS: `brew install ffmpeg`, "
            "Linux: `sudo apt install ffmpeg`).",
            EXIT_TOOL_ERROR,
        )
    return ffmpeg, ffprobe


def run_cmd(args: list[str]) -> subprocess.CompletedProcess[str]:
    """Run an external command without shell and decode UTF-8 safely."""
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def find_font() -> str | None:
    """Return the first available system font path for drawtext, or None."""
    for candidate in FONT_CANDIDATES:
        if os.path.isfile(candidate):
            return candidate
    return None


def escape_filter_value(text: str) -> str:
    """Escape special characters inside single-quoted ffmpeg filter option values."""
    return (
        text.replace("\\", "/")
        .replace(":", r"\:")
        .replace("'", r"\'")
    )


def default_out_dir(video_arg: str) -> Path:
    """Compute default <video_stem>_eyes directory inside current working directory."""
    if video_arg.startswith(("http://", "https://")):
        digest = hashlib.sha1(video_arg.encode("utf-8")).hexdigest()[:8]
        stem = f"video_{digest}"
    else:
        stem = Path(video_arg).stem or "video"
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("_") or "video"
    return Path.cwd() / f"{safe_stem}_eyes"


def resolve_video_input(video_arg: str, out_dir: Path) -> Path:
    """Resolve local video path or download URL via yt-dlp into out_dir."""
    if video_arg.startswith(("http://", "https://")):
        ytdlp = shutil.which("yt-dlp")
        if not ytdlp:
            raise VideoEyesError(
                "URL input requires yt-dlp on PATH. Install it with `pip install yt-dlp` "
                "or download the video locally first.",
                EXIT_TOOL_ERROR,
            )
        out_dir.mkdir(parents=True, exist_ok=True)
        existing = sorted(out_dir.glob("source.*"))
        if existing:
            return existing[0]
        target_tpl = str(out_dir / "source.%(ext)s")
        proc = run_cmd([ytdlp, "-f", "mp4/best[height<=720]", "-o", target_tpl, video_arg])
        if proc.returncode != 0:
            raise VideoEyesError(f"yt-dlp failed:\n{proc.stderr.strip()}", EXIT_TOOL_ERROR)
        downloaded = sorted(out_dir.glob("source.*"))
        if not downloaded:
            raise VideoEyesError("yt-dlp finished but no downloaded file was found.", EXIT_TOOL_ERROR)
        return downloaded[0]

    path = Path(video_arg)
    if not path.is_file():
        raise VideoEyesError(f"Video file not found: {video_arg}", EXIT_BAD_ARGS)
    return path


def _parse_fraction(raw: str | None) -> float | None:
    if not raw or raw in ("0/0", "N/A"):
        return None
    if "/" in raw:
        num, den = raw.split("/", 1)
        try:
            d = float(den)
            return round(float(num) / d, 3) if d else None
        except ValueError:
            return None
    try:
        return round(float(raw), 3)
    except ValueError:
        return None


def probe_video(video_path: Path, ffprobe: str) -> dict[str, Any]:
    """Run ffprobe and return structured video metadata."""
    proc = run_cmd([
        ffprobe,
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(video_path),
    ])
    if proc.returncode != 0:
        raise VideoEyesError(f"ffprobe failed on {video_path}:\n{proc.stderr.strip()}", EXIT_TOOL_ERROR)

    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise VideoEyesError(f"Invalid ffprobe JSON output: {exc}", EXIT_TOOL_ERROR) from exc

    streams = data.get("streams", [])
    fmt = data.get("format", {})
    video_streams = [s for s in streams if s.get("codec_type") == "video"]
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
    sub_streams = [s for s in streams if s.get("codec_type") == "subtitle"]

    if not video_streams:
        raise VideoEyesError(f"No video stream found in {video_path}.", EXIT_TOOL_ERROR)

    vs = video_streams[0]
    raw_duration = fmt.get("duration") or vs.get("duration") or "0"
    try:
        duration = float(raw_duration)
    except ValueError:
        duration = 0.0

    fps = _parse_fraction(vs.get("avg_frame_rate")) or _parse_fraction(vs.get("r_frame_rate"))
    sub_langs = [
        (s.get("tags") or {}).get("language") or f"stream_{idx}"
        for idx, s in enumerate(sub_streams)
    ]

    return {
        "file": str(video_path.resolve()),
        "duration": round(duration, 3),
        "duration_fmt": format_ts(duration, include_ms=True),
        "width": vs.get("width"),
        "height": vs.get("height"),
        "fps": fps,
        "video_codec": vs.get("codec_name"),
        "has_audio": bool(audio_streams),
        "audio_codec": audio_streams[0].get("codec_name") if audio_streams else None,
        "subtitle_streams": len(sub_streams),
        "subtitle_languages": sub_langs,
    }


def detect_scenes(video_path: Path, ffmpeg: str, threshold: float) -> tuple[list[float], float]:
    """Detect scene cut timestamps using ffmpeg select/showinfo filter."""
    vf = f"scale=320:-2,select='gt(scene,{threshold})',showinfo"
    base_cmd = [ffmpeg, "-hide_banner", "-i", str(video_path), "-an", "-vf", vf]

    start = time.monotonic()
    proc = run_cmd([*base_cmd, "-fps_mode", "vfr", "-f", "null", "-"])
    if proc.returncode != 0 and ("fps_mode" in proc.stderr or "Unrecognized option" in proc.stderr):
        proc = run_cmd([*base_cmd, "-vsync", "vfr", "-f", "null", "-"])
    elapsed = round(time.monotonic() - start, 2)

    if proc.returncode != 0:
        raise VideoEyesError(f"Scene detection failed:\n{proc.stderr.strip()}", EXIT_TOOL_ERROR)

    timestamps = [float(m.group(1)) for m in PTS_TIME_RE.finditer(proc.stderr)]
    return timestamps, elapsed


def select_overview_timestamps(
    scene_times: list[float],
    duration: float,
    max_frames: int,
    min_gap: float = 0.5,
) -> list[float]:
    """Merge t=0, scene cuts, and uniform padding within [0, duration) with min_gap dedup."""
    safe_end = max(0.0, duration - 0.05) if duration > 0.1 else 0.0
    candidates = sorted(t for t in scene_times if 0.0 <= t <= safe_end)

    kept: list[float] = [0.0]
    for t in candidates:
        if t - kept[-1] >= min_gap:
            kept.append(round(t, 3))

    min_target = min(max_frames, max(6, max_frames // 3))
    if len(kept) < min_target and safe_end > min_gap:
        step = safe_end / min_target
        for i in range(1, min_target):
            u = round(i * step, 3)
            if u <= safe_end and all(abs(u - k) >= min_gap for k in kept):
                kept.append(u)
        kept.sort()

    if len(kept) > max_frames:
        # Evenly sample while always preserving index 0.
        indices = [round(i * (len(kept) - 1) / (max_frames - 1)) for i in range(max_frames)]
        unique_indices: list[int] = []
        for idx in indices:
            if idx not in unique_indices:
                unique_indices.append(idx)
        kept = [kept[i] for i in unique_indices]

    return kept


def extract_frame(
    video_path: Path,
    ffmpeg: str,
    timestamp: float,
    out_path: Path,
    width: int,
    label: str | None = None,
    font_path: str | None = None,
    quality: int = 3,
) -> bool:
    """Extract a single frame; returns True if label burn-in succeeded (or no label requested)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    filters: list[str] = []
    if width > 0:
        filters.append(f"scale={width}:-2")

    label_applied = False
    if label and font_path:
        fontsize = max(14, min(28, (width // 22) if width > 0 else 20))
        vf_parts = list(filters) + [
            f"drawtext=fontfile='{escape_filter_value(font_path)}':"
            f"text='{escape_filter_value(label)}':"
            f"x=8:y=8:fontsize={fontsize}:fontcolor=white:"
            f"box=1:boxcolor=black@0.65:boxborderw=4"
        ]
        cmd = [
            ffmpeg, "-hide_banner", "-y",
            "-ss", f"{timestamp:.3f}",
            "-i", str(video_path),
            "-frames:v", "1",
            "-vf", ",".join(vf_parts),
            "-q:v", str(quality),
            str(out_path),
        ]
        proc = run_cmd(cmd)
        if proc.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 0:
            return True

    # Fallback without drawtext (or when width==0 / label omitted)
    cmd = [ffmpeg, "-hide_banner", "-y", "-ss", f"{timestamp:.3f}", "-i", str(video_path), "-frames:v", "1"]
    if filters:
        cmd.extend(["-vf", ",".join(filters)])
    cmd.extend(["-q:v", str(quality), str(out_path)])
    proc = run_cmd(cmd)

    if (proc.returncode != 0 or not out_path.is_file() or out_path.stat().st_size == 0) and timestamp > 0.25:
        retry_t = max(0.0, timestamp - 0.25)
        cmd[4] = f"{retry_t:.3f}"
        proc = run_cmd(cmd)

    if proc.returncode != 0 or not out_path.is_file() or out_path.stat().st_size == 0:
        raise VideoEyesError(
            f"Failed to extract frame at {timestamp:.3f}s:\n{proc.stderr.strip()}",
            EXIT_TOOL_ERROR,
        )
    return label_applied


def build_contact_sheets(
    frame_paths: list[Path],
    timestamps: list[float],
    sheets_dir: Path,
    ffmpeg: str,
    cols: int,
    rows: int,
    tile_width: int,
) -> list[dict[str, Any]]:
    """Tile extracted frames into contact sheet JPEGs and return sheet metadata."""
    if not frame_paths:
        return []
    sheets_dir.mkdir(parents=True, exist_ok=True)
    per_sheet = cols * rows
    sheets_info: list[dict[str, Any]] = []

    for sheet_idx, offset in enumerate(range(0, len(frame_paths), per_sheet), start=1):
        chunk_paths = frame_paths[offset : offset + per_sheet]
        chunk_times = timestamps[offset : offset + per_sheet]
        sheet_path = sheets_dir / f"sheet_{sheet_idx:02d}.jpg"

        with tempfile.TemporaryDirectory(prefix="video_eyes_tile_") as tmp:
            tmp_dir = Path(tmp)
            for idx, src in enumerate(chunk_paths, start=1):
                shutil.copy2(src, tmp_dir / f"{idx:03d}.jpg")

            vf = f"scale={tile_width}:-2,tile={cols}x{rows}:nb_frames={len(chunk_paths)}:padding=4:color=black"
            proc = run_cmd([
                ffmpeg, "-hide_banner", "-y",
                "-i", str(tmp_dir / "%03d.jpg"),
                "-vf", vf,
                "-frames:v", "1",
                "-q:v", "3",
                str(sheet_path),
            ])
            if proc.returncode != 0 or not sheet_path.is_file():
                raise VideoEyesError(
                    f"Failed to build contact sheet {sheet_path.name}:\n{proc.stderr.strip()}",
                    EXIT_TOOL_ERROR,
                )

        cells = []
        for cell_idx, (fpath, t) in enumerate(zip(chunk_paths, chunk_times)):
            r, c = divmod(cell_idx, cols)
            cells.append({
                "index": offset + cell_idx + 1,
                "row": r + 1,
                "col": c + 1,
                "time_sec": round(t, 3),
                "time_fmt": format_ts(t, include_ms=True),
                "frame": str(fpath),
            })

        sheets_info.append({
            "sheet": str(sheet_path),
            "grid": f"{cols}x{rows}",
            "cells": cells,
        })

    return sheets_info


def write_report(out_dir: Path, payload: dict[str, Any]) -> Path:
    """Write report.json in out_dir and return its path."""
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "report.json"
    report_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return report_path


def _print_sheets_markdown(lines: list[str], sheets: list[dict[str, Any]]) -> None:
    for s in sheets:
        lines.append(f"### Contact Sheet: `{s['sheet']}` ({s['grid']})")
        lines.append("| # | Row,Col | Time | Frame |")
        lines.append("|---|---------|------|-------|")
        for cell in s["cells"]:
            lines.append(
                f"| {cell['index']} | {cell['row']},{cell['col']} | "
                f"{cell['time_fmt']} | `{cell['frame']}` |"
            )
        lines.append("")


def cmd_probe(args: argparse.Namespace) -> int:
    _, ffprobe = require_ffmpeg()
    out_dir = Path(args.out) if args.out else default_out_dir(args.video)
    video_path = resolve_video_input(args.video, out_dir)
    info = probe_video(video_path, ffprobe)
    report_path = write_report(out_dir, {"command": "probe", "probe": info})

    lines = [
        f"# Video Probe: `{video_path.name}`",
        f"- **Duration:** {info['duration_fmt']} ({info['duration']}s)",
        f"- **Resolution:** {info['width']}x{info['height']} @ {info['fps']} fps ({info['video_codec']})",
        f"- **Audio:** {'yes (' + str(info['audio_codec']) + ')' if info['has_audio'] else 'no'}",
        f"- **Subtitles:** {info['subtitle_streams']} stream(s)"
        + (f" ({', '.join(info['subtitle_languages'])})" if info["subtitle_languages"] else ""),
        f"- **Report JSON:** `{report_path}`",
        "",
        f"**Next step:** run `overview \"{video_path}\"` to generate contact sheets.",
    ]
    print("\n".join(lines))
    return EXIT_OK


def cmd_overview(args: argparse.Namespace) -> int:
    if args.max_frames < 1:
        raise VideoEyesError("--max-frames must be >= 1.", EXIT_BAD_ARGS)
    if not (0.0 <= args.threshold <= 1.0):
        raise VideoEyesError("--threshold must be between 0.0 and 1.0.", EXIT_BAD_ARGS)
    if args.width < 64:
        raise VideoEyesError("--width must be >= 64.", EXIT_BAD_ARGS)

    cols, rows = parse_sheet_spec(args.sheet)
    ffmpeg, ffprobe = require_ffmpeg()
    out_dir = Path(args.out) if args.out else default_out_dir(args.video)
    video_path = resolve_video_input(args.video, out_dir)
    info = probe_video(video_path, ffprobe)

    scene_times, detect_elapsed = detect_scenes(video_path, ffmpeg, args.threshold)
    timestamps = select_overview_timestamps(scene_times, info["duration"], args.max_frames)

    font_path = find_font()
    frames_dir = out_dir / "frames"
    sheets_dir = out_dir / "sheets"
    frame_paths: list[Path] = []
    labels_applied = True if font_path else False

    for idx, t in enumerate(timestamps, start=1):
        fpath = frames_dir / f"f_{idx:04d}_t{t:08.3f}.jpg"
        label = f"#{idx} {format_ts(t, include_ms=True)}"
        applied = extract_frame(
            video_path, ffmpeg, t, fpath, args.width, label=label, font_path=font_path
        )
        labels_applied = labels_applied and applied
        frame_paths.append(fpath)

    sheets = build_contact_sheets(
        frame_paths, timestamps, sheets_dir, ffmpeg, cols, rows, args.width
    )
    payload = {
        "command": "overview",
        "probe": info,
        "scene_detect_sec": detect_elapsed,
        "detected_cuts_count": len(scene_times),
        "labels_applied": labels_applied,
        "timestamps": timestamps,
        "frames": [str(p) for p in frame_paths],
        "sheets": sheets,
    }
    report_path = write_report(out_dir, payload)

    lines = [
        f"# Video Overview: `{video_path.name}`",
        f"- **Duration:** {info['duration_fmt']} | **Resolution:** {info['width']}x{info['height']} | **Audio:** {'yes' if info['has_audio'] else 'no'}",
        f"- **Scene detection:** {len(scene_times)} cut(s) found in {detect_elapsed}s; selected **{len(timestamps)}** frame(s)",
        f"- **Timestamp labels:** {'burned onto frames' if labels_applied else 'omitted (no usable drawtext font; see table below)'}",
        f"- **Report JSON:** `{report_path}`",
        "",
    ]
    _print_sheets_markdown(lines, sheets)
    lines.append("**Next step:** open the contact sheet image(s) above using your image tool (`view_image`). Use `zoom` on interesting intervals or `frame --width 0` to read small text.")
    print("\n".join(lines))
    return EXIT_OK


def cmd_zoom(args: argparse.Namespace) -> int:
    if args.fps <= 0:
        raise VideoEyesError("--fps must be > 0.", EXIT_BAD_ARGS)
    if args.max_frames < 1:
        raise VideoEyesError("--max-frames must be >= 1.", EXIT_BAD_ARGS)
    if args.width < 64:
        raise VideoEyesError("--width must be >= 64.", EXIT_BAD_ARGS)

    start_s = parse_timestamp(args.start)
    end_s = parse_timestamp(args.end)
    if end_s <= start_s:
        raise VideoEyesError("--end must be greater than --start.", EXIT_BAD_ARGS)

    cols, rows = parse_sheet_spec(args.sheet)
    ffmpeg, ffprobe = require_ffmpeg()
    out_dir = Path(args.out) if args.out else default_out_dir(args.video)
    video_path = resolve_video_input(args.video, out_dir)
    info = probe_video(video_path, ffprobe)

    safe_end = min(end_s, max(0.0, info["duration"] - 0.05)) if info["duration"] > 0.1 else end_s
    if safe_end <= start_s:
        raise VideoEyesError(f"Start time {start_s}s is past video duration {info['duration']}s.", EXIT_BAD_ARGS)

    span = safe_end - start_s
    count = int(span * args.fps) + 1
    if count > args.max_frames:
        timestamps = [
            round(start_s + i * span / (args.max_frames - 1), 3)
            for i in range(args.max_frames)
        ] if args.max_frames > 1 else [round(start_s, 3)]
    else:
        step = 1.0 / args.fps
        timestamps = []
        cur = start_s
        while cur <= safe_end + 1e-6 and len(timestamps) < args.max_frames:
            timestamps.append(round(cur, 3))
            cur += step

    font_path = find_font()
    tag = f"{int(start_s)}_{int(end_s)}"
    zoom_dir = out_dir / f"zoom_{tag}"
    frames_dir = zoom_dir / "frames"
    sheets_dir = zoom_dir / "sheets"
    frame_paths: list[Path] = []
    labels_applied = True if font_path else False

    for idx, t in enumerate(timestamps, start=1):
        fpath = frames_dir / f"f_{idx:04d}_t{t:08.3f}.jpg"
        label = f"#{idx} {format_ts(t, include_ms=True)}"
        applied = extract_frame(
            video_path, ffmpeg, t, fpath, args.width, label=label, font_path=font_path
        )
        labels_applied = labels_applied and applied
        frame_paths.append(fpath)

    sheets = build_contact_sheets(
        frame_paths, timestamps, sheets_dir, ffmpeg, cols, rows, args.width
    )
    payload = {
        "command": "zoom",
        "start": start_s,
        "end": safe_end,
        "labels_applied": labels_applied,
        "timestamps": timestamps,
        "frames": [str(p) for p in frame_paths],
        "sheets": sheets,
    }
    report_path = write_report(out_dir, payload)

    lines = [
        f"# Video Zoom ({format_ts(start_s, True)} -> {format_ts(safe_end, True)}): `{video_path.name}`",
        f"- **Extracted:** {len(timestamps)} frame(s) | **Labels:** {'burned' if labels_applied else 'table only'}",
        f"- **Report JSON:** `{report_path}`",
        "",
    ]
    _print_sheets_markdown(lines, sheets)
    lines.append("**Next step:** open the zoomed sheet above, or run `frame --at <time> --width 0` on a single key moment.")
    print("\n".join(lines))
    return EXIT_OK


def cmd_frame(args: argparse.Namespace) -> int:
    if args.width < 0:
        raise VideoEyesError("--width must be >= 0 (0 = native resolution).", EXIT_BAD_ARGS)

    ts = parse_timestamp(args.at)
    ffmpeg, ffprobe = require_ffmpeg()
    out_dir = Path(args.out) if args.out else default_out_dir(args.video)
    video_path = resolve_video_input(args.video, out_dir)
    info = probe_video(video_path, ffprobe)

    clamped_ts = min(ts, max(0.0, info["duration"] - 0.05)) if info["duration"] > 0.1 else 0.0
    out_path = out_dir / "frames_hi" / f"frame_t{clamped_ts:08.3f}.jpg"
    extract_frame(video_path, ffmpeg, clamped_ts, out_path, args.width, label=None, font_path=None, quality=2)

    report_path = write_report(out_dir, {
        "command": "frame",
        "timestamp": round(clamped_ts, 3),
        "width": args.width,
        "frame": str(out_path),
    })

    res_note = "native resolution" if args.width == 0 else f"width={args.width}px"
    lines = [
        f"# Single Frame: `{video_path.name}` @ {format_ts(clamped_ts, True)}",
        f"- **File:** `{out_path}` ({res_note})",
        f"- **Report JSON:** `{report_path}`",
        "",
        f"**Next step:** open `{out_path}` with `view_image` to inspect details/text.",
    ]
    print("\n".join(lines))
    return EXIT_OK


def parse_srt_cues(srt_text: str) -> list[dict[str, str]]:
    """Parse SRT file contents into [{time, text}] cues."""
    cues: list[dict[str, str]] = []
    blocks = re.split(r"\r?\n\r?\n+", srt_text.strip())
    for block in blocks:
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        for i, line in enumerate(lines):
            m = SRT_TIME_RE.search(line)
            if m:
                start_sec = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
                body = " ".join(lines[i + 1 :]).strip()
                body = re.sub(r"<[^>]+>", "", body)
                if body:
                    cues.append({"time": format_ts(float(start_sec)), "text": body})
                break
    return cues


def _transcribe_with_whisper(video_path: Path, srt_path: Path) -> str | None:
    """Optional transcription if faster_whisper or whisper is installed."""
    try:
        from faster_whisper import WhisperModel  # type: ignore

        model = WhisperModel("base", device="cpu", compute_type="int8")
        segments, _ = model.transcribe(str(video_path))
        lines: list[str] = []
        for idx, seg in enumerate(segments, start=1):
            lines.append(str(idx))
            lines.append(f"{_srt_stamp(seg.start)} --> {_srt_stamp(seg.end)}")
            lines.append(seg.text.strip())
            lines.append("")
        srt_path.write_text("\n".join(lines), encoding="utf-8")
        return "faster_whisper"
    except ImportError:
        pass
    except Exception:
        return None

    try:
        import whisper  # type: ignore

        model = whisper.load_model("base")
        result = model.transcribe(str(video_path))
        lines = []
        for idx, seg in enumerate(result.get("segments", []), start=1):
            lines.append(str(idx))
            lines.append(f"{_srt_stamp(seg['start'])} --> {_srt_stamp(seg['end'])}")
            lines.append(str(seg["text"]).strip())
            lines.append("")
        srt_path.write_text("\n".join(lines), encoding="utf-8")
        return "whisper"
    except ImportError:
        return None
    except Exception:
        return None


def _srt_stamp(seconds: float) -> str:
    ms_total = int(round(max(0.0, seconds) * 1000))
    hrs, rem = divmod(ms_total, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{ms:03d}"


def cmd_subs(args: argparse.Namespace) -> int:
    ffmpeg, ffprobe = require_ffmpeg()
    out_dir = Path(args.out) if args.out else default_out_dir(args.video)
    out_dir.mkdir(parents=True, exist_ok=True)
    video_path = resolve_video_input(args.video, out_dir)
    info = probe_video(video_path, ffprobe)

    srt_path: Path | None = None
    source: str | None = None

    if info["subtitle_streams"] > 0:
        candidate = out_dir / "subs.srt"
        proc = run_cmd([ffmpeg, "-hide_banner", "-y", "-i", str(video_path), "-map", "0:s:0", str(candidate)])
        if proc.returncode == 0 and candidate.is_file():
            srt_path = candidate
            source = "embedded_subtitles"

    if srt_path is None and info["has_audio"]:
        candidate = out_dir / "transcript.srt"
        backend = _transcribe_with_whisper(video_path, candidate)
        if backend and candidate.is_file():
            srt_path = candidate
            source = backend

    if srt_path is None:
        msg = (
            "No embedded subtitle streams found"
            + (" and no audio stream present." if not info["has_audio"] else ", and neither `faster-whisper` nor `openai-whisper` is installed.")
        )
        report_path = write_report(out_dir, {
            "command": "subs",
            "status": "unavailable",
            "message": msg,
            "cues": [],
        })
        lines = [
            f"# Subtitles / Transcript: `{video_path.name}`",
            f"- **Status:** {msg}",
            "- **Hint:** Install an optional local transcriber (`pip install faster-whisper`) to transcribe speech offline.",
            f"- **Report JSON:** `{report_path}`",
        ]
        print("\n".join(lines))
        return EXIT_OK

    cues = parse_srt_cues(srt_path.read_text(encoding="utf-8", errors="replace"))
    report_path = write_report(out_dir, {
        "command": "subs",
        "status": "ok",
        "source": source,
        "srt_file": str(srt_path),
        "cue_count": len(cues),
        "cues": cues[:60],
    })

    lines = [
        f"# Subtitles / Transcript: `{video_path.name}`",
        f"- **Source:** {source} (`{srt_path}`)",
        f"- **Cues shown:** {min(len(cues), 60)} of {len(cues)}",
        f"- **Report JSON:** `{report_path}`",
        "",
    ]
    for cue in cues[:60]:
        lines.append(f"[{cue['time']}] {cue['text']}")
    if len(cues) > 60:
        lines.append(f"\n... ({len(cues) - 60} more cues in `{srt_path}`)")
    print("\n".join(lines))
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--out", help="Output directory (default: <video_stem>_eyes/ in cwd)")

    parser = argparse.ArgumentParser(
        prog="video_eyes",
        description="Extract timestamped keyframes, contact sheets, and subtitles from videos for AI agents.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_probe = sub.add_parser("probe", parents=[common], help="Inspect video metadata")
    p_probe.add_argument("video", help="Path to video file or URL (if yt-dlp installed)")
    p_probe.set_defaults(func=cmd_probe)

    p_over = sub.add_parser("overview", parents=[common], help="Scene-detect and build contact sheets")
    p_over.add_argument("video", help="Path to video file or URL")
    p_over.add_argument("--max-frames", type=int, default=24, help="Maximum keyframes to extract (default: 24)")
    p_over.add_argument("--threshold", type=float, default=0.3, help="Scene cut sensitivity 0..1 (default: 0.3)")
    p_over.add_argument("--sheet", default="3x3", help="Contact sheet grid CxR (default: 3x3)")
    p_over.add_argument("--width", type=int, default=480, help="Frame width in px (default: 480)")
    p_over.set_defaults(func=cmd_overview)

    p_zoom = sub.add_parser("zoom", parents=[common], help="Extract dense frames in a time window")
    p_zoom.add_argument("video", help="Path to video file or URL")
    p_zoom.add_argument("--start", required=True, help="Start timestamp (SS, MM:SS, HH:MM:SS)")
    p_zoom.add_argument("--end", required=True, help="End timestamp (SS, MM:SS, HH:MM:SS)")
    p_zoom.add_argument("--fps", type=float, default=2.0, help="Frames per second in window (default: 2.0)")
    p_zoom.add_argument("--max-frames", type=int, default=16, help="Maximum frames in window (default: 16)")
    p_zoom.add_argument("--sheet", default="4x4", help="Contact sheet grid CxR (default: 4x4)")
    p_zoom.add_argument("--width", type=int, default=480, help="Frame width in px (default: 480)")
    p_zoom.set_defaults(func=cmd_zoom)

    p_frame = sub.add_parser("frame", parents=[common], help="Extract one high-resolution frame")
    p_frame.add_argument("video", help="Path to video file or URL")
    p_frame.add_argument("--at", required=True, help="Timestamp (SS, MM:SS, HH:MM:SS)")
    p_frame.add_argument("--width", type=int, default=0, help="Width in px; 0 keeps native resolution (default: 0)")
    p_frame.set_defaults(func=cmd_frame)

    p_subs = sub.add_parser("subs", parents=[common], help="Extract embedded subtitles or transcribe audio")
    p_subs.add_argument("video", help="Path to video file or URL")
    p_subs.set_defaults(func=cmd_subs)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except VideoEyesError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return exc.code


if __name__ == "__main__":
    sys.exit(main())
