"""Stage 1: Script Writer worker producing tight vertical Short scripts."""

from __future__ import annotations

import json
from typing import Any

from src.schemas.artifacts import (
    ChannelConfig,
    CharacterBible,
    SceneSpec,
    ScriptArtifact,
    TopicProposal,
    YouTubeMetadata,
)
from src.utils.cost_estimator import BudgetGuard, estimate_text_cost
from src.workers.gemini_client import GeminiClientWrapper


def _build_mock_script(
    run_id: str,
    topic: TopicProposal,
    config: ChannelConfig,
    bible: CharacterBible,
) -> ScriptArtifact:
    # 6 scenes x 7s = 42s (matches target_duration_sec cleanly)
    style = bible.studio_style
    if topic.language == "en":
        title = f"{topic.title_idea[:78]} #Shorts"
        hook = "At 1:15 AM, Coach S-7 was completely empty... except for the window."
        scenes = [
            SceneSpec(
                scene_id=1,
                duration_sec=7,
                visual_prompt=f"{style} Wide vertical shot down empty sleeper Coach S-7 flickering teal lights, Aarav looking out rain-streaked glass.",
                voiceover_text="At 1:15 AM, when the entire train went silent, Coach S-7 felt painfully empty.",
                voice_style="whispered tense suspense, slow pacing",
                caption_text="1:15 AM — Coach S-7",
                sfx="distant train clatter, faint wind",
            ),
            SceneSpec(
                scene_id=2,
                duration_sec=7,
                visual_prompt=f"{style} Close-up of Aarav glancing at his worn leather wristwatch stuck at 1:15, amber glow on his brow.",
                voiceover_text="Aarav glanced at his wristwatch. One fifteen. It had shown the exact same minute for ten miles.",
                voice_style="uneasy realization, crisp pauses",
                caption_text="Time stopped at 1:15",
                sfx="muffled clock tick stopping abruptly",
            ),
            SceneSpec(
                scene_id=3,
                duration_sec=7,
                visual_prompt=f"{style} Over-the-shoulder shot of Aarav's reflection in the dark rain-streaked train window staring straight back.",
                voiceover_text="Then he noticed the reflection in the glass. He blinked... but the man in the window didn't.",
                voice_style="hushed disbelief, rising dread",
                caption_text="He blinked. It didn't.",
                sfx="subtle sub-bass drop, glass hum",
            ),
            SceneSpec(
                scene_id=4,
                duration_sec=7,
                visual_prompt=f"{style} Medium vertical shot of empty aisle, brass door latch trembling slowly as fog curls underneath.",
                voiceover_text="The coach door latch began to shake. Cold station fog drifted right under the steel frame.",
                voice_style="breathless suspense, slow build",
                caption_text="Something was outside S-7",
                sfx="metallic latch rattle, low wind howl",
            ),
            SceneSpec(
                scene_id=5,
                duration_sec=7,
                visual_prompt=f"{style} Tight shot of Aarav's reflection lifting a single finger toward the glass, rim-lit in cold teal.",
                voiceover_text="His own reflection raised one finger and tapped softly from the other side of the glass.",
                voice_style="cold whisper, razor-sharp silence before last word",
                caption_text="Don't turn around.",
                sfx="three soft glass knocks",
            ),
            SceneSpec(
                scene_id=6,
                duration_sec=7,
                visual_prompt=f"{style} Exterior pull-back of foggy Platform 7, rusted clock stuck at 1:15, train sliding back into mist.",
                voiceover_text="When the lights returned, the platform sign only read: Welcome to S-7. Part two tomorrow.",
                voice_style="ominous cliffhanger tone",
                caption_text="Part 2 Tomorrow — Follow!",
                sfx="distant train horn fading into silence",
            ),
        ]
        description = (
            f"{hook}\n\nSeries: {topic.series_info.series_name} "
            f"(Part {topic.series_info.part}/{topic.series_info.total_parts})\n"
            f"Generated with AI animation & synthetic voiceover. #Shorts #Horror #Mystery"
        )
    else:
        title = "ट्रेन के खाली डिब्बे में कौन था? #Shorts" if topic.series_info.part == 1 else f"{topic.title_idea[:78]} #Shorts"
        hook = "रात 1:15 बजे S-7 डिब्बे में कोई नहीं था... सिवाय शीशे के।"
        scenes = [
            SceneSpec(
                scene_id=1,
                duration_sec=7,
                visual_prompt=f"{style} Vertical 9:16 shot down empty Indian sleeper Coach S-7, cool-teal flickering lights, Aarav by dark rain window.",
                voiceover_text="जब ट्रेन आधी रात को खाली हुई, तो एस-सेवन डिब्बे में सन्नाटा गूंज रहा था।",
                voice_style="whispered tense suspense, slow pacing",
                caption_text="रात 1:15 बजे... डिब्बा खाली था",
                sfx="distant train clatter, faint wind",
            ),
            SceneSpec(
                scene_id=2,
                duration_sec=7,
                visual_prompt=f"{style} Close-up of Aarav looking at his worn wristwatch stuck at 1:15 AM, amber practical light on face.",
                voiceover_text="आरव ने घड़ी देखी... एक बजकर पंद्रह मिनट। पिछले दस मिनट से सुई वहीं रुकी थी।",
                voice_style="uneasy realization, quiet pauses",
                caption_text="घड़ी 1:15 पर रुक चुकी थी",
                sfx="slow clock tick stopping dead",
            ),
            SceneSpec(
                scene_id=3,
                duration_sec=7,
                visual_prompt=f"{style} Over-the-shoulder shot toward dark window glass; Aarav's reflection stares back motionless with teal rim light.",
                voiceover_text="तभी उसने खिड़की के शीशे में देखा। आरव ने पलक झपकाई... पर उसका अक्स नहीं हिला।",
                voice_style="hushed dread, slow cadence",
                caption_text="उसका अक्स... हिला ही नहीं",
                sfx="low sub-bass swell, faint glass hum",
            ),
            SceneSpec(
                scene_id=4,
                duration_sec=7,
                visual_prompt=f"{style} Medium shot of empty corridor, swinging brass latch trembling as thick amber-teal fog creeps under the steel door.",
                voiceover_text="दरवाज़े की कुंडी अचानक अपने आप कांपने लगी, और नीचे से ठंडा कोहरा अंदर आने लगा।",
                voice_style="tense trembling whisper, measured pace",
                caption_text="बाहर कोई दरवाज़ा खोल रहा था",
                sfx="metallic door latch rattle, cold wind",
            ),
            SceneSpec(
                scene_id=5,
                duration_sec=7,
                visual_prompt=f"{style} Dramatic close-up of the reflection inside the glass tilting its head and raising one finger slowly.",
                voiceover_text="शीशे के अंदर खड़े दूसरे आरव ने उंगली उठाई और धीरे से कहा... पीछे मत मुड़ना।",
                voice_style="low eerie whisper, sharp pause before warning",
                caption_text="\"पीछे मत मुड़ना...\"",
                sfx="three soft knocks on glass",
            ),
            SceneSpec(
                scene_id=6,
                duration_sec=7,
                visual_prompt=f"{style} Exterior foggy Platform 7, buzzing sodium lamp, rusted analog clock fixed at 1:15, cliffhanger fade.",
                voiceover_text="जब रोशनी लौटी तो डिब्बा खाली था... और प्लेटफ़ॉर्म पर सिर्फ़ एक आवाज़ बची। भाग दो कल।",
                voice_style="ominous cliffhanger tone",
                caption_text="भाग 2 कल... Follow करें!",
                sfx="distant train horn echoing away",
            ),
        ]
        description = (
            f"{hook}\n\nसीरीज़: {topic.series_info.series_name} "
            f"(भाग {topic.series_info.part}/{topic.series_info.total_parts})\n"
            f"AI एनिमेशन और सिंथेटिक वॉइसओवर के साथ निर्मित। #Shorts #HindiHorror #Mystery"
        )

    return ScriptArtifact(
        run_id=run_id,
        title=title,
        series_info=topic.series_info,
        language=topic.language,
        target_duration_sec=config.channel.target_duration_sec,
        hook=hook,
        scenes=scenes,
        youtube_metadata=YouTubeMetadata(
            description=description,
            tags=list(dict.fromkeys(config.channel.default_tags + topic.keywords)),
            category_id=config.channel.category_id,
            contains_synthetic_media=config.youtube.contains_synthetic_media,
        ),
        estimated_cost_usd=0.0,
    )


SCRIPT_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "series_info": {
            "type": "OBJECT",
            "properties": {
                "series_name": {"type": "STRING"},
                "part": {"type": "INTEGER"},
                "total_parts": {"type": "INTEGER"},
            },
            "required": ["series_name", "part", "total_parts"],
        },
        "language": {"type": "STRING"},
        "target_duration_sec": {"type": "INTEGER"},
        "hook": {"type": "STRING"},
        "scenes": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "scene_id": {"type": "INTEGER"},
                    "duration_sec": {"type": "INTEGER"},
                    "speaker": {"type": "STRING"},
                    "visual_prompt": {"type": "STRING"},
                    "voiceover_text": {"type": "STRING"},
                    "voice_style": {"type": "STRING"},
                    "caption_text": {"type": "STRING"},
                    "sfx": {"type": "STRING"},
                },
                "required": [
                    "scene_id",
                    "duration_sec",
                    "speaker",
                    "visual_prompt",
                    "voiceover_text",
                    "voice_style",
                    "caption_text",
                    "sfx",
                ],
            },
        },
        "youtube_metadata": {
            "type": "OBJECT",
            "properties": {
                "description": {"type": "STRING"},
                "tags": {"type": "ARRAY", "items": {"type": "STRING"}},
                "category_id": {"type": "STRING"},
                "contains_synthetic_media": {"type": "BOOLEAN"},
            },
            "required": ["description", "tags", "category_id", "contains_synthetic_media"],
        },
    },
    "required": [
        "title",
        "series_info",
        "language",
        "target_duration_sec",
        "hook",
        "scenes",
        "youtube_metadata",
    ],
}

_TOP_LEVEL_ALIASES: dict[str, tuple[str, ...]] = {
    "title": ("video_title", "script_title", "headline"),
    "hook": ("opening_hook", "hook_line", "hook_text"),
    "series_info": ("series", "series_meta"),
    "target_duration_sec": ("duration_sec", "total_duration_sec", "target_duration", "duration"),
    "youtube_metadata": ("metadata", "youtube", "yt_metadata"),
}

_SCENE_ALIASES: dict[str, tuple[str, ...]] = {
    "scene_id": ("scene_number", "scene_no", "scene_index", "number", "id", "index"),
    "duration_sec": (
        "duration",
        "duration_seconds",
        "duration_secs",
        "length_sec",
        "length",
        "time_sec",
        "seconds",
    ),
    "speaker": ("role", "voice_role", "speaker_role", "character"),
    "visual_prompt": (
        "image_prompt",
        "video_prompt",
        "prompt",
        "visual_description",
        "visual",
        "visuals",
        "shot_description",
        "scene_description",
        "description",
    ),
    "voiceover_text": (
        "narration",
        "voiceover",
        "dialogue",
        "spoken_text",
        "audio_text",
        "voice_over",
        "voice_over_text",
        "script",
        "text",
    ),
    "voice_style": ("tone", "style", "delivery", "voice_direction", "emotion", "pacing"),
    "caption_text": (
        "caption",
        "subtitle",
        "on_screen_text",
        "overlay_text",
        "captions",
        "subtitles",
        "screen_text",
    ),
    "sfx": ("sound_effects", "sound_effect", "audio_cue", "audio_cues", "bgm_sfx", "sound"),
}


def _apply_aliases(target: dict[str, Any], alias_map: dict[str, tuple[str, ...]]) -> dict[str, Any]:
    out = dict(target)
    for canonical, aliases in alias_map.items():
        if canonical in out and out[canonical] not in (None, ""):
            continue
        for alias in aliases:
            if alias in out and out[alias] not in (None, ""):
                out[canonical] = out[alias]
                break
    return out


def _coerce_int(value: Any) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(round(value))
    if isinstance(value, str):
        cleaned = value.strip().lower().rstrip("s").strip()
        try:
            return int(round(float(cleaned)))
        except ValueError:
            return value
    return value


def _summarize_raw_keys(raw_json: Any) -> str:
    if not isinstance(raw_json, dict):
        return f"raw_type={type(raw_json).__name__}"
    top_keys = sorted(str(k) for k in raw_json.keys())[:20]
    scenes = raw_json.get("scenes")
    scene_keys_preview: list[str] = []
    if isinstance(scenes, list):
        for idx, sc in enumerate(scenes[:6]):
            if isinstance(sc, dict):
                scene_keys_preview.append(f"{idx}:{sorted(str(k) for k in sc.keys())[:12]}")
            else:
                scene_keys_preview.append(f"{idx}:{type(sc).__name__}")
    return f"top_keys={top_keys}; scene_keys=[{', '.join(scene_keys_preview)}]"


def normalize_script_payload(
    raw_json: dict[str, Any],
    *,
    run_id: str,
    topic: TopicProposal,
    config: ChannelConfig,
    cost_usd: float,
) -> dict[str, Any]:
    """Normalize minor LLM key drift onto canonical ScriptArtifact fields before validation."""
    data = _apply_aliases(raw_json, _TOP_LEVEL_ALIASES)

    if not data.get("series_info"):
        data["series_info"] = topic.series_info.model_dump(mode="json")
    if not data.get("language"):
        data["language"] = config.channel.language
    if data.get("target_duration_sec") in (None, ""):
        data["target_duration_sec"] = config.channel.target_duration_sec
    else:
        data["target_duration_sec"] = _coerce_int(data["target_duration_sec"])

    yt_meta = data.get("youtube_metadata")
    if not isinstance(yt_meta, dict):
        yt_meta = {
            "description": f"{data.get('hook') or topic.hook_angle} #Shorts",
            "tags": list(config.channel.default_tags),
            "category_id": config.channel.category_id,
            "contains_synthetic_media": config.youtube.contains_synthetic_media,
        }
    else:
        yt_meta = dict(yt_meta)
        yt_meta.setdefault("description", f"{data.get('hook') or topic.hook_angle} #Shorts")
        yt_meta.setdefault("tags", list(config.channel.default_tags))
        yt_meta.setdefault("category_id", config.channel.category_id)
        yt_meta.setdefault("contains_synthetic_media", config.youtube.contains_synthetic_media)
    data["youtube_metadata"] = yt_meta

    raw_scenes = data.get("scenes")
    if isinstance(raw_scenes, list):
        norm_scenes: list[Any] = []
        for idx, scene in enumerate(raw_scenes, start=1):
            if not isinstance(scene, dict):
                norm_scenes.append(scene)
                continue
            sc = _apply_aliases(scene, _SCENE_ALIASES)
            if sc.get("scene_id") in (None, ""):
                sc["scene_id"] = idx
            else:
                sc["scene_id"] = _coerce_int(sc["scene_id"])
            if sc.get("duration_sec") not in (None, ""):
                sc["duration_sec"] = _coerce_int(sc["duration_sec"])
            if isinstance(sc.get("caption_text"), list):
                sc["caption_text"] = " ".join(str(x) for x in sc["caption_text"]).strip()
            if isinstance(sc.get("sfx"), list):
                sc["sfx"] = ", ".join(str(x) for x in sc["sfx"]).strip()
            if not sc.get("voice_style"):
                sc["voice_style"] = "quiet tense suspense, measured pacing"
            raw_speaker = str(sc.get("speaker") or "narrator").strip().lower().replace(" ", "_")
            if raw_speaker in ("narrator", "character_a", "character_b"):
                sc["speaker"] = raw_speaker
            elif "b" in raw_speaker or "ghost" in raw_speaker or "shadow" in raw_speaker or "whisper" in raw_speaker or "reflection" in raw_speaker:
                sc["speaker"] = "character_b"
            elif "a" in raw_speaker or "protagonist" in raw_speaker or "aarav" in raw_speaker or "girl" in raw_speaker or "woman" in raw_speaker:
                sc["speaker"] = "character_a"
            else:
                sc["speaker"] = "narrator"
            norm_scenes.append(sc)
        data["scenes"] = norm_scenes

    data["run_id"] = run_id
    data["stage"] = "script_writer"
    data["status"] = "passed"
    data["estimated_cost_usd"] = cost_usd
    return data


def run(
    *,
    run_id: str,
    topic: TopicProposal,
    config: ChannelConfig,
    bible: CharacterBible,
    budget: BudgetGuard,
    mock: bool = True,
    qa_feedback: str | None = None,
) -> dict[str, Any]:
    prompt = (
        f"You are Script Writer for ShortsFactory AI.\n"
        f"Write a tight vertical 9:16 YouTube Short script (~{config.channel.target_duration_sec}s, "
        f"target 40-48s of natural spoken audio, range {config.channel.min_duration_sec}-{config.channel.max_duration_sec}s).\n"
        f"Topic: {topic.title_idea}\n"
        f"Hook angle: {topic.hook_angle}\n"
        f"Language: {config.channel.language}\n"
        f"Series: {topic.series_info.model_dump_json()}\n"
        f"Visual style bible: {bible.studio_style}\n"
        f"Characters: {json.dumps([c.model_dump() for c in bible.characters], ensure_ascii=False)}\n"
        f"Rules:\n"
        f"- Return STRICT JSON matching the required schema with these EXACT field names:\n"
        f"  Top-level keys: title, series_info (series_name, part, total_parts), language, "
        f"target_duration_sec, hook, scenes, youtube_metadata (description, tags, category_id, contains_synthetic_media).\n"
        f"  Each object inside 'scenes' MUST use these EXACT keys: scene_id (int 1..N), duration_sec (int 3..15), "
        f"speaker ('narrator' | 'character_a' | 'character_b'), visual_prompt (string), voiceover_text (string), "
        f"voice_style (string), caption_text (string), sfx (string).\n"
        f"- Do NOT rename keys (never use scene_number, duration, narration, dialogue, image_prompt, or subtitle).\n"
        f"- SPOKEN HINDI STYLE (critical for natural narration when language is 'hi' or 'hi-en'):\n"
        f"  * Use crisp, everyday spoken Indian Hindi (bolchaal ki bhasha) — avoid heavy Sanskritized/literary words.\n"
        f"  * Write ALL spoken numbers/times as Hindi words in voiceover_text (e.g., 'एक बजकर पंद्रह मिनट', 'सात', 'तीन', NOT digits).\n"
        f"  * Use natural punctuation pauses (',', '...', '?', '!') inside voiceover_text for suspenseful pacing.\n"
        f"  * Tag each scene's speaker with 'narrator', 'character_a', or 'character_b' so dialogue/whispers use distinct voices.\n"
        f"  * WORD COUNT LIMIT: Keep total voiceover_text around 95-115 words across 5-6 scenes (~18-22 words/scene) "
        f"so natural speech fits cleanly in 40-48 seconds (never write 56s+ walls of text).\n"
        f"- Each scene duration_sec MUST be 3..15 and total should stay within {config.channel.min_duration_sec}-{config.channel.max_duration_sec}s.\n"
        f"- Keep voice_style SEPARATE from voiceover_text (never put stage directions inside voiceover_text).\n"
        f"- Include #Shorts in title or description.\n"
        f"- Set youtube_metadata.contains_synthetic_media = true."
    )
    if qa_feedback:
        prompt += f"\n\nREPAIR THESE QA ISSUES: {qa_feedback}"

    if mock:
        script = _build_mock_script(run_id, topic, config, bible)
        return {
            "artifact": script,
            "prompt": prompt,
            "files": [],
            "cost_usd": 0.0,
        }

    if not config.is_free_mode:
        est_cost = estimate_text_cost(len(prompt), 3500, config.pricing, mock=False)
        budget.assert_can_afford(est_cost, reason="script_writer Gemini call", mock=False)

    client = GeminiClientWrapper(config)
    raw_json, cost_usd = client.generate_json(
        prompt,
        stage="script_writer",
        response_schema=SCRIPT_RESPONSE_SCHEMA,
    )
    if config.is_free_mode:
        cost_usd = 0.0

    normalized = normalize_script_payload(
        raw_json,
        run_id=run_id,
        topic=topic,
        config=config,
        cost_usd=cost_usd,
    )
    try:
        script = ScriptArtifact.model_validate(normalized)
    except Exception as exc:
        raise ValueError(
            f"ScriptArtifact validation failed after alias normalization "
            f"({_summarize_raw_keys(raw_json)}): {exc}"
        ) from exc

    return {
        "artifact": script,
        "prompt": prompt,
        "files": [],
        "cost_usd": cost_usd,
    }
