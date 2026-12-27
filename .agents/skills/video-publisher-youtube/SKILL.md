---
name: video-publisher-youtube
description: Use this skill to publish or dry-run upload a finalized YouTube Short using YouTube Data API v3 with 2026 quota tracking, synthetic media disclosure, and duplicate protection.
---

# YouTube Publisher Skill

Uploads `final_short.mp4` via **YouTube Data API v3** (`videos.insert` resumable upload in **256 KB chunks**, OAuth 2.0 `youtube.upload` scope).

## Supported Modes

- `DRY_RUN` (or `--mock`): Writes `runs/<run_id>/youtube_upload_payload.json` with zero network calls and zero quota usage.
- `PRIVATE_REVIEW` *(default)*: On live runs, Manager pauses before this stage until Boss approves; then uploads with `privacyStatus: "private"`.
- `SCHEDULED`: Uploads with `privacyStatus: "private"` and RFC3339 `publishAt`.
- `PUBLIC`: Uploads directly with `privacyStatus: "public"` (only when explicitly configured/approved).

## 2026 Compliance Checklist

1. Check SHA-256 `(video_sha256, normalized_title)` against `runs/upload_registry.json` — abort if duplicate.
2. Check local quota tracker before calling API (`videos.insert` = own 100-call/day bucket; `thumbnails.set` = 50 units from 10,000-unit default pool; resets midnight PT).
3. Always set `status.containsSyntheticMedia = true` and include `#Shorts` in title/description.
4. Poll `videos.list` processing status until `succeeded` before calling `thumbnails.set`.
5. On HTTP `403` with `reason == "quotaExceeded"`: terminal stop (`halted_quota`) until midnight PT. Do NOT blindly retry on HTTP `429`.
6. If `thumbnails.set` is rejected by channel eligibility, log a warning with `hero_frame_timestamp_sec` and still mark video upload `passed`.
