"""FFmpeg & Pillow helpers for vertical 9:16 Shorts rendering and Devanagari font detection."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from src.schemas.artifacts import MediaSettings

CANDIDATE_DEVANAGARI_FONTS = (
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSerifDevanagari-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
)

CANDIDATE_LATIN_FONTS = (
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
)


def has_ffmpeg() -> tuple[bool, bool]:
    """Return (ffmpeg_available, ffprobe_available)."""
    return shutil.which("ffmpeg") is not None, shutil.which("ffprobe") is not None


def detect_devanagari_font(configured_path: str | None = None) -> str | None:
    """Resolve a Devanagari-capable TTF font path, preferring Noto Sans Devanagari Bold."""
    if configured_path:
        p = Path(configured_path)
        if p.exists():
            return str(p)
    for candidate in CANDIDATE_DEVANAGARI_FONTS:
        if Path(candidate).exists():
            return candidate
    if shutil.which("fc-match"):
        try:
            out = subprocess.check_output(
                ["fc-match", "-f", "%{file}", ":lang=hi:weight=bold"],
                text=True,
                timeout=5,
            ).strip()
            if out and Path(out).exists():
                return out
        except Exception:
            pass
    return None


def detect_latin_font() -> str | None:
    for candidate in CANDIDATE_LATIN_FONTS:
        if Path(candidate).exists():
            return candidate
    return detect_devanagari_font()


def is_noto_devanagari(font_path: str | None) -> bool:
    return bool(font_path and "devanagari" in font_path.lower())


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def run_ffmpeg(cmd: list[str], timeout: int = 180) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"FFmpeg command failed (exit {proc.returncode}): {' '.join(cmd[:6])}...\n"
            f"{proc.stderr[-1200:]}"
        )
    return proc


def probe_media(path: Path) -> dict[str, Any]:
    """Inspect video/audio metadata via ffprobe."""
    if not path.exists():
        raise FileNotFoundError(f"Media file not found: {path}")
    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=True)
    info = json.loads(proc.stdout)
    streams = info.get("streams", [])
    fmt = info.get("format", {})
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    fps = 0.0
    if v_stream and v_stream.get("r_frame_rate"):
        num_den = v_stream["r_frame_rate"].split("/")
        if len(num_den) == 2 and float(num_den[1]) != 0:
            fps = round(float(num_den[0]) / float(num_den[1]), 2)
    duration = float(fmt.get("duration") or (v_stream or a_stream or {}).get("duration") or 0.0)
    v_dur = float((v_stream or {}).get("duration") or duration or 0.0)
    a_dur = float((a_stream or {}).get("duration") or duration or 0.0) if a_stream else 0.0
    return {
        "width": int(v_stream.get("width", 0)) if v_stream else 0,
        "height": int(v_stream.get("height", 0)) if v_stream else 0,
        "fps": fps,
        "duration_sec": round(duration, 3),
        "video_duration_sec": round(v_dur, 3),
        "audio_duration_sec": round(a_dur, 3),
        "has_video": v_stream is not None,
        "has_audio": a_stream is not None,
        "video_codec": v_stream.get("codec_name") if v_stream else None,
        "audio_codec": a_stream.get("codec_name") if a_stream else None,
        "file_size_bytes": path.stat().st_size,
    }


def measure_loudness_lufs(path: Path) -> float | None:
    """Measure genuine integrated loudness (LUFS) via FFmpeg loudnorm JSON (fallback ebur128)."""
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-nostats",
        "-i",
        str(path),
        "-af",
        "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
    json_match = re.search(r"\{\s*\"input_i\".*?\}", proc.stderr, flags=re.DOTALL)
    if json_match:
        try:
            parsed = json.loads(json_match.group(0))
            val = float(parsed["input_i"])
            if -70.0 < val < 5.0:
                return round(val, 2)
        except Exception:
            pass
    # Fallback to ebur128
    cmd2 = [
        "ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
        "-af", "ebur128=framelog=verbose", "-f", "null", "-",
    ]
    proc2 = subprocess.run(cmd2, capture_output=True, text=True, timeout=60, check=False)
    matches = re.findall(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", proc2.stderr)
    return float(matches[-1]) if matches else None


def measure_volume_detect(path: Path) -> dict[str, float | None]:
    """Run FFmpeg volumedetect and return mean_volume_db and max_volume_db."""
    cmd = [
        "ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
        "-af", "volumedetect", "-f", "null", "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
    mean_m = re.search(r"mean_volume:\s*(-?\d+(?:\.\d+)?|-inf)\s*dB", proc.stderr)
    max_m = re.search(r"max_volume:\s*(-?\d+(?:\.\d+)?|-inf)\s*dB", proc.stderr)
    def _parse(m: re.Match[str] | None) -> float | None:
        if not m:
            return None
        tok = m.group(1)
        return -99.0 if tok == "-inf" else float(tok)
    return {"mean_volume_db": _parse(mean_m), "max_volume_db": _parse(max_m)}


def compute_motion_delta(video_path: Path, sample_interval_sec: float = 0.75) -> float:
    """Sample grayscale frames across the center character safe zone and compute mean pixel delta.

    Static slideshows yield values near 0.0; genuine articulated animation yields clear delta > 1.0.
    """
    import numpy as np

    sample_w, sample_h = 180, 320
    fps_expr = f"fps=1/{max(sample_interval_sec, 0.25):.3f}"
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-i", str(video_path),
        "-vf", f"{fps_expr},scale={sample_w}:{sample_h},format=gray",
        "-f", "rawvideo", "-pix_fmt", "gray", "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=60, check=False)
    if proc.returncode != 0 or not proc.stdout:
        return 0.0
    frame_bytes = sample_w * sample_h
    n_frames = len(proc.stdout) // frame_bytes
    if n_frames < 2:
        return 0.0
    arr = np.frombuffer(proc.stdout[: n_frames * frame_bytes], dtype=np.uint8).reshape(
        (n_frames, sample_h, sample_w)
    ).astype(np.float32)
    # Focus on center character region (exclude outer edges & bottom subtitle bar)
    y0, y1 = int(sample_h * 0.16), int(sample_h * 0.72)
    x0, x1 = int(sample_w * 0.15), int(sample_w * 0.85)
    roi = arr[:, y0:y1, x0:x1]
    deltas = np.abs(np.diff(roi, axis=0))
    return round(float(np.mean(deltas)), 3)


def _escape_drawtext(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("%", "\\%")
        .replace("\n", " ")
    )


def synthesize_mock_clip(
    output_path: Path,
    duration_sec: float,
    scene_id: int,
    label: str,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    font_path: str | None = None,
) -> Path:
    """Create a real playable 9:16 synthetic animated scene clip with FFmpeg."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    palettes = [
        "0x0B2430",  # cool midnight teal
        "0x13202C",  # slate navy
        "0x1A1822",  # dark indigo noir
        "0x221B18",  # warm amber shadow
        "0x0F2626",  # deep pine fog
        "0x181C24",  # steel dusk
    ]
    bg = palettes[(scene_id - 1) % len(palettes)]
    resolved_font = detect_latin_font()
    safe_label = _escape_drawtext(f"SCENE {scene_id}  |  {int(duration_sec)}s  |  9:16 VERTICAL")
    # Draw subtle moving horizontal scan bar for clear visual motion
    vf_parts = [
        f"drawbox=x=0:y='mod(t*220\\,1920)':w={width}:h=18:color=0xE89B3C@0.28:t=fill",
        f"drawbox=x=96:y=285:w={width - 192}:h={1635 - 285}:color=0xFFFFFF@0.09:t=3",
    ]
    if resolved_font:
        vf_parts.append(
            f"drawtext=fontfile='{resolved_font}':text='{safe_label}':"
            f"fontcolor=0xE89B3C:fontsize=36:x=(w-text_w)/2:y=356"
        )
    vf = ",".join(vf_parts)
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c={bg}:s={width}x{height}:r={fps}:d={duration_sec:.2f}",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency={180 + scene_id * 22}:duration={duration_sec:.2f}",
        "-vf",
        vf,
        "-af",
        "volume=0.06",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-ar",
        "48000",
        "-shortest",
        str(output_path),
    ]
    run_ffmpeg(cmd, timeout=90)
    return output_path


def synthesize_mock_voiceover(output_path: Path, duration_sec: float, sample_rate: int = 48000) -> Path:
    """Create a synthetic voiceover WAV bed with gentle modulated speech-like tones."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    # Soft dual-tone pulse modulated to mimic speech cadence without harsh beep
    expr = "0.14*sin(2*PI*210*t)*(0.5+0.5*sin(2*PI*3.2*t))+0.07*sin(2*PI*330*t)*(0.5+0.5*sin(2*PI*1.7*t))"
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"aevalsrc='{expr}':s={sample_rate}:d={duration_sec:.2f}",
        "-c:a",
        "pcm_s16le",
        str(output_path),
    ]
    run_ffmpeg(cmd, timeout=60)
    return output_path


def synthesize_atmospheric_horror_clip(
    output_path: Path,
    duration_sec: float,
    scene_id: int,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
) -> Path:
    """Generate a moody procedural dark-navy/cool-teal vertical 9:16 atmospheric horror clip.

    Used automatically in free mode whenever stock API keys are unset or a query returns no hits.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    palettes = [
        ("0x06141B", "0x112E3A"),  # deep abyss teal
        ("0x09101C", "0x162436"),  # midnight navy fog
        ("0x0D1119", "0x1E2633"),  # shadow corridor slate
        ("0x0B151A", "0x241B14"),  # faint amber practical glow
        ("0x071818", "0x122D2D"),  # eerie pine mist
        ("0x0A0E14", "0x1B222C"),  # storm steel dusk
    ]
    base_hex, fog_hex = palettes[(scene_id - 1) % len(palettes)]
    # Drifting vertical/horizontal atmospheric fog beams + occasional subtle light flicker
    vf = (
        f"drawbox=x='mod(t*45+{scene_id * 110}\\,{width})-{width // 3}':y=0:w={width // 2}:h={height}:"
        f"color={fog_hex}@0.38:t=fill,"
        f"drawbox=x=0:y='mod(t*60+{scene_id * 190}\\,{height})':w={width}:h=260:"
        f"color=0x0E2F3D@0.26:t=fill,"
        f"drawbox=x=0:y='mod(t*130+{scene_id * 80}\\,{height})':w={width}:h=64:"
        f"color=0xE89B3C@0.09:t=fill,"
        f"boxblur=luma_radius=36:luma_power=2,"
        f"vignette=PI/4,"
        f"noise=alls=7:allf=t+u,"
        f"eq=brightness='0.035*gt(sin(t*17+{scene_id})*sin(t*6.7)\\,0.88)'"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c={base_hex}:s={width}x{height}:r={fps}:d={duration_sec:.2f}",
        "-vf",
        vf,
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        str(output_path),
    ]
    run_ffmpeg(cmd, timeout=90)
    return output_path


def render_image_to_ken_burns_clip(
    image_path: Path,
    output_path: Path,
    duration_sec: float,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    zoom_in: bool = True,
) -> Path:
    """Convert any photo (including landscape) to a 9:16 vertical clip with slow Ken Burns motion."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    frames = max(int(round(duration_sec * fps)), fps)
    # Upscale & center-crop slightly larger than canvas for crisp smooth zoompan
    pre_w = int(width * 1.25)
    pre_h = int(height * 1.25)
    if zoom_in:
        z_expr = f"min(zoom+0.0009,1.16)"
        x_expr = "iw/2-(iw/zoom/2)+sin(on/45)*18"
    else:
        z_expr = f"if(eq(on,1),1.15,max(1.0,zoom-0.0008))"
        x_expr = "iw/2-(iw/zoom/2)-sin(on/50)*18"
    vf = (
        f"scale={pre_w}:{pre_h}:force_original_aspect_ratio=increase,"
        f"crop={pre_w}:{pre_h},"
        f"zoompan=z='{z_expr}':x='{x_expr}':y='ih/2-(ih/zoom/2)':"
        f"d={frames}:s={width}x{height}:fps={fps},"
        f"format=yuv420p"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-loop",
        "1",
        "-i",
        str(image_path),
        "-vf",
        vf,
        "-t",
        f"{duration_sec:.2f}",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        str(output_path),
    ]
    run_ffmpeg(cmd, timeout=120)
    return output_path


def write_ass_captions(
    output_path: Path,
    segments: list[dict[str, Any]],
    font_name: str,
    media: MediaSettings,
    width: int = 1080,
    height: int = 1920,
) -> Path:
    """Write ASS subtitle file strictly inside the central 4:5 Shorts safe zone."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    # Place captions cleanly around lower-middle of 4:5 safe zone (~y=1380)
    margin_v = max(height - media.safe_zone_bottom_px + 90, 290)
    margin_lr = media.safe_zone_margin_x_px

    def _fmt_ts(sec: float) -> str:
        hrs = int(sec // 3600)
        mins = int((sec % 3600) // 60)
        rem = sec % 60
        return f"{hrs}:{mins:02d}:{rem:05.2f}"

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Shorts,{font_name},{media.caption_font_size},&H00FFFFFF,&H003C9BE8,&H00081018,&H96000000,1,0,0,0,100,100,0,0,3,6,2,2,{margin_lr},{margin_lr},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    for seg in segments:
        start = _fmt_ts(float(seg["start_sec"]))
        end = _fmt_ts(float(seg["end_sec"]))
        text = str(seg["text"]).replace("\n", "\\N").replace("{", "").replace("}", "")
        lines.append(f"Dialogue: 0,{start},{end},Shorts,,0,0,0,,{text}\n")
    output_path.write_text("".join(lines), encoding="utf-8")
    return output_path


def extract_hero_frame(video_path: Path, timestamp_sec: float, output_path: Path) -> Path:
    """Extract a high-resolution PNG frame from the finalized Short for thumbnail fallback."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{max(timestamp_sec, 0.0):.2f}",
        "-i",
        str(video_path),
        "-frames:v",
        "1",
        "-q:v",
        "2",
        str(output_path),
    ]
    run_ffmpeg(cmd, timeout=30)
    return output_path
