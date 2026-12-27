---
name: video-editor-ffmpeg
description: Use this skill to assemble vertical 9:16 animated clips, sync voiceover and auto-ducked BGM, burn Devanagari/English captions in the Shorts 4:5 safe zone, and normalize loudness with FFmpeg.
---

# FFmpeg Video Editor Skill

Reads `ScriptArtifact` and `VideoAndAudioArtifact`, runs automated FFmpeg assembly (`src/workers/video_editor.py` + `src/utils/ffmpeg_helpers.py`), and exports a YouTube Shorts-ready `.mp4`.

## Render Spec

- **Canvas**: `1080x1920` (9:16), `30 fps`, H.264 (`libx264`, `yuv420p`, `+faststart`), AAC `48 kHz` `192 kbps`
- **Safe Zone Captions**: Centered inside the 4:5 Shorts safe zone (`y` between `285 px` and `1635 px`, horizontal padding `>= 96 px`)
- **Fonts**: Auto-detects `NotoSansDevanagari-Bold.ttf` (fallback `FreeSansBold.ttf`) for crisp Devanagari/Hindi + English text
- **Audio Mix**: Voiceover + ambient SFX/BGM bed with auto-ducking (`sidechaincompress`)
- **Loudness**: `loudnorm=I=-14:TP=-1.5:LRA=11` targeting ~`-14 LUFS`

## Output Contract (`EditedVideoArtifact`)

- `output_video_path`: `runs/<run_id>/final_short.mp4`
- `video_sha256`: SHA-256 hex digest (used for duplicate-upload protection)
- `width`: `1080`, `height`: `1920`, `duration_sec`: float, `has_audio`: true
- `measured_lufs`: float (when measurable)
- `font_used`: resolved font path
- `captions_burned`: bool

## Recovery Steps

- Missing font: run `sudo apt-get install -y fonts-noto-core fontconfig && fc-cache -fv` or configure `font_path` in `config/channel.yaml`.
- Audio/video duration mismatch: trim or `tpad` final clip to match master narration + tail pad cleanly.
