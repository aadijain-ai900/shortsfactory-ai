---
trigger: glob
globs: src/workers/video_editor.py,src/utils/ffmpeg_helpers.py,config/channel.yaml
description: Media rendering standards for vertical 9:16 FFmpeg assembly, Devanagari/English caption safe zones, audio ducking, and loudness normalization.
---

# Media Rendering Standards

1. **Output Format**: Always export `1080x1920` (9:16), `30 fps`, H.264 (`libx264`, `yuv420p`, `+faststart`), AAC audio (`48 kHz`, `192 kbps`).
2. **Loudness Normalization**: Normalize final mixed audio using FFmpeg `loudnorm=I=-14:TP=-1.5:LRA=11` targeting ~`-14 LUFS`.
3. **BGM Auto-Ducking**: Duck background music automatically underneath narration using FFmpeg `sidechaincompress` (or gain envelope fallback when no BGM file is present).
4. **Central 4:5 Shorts Safe Zone**: Burn captions inside the central 4:5 region (`y` between `285 px` and `1635 px`, horizontal margin `>= 96 px`) so YouTube UI overlays (title, buttons, captions) never obscure text.
5. **Devanagari / Hindi Font Support**: Always pass a verified TTF supporting Devanagari (`Noto Sans Devanagari Bold` preferred, `FreeSansBold` fallback). Check font existence before invoking FFmpeg `drawtext` / `subtitles`.
6. **TTS & Style Separation**: Keep `voice_style` directions inside `speech_metadata` for `gemini-3.8-flash-tts`, never inside caption text or spoken transcript.
7. **Deterministic Mock Synthesis**: Mock mode MUST generate a real playable `1080x1920` `.mp4` with test audio tone and rendered captions so FFmpeg and QA checks exercise the real media path.
