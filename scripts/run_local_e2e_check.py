#!/usr/bin/env python3
"""Deterministic non-mock end-to-end render & benchmark for ShortsFactory AI v2.

Runs the REAL Stage 2 (multi-voice Hindi edge-tts + RMS lip-sync + 2D skeletal anime rig)
-> Stage 3 (xfade/acrossfade + SFX + ducked BGM + libass Devanagari captions + loudnorm)
-> Stage 4 (hero frame + Hindi Pillow thumbnail) -> Hard QA Gate, measuring real wall-clock
time, peak RSS RAM, ffprobe stats, volumedetect, LUFS, and localized motion-delta.
Also extracts 6 sample PNG frames into <out_dir>/frames/ for visual inspection.
"""

from __future__ import annotations

import json
import resource
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.orchestrator.state_machine import TopicHistoryStore, UploadRegistry
from src.utils.config import load_channel_config, load_character_bible
from src.utils.cost_estimator import BudgetGuard
from src.utils.ffmpeg_helpers import compute_motion_delta, measure_loudness_lufs, measure_volume_detect, probe_media, run_ffmpeg
from src.workers import qa_critic, script_writer, thumbnail_creator, topic_scout, video_creator, video_editor


def main() -> int:
    out_dir = REPO_ROOT / "runs" / "local_e2e_v2"
    out_dir.mkdir(parents=True, exist_ok=True)
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    cfg = load_channel_config()
    cfg.animation.strict_genuine_animation = True
    cfg.animation.allow_stock_photos = False
    bible = load_character_bible()
    budget = BudgetGuard(REPO_ROOT / "runs", cfg)
    topic_store = TopicHistoryStore(out_dir, state_dir=out_dir)
    upload_reg = UploadRegistry(out_dir)

    run_id = "local_e2e_v2"
    topic = topic_scout._build_mock_topic(run_id, cfg, bible, [])
    script = script_writer._build_mock_script(run_id, topic, cfg, bible)
    (out_dir / "script_writer_output.json").write_text(script.model_dump_json(indent=2) + "\n", encoding="utf-8")

    t0 = time.monotonic()
    print("[1/4] Stage 2: Audio-first multi-voice Hindi TTS + RMS lip-sync + 2D skeletal anime rig...")
    t_s2 = time.monotonic()
    vc_res = video_creator.run(
        run_id=run_id,
        script=script,
        config=cfg,
        bible=bible,
        run_dir=out_dir,
        budget=budget,
        mock=False,  # REAL edge-tts + REAL 2D skeletal anime animation!
    )
    s2_elapsed = round(time.monotonic() - t_s2, 2)
    vc_art = vc_res["artifact"]
    (out_dir / "video_creator_output.json").write_text(vc_art.model_dump_json(indent=2) + "\n", encoding="utf-8")
    qa_vc = qa_critic.evaluate_stage(
        stage="video_creator", artifact=vc_art, config=cfg,
        runs_dir=out_dir, topic_store=topic_store, upload_registry=upload_reg, mock=False,
    )
    print(f"      Stage 2 done in {s2_elapsed:.2f}s | VO={vc_art.voiceover_duration_sec:.2f}s | engine={vc_art.animation_engine_used} | QA={qa_vc.passed}")
    if not qa_vc.passed:
        print("      BLOCKING:", qa_vc.blocking_issues, file=sys.stderr)
        return 1

    print("[2/4] Stage 3: FFmpeg xfade/acrossfade + SFX + ducked BGM + libass captions + loudnorm...")
    t_s3 = time.monotonic()
    ve_res = video_editor.run(
        run_id=run_id,
        script=script,
        media_artifact=vc_art,
        config=cfg,
        run_dir=out_dir,
        mock=False,
    )
    s3_elapsed = round(time.monotonic() - t_s3, 2)
    ve_art = ve_res["artifact"]
    (out_dir / "video_editor_output.json").write_text(ve_art.model_dump_json(indent=2) + "\n", encoding="utf-8")
    qa_ve = qa_critic.evaluate_stage(
        stage="video_editor", artifact=ve_art, config=cfg,
        runs_dir=out_dir, topic_store=topic_store, upload_registry=upload_reg, mock=False,
    )
    print(f"      Stage 3 done in {s3_elapsed:.2f}s | dur={ve_art.duration_sec:.2f}s | LUFS={ve_art.measured_lufs} | vol={ve_art.mean_volume_db} dB | motion={ve_art.motion_delta_mean} | QA={qa_ve.passed}")
    if not qa_ve.passed:
        print("      BLOCKING:", qa_ve.blocking_issues, file=sys.stderr)
        return 1

    print("[3/4] Stage 4: Hero-frame + Hindi Pillow thumbnail...")
    th_res = thumbnail_creator.run(
        run_id=run_id,
        script=script,
        edited_video=ve_art,
        config=cfg,
        bible=bible,
        run_dir=out_dir,
        budget=budget,
        mock=False,
    )
    th_art = th_res["artifact"]
    (out_dir / "thumbnail_creator_output.json").write_text(th_art.model_dump_json(indent=2) + "\n", encoding="utf-8")

    print("[4/4] Extracting 6 sample frames for visual inspection...")
    final_mp4 = Path(ve_art.output_video_path)
    dur = float(ve_art.duration_sec)
    sample_ts = [round(dur * frac, 2) for frac in (0.05, 0.22, 0.40, 0.58, 0.76, 0.90)]
    for i, ts in enumerate(sample_ts, start=1):
        out_png = frames_dir / f"frame_{i:02d}_{ts:.1f}s.png"
        run_ffmpeg(
            ["ffmpeg", "-y", "-ss", f"{ts:.2f}", "-i", str(final_mp4), "-frames:v", "1", "-q:v", "2", str(out_png)],
            timeout=30,
        )

    total_elapsed = round(time.monotonic() - t0, 2)
    peak_rss_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)
    probe = probe_media(final_mp4)
    vol = measure_volume_detect(final_mp4)
    lufs = measure_loudness_lufs(final_mp4)
    motion = compute_motion_delta(final_mp4, sample_interval_sec=0.75)

    report = {
        "final_video": str(final_mp4),
        "file_size_mb": round(probe["file_size_bytes"] / (1024 * 1024), 2),
        "stage2_sec": s2_elapsed,
        "stage3_sec": s3_elapsed,
        "total_sec": total_elapsed,
        "peak_rss_mb": peak_rss_mb,
        "probe": probe,
        "volumedetect": vol,
        "measured_lufs": lufs,
        "motion_delta_mean": motion,
        "qa_video_creator": qa_vc.model_dump(mode="json"),
        "qa_video_editor": qa_ve.model_dump(mode="json"),
        "sample_frames": [str(p) for p in sorted(frames_dir.glob("*.png"))],
    }
    (out_dir / "e2e_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
