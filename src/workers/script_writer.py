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
        f"range {config.channel.min_duration_sec}-{config.channel.max_duration_sec}s).\n"
        f"Topic: {topic.title_idea}\n"
        f"Hook angle: {topic.hook_angle}\n"
        f"Language: {config.channel.language}\n"
        f"Series: {topic.series_info.model_dump_json()}\n"
        f"Visual style bible: {bible.studio_style}\n"
        f"Characters: {json.dumps([c.model_dump() for c in bible.characters], ensure_ascii=False)}\n"
        f"Rules:\n"
        f"- Each scene duration_sec MUST be 3..15.\n"
        f"- Keep voice_style SEPARATE from voiceover_text (never put stage directions inside voiceover_text).\n"
        f"- Include #Shorts in title or description.\n"
        f"- Set youtube_metadata.contains_synthetic_media = true.\n"
        f"Return STRICT JSON matching ScriptArtifact."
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
    raw_json, cost_usd = client.generate_json(prompt)
    if config.is_free_mode:
        cost_usd = 0.0
    raw_json["run_id"] = run_id
    raw_json["stage"] = "script_writer"
    raw_json["estimated_cost_usd"] = cost_usd
    script = ScriptArtifact.model_validate(raw_json)
    return {
        "artifact": script,
        "prompt": prompt,
        "files": [],
        "cost_usd": cost_usd,
    }
