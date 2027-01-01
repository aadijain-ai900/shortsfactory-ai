"""Modular animation engine router (Blender 3D .blend auto-detect -> CPU-safe 2D skeletal rig).

Strict anti-fake-animation contract:
- NEVER falls back to static PNG slideshows, mock bars, or Unsplash/Pexels/Pixabay photo zooms.
- If neither Blender .blend nor 2D skeletal rig assets can render, raises RuntimeError loudly.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from src.schemas.artifacts import ChannelConfig, SceneSpec
from src.utils.config import REPO_ROOT


def has_blender() -> bool:
    return shutil.which("blender") is not None


def resolve_engine_for_character(character: str, config: ChannelConfig) -> tuple[str, Path | None]:
    """Select 'blender' if a .blend rig & Blender CLI exist, else 'rig_2d'."""
    chars_dir = Path(config.animation.assets_characters_dir)
    if not chars_dir.is_absolute():
        chars_dir = REPO_ROOT / chars_dir

    char_id = (character or config.animation.default_character).strip().lower()
    blend_path = chars_dir / char_id / f"{char_id}.blend"
    rig_2d_json = chars_dir / char_id / "rig_2d" / "rig.json"
    default_rig_2d_json = chars_dir / config.animation.default_character / "rig_2d" / "rig.json"

    choice = config.animation.engine
    if choice in ("auto", "blender") and has_blender() and blend_path.is_file():
        return "blender", blend_path
    if choice == "blender" and (not has_blender() or not blend_path.is_file()):
        raise RuntimeError(
            f"Blender engine explicitly requested for character='{char_id}', "
            f"but blender_installed={has_blender()} and blend_exists={blend_path.is_file()} ({blend_path})."
        )

    if rig_2d_json.is_file():
        return "rig_2d", rig_2d_json
    if default_rig_2d_json.is_file():
        return "rig_2d", default_rig_2d_json

    raise RuntimeError(
        f"GENUINE ANIMATION ERROR: Neither Blender .blend rig ({blend_path}) nor 2D skeletal rig "
        f"({rig_2d_json}) found. Run `python3 scripts/generate_starter_assets.py` first. "
        f"Refusing silent fallback to static/stock frames."
    )


def render_animated_scene(
    *,
    scene: SceneSpec,
    duration_sec: float,
    output_path: Path,
    lipsync_json: Path | None,
    config: ChannelConfig,
    work_dir: Path,
) -> dict[str, Any]:
    """Render one genuinely animated vertical 9:16 anime shot matched to exact audio duration."""
    character = scene.character or config.animation.default_character
    engine, asset_path = resolve_engine_for_character(character, config)
    chars_dir = Path(config.animation.assets_characters_dir)
    if not chars_dir.is_absolute():
        chars_dir = REPO_ROOT / chars_dir

    work_dir.mkdir(parents=True, exist_ok=True)
    shot_file = work_dir / f"shot_{scene.scene_id:02d}.json"
    shot_payload = {
        "scene_id": scene.scene_id,
        "output_path": str(output_path),
        "duration_sec": round(float(duration_sec), 3),
        "render_fps": config.animation.render_fps,
        "output_fps": config.animation.output_fps,
        "width": config.animation.blender_width,
        "height": config.animation.blender_height,
        "output_width": config.channel.width,
        "output_height": config.channel.height,
        "character": character,
        "characters_dir": str(chars_dir),
        "emotion": scene.emotion,
        "action_pose": scene.action_pose,
        "mouth_viseme_hint": scene.mouth_viseme_hint,
        "camera_move": scene.camera_move,
        "environment": scene.environment,
        "lipsync_json": str(lipsync_json) if lipsync_json else None,
    }
    shot_file.write_text(json.dumps(shot_payload, indent=2) + "\n", encoding="utf-8")

    if engine == "blender":
        assert asset_path is not None
        raw_out = work_dir / f"blender_raw_{scene.scene_id:02d}.mp4"
        shot_payload["output_path"] = str(raw_out)
        shot_file.write_text(json.dumps(shot_payload, indent=2) + "\n", encoding="utf-8")
        script = REPO_ROOT / "scripts" / "render_blender_scene.py"
        cmd = [
            "blender",
            "--background",
            str(asset_path),
            "--python",
            str(script),
            "--",
            str(shot_file),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False)
        if proc.returncode != 0 or not raw_out.exists():
            raise RuntimeError(
                f"Blender render failed for scene {scene.scene_id} (exit {proc.returncode}): "
                f"{(proc.stderr or proc.stdout)[-1000:]}"
            )
        # Lanczos upscale 720x1280 @ 12fps -> 1080x1920 @ 30fps
        from src.utils.ffmpeg_helpers import run_ffmpeg

        run_ffmpeg(
            [
                "ffmpeg", "-y", "-i", str(raw_out),
                "-vf", f"scale={config.channel.width}:{config.channel.height}:flags=lanczos,fps={config.animation.output_fps},format=yuv420p",
                "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "20",
                str(output_path),
            ],
            timeout=120,
        )
        return {
            "engine": "blender_3d",
            "model_used": f"blender:{asset_path.name}",
            "character": character,
            "output_path": str(output_path),
        }

    # CPU-safe genuine 2D skeletal anime rig engine
    import sys

    sys_path_str = str(REPO_ROOT)
    if sys_path_str not in sys.path:
        sys.path.insert(0, sys_path_str)
    from scripts.render_2d_rig import render_2d_scene

    res = render_2d_scene(shot_payload)
    return {
        "engine": "rig_2d",
        "model_used": f"rig_2d:{res['character']}",
        "character": res["character"],
        "frames_rendered": res["frames_rendered"],
        "output_path": str(output_path),
    }
