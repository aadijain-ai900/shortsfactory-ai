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
    # 6 scenes totaling ~42s of crisp everyday spoken Hindi with recurring anime cast
    style = bible.studio_style
    if topic.language == "en":
        title = f"{topic.title_idea[:78]} #Shorts"
        hook = "At 1:15 AM, Coach S-7 was completely empty... except for the window."
        scenes = [
            SceneSpec(
                scene_id=1,
                duration_sec=7,
                speaker="narrator",
                character="aarav",
                emotion="tense",
                action_pose="idle_breathe",
                mouth_viseme_hint="auto",
                camera_move="dolly_in",
                environment="sleeper_coach",
                sfx_cue="flicker_buzz",
                bgm_mood="dark_drone",
                visual_prompt=f"{style} Empty sleeper Coach S-7 flickering cool-teal lights, Aarav by dark rain window.",
                voiceover_text="At one fifteen in the morning, Coach S-7 went dead silent... and Aarav was completely alone.",
                voice_style="whispered tense suspense, slow pacing",
                caption_text="रात 1:15... Coach S-7",
                sfx="flicker_buzz",
            ),
            SceneSpec(
                scene_id=2,
                duration_sec=7,
                speaker="aarav",
                character="aarav",
                emotion="fear",
                action_pose="look_over_shoulder",
                mouth_viseme_hint="auto",
                camera_move="pan_left",
                environment="sleeper_coach",
                sfx_cue="heartbeat",
                bgm_mood="mystery_tension",
                visual_prompt=f"{style} Close-up of Aarav glancing over his shoulder in panic, amber glow on face.",
                voiceover_text="My wristwatch stopped at one fifteen! Wait... why is the window glass freezing cold?",
                voice_style="anxious fast breath",
                caption_text="घड़ी 1:15 पर रुक गई!",
                sfx="heartbeat",
            ),
            SceneSpec(
                scene_id=3,
                duration_sec=7,
                speaker="buzurg_tt",
                character="buzurg_tt",
                emotion="serious",
                action_pose="point_warning",
                mouth_viseme_hint="auto",
                camera_move="dolly_in",
                environment="dim_corridor",
                sfx_cue="door_creak",
                bgm_mood="dark_drone",
                visual_prompt=f"{style} Elderly TT in navy coat raising glowing antique brass lantern in warning.",
                voiceover_text="Son, never look twice at the dark glass. Keep your eyes down until the fog clears.",
                voice_style="slow gravelly warning",
                caption_text="शीशे में दोबारा मत देखना...",
                sfx="door_creak",
            ),
            SceneSpec(
                scene_id=4,
                duration_sec=7,
                speaker="narrator",
                character="shadow_entity",
                emotion="dread",
                action_pose="looming_sway",
                mouth_viseme_hint="auto",
                camera_move="shake",
                environment="dim_corridor",
                sfx_cue="boom",
                bgm_mood="dark_drone",
                visual_prompt=f"{style} Elongated obsidian shadow entity swaying at the far end of the corridor.",
                voiceover_text="Then the door latch rattled once... and a tall shadow stood right behind the lantern light.",
                voice_style="hushed disbelief, rising dread",
                caption_text="दरवाज़े के पीछे कोई खड़ा था!",
                sfx="boom",
            ),
            SceneSpec(
                scene_id=5,
                duration_sec=7,
                speaker="shadow_entity",
                character="shadow_entity",
                emotion="dread",
                action_pose="looming_sway",
                mouth_viseme_hint="auto",
                camera_move="dolly_in",
                environment="night_platform",
                sfx_cue="whoosh",
                bgm_mood="mystery_tension",
                visual_prompt=f"{style} Shadow entity eye slits widening softly through cold teal mist.",
                voiceover_text="You blinked... now it's my turn to ride inside Coach S-7.",
                voice_style="low eerie whisper",
                caption_text="अब मेरी बारी है...",
                sfx="whoosh",
            ),
            SceneSpec(
                scene_id=6,
                duration_sec=7,
                speaker="narrator",
                character="aarav",
                emotion="shock",
                action_pose="frozen_shock",
                mouth_viseme_hint="auto",
                camera_move="dolly_out",
                environment="foggy_lane",
                sfx_cue="train_horn",
                bgm_mood="dark_drone",
                visual_prompt=f"{style} Aarav frozen on foggy Platform 7 as distant train horn fades.",
                voiceover_text="Would you open that door? Comment below, and subscribe for part two tomorrow!",
                voice_style="ominous cliffhanger tone",
                caption_text="Part 2 कल — Comment करें!",
                sfx="train_horn",
            ),
        ]
        description = (
            f"{hook}\n\nSeries: {topic.series_info.series_name} "
            f"(Part {topic.series_info.part}/{topic.series_info.total_parts})\n"
            f"Original 2D anime horror short with synthetic Hindi/English voiceover. #Shorts #AnimeHorror #Mystery"
        )
    else:
        title = "ट्रेन के खाली डिब्बे में कौन था? #Shorts" if topic.series_info.part == 1 else f"{topic.title_idea[:78]} #Shorts"
        hook = "रात एक बजकर पंद्रह मिनट... और डिब्बे में सिर्फ़ आरव था।"
        scenes = [
            SceneSpec(
                scene_id=1,
                duration_sec=7,
                speaker="narrator",
                character="aarav",
                emotion="tense",
                action_pose="idle_breathe",
                mouth_viseme_hint="auto",
                camera_move="dolly_in",
                environment="sleeper_coach",
                sfx_cue="flicker_buzz",
                bgm_mood="dark_drone",
                visual_prompt=f"{style} Empty Indian sleeper Coach S-7 at 1:15 AM, flickering cool-teal light, Aarav sitting tense.",
                voiceover_text="रात एक बजकर पंद्रह मिनट... पूरा एस-सेवन डिब्बा खाली था, और बाहर तेज़ बारिश हो रही थी।",
                voice_style="whispered tense suspense, slow pacing",
                caption_text="रात 1:15... डिब्बा बिल्कुल खाली था",
                sfx="flicker_buzz",
            ),
            SceneSpec(
                scene_id=2,
                duration_sec=7,
                speaker="aarav",
                character="aarav",
                emotion="fear",
                action_pose="talk_panic",
                mouth_viseme_hint="auto",
                camera_move="pan_left",
                environment="sleeper_coach",
                sfx_cue="heartbeat",
                bgm_mood="mystery_tension",
                visual_prompt=f"{style} Aarav glances at his wristwatch stuck at 1:15 AM in rising panic, cool-teal rim light.",
                voiceover_text="अरे! मेरी घड़ी तो एक पंद्रह पर रुक गई... दस मिनट से ट्रेन एक ही जगह क्यों खड़ी है?",
                voice_style="anxious breathless realization",
                caption_text="घड़ी 1:15 पर रुक चुकी थी!",
                sfx="heartbeat",
            ),
            SceneSpec(
                scene_id=3,
                duration_sec=7,
                speaker="buzurg_tt",
                character="buzurg_tt",
                emotion="serious",
                action_pose="point_warning",
                mouth_viseme_hint="auto",
                camera_move="dolly_in",
                environment="dim_corridor",
                sfx_cue="door_creak",
                bgm_mood="dark_drone",
                visual_prompt=f"{style} Elderly railway TT holding glowing brass lantern, warning Aarav down the corridor.",
                voiceover_text="बेटा... खिड़की के काले शीशे में दोबारा मत देखना। जो दिख रहा है, वो तुम्हारा साया नहीं है।",
                voice_style="slow gravelly eerie warning",
                caption_text="शीशे में दोबारा मत देखना...",
                sfx="door_creak",
            ),
            SceneSpec(
                scene_id=4,
                duration_sec=7,
                speaker="narrator",
                character="shadow_entity",
                emotion="dread",
                action_pose="looming_sway",
                mouth_viseme_hint="auto",
                camera_move="shake",
                environment="dim_corridor",
                sfx_cue="boom",
                bgm_mood="dark_drone",
                visual_prompt=f"{style} Elongated obsidian shadow entity with pale white eye slits swaying in corridor fog.",
                voiceover_text="तभी पीछे दरवाज़े की कुंडी हिली... और लालटेन के ठीक पीछे एक लंबा काला साया खड़ा था!",
                voice_style="hushed dread, pause before reveal",
                caption_text="पीछे एक लंबा साया खड़ा था!",
                sfx="boom",
            ),
            SceneSpec(
                scene_id=5,
                duration_sec=6,
                speaker="shadow_entity",
                character="shadow_entity",
                emotion="dread",
                action_pose="looming_sway",
                mouth_viseme_hint="auto",
                camera_move="dolly_in",
                environment="night_platform",
                sfx_cue="whoosh",
                bgm_mood="mystery_tension",
                visual_prompt=f"{style} Shadow entity close-up against foggy night platform, cold spectral teal rim light.",
                voiceover_text="तुमने पलक झपकाई... अब मेरी बारी है।",
                voice_style="low cold whisper",
                caption_text="\"अब मेरी बारी है...\"",
                sfx="whoosh",
            ),
            SceneSpec(
                scene_id=6,
                duration_sec=7,
                speaker="narrator",
                character="aarav",
                emotion="shock",
                action_pose="frozen_shock",
                mouth_viseme_hint="auto",
                camera_move="dolly_out",
                environment="foggy_lane",
                sfx_cue="train_horn",
                bgm_mood="dark_drone",
                visual_prompt=f"{style} Aarav frozen in shock under a flickering streetlamp in rolling fog as horn echoes.",
                voiceover_text="अगर आप उस ट्रेन में होते तो क्या करते? कमेंट में बताओ... और भाग दो के लिए सब्सक्राइब करो!",
                voice_style="ominous cliffhanger tone",
                caption_text="भाग 2 कल — Comment करो!",
                sfx="train_horn",
            ),
        ]
        description = (
            f"{hook}\n\nसीरीज़: {topic.series_info.series_name} "
            f"(भाग {topic.series_info.part}/{topic.series_info.total_parts})\n"
            f"2D एनीमे स्टाइल हॉरर एनिमेशन और सिंथेटिक हिंदी वॉइसओवर के साथ निर्मित। #Shorts #HindiHorror #AnimeHorror"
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
                    "character": {"type": "STRING"},
                    "emotion": {"type": "STRING"},
                    "action_pose": {"type": "STRING"},
                    "mouth_viseme_hint": {"type": "STRING"},
                    "camera_move": {"type": "STRING"},
                    "environment": {"type": "STRING"},
                    "sfx_cue": {"type": "STRING"},
                    "bgm_mood": {"type": "STRING"},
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
                    "character",
                    "visual_prompt",
                    "voiceover_text",
                    "caption_text",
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
    "speaker": ("role", "voice_role", "speaker_role"),
    "character": ("char", "char_id", "actor", "subject"),
    "emotion": ("mood", "feeling"),
    "action_pose": ("pose", "action", "animation_pose"),
    "mouth_viseme_hint": ("viseme", "mouth_hint"),
    "camera_move": ("camera", "camera_motion", "shot_move"),
    "environment": ("bg", "background", "location", "setting"),
    "sfx_cue": ("sfx", "sound_effects", "sound_effect", "audio_cue", "sound"),
    "bgm_mood": ("bgm", "music_mood", "music"),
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
    "voice_style": ("tone", "style", "delivery", "voice_direction", "pacing"),
    "caption_text": (
        "caption",
        "subtitle",
        "on_screen_text",
        "overlay_text",
        "captions",
        "subtitles",
        "screen_text",
    ),
    "sfx": ("sfx_cue", "sound_effects", "sound_effect", "audio_cue", "audio_cues", "bgm_sfx", "sound"),
}

_VALID_SPEAKERS = ("narrator", "aarav", "buzurg_tt", "female_lead", "shadow_entity", "character_a", "character_b")
_VALID_CHARACTERS = ("aarav", "buzurg_tt", "shadow_entity")
_VALID_POSES = (
    "idle_breathe",
    "walk_loop",
    "look_over_shoulder",
    "talk_calm",
    "talk_panic",
    "frozen_shock",
    "hold_phone_flashlight",
    "point_warning",
    "looming_sway",
)
_VALID_CAMERA_MOVES = ("dolly_in", "dolly_out", "pan_left", "pan_right", "shake", "static_hold")
_VALID_ENVIRONMENTS = ("sleeper_coach", "night_platform", "dim_corridor", "foggy_lane")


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


def _normalize_speaker(raw: Any) -> str:
    s = str(raw or "narrator").strip().lower().replace(" ", "_")
    if s in _VALID_SPEAKERS:
        return s
    if any(k in s for k in ("tt", "buzurg", "old", "elder", "guard")):
        return "buzurg_tt"
    if any(k in s for k in ("shadow", "ghost", "entity", "reflection", "whisper", "echo")):
        return "shadow_entity"
    if any(k in s for k in ("female", "meera", "girl", "woman", "lady")):
        return "female_lead"
    if any(k in s for k in ("aarav", "protagonist", "hero", "boy")):
        return "aarav"
    if "b" == s or "character_b" in s:
        return "character_b"
    if "a" == s or "character_a" in s:
        return "character_a"
    return "narrator"


def _normalize_character(raw: Any, speaker: str) -> str:
    c = str(raw or "").strip().lower().replace(" ", "_")
    if c in _VALID_CHARACTERS:
        return c
    if any(k in c for k in ("tt", "buzurg", "old", "elder")):
        return "buzurg_tt"
    if any(k in c for k in ("shadow", "ghost", "entity", "reflection")):
        return "shadow_entity"
    if any(k in c for k in ("aarav", "boy", "hero")):
        return "aarav"
    # Infer from speaker if omitted
    if speaker in ("buzurg_tt", "character_b"):
        return "buzurg_tt"
    if speaker == "shadow_entity":
        return "shadow_entity"
    return "aarav"


def _normalize_env(raw: Any) -> str:
    e = str(raw or "").strip().lower().replace(" ", "_")
    if e in _VALID_ENVIRONMENTS:
        return e
    if any(k in e for k in ("platform", "station")):
        return "night_platform"
    if any(k in e for k in ("corridor", "hallway", "door")):
        return "dim_corridor"
    if any(k in e for k in ("lane", "street", "road", "fog")):
        return "foggy_lane"
    return "sleeper_coach"


def _normalize_pose(raw: Any, emotion: str) -> str:
    p = str(raw or "").strip().lower().replace(" ", "_")
    if p in _VALID_POSES:
        return p
    if "panic" in p or "panic" in emotion.lower():
        return "talk_panic"
    if "shock" in p or "shock" in emotion.lower():
        return "frozen_shock"
    if "walk" in p:
        return "walk_loop"
    if "point" in p or "warn" in p:
        return "point_warning"
    if "shoulder" in p or "turn" in p:
        return "look_over_shoulder"
    if "phone" in p or "flash" in p:
        return "hold_phone_flashlight"
    if "sway" in p or "loom" in p:
        return "looming_sway"
    if "talk" in p:
        return "talk_calm"
    return "idle_breathe"


def _normalize_camera(raw: Any) -> str:
    cm = str(raw or "").strip().lower().replace("_", " ")
    if cm.replace(" ", "_") in _VALID_CAMERA_MOVES:
        return cm.replace(" ", "_")
    if any(tok in cm for tok in ("dolly in", "pull in", "push in", "zoom in")):
        return "dolly_in"
    if any(tok in cm for tok in ("dolly out", "pull out", "pull back", "zoom out", "out")):
        return "dolly_out"
    if "left" in cm:
        return "pan_left"
    if "right" in cm:
        return "pan_right"
    if "shake" in cm or "hand" in cm:
        return "shake"
    if "static" in cm or "hold" in cm:
        return "static_hold"
    return "dolly_in"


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
            sc["scene_id"] = idx if sc.get("scene_id") in (None, "") else _coerce_int(sc["scene_id"])
            if sc.get("duration_sec") not in (None, ""):
                sc["duration_sec"] = _coerce_int(sc["duration_sec"])
            else:
                sc["duration_sec"] = 7
            if isinstance(sc.get("caption_text"), list):
                sc["caption_text"] = " ".join(str(x) for x in sc["caption_text"]).strip()
            if isinstance(sc.get("sfx"), list):
                sc["sfx"] = ", ".join(str(x) for x in sc["sfx"]).strip()
            if isinstance(sc.get("sfx_cue"), list):
                sc["sfx_cue"] = ", ".join(str(x) for x in sc["sfx_cue"]).strip()
            sc["sfx_cue"] = str(sc.get("sfx_cue") or sc.get("sfx") or "").strip()
            sc["sfx"] = str(sc.get("sfx") or sc["sfx_cue"]).strip()
            sc["emotion"] = str(sc.get("emotion") or "tense").strip()
            if not sc.get("voice_style"):
                sc["voice_style"] = "quiet tense suspense, measured pacing"
            sc["speaker"] = _normalize_speaker(sc.get("speaker"))
            sc["character"] = _normalize_character(sc.get("character"), sc["speaker"])
            sc["action_pose"] = _normalize_pose(sc.get("action_pose"), sc["emotion"])
            sc["camera_move"] = _normalize_camera(sc.get("camera_move"))
            sc["environment"] = _normalize_env(sc.get("environment"))
            sc["mouth_viseme_hint"] = str(sc.get("mouth_viseme_hint") or "auto").strip()
            sc["bgm_mood"] = str(sc.get("bgm_mood") or "dark_drone").strip()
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
        f"You are Script Writer for ShortsFactory AI (Hindi Anime Horror & Mystery).\n"
        f"Write a tight vertical 9:16 animated YouTube Short script (~{config.channel.target_duration_sec}s, "
        f"target 38-48s of crisp natural spoken Hindi, range {config.channel.min_duration_sec}-{config.channel.max_duration_sec}s).\n"
        f"Topic: {topic.title_idea}\n"
        f"Hook angle: {topic.hook_angle}\n"
        f"Language: {config.channel.language}\n"
        f"Series: {topic.series_info.model_dump_json()}\n"
        f"Visual style bible: {bible.studio_style}\n"
        f"Characters available for animation: aarav, buzurg_tt, shadow_entity\n"
        f"Environments available: sleeper_coach, night_platform, dim_corridor, foggy_lane\n"
        f"Poses available: idle_breathe, walk_loop, look_over_shoulder, talk_calm, talk_panic, "
        f"frozen_shock, hold_phone_flashlight, point_warning, looming_sway\n"
        f"Camera moves: dolly_in, dolly_out, pan_left, pan_right, shake, static_hold\n"
        f"SFX cues available: whoosh, door_creak, boom, heartbeat, train_horn, footsteps, flicker_buzz\n"
        f"BGM moods: dark_drone, mystery_tension\n"
        f"Rules:\n"
        f"- Return STRICT JSON ONLY (no markdown fences) with these EXACT field names:\n"
        f"  Top-level keys: title, series_info (series_name, part, total_parts), language, "
        f"target_duration_sec, hook, scenes, youtube_metadata (description, tags, category_id, contains_synthetic_media).\n"
        f"  Each object inside 'scenes' (5-7 scenes) MUST use these EXACT keys:\n"
        f"    scene_id (int 1..N), duration_sec (int 3..12), speaker ('narrator'|'aarav'|'buzurg_tt'|'female_lead'|'shadow_entity'), "
        f"character ('aarav'|'buzurg_tt'|'shadow_entity'), emotion (string), action_pose (string from list above), "
        f"mouth_viseme_hint ('auto'), camera_move (string from list above), environment (string from list above), "
        f"sfx_cue (string from list above), bgm_mood ('dark_drone'|'mystery_tension'), "
        f"visual_prompt (string), voiceover_text (string), voice_style (string), caption_text (string), sfx (string).\n"
        f"- Do NOT rename keys (never use scene_number, duration, narration, dialogue, image_prompt, or subtitle).\n"
        f"- SPOKEN HINDI STYLE (critical for natural narration when language is 'hi' or 'hi-en'):\n"
        f"  * Use crisp, everyday spoken Indian Hindi (bolchaal ki bhasha) — avoid heavy Sanskritized/literary words.\n"
        f"  * Write ALL spoken numbers/times as Hindi words in voiceover_text (e.g., 'एक बजकर पंद्रह मिनट', NOT digits).\n"
        f"  * Use natural punctuation pauses (',', '...', '?', '!') for suspenseful pacing.\n"
        f"  * Include a strong curiosity hook in the first 2 seconds and a brief comment/subscribe CTA at the end.\n"
        f"  * WORD COUNT LIMIT: Keep total voiceover_text around 90-112 words across 5-6 scenes (~16-20 words/scene) "
        f"so natural speech lands inside 38-48 seconds (strictly under 60s!).\n"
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
