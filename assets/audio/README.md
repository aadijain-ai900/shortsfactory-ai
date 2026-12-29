# Optional Manual Voiceover Override

Drop a custom voiceover file here to bypass TTS completely in `cost_mode: "free"`:
- `voiceover.wav` *(checked first)*
- `voiceover.mp3` *(automatically converted to 48 kHz WAV)*

When present, Stage 2 (`video_creator`) measures the exact audio duration via `ffprobe` and allocates scene video clip durations proportionally across the full narration so **nothing is ever sped up, warped, or chopped**.
