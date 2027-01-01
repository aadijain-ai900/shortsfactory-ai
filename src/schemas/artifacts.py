"""Strict Pydantic v2 schemas for every ShortsFactory AI handoff artifact."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


PIPELINE_STAGES: tuple[str, ...] = (
    "topic_scout",
    "script_writer",
    "video_creator",
    "video_editor",
    "thumbnail_creator",
    "video_publisher",
)


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class WorkerStatus(str, Enum):
    IDLE = "idle"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    PAUSED = "paused"


class RunStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    WAITING_APPROVAL = "waiting_approval"
    PASSED = "passed"
    FAILED = "failed"
    ABORTED = "aborted"
    HALTED_BUDGET = "halted_budget"
    HALTED_QUOTA = "halted_quota"


class PublishMode(str, Enum):
    DRY_RUN = "DRY_RUN"
    PRIVATE_REVIEW = "PRIVATE_REVIEW"
    SCHEDULED = "SCHEDULED"
    PUBLIC = "PUBLIC"


class SeriesInfo(BaseModel):
    model_config = ConfigDict(extra="ignore")

    series_name: str
    part: int = Field(ge=1)
    total_parts: int = Field(ge=1)


class YouTubeMetadata(BaseModel):
    model_config = ConfigDict(extra="ignore")

    description: str
    tags: list[str] = Field(default_factory=list)
    category_id: str = "24"
    contains_synthetic_media: bool = True


class TopicProposal(BaseModel):
    model_config = ConfigDict(extra="ignore")

    run_id: str
    stage: Literal["topic_scout"] = "topic_scout"
    status: str = "passed"
    topic_id: str
    title_idea: str = Field(min_length=4, max_length=120)
    hook_angle: str = Field(min_length=8)
    series_info: SeriesInfo
    language: Literal["hi", "en", "hi-en"] = "hi"
    niche: str
    keywords: list[str] = Field(default_factory=list)
    rationale: str = ""
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)


class SceneSpec(BaseModel):
    model_config = ConfigDict(extra="ignore")

    scene_id: int = Field(ge=1)
    duration_sec: int = Field(ge=3, le=15)
    speaker: str = "narrator"  # "narrator" | "aarav" | "buzurg_tt" | "female_lead" | "shadow_entity"
    character: str = "aarav"   # "aarav" | "buzurg_tt" | "shadow_entity" | "none"
    emotion: str = "tense"
    action_pose: str = "idle_breathe"
    mouth_viseme_hint: str = "auto"
    camera_move: str = "dolly_in"  # dolly_in | dolly_out | pan_left | pan_right | shake | static_hold
    environment: str = "sleeper_coach"  # sleeper_coach | night_platform | dim_corridor | foggy_lane
    sfx_cue: str = ""
    bgm_mood: str = "dark_drone"
    visual_prompt: str = Field(min_length=10)
    voiceover_text: str = Field(min_length=1)
    voice_style: str = "quiet tense suspense, measured pacing"
    caption_text: str = Field(min_length=1)
    sfx: str = ""


class ScriptArtifact(BaseModel):
    model_config = ConfigDict(extra="ignore")

    run_id: str
    stage: Literal["script_writer"] = "script_writer"
    status: str = "passed"
    title: str = Field(min_length=4, max_length=100)
    series_info: SeriesInfo
    language: Literal["hi", "en", "hi-en"] = "hi"
    target_duration_sec: int = Field(ge=15, le=59)
    hook: str = Field(min_length=4)
    scenes: list[SceneSpec] = Field(min_length=1)
    youtube_metadata: YouTubeMetadata
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)

    @property
    def total_scene_duration_sec(self) -> int:
        return sum(scene.duration_sec for scene in self.scenes)

    @field_validator("scenes")
    @classmethod
    def check_scene_order(cls, scenes: list[SceneSpec]) -> list[SceneSpec]:
        ids = [s.scene_id for s in scenes]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate scene_id values in script.")
        return sorted(scenes, key=lambda s: s.scene_id)


class ClipAsset(BaseModel):
    model_config = ConfigDict(extra="ignore")

    scene_id: int = Field(ge=1)
    path: str
    duration_sec: float = Field(gt=0.0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    has_audio: bool = False
    model_used: str
    cost_usd: float = Field(default=0.0, ge=0.0)


class VideoAndAudioArtifact(BaseModel):
    model_config = ConfigDict(extra="ignore")

    run_id: str
    stage: Literal["video_creator"] = "video_creator"
    status: str = "passed"
    character_sheet_path: str | None = None
    clips: list[ClipAsset] = Field(min_length=1)
    voiceover_path: str
    voiceover_duration_sec: float = Field(gt=0.0)
    voiceover_source: str = "tts"  # "tts" | "manual_override" | "mock"
    scene_audio_durations_sec: dict[int, float] = Field(default_factory=dict)
    scene_lipsync_envelopes: dict[int, str] = Field(default_factory=dict)
    animation_engine_used: str = "unknown"
    tts_model_used: str
    video_model_used: str
    speech_metadata_used: list[dict[str, Any]] = Field(default_factory=list)
    attributions: list[str] = Field(default_factory=list)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)


class EditedVideoArtifact(BaseModel):
    model_config = ConfigDict(extra="ignore")

    run_id: str
    stage: Literal["video_editor"] = "video_editor"
    status: str = "passed"
    output_video_path: str
    video_sha256: str = Field(min_length=32)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    fps: float = Field(gt=0.0)
    duration_sec: float = Field(gt=0.0)
    video_duration_sec: float | None = None
    audio_duration_sec: float | None = None
    has_audio: bool
    video_codec: str = "h264"
    audio_codec: str = "aac"
    measured_lufs: float | None = None
    mean_volume_db: float | None = None
    max_volume_db: float | None = None
    motion_delta_mean: float | None = None
    captions_path: str | None = None
    font_used: str | None = None
    captions_burned: bool = True
    safe_zone_verified: bool = True
    file_size_bytes: int = Field(gt=0)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)


class ThumbnailArtifact(BaseModel):
    model_config = ConfigDict(extra="ignore")

    run_id: str
    stage: Literal["thumbnail_creator"] = "thumbnail_creator"
    status: str = "passed"
    thumbnail_path: str
    hero_frame_path: str | None = None
    hero_frame_timestamp_sec: float = Field(default=1.5, ge=0.0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    hook_text: str
    model_used: str
    readability_score: float = Field(ge=0.0, le=1.0)
    readability_passed: bool
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)


class PublishArtifact(BaseModel):
    model_config = ConfigDict(extra="ignore")

    run_id: str
    stage: Literal["video_publisher"] = "video_publisher"
    status: str = "passed"
    mode: PublishMode
    dry_run: bool = False
    payload_path: str
    dedupe_hash: str
    video_id: str | None = None
    video_url: str | None = None
    privacy_status: str
    publish_at: str | None = None
    contains_synthetic_media: bool = True
    thumbnail_uploaded: bool = False
    thumbnail_fallback_timestamp_sec: float | None = None
    warnings: list[str] = Field(default_factory=list)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)


class QACheckItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    passed: bool
    detail: str
    severity: Literal["blocking", "warning"] = "blocking"


class QAReport(BaseModel):
    model_config = ConfigDict(extra="ignore")

    run_id: str
    stage: str
    passed: bool
    checks: list[QACheckItem] = Field(default_factory=list)
    blocking_issues: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    checked_at: str = Field(default_factory=utc_now_iso)


class WorkerRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    stage: str
    display_name: str
    order: int
    status: WorkerStatus = WorkerStatus.IDLE
    attempts: int = 0
    repair_attempts: int = 0
    started_at: str | None = None
    finished_at: str | None = None
    elapsed_sec: float = 0.0
    heartbeat_at: str | None = None
    prompt_input: str | None = None
    output_json: dict[str, Any] | None = None
    artifacts: list[str] = Field(default_factory=list)
    qa_report: QAReport | None = None
    error_message: str | None = None
    error_traceback: str | None = None
    estimated_cost_usd: float = 0.0


class RunState(BaseModel):
    model_config = ConfigDict(extra="ignore")

    run_id: str
    mode: Literal["mock", "live"] = "mock"
    publish_mode: PublishMode = PublishMode.PRIVATE_REVIEW
    status: RunStatus = RunStatus.PENDING
    current_stage: str | None = None
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)
    heartbeat_at: str = Field(default_factory=utc_now_iso)
    paused: bool = False
    abort_requested: bool = False
    boss_approved_script: bool = False
    boss_approved_publish: bool = False
    scheduled_publish_at: str | None = None
    daily_budget_usd: float = 2.0
    total_estimated_cost_usd: float = 0.0
    workers: dict[str, WorkerRecord] = Field(default_factory=dict)
    summary_markdown_path: str | None = None
    error_reason: str | None = None


class QuotaState(BaseModel):
    model_config = ConfigDict(extra="ignore")

    pt_date: str
    videos_insert_used: int = 0
    videos_insert_limit: int = 100
    default_pool_used: int = 0
    default_pool_limit: int = 10000
    quota_exceeded_until_pt_midnight: bool = False
    last_error_reason: str | None = None
    updated_at: str = Field(default_factory=utc_now_iso)


class CharacterProfile(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    name: str
    role: str
    appearance: str
    voice_speaker: str
    default_voice_style: str
    reference_sheet_path: str | None = None


class EnvironmentProfile(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    name: str
    description: str


class ActiveSeries(BaseModel):
    model_config = ConfigDict(extra="ignore")

    series_name: str
    total_parts: int = Field(ge=1)
    completed_parts: int = Field(ge=0)
    logline: str


class CharacterBible(BaseModel):
    model_config = ConfigDict(extra="ignore")

    bible_version: str
    studio_style: str
    negative_prompt: str
    active_series: ActiveSeries
    characters: list[CharacterProfile] = Field(default_factory=list)
    environments: list[EnvironmentProfile] = Field(default_factory=list)


class ChannelSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = "ShortsFactory AI"
    cost_mode: Literal["free", "paid"] = "free"
    timezone: str = "Asia/Kolkata"
    daily_run_time: str = "09:00"
    language: Literal["hi", "en", "hi-en"] = "hi"
    niche: str = "Hindi anime-style horror & mystery stories"
    target_duration_sec: int = Field(default=42, ge=30, le=55)
    min_duration_sec: int = Field(default=30, ge=15, le=55)
    max_duration_sec: int = Field(default=55, ge=30, le=59)
    aspect_ratio: str = "9:16"
    width: int = 1080
    height: int = 1920
    fps: int = 30
    publish_mode: PublishMode = PublishMode.PRIVATE_REVIEW
    videos_per_day: int = 1
    daily_budget_usd: float = 0.0
    category_id: str = "24"
    topic_dedup_days: int = Field(default=60, ge=1, le=365)
    default_tags: list[str] = Field(default_factory=list)


class AnimationSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    engine: Literal["auto", "blender", "rig_2d"] = "auto"
    strict_genuine_animation: bool = True
    allow_stock_photos: bool = False
    render_fps: int = Field(default=12, ge=6, le=30)
    output_fps: int = Field(default=30, ge=12, le=60)
    blender_width: int = 720
    blender_height: int = 1280
    min_motion_delta: float = Field(default=0.8, ge=0.0)
    assets_characters_dir: str = "assets/characters"
    assets_sfx_dir: str = "assets/sfx"
    assets_bgm_dir: str = "assets/bgm"
    default_character: str = "aarav"
    default_environment: str = "sleeper_coach"


class MediaSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    font_path: str | None = None
    caption_font_size: int = 62
    safe_zone_top_px: int = 285
    safe_zone_bottom_px: int = 1635
    safe_zone_margin_x_px: int = 96
    target_lufs: float = -14.0
    true_peak_db: float = -1.5
    lra: float = 11.0
    bgm_volume: float = 0.22
    sfx_volume: float = 0.65
    transition_sec: float = Field(default=0.35, ge=0.0, le=1.0)
    max_parallel_clips: int = Field(default=1, ge=1, le=4)
    audio_sample_rate: int = 48000
    video_crf: int = 21
    horror_grade_enabled: bool = True
    ken_burns_enabled: bool = False
    vignette_enabled: bool = True
    film_grain_enabled: bool = True
    flicker_enabled: bool = True


class FreeMediaSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    tts_provider: Literal["edge_tts", "gtts"] = "edge_tts"
    tts_max_attempts: int = Field(default=3, ge=1, le=5)
    tts_strict_edge_in_live: bool = False
    edge_tts_locale: str = "hi-IN"
    edge_tts_preferred_voices: list[str] = Field(
        default_factory=lambda: ["hi-IN-MadhurNeural", "hi-IN-SwaraNeural"]
    )
    edge_tts_rate: str = "-2%"
    edge_tts_pitch: str = "-3Hz"
    scene_pause_sec: float = Field(default=0.20, ge=0.0, le=1.0)
    custom_audio_dir: str = "assets/audio"
    speaker_profiles: dict[str, dict[str, Any]] = Field(
        default_factory=lambda: {
            "aarav": {
                "preferred_voices": ["hi-IN-MadhurNeural", "hi-IN-SwaraNeural"],
                "rate": "+4%",
                "pitch": "+0Hz",
                "panic_rate": "+10%",
                "panic_pitch": "+2Hz",
            },
            "buzurg_tt": {
                "preferred_voices": ["hi-IN-MadhurNeural", "hi-IN-SwaraNeural"],
                "rate": "-10%",
                "pitch": "-6Hz",
            },
            "shadow_entity": {
                "preferred_voices": ["hi-IN-MadhurNeural", "hi-IN-SwaraNeural"],
                "rate": "-16%",
                "pitch": "-10Hz",
            },
            "narrator": {
                "preferred_voices": ["hi-IN-MadhurNeural", "hi-IN-SwaraNeural"],
                "rate": "-2%",
                "pitch": "-3Hz",
            },
            "female_lead": {
                "preferred_voices": ["hi-IN-SwaraNeural", "hi-IN-MadhurNeural"],
                "rate": "+0%",
                "pitch": "+0Hz",
            },
            "character_a": {
                "preferred_voices": ["hi-IN-SwaraNeural", "hi-IN-MadhurNeural"],
                "rate": "+4%",
                "pitch": "+2Hz",
            },
            "character_b": {
                "preferred_voices": ["hi-IN-MadhurNeural", "hi-IN-SwaraNeural"],
                "rate": "-10%",
                "pitch": "-6Hz",
            },
        }
    )
    stock_primary: Literal["unsplash", "pixabay", "pexels"] = "unsplash"
    stock_secondary: list[Literal["unsplash", "pixabay", "pexels"]] = Field(
        default_factory=lambda: ["pixabay", "pexels"]
    )
    local_backgrounds_dir: str = "assets/backgrounds"
    default_stock_queries: list[str] = Field(
        default_factory=lambda: [
            "dark foggy forest night",
            "abandoned corridor shadow",
            "dark train window rain night",
        ]
    )


class ModelSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    text_model: str = "gemini-3.8-flash"
    fallback_text_models: list[str] = Field(
        default_factory=lambda: [
            "gemini-3.6-flash",
            "gemini-3.5-flash",
            "gemini-3.5-flash-lite",
            "gemini-2.5-flash",
            "gemini-2.5-flash-lite",
        ]
    )
    text_thinking_budget: int | None = 0
    text_timeout_ms: int = Field(default=75_000, ge=5_000, le=300_000)
    use_strict_response_schema: bool = False
    video_model: str = "gemini-omni-1.2-flash"
    tts_model: str = "gemini-3.8-flash-tts"
    tts_api_version: str = "v1beta"
    tts_voice: str = "Kore"
    image_model: str = "gemini-nano-banana-2.1"


class PricingSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    text_input_per_1m_usd: float = 0.75
    text_output_per_1m_usd: float = 3.75
    video_per_second_usd: float = 0.03
    tts_per_1k_chars_usd: float = 0.02
    image_per_call_usd: float = 0.035


class RetrySettings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    transient_max_attempts: int = 3
    transient_base_delay_sec: float = 1.5
    gemini_max_attempts: int = 2
    gemini_retry_delays_sec: list[float] = Field(default_factory=lambda: [3.0, 7.0])
    gemini_retry_jitter_sec: float = 1.2
    free_tier_429_max_attempts: int = 2
    free_tier_429_base_delay_sec: float = 3.0
    schema_repair_max_attempts: int = 2


class YouTubeSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    resumable_chunk_size_bytes: int = 262144
    insert_daily_bucket_limit: int = 100
    default_pool_daily_limit: int = 10000
    thumbnails_set_cost_units: int = 50
    processing_poll_interval_sec: int = 5
    processing_max_polls: int = 24
    contains_synthetic_media: bool = True
    made_for_kids: bool = False
    quota_reset_timezone: str = "America/Los_Angeles"


class DashboardSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    host: str = "0.0.0.0"
    port: int = 8787
    poll_interval_ms: int = 2500


class ChannelConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    channel: ChannelSettings = Field(default_factory=ChannelSettings)
    animation: AnimationSettings = Field(default_factory=AnimationSettings)
    media: MediaSettings = Field(default_factory=MediaSettings)
    free_media: FreeMediaSettings = Field(default_factory=FreeMediaSettings)
    models: ModelSettings = Field(default_factory=ModelSettings)
    pricing: PricingSettings = Field(default_factory=PricingSettings)
    retries: RetrySettings = Field(default_factory=RetrySettings)
    youtube: YouTubeSettings = Field(default_factory=YouTubeSettings)
    dashboard: DashboardSettings = Field(default_factory=DashboardSettings)
    banned_model_prefixes: list[str] = Field(
        default_factory=lambda: ["veo-3.1-", "imagen-", "gemini-4-argon"]
    )
    paid_only_model_prefixes: list[str] = Field(
        default_factory=lambda: [
            "gemini-omni-",
            "gemini-nano-banana-",
            "gemini-3.8-flash-tts",
            "gemini-3.8-flash-lite-tts",
            "gemini-3-pro-image",
            "gemini-3.1-pro",
            "gemini-2.5-flash-image",
            "gemini-3.1-flash-image",
            "gemini-3.1-flash-lite-image",
            "gemini-4-carbon",
            "gemini-4-neon",
            "veo-",
            "imagen-",
        ]
    )

    def model_post_init(self, __context: Any) -> None:
        # Hard zero-spend invariant: free mode always forces daily_budget_usd = 0.00
        if self.channel.cost_mode == "free":
            self.channel.daily_budget_usd = 0.0

    @property
    def is_free_mode(self) -> bool:
        return self.channel.cost_mode == "free"

    def is_paid_only_model(self, model_id: str) -> bool:
        lowered = model_id.lower().strip()
        if any(lowered.startswith(prefix.lower()) for prefix in self.paid_only_model_prefixes):
            return True
        if any(tok in lowered for tok in ("-tts", "-image", "omni", "nano-banana", "veo", "imagen", "-pro")):
            return True
        return False

    def assert_no_banned_models(self) -> None:
        """Raise ValueError if any configured model matches a deprecated prefix."""
        active: dict[str, str] = {
            "text_model": self.models.text_model,
            "video_model": self.models.video_model,
            "tts_model": self.models.tts_model,
            "image_model": self.models.image_model,
        }
        for i, fb in enumerate(self.models.fallback_text_models):
            active[f"fallback_text_models[{i}]"] = fb
        for key, model_id in active.items():
            lowered = model_id.lower().strip()
            for prefix in self.banned_model_prefixes:
                if lowered.startswith(prefix.lower()):
                    raise ValueError(
                        f"Configured model '{key}={model_id}' is banned/deprecated "
                        f"(matches '{prefix}'). Update config/channel.yaml."
                    )

    def assert_model_allowed_for_cost_mode(self, model_id: str, purpose: str = "API call") -> None:
        """Hard ₹0 guard: block any paid/billed endpoint whenever cost_mode == 'free'."""
        lowered = model_id.lower().strip()
        for prefix in self.banned_model_prefixes:
            if lowered.startswith(prefix.lower()):
                raise ValueError(
                    f"Model '{model_id}' is banned/deprecated (matches '{prefix}')."
                )
        if self.is_free_mode and self.is_paid_only_model(model_id):
            raise PermissionError(
                f"ZERO-SPEND GUARD: Refusing paid model '{model_id}' for '{purpose}' "
                f"because cost_mode='free' (₹0 spend enforced). Set cost_mode='paid' "
                f"in config/channel.yaml (or COST_MODE=paid) only to opt in to billing."
            )

