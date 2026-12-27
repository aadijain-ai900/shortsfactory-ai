# ShortsFactory AI

A modular, cloud-first **multi-agent YouTube Shorts AI company** built for **Google Antigravity Web (Remote Agents)** backed by GitHub (`aadijain-ai900/shortsfactory-ai`).

## Architecture (Line-Wise Pipeline)

- **Boss (Human Owner):** Full observability via the dark-mode Control Center dashboard (`0.0.0.0:8787`), pause/resume/abort controls, script edit & approval, retry from any failed stage, and publish approval gate.
- **Manager Agent (`src/orchestrator/manager.py`):** Runs daily at `09:00 Asia/Kolkata`, enforces exclusive file locks, retries, daily spend cap (`daily_budget_usd`), YouTube quota buckets, and sends summary alerts.
- **Worker Agents (sequential with `qa_critic` gate after every stage):**
  0. `topic_scout` — Continues active multi-part series or proposes a fresh non-repeating topic.
  1. `script_writer` — Generates vertical Short script (0–3s hook, shot list, VO, captions, SFX/BGM, `#Shorts` metadata) via `gemini-3.8-flash`.
  2. `video_creator` — References `config/character_bible.json`, generates 9:16 clips (3–15s each) via `gemini-omni-1.2-flash`, and generates voiceover via `gemini-3.8-flash-tts` (`v1beta` with structured `speech_metadata`, never inline directions).
  3. `video_editor` — Automated FFmpeg pipeline: assembles clips, syncs VO + auto-ducked BGM, burns Devanagari/English captions in the central 4:5 Shorts safe zone, normalizes loudness (~`-14 LUFS`), and exports `1080x1920` H.264/AAC `.mp4`.
  4. `thumbnail_creator` — High-contrast 9:16 cover via `gemini-nano-banana-2.1` with readability check + hero-frame fallback timestamp.
  5. `video_publisher` — YouTube Data API v3 (`videos.insert` resumable upload in 256 KB chunks, `status.containsSyntheticMedia = true`, separate 100-call/day bucket reset midnight PT, `thumbnails.set` after processing). Pauses before Stage 5 in `PRIVATE_REVIEW` mode on live runs until Boss approves.

## Quick Start (Zero-Cost Dry Run)

```bash
# 1. Verify tools, FFmpeg, Devanagari font, configs, rules, skills
python3 scripts/verify_setup.py

# 2. Run pytest suite (mocked APIs, zero spend)
pytest -v

# 3. Run end-to-end mock dry run (updates runs/_sample_dry_run/)
python3 scripts/run_daily.py --mock --sample --auto-approve

# 4. Launch Boss Control Center Dashboard (Antigravity Web Previews)
uvicorn src.dashboard.server:app --host 0.0.0.0 --port 8787
```

## Cloud Secrets Setup (NEVER commit `.env` or `token.json`)

Variable names are documented in `config/.env.example`. Configure real values in **both**:

1. **Antigravity Web:** Open **Project Settings → Environment → Environment Variables / Secrets** and add:
   - `GEMINI_API_KEY`
   - `YOUTUBE_TOKEN_JSON` (recommended — generated once via `python3 scripts/setup_youtube_oauth.py --client-secrets /path/outside/repo/client_secrets.json`)
   - *(Optional)* `NOTIFIER_WEBHOOK_URL`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `DISCORD_WEBHOOK_URL`
2. **GitHub Actions:** Open **Repo → Settings → Secrets and variables → Actions**:
   - Add the same secrets under **Secrets**.
   - Keep repository **Variable** `ENABLE_LIVE_SCHEDULE` unset (or `false`) while testing. Set it to `true` only when you want the daily 09:00 AM IST cron job to run live and incur Gemini API spend.

## Dual Daily Scheduling (09:00 AM IST)

### Option A: Antigravity Cloud `/automation` (Google AI Pro / Ultra or eligible paid plans)
Run `/automation` inside Antigravity Web and paste this spec:
- **Schedule:** `CRON_TZ=Asia/Kolkata 0 9 * * *`
- **Task Prompt:**
  > Pull latest `main` in `aadijain-ai900/shortsfactory-ai`, run `python3 scripts/verify_setup.py --allow-missing-secrets`, then run `python3 scripts/run_daily.py --live` (default `PRIVATE_REVIEW` pauses before Stage 5 awaiting Boss approval). Report the resulting `runs/<run_id>/daily_summary.md`, spend vs `$2.00` cap, and any QA warnings.
- **Required Scoped Permissions:** Shell execution inside workspace, outbound HTTPS to Gemini API & YouTube Data API hosts, and read access to project env vars.

### Option B: GitHub Actions Fallback (Any Plan)
Already configured in `.github/workflows/daily_short.yml`:
- Daily schedule: `cron: '30 3 * * *'` (03:30 UTC = 09:00 AM IST), safely guarded by `vars.ENABLE_LIVE_SCHEDULE == 'true'` (defaults to zero-cost `mock` mode).
- Manual run: **Actions → ShortsFactory AI Daily Short → Run workflow** (`mock` or `live`).
- Outputs (`state.json`, `logs.jsonl`, `daily_summary.md`, `.mp4`, `.png`, `youtube_upload_payload.json`) are uploaded as GitHub Actions Artifacts for 14 days.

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
│   ├── channel.yaml                # Single source of truth for config & 2026 model IDs
│   ├── character_bible.json        # Persistent 3D character & style reference bible
│   └── .env.example                # Env var names (documentation only)
├── src/
│   ├── schemas/                    # Pydantic v2 handoff schemas
│   ├── utils/                      # Config, logger, budget guard, YouTube quota, FFmpeg, notifier
│   ├── orchestrator/               # File lock, retry policy, state machine, line-wise Manager
│   ├── workers/                    # Gemini 2026 wrapper + Stages 0-5 + QA Critic gate
│   └── dashboard/                  # FastAPI + dark-mode responsive Boss Control Center
├── scripts/                        # run_daily.py, verify_setup.py, setup_youtube_oauth.py
├── runs/_sample_dry_run/           # Verified dry-run proof artifacts
└── tests/                          # Mocked pytest unit & integration suite
```

## Notes on 2026 YouTube & Gemini Compliance
- **Banned/Deprecated models blocked at startup:** `veo-3.1-*`, legacy `imagen-*`, and `gemini-4-argon`.
- **`videos.insert` quota bucket:** Tracked independently (100 calls/day, reset midnight `America/Los_Angeles`).
- **`thumbnails.set`:** Uses 50 units from the separate 10,000-unit default pool; gracefully falls back to `hero_frame_timestamp_sec` if channel upload is rejected.
- **`containsSyntheticMedia`:** Always set to `true` on upload payloads.