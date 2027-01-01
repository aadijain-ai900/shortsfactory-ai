# ShortsFactory AI — Autonomous Hindi Anime Horror Shorts Pipeline (v2.0, ₹0 Free Mode)

**ShortsFactory AI** is a modular, multi-agent YouTube Shorts factory built for **Google Antigravity Web (Remote Agents)** and **GitHub Actions** that produces **EXACTLY ONE** genuinely animated, **Hindi anime-style horror/mystery Short** every day at `09:00 AM IST` (`cron: "30 3 * * *"`), at **strict ₹0 spend (`cost_mode: "free"`, `daily_budget_usd: 0.00`)**.

---

## 1. Architecture & Pipeline Contract

```mermaid
flowchart LR
    T0["Stage 0: topic_scout<br/>(60-day dedup + fallback chain)"] --> T1["Stage 1: script_writer<br/>(Bolchaal Hindi + anime direction)"]
    T1 --> T2["Stage 2: video_creator<br/>(Audio-First edge-tts + RMS Lip-Sync<br/>+ Blender / 2D Skeletal Rig)"]
    T2 --> T3["Stage 3: video_editor<br/>(xfade + acrossfade + SFX + ducked BGM<br/>+ libass Devanagari + -14 LUFS)"]
    T3 --> T4["Stage 4: thumbnail_creator<br/>(Hero frame + Pillow Hindi hook)"]
    T4 --> QA["Hard QA Gate<br/>(1080x1920, 30-60s, sync <0.5s,<br/>volumedetect, motion-delta)"]
    QA --> LOCK["Commit state/daily_lock.json<br/>+ state/topic_history.json"]
    LOCK --> T5["Stage 5: PRIVATE_REVIEW Gate<br/>(Boss approval required before upload)"]
```

### Key Guarantees
- **Genuine Character Animation (Zero Slideshow / Zero Photo Zoom):**
  - Default CPU-safe engine: `scripts/render_2d_rig.py` animates multi-part transparent RGBA anime rigs (`assets/characters/<char_id>/rig_2d/`) with torso breathing, head tilt/nod, front/back hair sway, pose-specific arm gestures, periodic blinking, audio-RMS mouth viseme lip-sync (`closed` / `small_open` / `wide_open` / `o_shape`), parallax environments, rain, mist, flicker, and dread speedlines — rendered "on twos" (`12 fps`) and Lanczos-upscaled to `1080×1920 @ 30 fps`.
  - Auto-detected 3D engine: `scripts/render_blender_scene.py` automatically takes over whenever Blender and `assets/characters/<char_id>/<char_id>.blend` are present.
  - Strict anti-fake-animation ban in live mode (`STRICT_GENUINE_ANIMATION=true`, `--no-mock-fallback`): Unsplash/Pexels/Pixabay photo Ken Burns zooms and mock/static fallbacks are **disabled and blocked** by QA.
- **Audio-First Multi-Voice Hindi Narration:**
  - Synthesizes voiceover **per scene** via `edge-tts` using recurring voice profiles from `docs/CHARACTER_BIBLE.md` (`aarav`, `buzurg_tt`, `shadow_entity`, `narrator`, `female_lead`).
  - Measures exact WAV duration via `ffprobe` and drives each scene clip to `audio_duration + 0.2s` breathing pause (zero truncation, zero speedup).
  - Extracts a 12 fps RMS amplitude envelope JSON per scene to drive mouth lip-sync.
- **Free-Tier Gemini Fallback Chain:**
  - Primary `gemini-3.8-flash` → automatic fallback through `fallback_text_models` (`gemini-3.6-flash`, `gemini-3.5-flash`, `gemini-3.5-flash-lite`, `gemini-2.5-flash`, `gemini-2.5-flash-lite`).
  - Every primary & fallback model passes the hard ₹0 zero-spend guard (blocks `gemini-omni-*`, `gemini-nano-banana-*`, `*-tts`, `*-image`, `*-pro`, `veo-*`, `imagen-*`).
- **Exactly One Short per IST Day:**
  - `state/daily_lock.json` enforces one successful Short per `Asia/Kolkata` date across scheduled and manual runs.
  - `state/topic_history.json` enforces 60-day rolling normalized title/premise deduplication.
  - Both files are updated & committed **only after** the Hard QA Gate passes.

---

## 2. Hardware Limitations Table (₹0 CPU Cloud vs Local GPU)

| Approach | GitHub Actions CPU-only (`ubuntu-24.04`, 2 vCPU, 7 GB RAM) | Local PC / Windows Self-Hosted Runner + GPU (RTX 3060+ / 8–12 GB VRAM) |
|---|---|---|
| **2D Skeletal Anime Rig (`scripts/render_2d_rig.py`)** | **Recommended default (₹0)** — Reliable, fast, crisp cel-shaded lines, genuine articulation & lip-sync | Runs even faster |
| **Blender 3D Headless (`scripts/render_blender_scene.py`, `.blend`/`.vrm`)** | Possible at `720×1280` 12 fps for simple toon rigs, **slow (~10–20 min/Short)** without GPU | **Great** — Eevee/Cycles renders smoothly in ~1–3 min |
| **ComfyUI / Heavy AI Video Diffusion (Wan / Hunyuan / SVD)** | **NOT viable unattended at ₹0** — Needs 12–24+ GB VRAM, OOMs or times out on 2-core CPU runners | Viable locally with 12–24 GB VRAM GPU & self-hosted runner |

---

## 3. Quick Start & Setup

### A. Install System & Python Dependencies
```bash
sudo apt-get update && sudo apt-get install -y ffmpeg fonts-noto-core fontconfig
fc-cache -fv
python3 -m pip install -r requirements.txt
python3 scripts/generate_starter_assets.py
```

### B. Configure GitHub Actions Secrets
Go to **Repository Settings → Secrets and variables → Actions**:
- `GEMINI_API_KEY` *(required for live Stage 0/1 Gemini free-tier text generation)*
- Optional notifier webhooks: `NOTIFIER_WEBHOOK_URL`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `DISCORD_WEBHOOK_URL`
- Optional YouTube OAuth (only if manually approving uploads): `YOUTUBE_TOKEN_JSON` or `YOUTUBE_CLIENT_ID` + `YOUTUBE_CLIENT_SECRET` + `YOUTUBE_REFRESH_TOKEN`

> `UNSPLASH_ACCESS_KEY` is intentionally **unused** in strict genuine animation mode (`animation.allow_stock_photos: false`). You do not need to delete it from Secrets.

### C. Verify & Run Locally
```bash
# Run unit & integration test suite
pytest -v

# Run deterministic non-mock E2E anime render + benchmark (no Gemini call needed)
python3 scripts/run_local_e2e_check.py

# Run full strict live daily pipeline (₹0 free mode, PRIVATE_REVIEW, no mock fallback)
python3 scripts/run_daily.py --live --publish-mode PRIVATE_REVIEW --no-mock-fallback

# Override IST daily lock for a manual re-run
python3 scripts/run_daily.py --live --publish-mode PRIVATE_REVIEW --no-mock-fallback --force-run
```

### D. Launch Boss Control Center Dashboard
```bash
uvicorn src.dashboard.server:app --host 0.0.0.0 --port 8787
```

---

## 4. Upgrading Characters to Custom 3D Models (VRoid Studio `.vrm` / `.blend`)

1. Design `aarav`, `buzurg_tt`, or `shadow_entity` in free **VRoid Studio** (export `.vrm`).
2. Import `.vrm` into **Blender** (using the free *VRM Add-on for Blender*), add a basic horror key/rim light and camera framed vertically `9:16`, verify shape keys (`Fcl_MTH_A` / `Mouth_Open` and `Fcl_EYE_Close` / `Blink`), and save to:
   - `assets/characters/aarav/aarav.blend`
   - `assets/characters/buzurg_tt/buzurg_tt.blend`
   - `assets/characters/shadow_entity/shadow_entity.blend`
3. Install Blender on your runner (or use a self-hosted Windows/Linux GPU runner). `src/workers/animation_engine.py` automatically detects `<char_id>.blend` and routes to `scripts/render_blender_scene.py`.
4. Record model license/attribution in `assets/LICENSES.md`.

### Optional: Windows Self-Hosted Runner (GPU)
1. In GitHub: **Settings → Actions → Runners → New self-hosted runner (Windows x64)**.
2. Install **Blender**, **FFmpeg** (on `PATH`), **Python 3.12**, and **Noto Sans Devanagari** fonts.
3. Change `runs-on: ubuntu-24.04` to `runs-on: [self-hosted, windows]` in `.github/workflows/daily_short.yml`.

---

## 5. Manual Drop-In Overrides (Zero Code Changes)
- **Custom Hindi Voiceover:** Drop `assets/audio/voiceover.wav` or `assets/audio/voiceover.mp3`.
- **Custom Animated Scene Clips:** Drop `assets/backgrounds/scene_01.mp4`, `scene_02.mp4`, etc. (static photo overrides are ignored in strict genuine animation mode).

---

## 6. Troubleshooting
- **`edge-tts` timeouts/failures:** Microsoft's free `edge-tts` endpoint occasionally rate-limits cloud IPs. Stage 2 retries up to 3 times (`free_media.tts_max_attempts`). By default it logs a **LOUD warning** before falling back to `gTTS`; set `tts_strict_edge_in_live: true` in `config/channel.yaml` to hard-fail instead.
- **`504` / `503` / `429` from Gemini:** `src/workers/gemini_client.py` automatically performs bounded retries and walks through `models.fallback_text_models` (all verified free-tier). Check `logs.jsonl` for exact `[stage=... old -> new]` transitions.
- **Hard QA fails on `anti_slideshow_motion_delta`:** A scene rendered static/frozen frames (`motion_delta_mean < 0.8`). Inspect `runs/<run_id>/video_creator_output.json` and `media/clips/`.
- **Duplicate run skipped cleanly:** `state/daily_lock.json` already contains today's IST date. Use GitHub Actions `workflow_dispatch` with `force_run: "true"` to override intentionally.