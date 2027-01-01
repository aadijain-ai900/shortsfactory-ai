#!/usr/bin/env python3
"""CPU-safe genuine 2D skeletal anime animation engine for ShortsFactory AI.

Animates multi-part transparent RGBA character rigs (assets/characters/<char_id>/rig_2d/):
- Independent torso breathing, head tilt/nod, front & back hair sway, arm gestures per action_pose
- Periodic automatic eye blinking + emotion-driven eye states (open, blink, wide_fear, squint)
- Audio RMS-envelope-driven mouth viseme swaps (closed, small_open, wide_open, o_shape)
- Multi-layer parallax anime environments (sleeper_coach, night_platform, dim_corridor, foggy_lane)
- Animated rain streaks, drifting dust/mist motes, overhead light flicker, rim-light pulse,
  camera dolly/pan/shake, and anime dread speedlines on climax beats
- Native 12 fps ("on twos") piped directly to FFmpeg stdin -> crisp 30 fps 1080x1920 H.264 MP4
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

REPO_ROOT = Path(__file__).resolve().parents[1]

# Palette (docs/CHARACTER_BIBLE.md)
NAVY = (11, 19, 32)
NAVY_DARK = (6, 10, 18)
TEAL = (31, 78, 95)
TEAL_BRIGHT = (52, 138, 158)
AMBER = (232, 168, 56)
DREAD = (139, 30, 36)
INK = (7, 10, 16)


def _load_rig(char_dir: Path) -> tuple[dict[str, Any], dict[str, Image.Image]]:
    rig_json = char_dir / "rig.json"
    if not rig_json.exists():
        raise FileNotFoundError(f"2D skeletal rig manifest not found: {rig_json}")
    meta = json.loads(rig_json.read_text(encoding="utf-8"))
    parts: dict[str, Image.Image] = {}
    for base in ("hair_back", "torso", "arm_left", "arm_right", "head", "hair_front"):
        p = char_dir / f"{base}.png"
        if not p.exists():
            raise FileNotFoundError(f"Missing rig part PNG: {p}")
        parts[base] = Image.open(p).convert("RGBA")
    for k, fname in meta.get("eyes", {}).items():
        parts[f"eyes_{k}"] = Image.open(char_dir / fname).convert("RGBA")
    for k, fname in meta.get("mouths", {}).items():
        parts[f"mouth_{k}"] = Image.open(char_dir / fname).convert("RGBA")
    return meta, parts


def _load_lipsync(path_str: str | None) -> list[float]:
    if not path_str:
        return []
    p = Path(path_str)
    if not p.exists():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return [float(v) for v in data.get("values", [])]
    return [float(v) for v in data] if isinstance(data, list) else []


def _viseme_from_amp(amp: float) -> str:
    if amp < 0.12:
        return "closed"
    if amp < 0.38:
        return "small_open"
    if amp < 0.70:
        return "wide_open"
    return "o_shape"


def _rotate_around_pivot(img: Image.Image, angle_deg: float, pivot: tuple[float, float]) -> Image.Image:
    if abs(angle_deg) < 0.05:
        return img
    return img.rotate(angle_deg, resample=Image.Resampling.BILINEAR, center=pivot, expand=False)


def _paste_offset(dst: Image.Image, src: Image.Image, dx: float = 0.0, dy: float = 0.0) -> None:
    dst.alpha_composite(src, (int(round(dx)), int(round(dy))))


def _render_environment_base(env_id: str, w: int, h: int) -> tuple[Image.Image, Image.Image]:
    """Pre-render crisp cel-shaded far background and scrolling midground layer (slightly wider for parallax)."""
    pw = int(w * 1.30)
    far = Image.new("RGBA", (pw, h), (*NAVY_DARK, 255))
    fd = ImageDraw.Draw(far)

    # Vertical deep navy -> cool teal atmospheric gradient
    for y in range(0, h, 4):
        f = y / float(h)
        r = int(NAVY_DARK[0] + (NAVY[0] + 10 - NAVY_DARK[0]) * f)
        g = int(NAVY_DARK[1] + (TEAL[1] * 0.55 - NAVY_DARK[1]) * (1.0 - abs(f - 0.52) * 1.6))
        b = int(NAVY_DARK[2] + (TEAL[2] * 0.75 - NAVY_DARK[2]) * (1.0 - abs(f - 0.50) * 1.5))
        fd.rectangle([0, y, pw, y + 4], fill=(max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)), 255))

    mid = Image.new("RGBA", (pw, h), (0, 0, 0, 0))
    md = ImageDraw.Draw(mid)

    if env_id == "sleeper_coach":
        # Distant night trees / poles flashing past train windows
        for x in range(40, pw, 170):
            fd.rectangle([x, int(h * 0.28), x + 16, int(h * 0.62)], fill=(10, 18, 28, 255))
            fd.polygon([(x - 45, int(h * 0.32)), (x + 8, int(h * 0.14)), (x + 62, int(h * 0.32))], fill=(12, 24, 34, 255))
        # Steel coach walls & arched ceiling
        md.rectangle([0, 0, pw, int(h * 0.16)], fill=(16, 26, 40, 255))
        md.line([(0, int(h * 0.16)), (pw, int(h * 0.16))], fill=INK, width=5)
        # Overhead fluorescent tube strip
        md.rounded_rectangle([int(pw * 0.18), int(h * 0.08), int(pw * 0.82), int(h * 0.105)], radius=10, fill=(195, 232, 238, 240))
        # Large dark train windows with steel frames
        win_y0, win_y1 = int(h * 0.24), int(h * 0.58)
        for wx in (int(pw * 0.06), int(pw * 0.54)):
            ww = int(pw * 0.38)
            md.rounded_rectangle([wx - 12, win_y0 - 12, wx + ww + 12, win_y1 + 12], radius=22, fill=(24, 38, 54, 255), outline=INK, width=6)
            md.rounded_rectangle([wx, win_y0, wx + ww, win_y1], radius=14, fill=(8, 20, 32, 120), outline=(45, 92, 110, 220), width=4)
            # Horizontal window security bars (classic Indian sleeper coach!)
            for frac in (0.28, 0.52, 0.76):
                by = int(win_y0 + (win_y1 - win_y0) * frac)
                md.line([(wx, by), (wx + ww, by)], fill=(18, 28, 38, 230), width=5)
        # Lower blue sleeper berth benches
        md.rectangle([0, int(h * 0.66), pw, h], fill=(12, 22, 36, 255))
        md.rounded_rectangle([int(pw * 0.02), int(h * 0.63), int(pw * 0.30), int(h * 0.76)], radius=16, fill=(24, 52, 74, 255), outline=INK, width=5)
        md.rounded_rectangle([int(pw * 0.68), int(h * 0.63), int(pw * 0.98), int(h * 0.76)], radius=16, fill=(24, 52, 74, 255), outline=INK, width=5)
        # Perspective aisle lines
        cx = pw // 2
        md.line([(cx - 120, int(h * 0.66)), (0, h)], fill=(45, 86, 102, 180), width=4)
        md.line([(cx + 120, int(h * 0.66)), (pw, h)], fill=(45, 86, 102, 180), width=4)

    elif env_id == "night_platform":
        # Glowing pale moon halo
        fd.ellipse([int(pw * 0.60), int(h * 0.12), int(pw * 0.78), int(h * 0.12) + int(pw * 0.18)], fill=(208, 226, 232, 210))
        # Distant banyan tree silhouettes
        for bx in (100, 320, 620, 820):
            fd.ellipse([bx - 120, int(h * 0.34), bx + 120, int(h * 0.56)], fill=(8, 16, 24, 240))
            fd.rectangle([bx - 18, int(h * 0.48), bx + 18, int(h * 0.66)], fill=(8, 16, 24, 255))
        # Overhead shed canopy & pillar
        md.polygon([(0, int(h * 0.16)), (pw, int(h * 0.22)), (pw, int(h * 0.10)), (0, int(h * 0.04))], fill=(14, 22, 34, 255), outline=INK, width=5)
        md.rectangle([int(pw * 0.16), int(h * 0.14), int(pw * 0.20), int(h * 0.76)], fill=(26, 36, 48, 255), outline=INK, width=5)
        # Amber sodium lamp cone
        glow = Image.new("RGBA", (pw, h), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        lx = int(pw * 0.26)
        gd.polygon([(lx - 14, int(h * 0.18)), (lx + 14, int(h * 0.18)), (lx + 240, int(h * 0.85)), (lx - 210, int(h * 0.85))], fill=(*AMBER, 52))
        glow = glow.filter(ImageFilter.GaussianBlur(28))
        mid = Image.alpha_composite(mid, glow)
        md = ImageDraw.Draw(mid)
        md.ellipse([lx - 22, int(h * 0.17), lx + 22, int(h * 0.20)], fill=(255, 222, 138, 255))
        # Rusted station clock stuck at 1:15
        ccx, ccy = int(pw * 0.72), int(h * 0.28)
        md.ellipse([ccx - 56, ccy - 56, ccx + 56, ccy + 56], fill=(224, 214, 192, 245), outline=(64, 48, 36, 255), width=8)
        md.line([(ccx, ccy), (ccx + 14, ccy - 26)], fill=INK, width=6)  # ~1
        md.line([(ccx, ccy), (ccx + 36, ccy)], fill=INK, width=4)       # :15
        # Concrete platform deck
        md.rectangle([0, int(h * 0.68), pw, h], fill=(16, 24, 34, 255))
        md.rectangle([0, int(h * 0.68), pw, int(h * 0.70)], fill=(186, 152, 68, 170))

    elif env_id == "dim_corridor":
        # Perspective receding walls toward central steel door
        cx, cy = pw // 2, int(h * 0.44)
        fd.polygon([(0, 0), (cx - 130, cy - 190), (cx - 130, cy + 280), (0, h)], fill=(14, 26, 38, 255))
        fd.polygon([(pw, 0), (cx + 130, cy - 190), (cx + 130, cy + 280), (pw, h)], fill=(14, 26, 38, 255))
        fd.polygon([(0, h), (cx - 130, cy + 280), (cx + 130, cy + 280), (pw, h)], fill=(9, 15, 24, 255))
        # Dark steel frame door at vanishing point
        md.rectangle([cx - 135, cy - 195, cx + 135, cy + 280], fill=(20, 30, 44, 255), outline=INK, width=6)
        md.rectangle([cx - 102, cy - 155, cx + 102, cy + 275], fill=(9, 14, 22, 255), outline=TEAL, width=4)
        # Brass latch handle
        md.rounded_rectangle([cx + 58, cy + 48, cx + 82, cy + 92], radius=6, fill=AMBER, outline=INK, width=3)
        # Overhead corridor rib arches
        for frac in (0.12, 0.28, 0.46):
            rx = int(cx - (pw * 0.46) * (1.0 - frac))
            rx2 = int(cx + (pw * 0.46) * (1.0 - frac))
            ty = int(cy * frac)
            md.line([(rx, ty), (rx, h - ty)], fill=(28, 48, 62, 165), width=7)
            md.line([(rx2, ty), (rx2, h - ty)], fill=(28, 48, 62, 165), width=7)
            md.rounded_rectangle([rx + 40, ty + 18, rx2 - 40, ty + 32], radius=6, fill=(180, 224, 232, 120))

    else:  # foggy_lane
        # Distant dark buildings
        for x, bh in ((0, 0.44), (160, 0.36), (340, 0.50), (540, 0.38), (720, 0.46)):
            fd.rectangle([x, int(h * bh), x + 170, int(h * 0.72)], fill=(8, 14, 24, 255), outline=INK, width=4)
        # Wet asphalt lane & curb
        md.rectangle([0, int(h * 0.68), pw, h], fill=(10, 16, 26, 255))
        # Leaning utility pole + amber streetlamp glow
        px = int(pw * 0.22)
        md.line([(px, int(h * 0.14)), (px - 18, int(h * 0.76))], fill=(20, 26, 36, 255), width=14)
        md.line([(px, int(h * 0.18)), (px + 110, int(h * 0.16))], fill=(20, 26, 36, 255), width=9)
        glow = Image.new("RGBA", (pw, h), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        gd.ellipse([px + 20, int(h * 0.08), px + 220, int(h * 0.28)], fill=(*AMBER, 130))
        gd.polygon([(px + 100, int(h * 0.17)), (px + 340, int(h * 0.88)), (px - 120, int(h * 0.88))], fill=(*AMBER, 38))
        glow = glow.filter(ImageFilter.GaussianBlur(28))
        mid = Image.alpha_composite(mid, glow)
        md = ImageDraw.Draw(mid)
        md.ellipse([px + 96, int(h * 0.155), px + 132, int(h * 0.18)], fill=(255, 224, 150, 255))
        # Hanging electric wires
        md.arc([px - 40, int(h * 0.12), pw + 40, int(h * 0.36)], start=0, end=180, fill=(18, 24, 34, 220), width=3)

    return far, mid


def _pose_transforms(pose: str, t: float, is_speaking: bool) -> dict[str, float]:
    """Compute articulated joint angles & body bobbing per frame."""
    breath = math.sin(t * 2.2)
    talk_nod = math.sin(t * 7.2) * (1.0 if is_speaking else 0.15)
    hair_sway = math.sin(t * 1.9 + 0.6) * 2.6 + math.sin(t * 4.3) * 0.7

    body_y = breath * 5.0
    body_x = 0.0
    torso_rot = breath * 0.9
    head_rot = breath * 1.4 + talk_nod * 2.4
    head_y = breath * 3.0 + abs(talk_nod) * 2.0
    arm_l_rot = -3.0 + breath * 2.0
    arm_r_rot = 3.0 - breath * 2.0
    force_eyes = "open"

    if pose == "walk_loop":
        stride = math.sin(t * 5.6)
        body_y = abs(stride) * -14.0
        body_x = math.sin(t * 2.8) * 14.0
        torso_rot = stride * 2.8
        head_rot = -stride * 2.2 + talk_nod * 2.0
        arm_l_rot = stride * 18.0
        arm_r_rot = -stride * 18.0
        hair_sway += stride * 4.2
    elif pose == "look_over_shoulder":
        head_rot = 9.5 + math.sin(t * 1.6) * 2.2
        torso_rot = -4.2 + breath * 1.1
        arm_l_rot = -9.0
        arm_r_rot = 11.0
        force_eyes = "wide_fear"
    elif pose == "talk_calm":
        head_rot = math.sin(t * 2.6) * 3.4 + talk_nod * 3.0
        arm_l_rot = -5.0 + math.sin(t * 2.2) * 3.5
        arm_r_rot = 14.0 + math.sin(t * 4.4) * (11.0 if is_speaking else 3.0)
    elif pose == "talk_panic":
        tremor = math.sin(t * 21.0)
        body_x = tremor * 5.5
        body_y = breath * 7.5 + abs(tremor) * 3.0
        torso_rot = tremor * 2.0
        head_rot = tremor * 3.5 + talk_nod * 4.0
        arm_l_rot = -24.0 + math.sin(t * 11.0) * 8.0
        arm_r_rot = 26.0 + math.cos(t * 12.0) * 8.0
        force_eyes = "wide_fear"
    elif pose == "frozen_shock":
        shiver = math.sin(t * 27.0)
        body_x = shiver * 3.2
        body_y = -4.0 + shiver * 1.6
        torso_rot = shiver * 1.2
        head_rot = shiver * 2.0
        arm_l_rot = -12.0
        arm_r_rot = 12.0
        force_eyes = "wide_fear"
    elif pose == "hold_phone_flashlight":
        arm_r_rot = 36.0 + math.sin(t * 1.8) * 3.5
        arm_l_rot = -6.0
        head_rot = -4.0 + breath * 1.6
        force_eyes = "squint"
    elif pose == "point_warning":
        arm_r_rot = 48.0 + math.sin(t * 3.6) * 3.8
        arm_l_rot = -8.0
        torso_rot = -2.2
        head_rot = 3.0 + talk_nod * 2.6
        force_eyes = "squint"
    elif pose == "looming_sway":
        sway = math.sin(t * 1.35)
        body_x = sway * 24.0
        body_y = math.cos(t * 2.7) * 9.0
        torso_rot = sway * 4.8
        head_rot = -sway * 8.5 + 7.0
        arm_l_rot = -8.0 + sway * 9.0
        arm_r_rot = 8.0 + sway * 9.0
        hair_sway = sway * 7.0
        force_eyes = "open"

    return {
        "body_x": body_x,
        "body_y": body_y,
        "torso_rot": torso_rot,
        "head_rot": head_rot,
        "head_y": head_y,
        "arm_l_rot": arm_l_rot,
        "arm_r_rot": arm_r_rot,
        "hair_sway": hair_sway,
        "force_eyes": force_eyes,
    }


def _compose_character(
    meta: dict[str, Any],
    parts: dict[str, Image.Image],
    *,
    t: float,
    pose: str,
    emotion: str,
    mouth_amp: float,
    frame_idx: int,
    render_fps: int,
) -> Image.Image:
    cw, ch = meta["canvas"]
    piv = meta["pivots"]
    is_speaking = mouth_amp >= 0.12
    tr = _pose_transforms(pose, t, is_speaking)

    # Determine eye state (periodic natural blink every ~3.0s for 2 frames at 12fps)
    blink_period = max(int(render_fps * 3.1), 18)
    blink_phase = frame_idx % blink_period
    if blink_phase in (0, 1) and pose != "looming_sway":
        eye_state = "blink"
    elif any(tok in emotion.lower() for tok in ("panic", "fear", "shock", "terror")):
        eye_state = "wide_fear"
    elif any(tok in emotion.lower() for tok in ("serious", "suspect", "eerie", "dread")):
        eye_state = tr["force_eyes"] if tr["force_eyes"] != "open" else "squint"
    else:
        eye_state = tr["force_eyes"]
    if f"eyes_{eye_state}" not in parts:
        eye_state = "open"

    viseme = _viseme_from_amp(mouth_amp)
    if f"mouth_{viseme}" not in parts:
        viseme = "closed"

    # Assemble head sub-canvas so face features follow head rotation/nod perfectly
    head_grp = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    head_grp.alpha_composite(_rotate_around_pivot(parts["hair_back"], tr["hair_sway"] * 0.9, tuple(piv["hair_back"])))
    head_grp.alpha_composite(parts["head"])
    head_grp.alpha_composite(parts[f"eyes_{eye_state}"])
    head_grp.alpha_composite(parts[f"mouth_{viseme}"])
    head_grp.alpha_composite(_rotate_around_pivot(parts["hair_front"], -tr["hair_sway"] * 0.7, tuple(piv["hair_front"])))
    head_rot_img = _rotate_around_pivot(head_grp, tr["head_rot"], tuple(piv["head"]))

    # Assemble full body on local canvas
    char_canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    body_grp = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    body_grp.alpha_composite(_rotate_around_pivot(parts["arm_left"], tr["arm_l_rot"], tuple(piv["arm_left"])))
    body_grp.alpha_composite(parts["torso"])
    _paste_offset(body_grp, head_rot_img, 0.0, tr["head_y"])
    body_grp.alpha_composite(_rotate_around_pivot(parts["arm_right"], tr["arm_r_rot"], tuple(piv["arm_right"])))

    body_rot = _rotate_around_pivot(body_grp, tr["torso_rot"], tuple(piv["torso"]))
    _paste_offset(char_canvas, body_rot, tr["body_x"], tr["body_y"])
    return char_canvas


def render_2d_scene(shot: dict[str, Any]) -> dict[str, Any]:
    out_path = Path(shot["output_path"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    duration_sec = max(float(shot.get("duration_sec", 6.0)), 0.8)
    render_fps = int(shot.get("render_fps", 12))
    output_fps = int(shot.get("output_fps", 30))
    out_w = int(shot.get("output_width", 1080))
    out_h = int(shot.get("output_height", 1920))
    # Internal render resolution (720x1280 for crisp fast CPU anime rendering -> Lanczos 1080x1920)
    rw = int(shot.get("width", 720))
    rh = int(shot.get("height", 1280))

    char_id = str(shot.get("character", "aarav")).strip().lower()
    chars_root = Path(shot.get("characters_dir", REPO_ROOT / "assets" / "characters"))
    rig_dir = chars_root / char_id / "rig_2d"
    if not (rig_dir / "rig.json").exists():
        # Explicit fallback only between existing registered cast rigs
        fallback = chars_root / "aarav" / "rig_2d"
        if not (fallback / "rig.json").exists():
            raise FileNotFoundError(
                f"No 2D skeletal rig found for character='{char_id}' under {chars_root}. "
                f"Run scripts/generate_starter_assets.py first."
            )
        rig_dir = fallback

    meta, parts = _load_rig(rig_dir)
    envelope = _load_lipsync(shot.get("lipsync_json"))

    pose = str(shot.get("action_pose", "idle_breathe"))
    emotion = str(shot.get("emotion", "tense"))
    cam_move = str(shot.get("camera_move", "dolly_in"))
    env_id = str(shot.get("environment", "sleeper_coach"))
    scene_id = int(shot.get("scene_id", 1))
    is_dread = any(tok in emotion.lower() for tok in ("dread", "panic", "shock", "terror")) or cam_move == "shake"

    far_layer, mid_layer = _render_environment_base(env_id, rw, rh)
    total_frames = max(int(round(duration_sec * render_fps)), render_fps)

    # Pre-generate deterministic particles (rain streaks + drifting dust/mist motes)
    rng = np.random.default_rng(100 + scene_id)
    rain_n = 44 if env_id in ("sleeper_coach", "foggy_lane", "night_platform") else 16
    rain_x = rng.uniform(0, rw, rain_n)
    rain_y = rng.uniform(0, rh, rain_n)
    rain_spd = rng.uniform(420, 760, rain_n)
    mote_n = 28
    mote_x = rng.uniform(0, rw, mote_n)
    mote_y = rng.uniform(rh * 0.15, rh * 0.90, mote_n)
    mote_spd = rng.uniform(18, 46, mote_n)

    # Pipe raw RGB24 frames directly into FFmpeg -> zero temp PNG bloat!
    ff_cmd = [
        "ffmpeg",
        "-y",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{rw}x{rh}",
        "-r", str(render_fps),
        "-i", "-",
        "-vf", f"scale={out_w}:{out_h}:flags=lanczos,fps={output_fps},format=yuv420p",
        "-t", f"{duration_sec:.3f}",
        "-an",
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "20",
        "-pix_fmt", "yuv420p",
        str(out_path),
    ]
    proc = subprocess.Popen(ff_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    max_pan = int(far_layer.width - rw)
    base_char_scale = 1.24 if pose in ("talk_panic", "point_warning", "look_over_shoulder") else 1.12
    if meta.get("is_entity"):
        base_char_scale = 1.18

    for f in range(total_frames):
        t = f / float(render_fps)
        frac = t / max(duration_sec, 0.1)
        mouth_amp = envelope[min(f, len(envelope) - 1)] if envelope else (
            0.35 * max(0.0, math.sin(t * 7.5)) if pose.startswith("talk") else 0.0
        )

        # Parallax camera offsets
        zoom = 1.0
        pan_x = max_pan * 0.5
        shake_x = shake_y = 0.0
        if cam_move == "dolly_in":
            zoom = 1.0 + 0.12 * frac
        elif cam_move == "dolly_out":
            zoom = 1.12 - 0.10 * frac
        elif cam_move == "pan_left":
            pan_x = max_pan * (0.85 - 0.70 * frac)
        elif cam_move == "pan_right":
            pan_x = max_pan * (0.15 + 0.70 * frac)
        elif cam_move == "shake":
            zoom = 1.06 + 0.04 * math.sin(t * 8.0)
            shake_x = math.sin(t * 27.0) * 11.0
            shake_y = math.cos(t * 23.0) * 8.0

        # Scroll far layer faster for sleeper coach motion effect!
        if env_id == "sleeper_coach":
            far_x = int((t * 140) % max(max_pan, 1))
        else:
            far_x = int(max(0, min(max_pan, pan_x * 0.45 + max_pan * 0.25)))
        mid_x = int(max(0, min(max_pan, pan_x)))

        canvas = Image.new("RGBA", (rw, rh), (*NAVY_DARK, 255))
        canvas.alpha_composite(far_layer.crop((far_x, 0, far_x + rw, rh)), (0, 0))
        canvas.alpha_composite(mid_layer.crop((mid_x, 0, mid_x + rw, rh)), (0, 0))

        # Rolling foreground mist band (behind character lower torso)
        mist_shift = int(math.sin(t * 0.9 + scene_id) * 65)
        mist = Image.new("RGBA", (rw, rh), (0, 0, 0, 0))
        md = ImageDraw.Draw(mist)
        md.ellipse([-140 + mist_shift, int(rh * 0.62), rw + 140 + mist_shift, int(rh * 0.96)], fill=(*TEAL_BRIGHT, 38))
        mist = mist.filter(ImageFilter.GaussianBlur(24))
        canvas = Image.alpha_composite(canvas, mist)

        # Articulated anime character!
        char_img = _compose_character(
            meta,
            parts,
            t=t,
            pose=pose,
            emotion=emotion,
            mouth_amp=mouth_amp,
            frame_idx=f,
            render_fps=render_fps,
        )
        cscale = base_char_scale * zoom
        cw2 = int(round(char_img.width * cscale))
        ch2 = int(round(char_img.height * cscale))
        char_scaled = char_img.resize((cw2, ch2), resample=Image.Resampling.BILINEAR)
        # Keep head/face cleanly centered inside Shorts 4:5 safe zone (y ≈ 300..1120 on 720x1280)
        cx = int((rw - cw2) * 0.5 + shake_x)
        cy = int(rh * 0.16 + shake_y - (zoom - 1.0) * 140)
        canvas.alpha_composite(char_scaled, (cx, cy))

        # Rain streaks & drifting dust motes
        fx_layer = Image.new("RGBA", (rw, rh), (0, 0, 0, 0))
        fd = ImageDraw.Draw(fx_layer)
        for i in range(rain_n):
            ry = (rain_y[i] + t * rain_spd[i]) % (rh + 60) - 30
            rx = (rain_x[i] - t * 90.0) % rw
            fd.line([(rx, ry), (rx - 7, ry + 34)], fill=(182, 224, 236, 74 if env_id != "sleeper_coach" else 52), width=2)
        for i in range(mote_n):
            my = (mote_y[i] - t * mote_spd[i]) % rh
            mx = (mote_x[i] + math.sin(t * 1.4 + i) * 18.0) % rw
            r = 2 + (i % 3)
            col = (*AMBER, 95) if (meta.get("has_lantern") or i % 3 == 0) else (168, 224, 232, 75)
            fd.ellipse([mx - r, my - r, mx + r, my + r], fill=col)

        # Dread anime speedlines on climax/panic/shake beats!
        if is_dread:
            cx0, cy0 = rw // 2, int(rh * 0.42)
            line_alpha = int(78 + 42 * abs(math.sin(t * 14.0)))
            for k in range(20):
                ang = (k / 20.0) * 2.0 * math.pi + math.sin(t * 16.0 + k) * 0.04
                r1 = 230 + (k % 3) * 32
                r2 = 580
                col = (*DREAD, line_alpha) if k % 4 == 0 else (210, 232, 238, int(line_alpha * 0.55))
                fd.line(
                    [(cx0 + math.cos(ang) * r1, cy0 + math.sin(ang) * r1),
                     (cx0 + math.cos(ang) * r2, cy0 + math.sin(ang) * r2)],
                    fill=col,
                    width=3,
                )

        # Subtle overhead light flicker overlay
        flicker_hit = math.sin(t * 17.3 + scene_id) * math.sin(t * 6.7) > 0.87
        if flicker_hit:
            fd.rectangle([0, 0, rw, rh], fill=(0, 6, 12, 95))
        elif meta.get("has_lantern"):
            pulse_a = int(18 + 10 * math.sin(t * 5.2))
            fd.rectangle([0, 0, rw, rh], fill=(*AMBER, pulse_a))

        canvas = Image.alpha_composite(canvas, fx_layer)
        proc.stdin.write(canvas.convert("RGB").tobytes())

    proc.stdin.close()
    stderr = proc.stderr.read().decode("utf-8", errors="ignore") if proc.stderr else ""
    rc = proc.wait(timeout=180)
    if rc != 0:
        raise RuntimeError(f"FFmpeg pipe failed while encoding 2D anime scene {scene_id} (exit {rc}): {stderr[-1000:]}")

    return {
        "engine": "rig_2d",
        "character": meta.get("char_id", char_id),
        "frames_rendered": total_frames,
        "render_fps": render_fps,
        "output_fps": output_fps,
        "output_path": str(out_path),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Render genuine 2D skeletal anime shot.")
    parser.add_argument("shot_json", help="Path to shot specification JSON.")
    args = parser.parse_args()
    shot = json.loads(Path(args.shot_json).read_text(encoding="utf-8"))
    result = render_2d_scene(shot)
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
