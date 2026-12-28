# Optional Local Royalty-Free Backgrounds

Drop any royalty-free dark/moody horror/mystery images (`.jpg`, `.jpeg`, `.png`, `.webp`) or videos (`.mp4`, `.mov`, `.webm`) into this directory.

In `cost_mode: "free"`, Stage 2 (`video_creator`) picks visuals in this order:
1. **Unsplash API** (`UNSPLASH_ACCESS_KEY`)
2. **Pixabay API** (`PIXABAY_API_KEY`)
3. **Pexels API** (`PEXELS_API_KEY`)
4. **This folder (`assets/backgrounds/`)** — cycled across scenes and automatically scaled/center-cropped to `1080x1920` with slow Ken Burns motion for photos.
5. **Procedural FFmpeg dark atmospheric clips** — always works offline with zero files or keys.
