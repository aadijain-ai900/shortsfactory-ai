---
trigger: always_on
description: Enforce 2026 YouTube Data API v3 upload compliance, quota bucket tracking, synthetic media disclosure, and duplicate protection.
---

# YouTube Compliance Rules (2026)

1. **Synthetic Media Disclosure**: Every `videos.insert` request for AI-generated Shorts MUST set `status.containsSyntheticMedia = true`.
2. **Shorts Metadata**: Title or description MUST include `#Shorts`, video MUST be vertical `9:16` (`1080x1920`), and duration MUST stay within `target_duration` bounds (default `30–55s`, strictly under `60s`).
3. **Resumable Uploads**: Use `videos.insert` resumable upload in **256 KB chunks** (`chunksize = 256 * 1024`) with OAuth 2.0 `https://www.googleapis.com/auth/youtube.upload` scope.
4. **Quota Bucket Separation (June 2026+ Rules)**:
   - `videos.insert` uses its own **100-call/day** bucket, separate from the default 10,000-unit pool.
   - `thumbnails.set` consumes **50 units** from the default 10,000-unit pool.
   - Reset local counters at **midnight `America/Los_Angeles` (PT)**.
5. **Quota Error Handling**: Branch on HTTP `403` with `reason == "quotaExceeded"` as a terminal stop until midnight PT. Do NOT blindly retry on HTTP `429`.
6. **Thumbnail Timing & Fallback**: Call `thumbnails.set` only after video processing reaches `succeeded`. If custom cover upload is rejected for the channel, record the hero-frame timestamp fallback and log a clear warning instead of failing the upload.
7. **Duplicate Protection**: Hash `(final_video_sha256, normalized_title)` in `runs/upload_registry.json`. Never upload the same Short twice.
8. **Safe Default Visibility**: Default `publish_mode` MUST be `PRIVATE_REVIEW`. For `SCHEDULED`, send `privacyStatus: "private"` with an RFC3339 future `publishAt` timestamp.
