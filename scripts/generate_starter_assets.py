#!/usr/bin/env python3
"""Generate original, CC0-safe starter assets for ShortsFactory AI.

Outputs:
- assets/characters/<char_id>/rig_2d/*.png + rig.json (aarav, buzurg_tt, shadow_entity)
- assets/sfx/{whoosh,door_creak,boom,heartbeat,train_horn,footsteps,flicker_buzz}.wav
- assets/bgm/{dark_drone_loop,mystery_tension_loop}.wav
"""

from __future__ import annotations

import json
import math
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

REPO_ROOT = Path(__file__).resolve().parents[1]
CHARS_DIR = REPO_ROOT / "assets" / "characters"
SFX_DIR = REPO_ROOT / "assets" / "sfx"
BGM_DIR = REPO_ROOT / "assets" / "bgm"

# Shared anime horror palette (from docs/CHARACTER_BIBLE.md)
INK = (7, 10, 16, 255)
NAVY = (11, 19, 32, 255)
TEAL_RIM = (31, 78, 95, 255)
TEAL_GLOW = (54, 152, 174, 255)
AMBER = (232, 168, 56, 255)
AMBER_LIGHT = (255, 206, 112, 255)
SKIN = (233, 212, 192, 255)
SKIN_SHADOW = (182, 156, 146, 255)
DREAD = (139, 30, 36, 255)
WHITE = (242, 245, 248, 255)
TRANSPARENT = (0, 0, 0, 0)

# Canvas dimensions for every part (aligned around a 512x768 character space)
# All parts share a generous local canvas with explicit pivots in rig.json.
SR = 48000


def _save_wav(path: Path, samples: np.ndarray, sample_rate: int = SR) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    peak = float(np.max(np.abs(samples))) if samples.size else 0.0
    if peak > 0.98:
        samples = samples * (0.95 / peak)
    pcm = np.clip(samples * 32767.0, -32768, 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    return path


def generate_sfx_assets() -> list[Path]:
    created: list[Path] = []
    rng = np.random.default_rng(42)

    # 1. whoosh.wav (0.9s filtered noise sweep)
    t = np.linspace(0, 0.9, int(SR * 0.9), endpoint=False)
    noise = rng.standard_normal(t.size)
    # Simple moving-average smoothing with time-varying window approximation
    env = np.sin(np.pi * (t / 0.9)) ** 1.7
    low = np.convolve(noise, np.ones(45) / 45.0, mode="same")
    mid = np.convolve(noise, np.ones(12) / 12.0, mode="same")
    sweep = (1.0 - np.abs(t / 0.45 - 1.0)) * mid + np.abs(t / 0.45 - 1.0) * low
    whoosh = sweep * env * 1.4
    created.append(_save_wav(SFX_DIR / "whoosh.wav", whoosh))

    # 2. door_creak.wav (1.4s metallic scrape + low harmonic groan)
    t = np.linspace(0, 1.4, int(SR * 1.4), endpoint=False)
    freq = 165.0 + 75.0 * np.sin(2 * np.pi * 1.3 * t) + 18.0 * np.sin(2 * np.pi * 9.0 * t)
    phase = 2 * np.pi * np.cumsum(freq) / SR
    groan = 0.35 * np.sin(phase) + 0.18 * np.sin(2.03 * phase) + 0.10 * np.sin(3.98 * phase)
    jitter = 0.55 + 0.45 * np.sin(2 * np.pi * 24.0 * t + 1.2 * np.sin(2 * np.pi * 3.1 * t))
    env = np.minimum(t / 0.15, 1.0) * np.exp(-1.5 * np.maximum(t - 0.35, 0.0))
    creak = groan * jitter * env * 0.85
    created.append(_save_wav(SFX_DIR / "door_creak.wav", creak))

    # 3. boom.wav (1.8s cinematic horror sub-drop impact)
    t = np.linspace(0, 1.8, int(SR * 1.8), endpoint=False)
    f_boom = 110.0 * np.exp(-2.8 * t) + 34.0
    ph = 2 * np.pi * np.cumsum(f_boom) / SR
    sub = np.sin(ph) * np.exp(-2.1 * t)
    thump = 0.4 * np.convolve(rng.standard_normal(t.size), np.ones(80) / 80.0, mode="same") * np.exp(-9.0 * t)
    boom = np.tanh((sub * 1.3 + thump * 1.8) * 1.4) * 0.82
    created.append(_save_wav(SFX_DIR / "boom.wav", boom))

    # 4. heartbeat.wav (2.4s lub-dub tension pulse)
    t = np.linspace(0, 2.4, int(SR * 2.4), endpoint=False)
    hb = np.zeros_like(t)
    for beat_t, amp, dur in [(0.15, 0.85, 0.16), (0.39, 0.58, 0.14), (1.35, 0.90, 0.16), (1.59, 0.62, 0.14)]:
        mask = t >= beat_t
        lt = t[mask] - beat_t
        pulse = amp * np.sin(2 * np.pi * 54.0 * lt) * np.exp(-lt / (dur * 0.32)) * np.minimum(lt / 0.012, 1.0)
        hb[mask] += pulse
    created.append(_save_wav(SFX_DIR / "heartbeat.wav", hb * 0.92))

    # 5. train_horn.wav (2.6s distant Indian railway dual-tone horn)
    t = np.linspace(0, 2.6, int(SR * 2.6), endpoint=False)
    env = np.minimum(t / 0.25, 1.0) * np.exp(-1.1 * np.maximum(t - 1.2, 0.0))
    f1, f2 = 242.0, 304.0
    horn = (
        0.35 * np.sin(2 * np.pi * f1 * t)
        + 0.22 * np.sin(2 * np.pi * f1 * 2 * t)
        + 0.28 * np.sin(2 * np.pi * f2 * t)
        + 0.15 * np.sin(2 * np.pi * f2 * 2 * t)
        + 0.06 * np.sin(2 * np.pi * f1 * 3 * t)
    )
    horn = np.tanh(horn * 1.15) * env * 0.58
    created.append(_save_wav(SFX_DIR / "train_horn.wav", horn))

    # 6. footsteps.wav (2.4s slow eerie echoing footsteps on platform)
    t = np.linspace(0, 2.4, int(SR * 2.4), endpoint=False)
    steps = np.zeros_like(t)
    for step_t in (0.15, 0.80, 1.45, 2.05):
        mask = t >= step_t
        lt = t[mask] - step_t
        click = rng.standard_normal(lt.size)
        click = np.convolve(click, np.ones(18) / 18.0, mode="same")
        thud = 0.55 * np.sin(2 * np.pi * 85.0 * lt) * np.exp(-lt / 0.045)
        tail = 0.35 * click * np.exp(-lt / 0.09)
        steps[mask] += (thud + tail)
    created.append(_save_wav(SFX_DIR / "footsteps.wav", steps * 0.82))

    # 7. flicker_buzz.wav (1.8s fluorescent tube hum + erratic sputter)
    t = np.linspace(0, 1.8, int(SR * 1.8), endpoint=False)
    hum = 0.24 * np.sin(2 * np.pi * 100.0 * t) + 0.14 * np.sin(2 * np.pi * 200.0 * t) + 0.08 * np.sin(2 * np.pi * 300.0 * t)
    sputter = (np.sin(2 * np.pi * 11.0 * t) * np.sin(2 * np.pi * 3.7 * t) > 0.15).astype(np.float32)
    buzz = (hum * (0.25 + 0.75 * sputter)) + 0.04 * rng.standard_normal(t.size) * sputter
    env = np.minimum(t / 0.05, 1.0) * np.minimum((1.8 - t) / 0.1, 1.0)
    created.append(_save_wav(SFX_DIR / "flicker_buzz.wav", buzz * env * 0.75))

    return created


def generate_bgm_assets() -> list[Path]:
    created: list[Path] = []
    rng = np.random.default_rng(7)
    dur = 16.0
    t = np.linspace(0, dur, int(SR * dur), endpoint=False)

    # Seamless crossfade window at loop edges
    loop_env = np.ones_like(t)
    fade_n = int(SR * 0.8)
    loop_env[:fade_n] = np.linspace(0, 1, fade_n)
    loop_env[-fade_n:] = np.linspace(1, 0, fade_n)

    # 1. dark_drone_loop.wav (deep navy horror drone, minor-2nd tension)
    lfo1 = 0.75 + 0.25 * np.sin(2 * np.pi * (1.0 / 8.0) * t)
    lfo2 = 0.70 + 0.30 * np.sin(2 * np.pi * (1.0 / 5.33) * t + 1.1)
    drone = (
        0.34 * np.sin(2 * np.pi * 55.0 * t) * lfo1
        + 0.22 * np.sin(2 * np.pi * 82.41 * t) * lfo2
        + 0.14 * np.sin(2 * np.pi * 58.27 * t) * (1.0 - 0.5 * lfo1)  # eerie minor 2nd
        + 0.09 * np.sin(2 * np.pi * 110.0 * t + 0.2 * np.sin(2 * np.pi * 0.25 * t))
    )
    wind = np.convolve(rng.standard_normal(t.size), np.ones(160) / 160.0, mode="same") * 0.35
    created.append(_save_wav(BGM_DIR / "dark_drone_loop.wav", (drone + wind) * loop_env * 0.55))

    # 2. mystery_tension_loop.wav (subtle pulsing bass + glassy high shimmer)
    pulse = 0.6 + 0.4 * (np.sin(2 * np.pi * 0.75 * t) ** 2)
    tension = (
        0.30 * np.sin(2 * np.pi * 49.0 * t) * pulse
        + 0.20 * np.sin(2 * np.pi * 73.42 * t)
        + 0.12 * np.sin(2 * np.pi * 103.83 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * 0.1875 * t))
        + 0.05 * np.sin(2 * np.pi * 587.33 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * 0.125 * t))
    )
    air = np.convolve(rng.standard_normal(t.size), np.ones(90) / 90.0, mode="same") * 0.18
    created.append(_save_wav(BGM_DIR / "mystery_tension_loop.wav", (tension + air) * loop_env * 0.52))

    return created


def _new_layer(w: int = 512, h: int = 768) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGBA", (w, h), TRANSPARENT)
    return img, ImageDraw.Draw(img)


def _save_part(char_dir: Path, name: str, img: Image.Image) -> str:
    char_dir.mkdir(parents=True, exist_ok=True)
    out = char_dir / f"{name}.png"
    img.save(out, format="PNG")
    return out.name


def _draw_anime_eyes(
    char_dir: Path,
    *,
    eye_y: int,
    lx: int,
    rx: int,
    eye_w: int,
    eye_h: int,
    iris_col: tuple[int, int, int, int],
    brow_col: tuple[int, int, int, int],
    thick_brow: bool = False,
) -> dict[str, str]:
    files: dict[str, str] = {}

    # Open
    im, d = _new_layer()
    for cx, side in ((lx, -1), (rx, 1)):
        # Eyebrow
        bh = 10 if thick_brow else 6
        d.polygon(
            [(cx - eye_w // 2 - 4, eye_y - eye_h - 10), (cx + eye_w // 2 + 4, eye_y - eye_h - (6 if side == -1 else 10)),
             (cx + eye_w // 2 + 4, eye_y - eye_h - (6 if side == -1 else 10) + bh), (cx - eye_w // 2 - 4, eye_y - eye_h - 10 + bh)],
            fill=brow_col,
        )
        # Sclera
        d.rounded_rectangle([cx - eye_w // 2, eye_y - eye_h // 2, cx + eye_w // 2, eye_y + eye_h // 2], radius=12, fill=WHITE, outline=INK, width=5)
        # Upper anime lash arc
        d.arc([cx - eye_w // 2 - 2, eye_y - eye_h // 2 - 3, cx + eye_w // 2 + 2, eye_y + eye_h // 2], start=190, end=350, fill=INK, width=8)
        # Iris & pupil
        ir = int(min(eye_w, eye_h) * 0.42)
        d.ellipse([cx - ir, eye_y - ir, cx + ir, eye_y + ir], fill=iris_col, outline=INK, width=3)
        pr = max(ir // 2, 5)
        d.ellipse([cx - pr, eye_y - pr, cx + pr, eye_y + pr], fill=INK)
        # Crisp catchlight
        d.ellipse([cx - ir // 2 - 2, eye_y - ir // 2 - 2, cx - ir // 2 + 6, eye_y - ir // 2 + 6], fill=WHITE)
    files["open"] = _save_part(char_dir, "eyes_open", im)

    # Blink
    im, d = _new_layer()
    for cx in (lx, rx):
        d.line([(cx - eye_w // 2 - 2, eye_y + 4), (cx + eye_w // 2 + 2, eye_y + 4)], fill=INK, width=8)
        d.line([(cx - eye_w // 2 - 4, eye_y - eye_h - 4), (cx + eye_w // 2 + 4, eye_y - eye_h - 2)], fill=brow_col, width=9 if thick_brow else 6)
    files["blink"] = _save_part(char_dir, "eyes_blink", im)

    # Wide fear
    im, d = _new_layer()
    for cx in (lx, rx):
        d.line([(cx - eye_w // 2 - 5, eye_y - eye_h - 18), (cx + eye_w // 2 + 5, eye_y - eye_h - 22)], fill=brow_col, width=9 if thick_brow else 6)
        ew2, eh2 = eye_w + 8, eye_h + 14
        d.ellipse([cx - ew2 // 2, eye_y - eh2 // 2, cx + ew2 // 2, eye_y + eh2 // 2], fill=WHITE, outline=INK, width=5)
        # Shrunken tense pupil
        pr = 7
        d.ellipse([cx - pr - 3, eye_y - pr - 3, cx + pr + 3, eye_y + pr + 3], fill=iris_col, outline=INK, width=2)
        d.ellipse([cx - pr // 2, eye_y - pr // 2, cx + pr // 2 + 1, eye_y + pr // 2 + 1], fill=INK)
        d.ellipse([cx + 4, eye_y - 7, cx + 9, eye_y - 2], fill=WHITE)
    files["wide_fear"] = _save_part(char_dir, "eyes_wide_fear", im)

    # Squint
    im, d = _new_layer()
    for cx in (lx, rx):
        d.line([(cx - eye_w // 2 - 4, eye_y - 16), (cx + eye_w // 2 + 4, eye_y - 12)], fill=brow_col, width=10 if thick_brow else 7)
        d.rounded_rectangle([cx - eye_w // 2, eye_y - 8, cx + eye_w // 2, eye_y + 10], radius=5, fill=WHITE, outline=INK, width=5)
        d.ellipse([cx - 8, eye_y - 6, cx + 8, eye_y + 8], fill=iris_col, outline=INK, width=2)
        d.ellipse([cx - 4, eye_y - 2, cx + 4, eye_y + 5], fill=INK)
    files["squint"] = _save_part(char_dir, "eyes_squint", im)

    return files


def _draw_mouth_visemes(char_dir: Path, *, cx: int, cy: int, w: int = 44) -> dict[str, str]:
    files: dict[str, str] = {}
    inside = (74, 24, 30, 255)
    tongue = (156, 56, 62, 255)

    # closed
    im, d = _new_layer()
    d.line([(cx - w // 2, cy), (cx + w // 2, cy + 2)], fill=INK, width=6)
    files["closed"] = _save_part(char_dir, "mouth_closed", im)

    # small_open
    im, d = _new_layer()
    d.rounded_rectangle([cx - w // 2 + 4, cy - 6, cx + w // 2 - 4, cy + 12], radius=8, fill=inside, outline=INK, width=5)
    d.line([(cx - w // 2 + 10, cy - 2), (cx + w // 2 - 10, cy - 2)], fill=WHITE, width=4)
    files["small_open"] = _save_part(char_dir, "mouth_small_open", im)

    # wide_open
    im, d = _new_layer()
    d.rounded_rectangle([cx - w // 2 - 2, cy - 10, cx + w // 2 + 2, cy + 26], radius=14, fill=inside, outline=INK, width=5)
    d.rectangle([cx - w // 2 + 8, cy - 6, cx + w // 2 - 8, cy + 1], fill=WHITE)
    d.pieslice([cx - w // 2 + 6, cy + 6, cx + w // 2 - 6, cy + 25], start=180, end=360, fill=tongue)
    files["wide_open"] = _save_part(char_dir, "mouth_wide_open", im)

    # o_shape
    im, d = _new_layer()
    d.ellipse([cx - 16, cy - 12, cx + 16, cy + 22], fill=inside, outline=INK, width=5)
    d.ellipse([cx - 9, cy + 6, cx + 9, cy + 18], fill=tongue)
    files["o_shape"] = _save_part(char_dir, "mouth_o_shape", im)

    return files


def build_aarav_rig() -> Path:
    cdir = CHARS_DIR / "aarav" / "rig_2d"
    hair = (27, 31, 42, 255)
    hair_hi = (52, 68, 92, 255)
    mustard = (158, 118, 48, 255)
    mustard_sh = (104, 76, 28, 255)
    undershirt = (46, 52, 64, 255)
    bag = (20, 23, 29, 255)
    silver = (195, 206, 218, 255)

    # hair_back
    im, d = _new_layer()
    d.polygon([(148, 230), (132, 130), (190, 74), (322, 74), (382, 132), (366, 240), (336, 286), (174, 286)], fill=hair, outline=INK, width=6)
    # jagged back hair spikes
    d.polygon([(146, 240), (126, 268), (168, 266)], fill=hair, outline=INK, width=5)
    d.polygon([(366, 242), (386, 270), (344, 268)], fill=hair, outline=INK, width=5)
    _save_part(cdir, "hair_back", im)

    # torso (mustard overshirt + dark grey tee + crossbody bag strap)
    im, d = _new_layer()
    # Neck
    d.rectangle([224, 282, 288, 355], fill=SKIN_SHADOW, outline=INK, width=6)
    # Shoulders & overshirt
    d.polygon([(142, 355), (370, 355), (402, 738), (110, 738)], fill=mustard, outline=INK, width=7)
    # Cel shade side
    d.polygon([(142, 355), (210, 355), (196, 738), (110, 738)], fill=mustard_sh)
    # Center dark grey undershirt V/panel
    d.polygon([(208, 352), (304, 352), (312, 738), (200, 738)], fill=undershirt, outline=INK, width=6)
    # Overshirt collar lapels
    d.polygon([(206, 344), (232, 424), (178, 404)], fill=mustard, outline=INK, width=6)
    d.polygon([(306, 344), (280, 424), (334, 404)], fill=mustard, outline=INK, width=6)
    # Crossbody black bag strap
    d.polygon([(164, 355), (198, 355), (346, 738), (308, 738)], fill=bag, outline=INK, width=5)
    # Cool teal rim highlight along right edge
    d.line([(368, 360), (398, 732)], fill=TEAL_GLOW, width=6)
    _save_part(cdir, "torso", im)

    # arm_left (with silver wristwatch!)
    im, d = _new_layer()
    d.rounded_rectangle([92, 360, 152, 628], radius=26, fill=mustard_sh, outline=INK, width=7)
    # Hand
    d.ellipse([96, 616, 148, 678], fill=SKIN, outline=INK, width=6)
    # Silver wristwatch
    d.rectangle([94, 594, 150, 614], fill=silver, outline=INK, width=4)
    d.ellipse([110, 590, 134, 618], fill=WHITE, outline=INK, width=3)
    d.line([(122, 604), (122, 594)], fill=INK, width=2)
    d.line([(122, 604), (130, 604)], fill=INK, width=2)
    _save_part(cdir, "arm_left", im)

    # arm_right (with subtle teal rim highlight)
    im, d = _new_layer()
    d.rounded_rectangle([360, 360, 420, 628], radius=26, fill=mustard, outline=INK, width=7)
    d.line([(414, 376), (414, 612)], fill=TEAL_GLOW, width=5)
    d.ellipse([364, 616, 416, 678], fill=SKIN, outline=INK, width=6)
    _save_part(cdir, "arm_right", im)

    # head
    im, d = _new_layer()
    # Ears
    d.ellipse([156, 198, 186, 248], fill=SKIN_SHADOW, outline=INK, width=5)
    d.ellipse([326, 198, 356, 248], fill=SKIN, outline=INK, width=5)
    # Face jawline
    d.polygon(
        [(172, 132), (340, 132), (344, 246), (298, 304), (256, 322), (214, 304), (168, 246)],
        fill=SKIN,
        outline=INK,
        width=7,
    )
    # Left-side cel shadow
    d.polygon([(172, 134), (216, 134), (210, 260), (256, 320), (214, 302), (170, 246)], fill=SKIN_SHADOW)
    # Nose
    d.line([(256, 212), (251, 242), (261, 244)], fill=INK, width=4)
    # Rim highlight on right cheek
    d.line([(338, 180), (336, 244), (296, 298)], fill=TEAL_GLOW, width=4)
    _save_part(cdir, "head", im)

    # hair_front (messy dark anime bangs)
    im, d = _new_layer()
    d.polygon(
        [
            (158, 176), (162, 114), (212, 74), (292, 68), (350, 108), (358, 184),
            (336, 152), (318, 194), (292, 148), (272, 198), (250, 144),
            (226, 196), (206, 148), (184, 192),
        ],
        fill=hair,
        outline=INK,
        width=6,
    )
    # Subtle anime hair sheen highlight
    d.line([(212, 112), (268, 100), (318, 118)], fill=hair_hi, width=6)
    _save_part(cdir, "hair_front", im)

    eyes = _draw_anime_eyes(cdir, eye_y=204, lx=216, rx=296, eye_w=46, eye_h=30, iris_col=(44, 58, 82, 255), brow_col=hair)
    mouths = _draw_mouth_visemes(cdir, cx=256, cy=274, w=42)

    rig = {
        "char_id": "aarav",
        "name": "Aarav",
        "canvas": [512, 768],
        "pivots": {
            "torso": [256, 720],
            "head": [256, 308],
            "hair_back": [256, 160],
            "hair_front": [256, 120],
            "arm_left": [122, 378],
            "arm_right": [390, 378],
        },
        "eyes": eyes,
        "mouths": mouths,
        "has_lantern": False,
    }
    rig_path = cdir / "rig.json"
    rig_path.write_text(json.dumps(rig, indent=2) + "\n", encoding="utf-8")
    return rig_path


def build_buzurg_tt_rig() -> Path:
    cdir = CHARS_DIR / "buzurg_tt" / "rig_2d"
    coat = (26, 37, 56, 255)
    coat_sh = (16, 22, 36, 255)
    brass = (181, 148, 73, 255)
    white_hair = (199, 204, 209, 255)
    old_skin = (206, 180, 158, 255)
    old_skin_sh = (158, 134, 120, 255)

    # hair_back (coat high collar & grey nape)
    im, d = _new_layer()
    d.polygon([(146, 210), (168, 118), (344, 118), (366, 210), (350, 290), (162, 290)], fill=white_hair, outline=INK, width=6)
    _save_part(cdir, "hair_back", im)

    # torso (tall weathered navy TT coat with brass buttons)
    im, d = _new_layer()
    d.rectangle([222, 286, 290, 355], fill=old_skin_sh, outline=INK, width=6)
    d.polygon([(126, 350), (386, 350), (426, 750), (88, 750)], fill=coat, outline=INK, width=7)
    d.polygon([(126, 350), (212, 350), (186, 750), (88, 750)], fill=coat_sh)
    # Double-breasted lapels
    d.polygon([(216, 345), (256, 460), (166, 420)], fill=coat, outline=INK, width=6)
    d.polygon([(296, 345), (256, 460), (346, 420)], fill=coat, outline=INK, width=6)
    # White shirt triangle
    d.polygon([(228, 348), (284, 348), (256, 434)], fill=(214, 218, 224, 255), outline=INK, width=4)
    # Brass buttons
    for by in (478, 540, 602, 664):
        d.ellipse([212, by - 9, 230, by + 9], fill=brass, outline=INK, width=3)
        d.ellipse([282, by - 9, 300, by + 9], fill=brass, outline=INK, width=3)
    # Amber lantern bounce rim on right coat edge
    d.line([(384, 358), (422, 742)], fill=AMBER, width=7)
    _save_part(cdir, "torso", im)

    # arm_left
    im, d = _new_layer()
    d.rounded_rectangle([74, 360, 138, 646], radius=28, fill=coat_sh, outline=INK, width=7)
    d.ellipse([80, 636, 132, 696], fill=old_skin_sh, outline=INK, width=6)
    _save_part(cdir, "arm_left", im)

    # arm_right holding antique glowing brass lantern!
    im, d = _new_layer()
    d.rounded_rectangle([374, 360, 438, 578], radius=28, fill=coat, outline=INK, width=7)
    d.ellipse([380, 560, 434, 616], fill=old_skin, outline=INK, width=6)
    # Lantern glow halo
    glow = Image.new("RGBA", (512, 768), TRANSPARENT)
    gd = ImageDraw.Draw(glow)
    gd.ellipse([338, 588, 488, 748], fill=(255, 183, 77, 155))
    glow = glow.filter(ImageFilter.GaussianBlur(24))
    im = Image.alpha_composite(im, glow)
    d = ImageDraw.Draw(im)
    # Lantern metal cage + warm glass core
    d.line([(407, 598), (407, 622)], fill=brass, width=6)
    d.rounded_rectangle([382, 620, 432, 634], radius=5, fill=brass, outline=INK, width=4)
    d.rounded_rectangle([376, 632, 438, 706], radius=10, fill=AMBER_LIGHT, outline=INK, width=5)
    d.line([(396, 632), (396, 706)], fill=brass, width=4)
    d.line([(418, 632), (418, 706)], fill=brass, width=4)
    d.rounded_rectangle([372, 704, 442, 720], radius=5, fill=brass, outline=INK, width=4)
    _save_part(cdir, "arm_right", im)

    # head (with weathered wrinkles & thick white moustache)
    im, d = _new_layer()
    d.ellipse([156, 198, 186, 250], fill=old_skin_sh, outline=INK, width=5)
    d.ellipse([326, 198, 356, 250], fill=old_skin, outline=INK, width=5)
    d.polygon(
        [(172, 132), (340, 132), (344, 252), (304, 308), (256, 326), (208, 308), (168, 252)],
        fill=old_skin,
        outline=INK,
        width=7,
    )
    d.polygon([(172, 134), (218, 134), (212, 266), (256, 324), (208, 306), (170, 252)], fill=old_skin_sh)
    # Age lines
    d.line([(196, 224), (208, 242)], fill=INK, width=3)
    d.line([(316, 224), (304, 242)], fill=INK, width=3)
    d.line([(256, 206), (252, 244), (262, 246)], fill=INK, width=4)
    # Distinguished white-streaked moustache
    d.polygon([(204, 262), (256, 248), (308, 262), (302, 276), (256, 264), (210, 276)], fill=white_hair, outline=INK, width=4)
    _save_part(cdir, "head", im)

    # hair_front -> vintage peaked railway cap!
    im, d = _new_layer()
    d.polygon([(148, 146), (168, 84), (344, 84), (364, 146)], fill=coat, outline=INK, width=6)
    # Brass cap band & badge
    d.rectangle([156, 126, 356, 148], fill=coat_sh, outline=INK, width=5)
    d.ellipse([240, 96, 272, 124], fill=brass, outline=INK, width=3)
    # Visor brim
    d.polygon([(152, 146), (360, 146), (346, 168), (166, 168)], fill=(12, 16, 24, 255), outline=INK, width=6)
    _save_part(cdir, "hair_front", im)

    eyes = _draw_anime_eyes(
        cdir,
        eye_y=206,
        lx=216,
        rx=296,
        eye_w=42,
        eye_h=24,
        iris_col=(62, 68, 76, 255),
        brow_col=white_hair,
        thick_brow=True,
    )
    mouths = _draw_mouth_visemes(cdir, cx=256, cy=284, w=38)

    rig = {
        "char_id": "buzurg_tt",
        "name": "Buzurg TT",
        "canvas": [512, 768],
        "pivots": {
            "torso": [256, 735],
            "head": [256, 314],
            "hair_back": [256, 160],
            "hair_front": [256, 130],
            "arm_left": [106, 378],
            "arm_right": [406, 378],
        },
        "eyes": eyes,
        "mouths": mouths,
        "has_lantern": True,
    }
    rig_path = cdir / "rig.json"
    rig_path.write_text(json.dumps(rig, indent=2) + "\n", encoding="utf-8")
    return rig_path


def build_shadow_entity_rig() -> Path:
    cdir = CHARS_DIR / "shadow_entity" / "rig_2d"
    obs = (5, 7, 11, 248)
    rim = (45, 125, 138, 255)
    eye_slit = (216, 243, 247, 255)

    # hair_back (wispy spectral aura tendrils)
    im, d = _new_layer()
    d.ellipse([130, 56, 382, 312], fill=(24, 68, 82, 85))
    im = im.filter(ImageFilter.GaussianBlur(18))
    _save_part(cdir, "hair_back", im)

    # torso (elongated uncanny silhouette)
    im, d = _new_layer()
    d.polygon([(142, 300), (370, 300), (392, 760), (120, 760)], fill=obs)
    d.line([(144, 304), (122, 756)], fill=rim, width=7)
    d.line([(368, 304), (390, 756)], fill=rim, width=7)
    _save_part(cdir, "torso", im)

    # elongated arms
    im, d = _new_layer()
    d.polygon([(104, 310), (154, 310), (126, 708), (94, 700)], fill=obs)
    d.line([(104, 312), (94, 698)], fill=rim, width=5)
    _save_part(cdir, "arm_left", im)

    im, d = _new_layer()
    d.polygon([(358, 310), (408, 310), (418, 700), (386, 708)], fill=obs)
    d.line([(408, 312), (418, 698)], fill=rim, width=5)
    _save_part(cdir, "arm_right", im)

    # head (smooth elongated oval)
    im, d = _new_layer()
    d.ellipse([172, 92, 340, 318], fill=obs, outline=rim, width=6)
    _save_part(cdir, "head", im)

    # hair_front (transparent minimal wisps)
    im, d = _new_layer()
    d.polygon([(180, 128), (206, 70), (242, 114), (272, 66), (312, 118), (336, 98), (330, 140), (186, 140)], fill=obs)
    _save_part(cdir, "hair_front", im)

    # Eerie glowing white eye slits
    eyes: dict[str, str] = {}
    for state, eh in (("open", 9), ("blink", 2), ("wide_fear", 20), ("squint", 5)):
        im, d = _new_layer()
        glow = Image.new("RGBA", (512, 768), TRANSPARENT)
        gd = ImageDraw.Draw(glow)
        for cx in (220, 292):
            gd.ellipse([cx - 24, 198 - eh - 6, cx + 24, 198 + eh + 6], fill=(120, 224, 236, 160))
        glow = glow.filter(ImageFilter.GaussianBlur(8))
        im = Image.alpha_composite(im, glow)
        d = ImageDraw.Draw(im)
        for cx in (220, 292):
            d.ellipse([cx - 18, 198 - eh, cx + 18, 198 + eh], fill=eye_slit)
        eyes[state] = _save_part(cdir, f"eyes_{state}", im)

    # Spectral mouth slit visemes
    mouths: dict[str, str] = {}
    for vis, mh, mw in (("closed", 3, 28), ("small_open", 10, 32), ("wide_open", 24, 38), ("o_shape", 20, 20)):
        im, d = _new_layer()
        if vis == "closed":
            d.line([(256 - mw // 2, 266), (256 + mw // 2, 266)], fill=rim, width=4)
        else:
            d.ellipse([256 - mw // 2, 266 - mh // 2, 256 + mw // 2, 266 + mh // 2], fill=(2, 4, 8, 255), outline=eye_slit, width=3)
        mouths[vis] = _save_part(cdir, f"mouth_{vis}", im)

    rig = {
        "char_id": "shadow_entity",
        "name": "Shadow Entity",
        "canvas": [512, 768],
        "pivots": {
            "torso": [256, 740],
            "head": [256, 304],
            "hair_back": [256, 170],
            "hair_front": [256, 118],
            "arm_left": [128, 322],
            "arm_right": [384, 322],
        },
        "eyes": eyes,
        "mouths": mouths,
        "has_lantern": False,
        "is_entity": True,
    }
    rig_path = cdir / "rig.json"
    rig_path.write_text(json.dumps(rig, indent=2) + "\n", encoding="utf-8")
    return rig_path


def main() -> int:
    sfx = generate_sfx_assets()
    bgm = generate_bgm_assets()
    rigs = [build_aarav_rig(), build_buzurg_tt_rig(), build_shadow_entity_rig()]
    print(f"Generated {len(rigs)} articulated 2D anime rigs:")
    for r in rigs:
        print(f"  - {r.relative_to(REPO_ROOT)}")
    print(f"Generated {len(sfx)} SFX WAV files in assets/sfx/")
    print(f"Generated {len(bgm)} BGM WAV loops in assets/bgm/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
