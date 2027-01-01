# ShortsFactory AI v2.0 — Engineering Audit & Test Report

**Date:** `2026-12-31` / `2027-01-01`
**Branch:** `main`
**Environment Tested:** Ubuntu Linux VM, Python `3.12.16`, 4 vCPU Intel Xeon @ 2.30 GHz, 15 GiB RAM, FFmpeg `6.1.1-3ubuntu5` (`ass`, `xfade`, `acrossfade`, `loudnorm`, `volumedetect`, `sidechaincompress` verified), `Noto Sans Devanagari` installed, `blender`: **NOT installed**, `GEMINI_API_KEY`: **set** (value never printed), `UNSPLASH_ACCESS_KEY`: **not set** (intentionally unused in strict genuine animation mode).

---

## 1. Confirmed Bugs Found & Fixed

| # | Bug / Root Cause | Fix Applied |
|---|---|---|
| 1 | **Scheduled runs defaulted to mock** (run `52456112998`, `#8`): `.github/workflows/daily_short.yml` ran mock mode unless `ENABLE_LIVE_SCHEDULE == 'true'`. | Rewrote `.github/workflows/daily_short.yml` to run strictly `--live --publish-mode PRIVATE_REVIEW --no-mock-fallback` with `COST_MODE=free`, `STRICT_GENUINE_ANIMATION=true` on `cron: "30 3 * * *"` (`09:00 AM IST`). Added `--no-mock-fallback` guard in `scripts/run_daily.py` and `ManagerOrchestrator`. |
| 2 | **Audio/video duration mismatch** (`#7`: `42.0s` clips vs `56.184s` VO = `14.184s` drift). | Enforced per-scene audio-first sync (`edge-tts` WAV measured via `ffprobe`, clip duration strictly locked to `audio_duration + 0.2s` pause). Verified in `runs/local_e2e_v2/video_creator_output.json`: clips `52.766s` vs VO `52.824s` (**0.058s drift**), final `final_short.mp4`: `video=51.067s` vs `audio=51.074s` (**0.007s diff**). |
| 3 | **Non-anime visuals & flat narration** (`#7`: `unsplash-photo-kenburns` + single narrator rate/pitch). | Built recurring articulated 2D skeletal anime rigs (`aarav`, `buzurg_tt`, `shadow_entity`) + `scripts/render_2d_rig.py` + `scripts/render_blender_scene.py` + `src/workers/animation_engine.py`. Hard-banned Unsplash/Pexels/Pixabay photo zooms in strict live mode. Added `docs/CHARACTER_BIBLE.md` voice presets (`rate`/`pitch` + panic beat) and 12 fps RMS lip-sync envelope extraction. |
| 4 | **Single-model Gemini fragility** (run `52242700988`: `504` then `503` on `gemini-3.8-flash`). | Discovered live free-tier models via `models.list()`, added ordered `fallback_text_models` (`gemini-3.6-flash`, `gemini-3.5-flash`, `gemini-3.5-flash-lite`, `gemini-2.5-flash`, `gemini-2.5-flash-lite`), disabled strict `response_schema` by default (`use_strict_response_schema: false`), set 75s per-request timeout + `thinking_budget: 0`, and passed EVERY primary & fallback model through the hard ₹0 guard. |
| 5 | **Zero-spend guard gap**: `paid_only_model_prefixes` missed `gemini-*-image`, `veo-*`, `imagen-*`, `*-pro`. | Expanded `paid_only_model_prefixes` and added substring guard (`-tts`, `-image`, `omni`, `nano-banana`, `veo`, `imagen`, `-pro`) in `ChannelConfig.is_paid_only_model()`. |
| 6 | **No cross-run IST daily lock or 60-day topic deduplication** (`#7` & `#8` both produced `2026-12-29_001`). | Added tracked `state/daily_lock.json` (`DailyLockStore`) and `state/topic_history.json` (`TopicHistoryStore`, 60-day rolling normalized title/premise SHA-256 hash window). Committed only **after** Hard QA Gate passes. |
| 7 | **GitHub Actions Node.js 20 deprecations** (`checkout@v4`, `setup-python@v5`, `upload-artifact@v4`). | Upgraded to verified Node 24-compatible majors: `actions/checkout@v7`, `actions/setup-python@v7`, `actions/upload-artifact@v7`, and `runs-on: ubuntu-24.04` with `permissions: contents: write`. |
| 8 | **Stage 3 caption & LUFS audit**: Confirmed Stage 3 ALREADY used `libass`/`ass` (not bare `drawtext`) and genuine FFmpeg loudness measurement; however it lacked `xfade`/`acrossfade`, SFX hits, real BGM loops, `volumedetect`, and anti-slideshow motion-delta gating. | Upgraded `src/workers/video_editor.py` and `src/workers/qa_critic.py` with all of the above. |
| 9 | **`_normalize_camera` alias bug** caught by `pytest`: `"pull in"` matched `"pull"` and mapped to `dolly_out`. | Fixed `_normalize_camera()` in `src/workers/script_writer.py` to match `"pull in"`/`"push in"`/`"zoom in"` as `dolly_in` before `"pull out"`/`"out"`. |

---

## 2. Exact `pytest` Verification Results

Total across all 6 test files: **37 passed, 0 failed** (verified individually after CPU contention caused the combined run to hit a shell command timeout on the final FFmpeg test):

- `tests/test_anime_overhaul.py`: **7/7 passed** (zero-spend guard on primary & fallback models, `503`/`504`/`429` fallback chain switching, Stage 1 anime alias normalization, 60-day dedup & IST daily lock, RMS lip-sync envelope & `.ass` Devanagari captions, genuine 2D rig non-zero motion-delta + static slideshow & silent audio QA rejection, `--no-mock-fallback` & missing rig hard failures).
- `tests/test_script_normalization.py`: **9/9 passed** (updated `scene_req` assertion + `use_strict_response_schema` opt-in + `75_000ms` timeout).
- `tests/test_audio_sync.py`: **5/5 passed**.
- `tests/test_free_mode.py`: **7/7 passed**.
- `tests/test_dashboard.py`: **1/1 passed**.
- `tests/test_pipeline.py`: **8/8 passed** (`test_youtube_quota_exceeded_terminal_stop_and_dedupe` passed solo in `152.93s`).

Note: `python3 scripts/verify_setup.py --allow-missing-secrets` also **PASSED** (`config/character_bible.json v2.0.0`, `cost_mode=free`, `budget=$0.00`, `NotoSansDevanagari-Bold.ttf`, 4 flat rules, 8 skills, `GEMINI_API_KEY` set).

---

## 3. Real Non-Mock End-to-End Anime Render Benchmark

Executed `scripts/run_local_e2e_check.py` (deterministic 6-scene Hindi horror script using **REAL** `edge-tts` multi-voice narration, **REAL** 12 fps RMS lip-sync envelopes, **REAL** `rig_2d` articulated skeletal animation, **REAL** `xfade`/`acrossfade` + SFX + sidechain-ducked BGM + `libass` Devanagari subtitles + `loudnorm`):

- **Primary artifact (full quality, local gitignored):** `runs/local_e2e_v2/final_short.mp4` (`18.42 MB`, `19,312,417 bytes`)
- **Committed compact preview (under 10 MB):** `docs/samples/sample_short.mp4` (`8.2 MB`, `1080×1920`, H.264 CRF 28, AAC 128k) + `docs/samples/thumbnail.png` (`289 KB`, readability score `0.543`, passed)
- **Subtitle file:** `runs/local_e2e_v2/captions.ass` (`Noto Sans Devanagari`)
- **Estimated API Spend:** **`$0.00` (₹0)**

### Timing & Resource Benchmark (4 vCPU Xeon @ 2.30 GHz, 15 GiB RAM)
- **Stage 2** (`edge-tts` 6 scenes + 6 lip-sync JSONs + 6 `rig_2d` clips `720×1280` 12 fps → `1080×1920` 30 fps): **~3.5 min** (`07:27` → `07:31`)
- **Stage 3** (FFmpeg `norm_01..06` + `xfade`/`acrossfade` + SFX + ducked BGM + `libass` + `loudnorm`): **~5 min** (`07:31` → `07:36`, slightly elevated due to concurrent `pytest` sharing CPU cores)
- **Note on outer script timeout:** `scripts/run_local_e2e_check.py` hit the 10-minute bash command cap immediately *after* `final_short.mp4` finished writing because `pytest` ran concurrently. Metrics below were then measured directly on the finished `final_short.mp4` via a separate command (`exit 0`).

### Exact Media Metrics (`final_short.mp4`)
| Metric | Measured Value | QA Gate Threshold | Result |
|---|---|---|---|
| Resolution | `1080×1920` (9:16) | `1080×1920` | PASS |
| FPS | `30.0` | `30.0` | PASS |
| Video / Audio Codecs | `h264` / `aac` | `h264` / `aac` | PASS |
| Total Duration | `51.074s` | `30.0–60.0s` | PASS |
| Video vs Audio Stream Sync | `51.067s` vs `51.074s` (`diff=0.007s`) | `< 0.50s` | PASS |
| `volumedetect` Mean / Max | `-15.3 dB` / `-1.4 dB` | Mean `> -40.0 dB` | PASS |
| Genuine Measured Loudness (`loudnorm` JSON) | **`-14.78 LUFS`** | Target `-14.0 LUFS` (`-20..-9`) | PASS |
| Anti-Slideshow Motion-Delta (center ROI) | **`13.12`** | `>= 0.80` | PASS |
| Clip vs VO Total Drift (Stage 2) | `52.766s` vs `52.824s` (`drift=0.058s`) | `<= 1.50s` | PASS |
| TTS Provider (all 6 scenes) | `edge_tts:hi-IN-MadhurNeural` (`fallback_used: false`) | — | PASS |

### Visual Frame Inspection (6 Extracted Frames + Thumbnail)
Inspected `frame_01_2.5s.png`, `frame_02_11.2s.png`, `frame_03_20.4s.png`, `frame_04_29.6s.png`, `frame_05_38.8s.png`, `frame_06_46.0s.png`, and `thumbnail.png`:
- All three recurring characters (`aarav`, `buzurg_tt`, `shadow_entity`) render distinctly with crisp dark outlines, cool-teal rim lighting, amber practical bounce, articulated arms/head/mouth visemes, eye state changes (`open`, `wide_fear`, `squint`), parallax night backgrounds, rain/dust particles, and dread speedlines.
- All Devanagari subtitles and matras (`रात 1:15... डिब्बा बिल्कुल खाली था`, `घड़ी 1:15 पर रुक चुकी थी!`, `शीशे में दोबारा मत देखना...`, `पीछे एक लंबा साया खड़ा था!`, `"अब मेरी बारी है..."`, `भाग 2 कल — Comment करो!`) render cleanly inside the central safe zone via `libass`.
- `thumbnail.png` renders crisp Latin (`MYSTERY`, `1:15 AM | COACH S-7`) and Devanagari (`ट्रेन के खाली डिब्बे में`) with zero tofu boxes.
- **Minor visual polish opportunities (non-blocking):**
  1. On `buzurg_tt`'s `point_warning` pose, the raised right arm swings the antique lantern slightly past the right frame edge.
  2. Character torso bottom edges stop just above the subtitle box; extending torso length or lowering character Y-anchor slightly will hide the hem off-frame for a tighter waist-up composition.

---

## 4. Live Gemini Free-Tier Smoke Test

Tested `topic_scout.run(..., mock=False)` and `script_writer.run(..., mock=False)` directly against the configured `GEMINI_API_KEY` (zero secrets printed):
- **Stage 0 (`topic_scout`)**: **PASSED** in `40.76s` (`topic_id=rat-ka-safar-ep1`, `title=Coach S-7 ka Rahasya: 1:15 AM ki Train`)
- **Stage 1 (`script_writer`)**: **PASSED** in `53.54s` (`6` scenes, `total_dur=42s`, `speakers=['narrator', 'aarav', 'narrator', 'aarav', 'narrator', 'narrator']`, `characters=['aarav', 'aarav', 'buzurg_tt', 'aarav', 'shadow_entity', 'aarav']`, `poses=['idle_breathe', 'frozen_shock', 'point_warning', 'look_over_shoulder', 'looming_sway', 'hold_phone_flashlight']`)

---

## 5. Honest Remaining Limitations (Not Tested / Hardware Limits)

1. **Blender 3D engine (`scripts/render_blender_scene.py`)**: Not executed live in this environment because `blender` is NOT installed and no custom `.blend`/`.vrm` character models exist yet in `assets/characters/`. The driver script and auto-detection router are implemented and ready once models are dropped in.
2. **GitHub Actions `daily_short.yml` end-to-end live run**: Needs one real run on `ubuntu-24.04` (2 vCPU, 7 GB RAM) via `workflow_dispatch` after pushing to confirm cloud runner wall-clock time, `edge-tts` cloud-IP reliability, and automated bot commit/push of `state/daily_lock.json` + `state/topic_history.json`.
3. **YouTube live upload (`Stage 5`)**: Intentionally NOT executed (`PRIVATE_REVIEW` pauses for Boss approval; YouTube OAuth env vars are not set in this VM).
4. **Heavy AI video diffusion (ComfyUI / Wan / Hunyuan)**: Cannot run reliably unattended at ₹0 on CPU-only GitHub Actions runners (requires 12–24+ GB VRAM GPU).
5. **2D Rig Visual Polish**: Procedural starter rigs (`scripts/generate_starter_assets.py`) are clean articulated cel-shaded starter characters, not studio hand-drawn anime or 3D VRoid meshes. Users can drop custom VRoid Studio `.vrm`/`.blend` rigs into `assets/characters/` anytime (see `README.md`).
