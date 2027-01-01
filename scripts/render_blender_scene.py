#!/usr/bin/env python3
"""Headless Blender 3D anime scene driver for ShortsFactory AI.

Usage:
  blender --background assets/characters/<char_id>/<char_id>.blend \
    --python scripts/render_blender_scene.py -- /path/to/shot.json

Expects shot.json with:
  output_path, duration_sec, render_fps (12), output_fps (30), width (720), height (1280),
  character, action_pose, emotion, camera_move, environment, lipsync_json, scene_id
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path


def _parse_shot_arg() -> Path:
    if "--" in sys.argv:
        idx = sys.argv.index("--")
        if idx + 1 < len(sys.argv):
            return Path(sys.argv[idx + 1])
    raise RuntimeError("Missing shot.json path after '--'.")


def _load_envelope(path_str: str | None) -> list[float]:
    if not path_str:
        return []
    p = Path(path_str)
    if not p.exists():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return [float(v) for v in data.get("values", [])]
    return [float(v) for v in data] if isinstance(data, list) else []


def main() -> int:
    import bpy  # type: ignore[import-not-found]

    shot_path = _parse_shot_arg()
    shot = json.loads(shot_path.read_text(encoding="utf-8"))

    duration_sec = float(shot.get("duration_sec", 6.0))
    render_fps = int(shot.get("render_fps", 12))
    width = int(shot.get("width", 720))
    height = int(shot.get("height", 1280))
    out_path = Path(shot["output_path"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pose = str(shot.get("action_pose", "idle_breathe"))
    cam_move = str(shot.get("camera_move", "dolly_in"))
    envelope = _load_envelope(shot.get("lipsync_json"))

    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in {e.identifier for e in scene.render.bl_rna.properties["render"].fixed_type.properties["engine"].enum_items} else "BLENDER_EEVEE"
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.fps = render_fps
    scene.frame_start = 1
    total_frames = max(int(round(duration_sec * render_fps)), render_fps)
    scene.frame_end = total_frames
    scene.render.image_settings.file_format = "FFMPEG"
    scene.render.ffmpeg.format = "MPEG4"
    scene.render.ffmpeg.codec = "H264"
    scene.render.filepath = str(out_path)

    # Atmospheric dark-navy background world
    if scene.world is None:
        scene.world = bpy.data.worlds.new("HorrorWorld")
    scene.world.use_nodes = True
    bg_node = scene.world.node_tree.nodes.get("Background")
    if bg_node:
        bg_node.inputs[0].default_value = (0.043, 0.075, 0.125, 1.0)
        bg_node.inputs[1].default_value = 0.6

    # Key/rim/flicker lighting
    lights = [obj for obj in bpy.data.objects if obj.type == "LIGHT"]
    key_light = lights[0] if lights else None
    if key_light is None:
        bpy.ops.object.light_add(type="AREA", location=(1.8, -2.2, 2.5))
        key_light = bpy.context.active_object
        key_light.data.color = (0.91, 0.66, 0.22)  # Lantern Amber
        key_light.data.energy = 140.0

    # Camera animation (dolly/pan/shake)
    cam = scene.camera
    if cam is None:
        bpy.ops.object.camera_add(location=(0.0, -3.6, 1.45), rotation=(math.radians(88), 0, 0))
        cam = bpy.context.active_object
        scene.camera = cam

    base_loc = tuple(cam.location)
    base_rot = tuple(cam.rotation_euler)

    # Armature / mesh shape keys for breathing, blinking, and RMS lip-sync
    armature = next((obj for obj in bpy.data.objects if obj.type == "ARMATURE"), None)
    meshes_with_keys = [obj for obj in bpy.data.objects if obj.type == "MESH" and obj.data.shape_keys]

    for f in range(1, total_frames + 1):
        t = (f - 1) / float(render_fps)
        frac = t / max(duration_sec, 0.1)

        # Camera movement
        dx = dy = dz = 0.0
        if cam_move == "dolly_in":
            dy = 0.55 * frac
        elif cam_move == "dolly_out":
            dy = -0.55 * frac
        elif cam_move == "pan_left":
            dx = -0.42 * (frac - 0.5)
        elif cam_move == "pan_right":
            dx = 0.42 * (frac - 0.5)
        elif cam_move == "shake":
            dx = 0.06 * math.sin(t * 23.0)
            dz = 0.04 * math.cos(t * 19.0)
        cam.location = (base_loc[0] + dx, base_loc[1] + dy, base_loc[2] + dz)
        cam.rotation_euler = base_rot
        cam.keyframe_insert(data_path="location", frame=f)

        # Overhead light flicker
        flicker = 1.0 - (0.55 if math.sin(t * 17.3) * math.sin(t * 6.9) > 0.88 else 0.0)
        key_light.data.energy = 140.0 * (0.94 + 0.06 * math.sin(t * 2.4)) * flicker
        key_light.data.keyframe_insert(data_path="energy", frame=f)

        # Armature breathing & pose
        if armature and armature.pose:
            for bone_name in ("Chest", "Spine", "Head"):
                pb = armature.pose.bones.get(bone_name)
                if not pb:
                    continue
                if bone_name == "Head":
                    yaw = 0.18 if pose == "look_over_shoulder" else 0.06 * math.sin(t * 1.9)
                    pitch = 0.05 * math.sin(t * 3.1)
                    pb.rotation_euler = (pitch, 0.0, yaw)
                else:
                    amp = 0.04 if pose in ("talk_panic", "walk_loop") else 0.02
                    pb.rotation_euler = (amp * math.sin(t * 2.4), 0.0, 0.0)
                pb.keyframe_insert(data_path="rotation_euler", frame=f)

        # Mouth shape-key lip-sync + periodic eye blink
        mouth_val = envelope[min(f - 1, len(envelope) - 1)] if envelope else 0.0
        blink_on = 1.0 if ((f % int(render_fps * 3.2)) in (0, 1)) else 0.0
        for mesh_obj in meshes_with_keys:
            kb = mesh_obj.data.shape_keys.key_blocks
            for m_key in ("Mouth_Open", "mouth_open", "Fcl_MTH_A"):
                if m_key in kb:
                    kb[m_key].value = mouth_val
                    kb[m_key].keyframe_insert(data_path="value", frame=f)
            for b_key in ("Blink", "blink", "Fcl_EYE_Close"):
                if b_key in kb:
                    kb[b_key].value = blink_on
                    kb[b_key].keyframe_insert(data_path="value", frame=f)

    bpy.ops.render.render(animation=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
