# Optional Local Visuals & Scene-Numbered Overrides

Drop royalty-free dark/moody horror/mystery images (`.jpg`, `.jpeg`, `.png`, `.webp`) or animated videos (`.mp4`, `.mov`, `.webm`, `.mkv`) into this directory.

In `cost_mode: "free"`, Stage 2 (`video_creator`) selects visuals in this exact priority order:
1. **Scene-numbered custom overrides** (`scene_01.mp4`, `scene_02.png`, etc. — also matches `scene_1.*`) — prioritized BEFORE any stock API call!
2. **Unsplash API** (`UNSPLASH_ACCESS_KEY`)
3. **Pixabay API** (`PIXABAY_API_KEY`)
4. **Pexels API** (`PEXELS_API_KEY`)
5. **Generic local files** in this directory (cycled across scenes)
6. **Procedural FFmpeg dark atmospheric clips** — always works offline with zero files or keys.

All clips and photos (including landscape ones) are automatically scaled/center-cropped to `1080x1920` (9:16), synced to exact per-scene audio duration, and enhanced with slow Ken Burns motion, cool-teal/deep-navy horror grading, vignette, subtle film grain, and light flicker.
