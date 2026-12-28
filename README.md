# ShortsFactory AI

A modular, cloud-first **multi-agent YouTube Shorts AI company** built for **Google Antigravity Web (Remote Agents)** backed by GitHub (`aadijain-ai900/shortsfactory-ai`).

## Strict Zero-Cost Default Mode (`cost_mode: "free"`, ₹0 Spend)

By default, `config/channel.yaml` runs in **`cost_mode: "free"`** with **`daily_budget_usd: 0.00`**:
- **Hard zero-spend guard:** API calls to `gemini-omni-*`, `gemini-nano-banana-*`, `gemini-3.8-flash-tts*`, and other paid/billed models are **hard-blocked in code**.
- **Script & Topic (Stages 0–1):** Configurable free-tier Gemini Flash text model (`gemini-3.8-flash`) via Google AI Studio (`GEMINI_API_KEY`). HTTP `429` free-tier rate limits retry briefly with backoff then halt cleanly — never falling back to a paid endpoint.
- **Voiceover (Stage 2 TTS):** Free `edge-tts` with dynamic `hi-IN` voice selection (zero API key) and graceful `gTTS` fallback.
- **Visuals (Stage 2):** Free **Unsplash API** (`UNSPLASH_ACCESS_KEY`, `Authorization: Client-ID <key>`) as primary portrait moody photo source — automatically triggers `links.download_location` and records `"Photo by <name> on Unsplash"` attribution in run metadata & the YouTube description draft. Optional secondary APIs: **Pixabay** (`PIXABAY_API_KEY`) and **Pexels** (`PEXELS_API_KEY`). Also supports local royalty-free photos/clips in `assets/backgrounds/`, falling back to **procedural dark atmospheric FFmpeg** vertical clips so runs never fail.
- **Cinematic Horror Editor (Stage 3 FFmpeg):** Scales & center-crops clips/photos (including landscape) to `1080x1920` (9:16), adds slow Ken Burns zoom/pan motion, cool-teal/deep-navy horror color grading, vignette, subtle film grain, light-flicker effect, Devanagari captions in the central 4:5 safe zone (`Noto Sans Devanagari`), auto-ducked ambient BGM, and `-14 LUFS` loudness normalization.
- **Thumbnail (Stage 4):** FFmpeg hero-frame extraction from the rendered Short + Pillow moody dark overlay + crisp bold dual-font Devanagari hook text (zero API key required).
- **Publisher (Stage 5):** Default `publish_mode: "PRIVATE_REVIEW"` pauses before upload on live runs until Boss approval; enforces `containsSyntheticMedia: true`, `#Shorts`, photographer credit lines, 256 KB resumable uploads, and 2026 quota buckets.

*(To opt in to billed Gemini media APIs, explicitly set `cost_mode: "paid"` in `config/channel.yaml` or `COST_MODE=paid` in env.)*

## Architecture (Line-Wise Pipeline)

- **Boss (Human Owner):** Full observability via the dark-mode Control Center dashboard (`0.0.0.0:8787`), pause/resume/abort controls, script edit & approval, retry from any failed stage, and publish approval gate.
- **Manager Agent (`src/orchestrator/manager.py`):** Runs daily at `09:00 Asia/Kolkata`, enforces exclusive file locks, retries, daily spend cap (`daily_budget_usd`), YouTube quota buckets, and sends summary alerts.
- **Worker Agents (sequential with `qa_critic` gate after every stage):**
  0. `topic_scout` — Continues active multi-part series or proposes a fresh non-repeating topic.
  1. `script_writer` — Generates vertical Short script (0–3s hook, shot list, VO, captions, SFX/BGM, `#Shorts` metadata).
  2. `video_creator` — Free default: `edge-tts` (`gTTS` fallback) + Unsplash (`download_location` + attribution) → Pixabay → Pexels → `assets/backgrounds/` → procedural FFmpeg horror clips. Paid opt-in: `gemini-omni-1.2-flash` + `gemini-3.8-flash-tts` (`v1beta`, structured `speech_metadata`).
  3. `video_editor` — Automated FFmpeg pipeline with horror grading, Ken Burns, vignette, grain, flicker, Devanagari/English safe-zone captions, auto-ducked BGM, and `-14 LUFS`.
  4. `thumbnail_creator` — Free default: hero-frame extraction + Pillow dark overlay + Devanagari hook typography. Paid opt-in: `gemini-nano-banana-2.1`.
  5. `video_publisher` — YouTube Data API v3 (`videos.insert` resumable upload in 256 KB chunks, `status.containsSyntheticMedia = true`, separate 100-call/day bucket reset midnight PT, `thumbnails.set` after processing).

## Quick Start (Zero-Cost Dry Run)

```bash
# 1. Verify tools, FFmpeg, Devanagari font, edge-tts, gTTS, configs, rules, skills
python3 scripts/verify_setup.py

# 2. Run pytest suite (mocked APIs, zero spend)
pytest -v

# 3. Run end-to-end mock dry run
python3 scripts/run_daily.py --mock

# 4. Refresh tracked sample dry-run proof
python3 scripts/run_daily.py --mock --sample --auto-approve

# 5. Launch Boss Control Center Dashboard (Antigravity Web Previews)
uvicorn src.dashboard.server:app --host 0.0.0.0 --port 8787
```

## Cloud Secrets Setup (NEVER commit `.env` or `token.json`)

Variable names are documented in `config/.env.example`. Configure real values in **both** **Antigravity Project Settings → Environment** and **GitHub Repo → Settings → Secrets and variables → Actions → Secrets**:

- `COST_MODE=free` *(default — keeps ₹0 spend hard-enforced)*
- `GEMINI_API_KEY` *(free-tier Google AI Studio key for scripting)*
- `UNSPLASH_ACCESS_KEY` *(free access key from [unsplash.com/developers](https://unsplash.com/developers) — primary stock visuals)*
- `PIXABAY_API_KEY` *(optional secondary stock API)*
- `PEXELS_API_KEY` *(optional secondary stock API)*
- `YOUTUBE_TOKEN_JSON` *(for live YouTube upload — generated once via `python3 scripts/setup_youtube_oauth.py --client-secrets /path/outside/repo/client_secrets.json`)*
- *(Optional)* `NOTIFIER_WEBHOOK_URL`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `DISCORD_WEBHOOK_URL`

Keep GitHub repository **Variable** `ENABLE_LIVE_SCHEDULE` unset (or `false`) while testing. Set it to `true` only when you want the daily 09:00 AM IST cron job to run live (still in `COST_MODE=free` and `PRIVATE_REVIEW`).

## Dual Daily Scheduling (09:00 AM IST)

### Option A: Antigravity Cloud `/automation` (eligible paid plans)
- **Schedule:** `CRON_TZ=Asia/Kolkata 0 9 * * *`
- **Task Prompt:** Pull latest `main` in `aadijain-ai900/shortsfactory-ai`, run `python3 scripts/verify_setup.py --allow-missing-secrets`, then run `python3 scripts/run_daily.py --live` (`COST_MODE=free`, `PRIVATE_REVIEW` pauses before Stage 5 awaiting Boss approval). Report `runs/<run_id>/daily_summary.md` and any QA warnings.

### Option B: GitHub Actions Fallback (Any Plan)
Already configured in `.github/workflows/daily_short.yml`:
- Passes `COST_MODE=free`, `GEMINI_API_KEY`, `UNSPLASH_ACCESS_KEY`, and optional `PIXABAY_API_KEY` / `PEXELS_API_KEY` from Secrets.
- Daily schedule: `cron: '30 3 * * *'` (03:30 UTC = 09:00 AM IST), safely guarded by `vars.ENABLE_LIVE_SCHEDULE == 'true'` (defaults to `mock` mode).
- Manual run: **Actions → ShortsFactory AI Daily Short → Run workflow** (`mock` or `live`).
- Uploads `state.json`, `logs.jsonl`, `daily_summary.md`, `.mp4`, `.png`, and `.json` as GitHub Actions Artifacts (14-day retention).

## Repository Layout

```text
shortsfactory-ai/
├── AGENTS.md                       # Always-active company charter
├── .agents/
│   ├── environment.json            # Auto-setup for fresh remote containers
│   ├── rules/                      # Flat rules directory with YAML trigger frontmatter
│   └── skills/                     # 8 focused SKILL.md runbooks
├── .github/workflows/daily_short.yml
├── config/
│   ├── channel.yaml                # Single source of truth (cost_mode: free default)
│   ├── character_bible.json        # Persistent character & style reference bible
│   └── .env.example                # Env var names (documentation only)
├── src/
│   ├── schemas/                    # Pydantic v2 handoff schemas + zero-spend guard
│   ├── utils/                      # Config, logger, budget, YouTube quota, free_tts, stock_media, FFmpeg, notifier
│   ├── orchestrator/               # File lock, retry policy, state machine, line-wise Manager
│   ├── workers/                    # Gemini free-tier wrapper + Stages 0-5 + QA Critic gate
│   └── dashboard/                  # FastAPI + dark-mode responsive Boss Control Center
├── scripts/                        # run_daily.py, verify_setup.py, setup_youtube_oauth.py
├── runs/_sample_dry_run/           # Verified dry-run proof artifacts
└── tests/                          # Mocked pytest unit & integration suite (incl. free-mode tests)
```