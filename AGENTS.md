# ShortsFactory AI — Company Charter & Agent Operating Rules

You are working inside **ShortsFactory AI**, a production-grade, modular multi-agent YouTube Shorts company designed to run in **Google Antigravity Web (Remote Agents)** backed by GitHub (`aadijain-ai900/shortsfactory-ai`).

## 1. Org Chart & Hierarchy

- **Boss (Human Owner):** Full observability and final authority. Can inspect any worker's prompt, raw JSON output, assets, logs, and API spend; can pause, resume, kill, edit, retry, or approve/reject any stage.
- **Manager Agent (`src/orchestrator/manager.py`):** Runs daily at `09:00 Asia/Kolkata` (configurable in `config/channel.yaml`). Executes workers strictly **line-wise (sequentially)**, enforces file locks, retries, daily budget caps, YouTube quota counters, Boss approval gates, and sends a daily summary.
- **Worker Agents (Line-Wise Pipeline):**
  0. `topic_scout` — Proposes today's non-repeating Short topic or continues the active multi-part series.
  1. `script_writer` — Writes tight vertical Short script (0–3s hook, shot list, voiceover lines, captions, SFX/BGM cues, YouTube metadata with `#Shorts`).
  2. `video_creator` — Updates/references `config/character_bible.json`, generates 9:16 video clips (3–15s each) via `gemini-omni-1.2-flash`, and generates voiceover audio via `gemini-3.8-flash-tts` (`v1beta`, structured `speech_metadata`).
  3. `video_editor` — Automated FFmpeg pipeline: assembles clips, syncs VO + SFX + auto-ducked BGM, burns Devanagari/English captions in central 4:5 safe zone, normalizes loudness (~`-14 LUFS`), exports `1080x1920` H.264/AAC `.mp4`.
  4. `thumbnail_creator` — Generates high-contrast 9:16 cover via `gemini-nano-banana-2.1` with hook text + readability check and hero-frame fallback timestamp.
  5. `video_publisher` — Uploads via YouTube Data API v3 (`videos.insert` resumable upload in 256 KB chunks, OAuth 2.0 `youtube.upload` scope), sets `status.containsSyntheticMedia = true`, polls processing before `thumbnails.set`, supports `DRY_RUN`, `PRIVATE_REVIEW` (default), `SCHEDULED`, and `PUBLIC`.
  6. `qa_critic` *(Support Gate after every stage)* — Validates output schema, duration, aspect ratio, audio presence, Devanagari/English rendering, policy/copyright risk, and duplicate-upload hash protection before advancing.

## 2. Line-Wise Pipeline Contract

Every stage must:
1. Validate its input artifact against its Pydantic model in `src/schemas/artifacts.py`.
2. Persist its prompt, raw JSON output, generated files, logs, elapsed time, and estimated cost under `runs/<run_id>/`.
3. Pass `qa_critic` before the Manager advances to the next stage.
4. Support `--mock` / `DRY_RUN=true` with zero external API calls and zero spend.
5. Support `--from-stage <stage>` retry without re-running earlier passed (paid) stages.

In `PRIVATE_REVIEW` mode (default):
- On **live** runs, the Manager MUST pause with status `waiting_approval` before Stage 5 (`video_publisher`) until the Boss explicitly approves.
- On `--mock` runs with `--auto-approve`, Stage 5 runs through cleanly to produce `youtube_upload_payload.json`.

## 3. Coding Rules & Banned Shortcuts

- **Model IDs:** Load strictly from `config/channel.yaml`. NEVER hardcode model names inside worker logic.
- **Banned / Deprecated Endpoints:** NEVER call `veo-3.1-*` preview models, legacy `imagen-*` models, or deprecated `gemini-4-argon`.
- **TTS Rule:** For `gemini-3.8-flash-tts` (`api_version="v1beta"`), always pass voice/tone/pacing instructions via structured `speech_metadata` — NEVER embed stage directions inline inside the spoken transcript text.
- **No Silent Mock Fallback on Live Errors:** When running `--live`, raise/halt properly on API, auth, budget, or quota errors. Never fake success or swallow exceptions.
- **YouTube Quota Accuracy (2026):**
  - `videos.insert` uses its own 100-call/day bucket (reset midnight `America/Los_Angeles`).
  - `thumbnails.set` consumes 50 units from the separate 10,000-unit default pool.
  - HTTP `403` with `reason == "quotaExceeded"` is a terminal stop until midnight PT. Do NOT blindly retry on `429`.
- **Idempotency:** Always hold the file lock during runs and check SHA-256 `(video_bytes + title)` before uploading to YouTube.

## 4. Secret-Handling Policy

- Read all credentials (`GEMINI_API_KEY`, `YOUTUBE_CLIENT_SECRETS_JSON`, `YOUTUBE_TOKEN_JSON`, `YOUTUBE_REFRESH_TOKEN`, `NOTIFIER_WEBHOOK_URL`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `DISCORD_WEBHOOK_URL`) strictly from environment variables.
- NEVER commit `.env`, `token.json`, `client_secrets*.json`, API keys, or OAuth tokens to git.
- NEVER print or log secret values, tokens, or auth headers.
- `config/.env.example` documents variable names only.

## 5. Exact Verification Commands

```bash
# Verify environment, FFmpeg, Devanagari font, configs, and schemas
python3 scripts/verify_setup.py

# Run full unit & integration test suite (mocked APIs, zero spend)
pytest -v

# Execute end-to-end mock dry run and update tracked sample proof
python3 scripts/run_daily.py --mock --sample --auto-approve

# Launch Boss Control Center Dashboard (Antigravity Web Previews)
uvicorn src.dashboard.server:app --host 0.0.0.0 --port 8787
```
