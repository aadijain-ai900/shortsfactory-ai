# ShortsFactory AI — Character & Visual Style Bible

**Version:** `2.0.0` (2D Skeletal Anime & Future 3D Rig Standard)
**Genre:** Hindi anime-style horror & mystery Shorts (9:16 vertical, `1080×1920`)
**Safe Zone:** Central 4:5 region (`x: 96..984`, `y: 285..1635`) — all character faces, key props, and Devanagari subtitles stay clear of YouTube Shorts UI chrome.

## 1. Visual Aesthetic & Master Palette

Cel-shaded dark anime horror/mystery aesthetic (night-train / uncanny nocturnal station mood):
- Bold crisp dark ink outlines (`#070A10`)
- Sharp two-tone cel shading with directional cool-teal rim lighting and warm amber practical bounce light
- Subtle film grain, light flicker on dread beats, drifting rain/mist/dust motes
- Animated **"on twos"** (`12 fps`) upscaled cleanly to `30 fps` output for authentic anime cadence and fast CPU rendering

| Role | Name | Hex | RGB |
|---|---|---|---|
| Background Base | Deep Navy | `#0B1320` | `(11, 19, 32)` |
| Shadows & Rim Light | Cool Teal | `#1F4E5F` | `(31, 78, 95)` |
| Practical Light | Lantern Amber | `#E8A838` | `(232, 168, 56)` |
| Skin Highlight | Pale Skin Highlight | `#E9D4C0` | `(233, 212, 192)` |
| Dread / Climax Accent | Dread Crimson | `#8B1E24` | `(139, 30, 36)` |
| Entity Fill | Obsidian | `#05070B` | `(5, 7, 11)` |
| Entity Rim | Cold Spectral Teal | `#2D7D8A` | `(45, 125, 138)` |
| Entity Eyes | Pale Eye Slit | `#D8F3F7` | `(216, 243, 247)` |

---

## 2. Recurring Cast & Voice Profiles

### `aarav` — Aarav (Protagonist)
- **Age / Role:** 21-year-old Indian student / late-night commuter.
- **Silhouette & Outfit:**
  - Messy dark charcoal hair (`#1B1F2A`) with layered swaying front/back locks
  - Mustard-ochre faded overshirt (`#9E7630`) over dark grey undershirt (`#2E3440`)
  - Black crossbody shoulder bag strap (`#14171D`)
  - Silver wristwatch on left wrist (stuck at 1:15)
  - Pale warm skin (`#E9D4C0`) with cool-teal shadow band
- **Voice (`edge-tts`):**
  - Default: `hi-IN-MadhurNeural` (`rate="+4%"`, `pitch="+0Hz"`)
  - Panic beat: `hi-IN-MadhurNeural` (`rate="+10%"`, `pitch="+2Hz"`)

### `buzurg_tt` — Buzurg TT (Elderly Railway Ticket Examiner)
- **Age / Role:** Mysterious older railway TT who knows the truth about midnight trains.
- **Silhouette & Outfit:**
  - Tall, slightly stooped silhouette
  - White-streaked moustache & thick brows (`#C7CCD1`)
  - Weathered navy coat (`#1A2538`) with brass buttons (`#B59449`)
  - Vintage peaked railway cap
  - Glowing antique brass lantern (`#FFB74D`) held in right hand casting amber rim glow
- **Voice (`edge-tts`):**
  - Default: `hi-IN-MadhurNeural` (`rate="-10%"`, `pitch="-6Hz"`)

### `shadow_entity` — The Uncanny Shadow / Reflection Entity
- **Role:** Recurring antagonist silhouette appearing behind glass, doorways, or end of empty aisles.
- **Silhouette & Outfit:**
  - Elongated obsidian silhouette (`#05070B`) with unnatural slight head tilt
  - Cold spectral teal rim glow (`#2D7D8A`)
  - Faint pale white eye slits (`#D8F3F7`) that widen or blink slowly
- **Voice (`edge-tts`):**
  - Whisper / dread echo: `hi-IN-MadhurNeural` (`rate="-16%"`, `pitch="-10Hz"`)

### `narrator` — Off-Screen Storyteller
- **Role:** Crisp, everyday spoken Hindi storyteller framing hooks, transitions, and suspense beats.
- **Voice (`edge-tts`):**
  - Default: `hi-IN-MadhurNeural` (`rate="-2%"`, `pitch="-3Hz"`)

### `female_lead` — Secondary Female Role (e.g., Meera / Fellow Passenger / Ghost Voice)
- **Role:** Co-passenger, caller, or eerie warning voice.
- **Voice (`edge-tts`):**
  - Default: `hi-IN-SwaraNeural` (`rate="+0%"`, `pitch="+0Hz"`)

---

## 3. Required Articulation Specification (2D Rig & Future 3D `.blend`/`.vrm`)

### Character Rig Layers (`assets/characters/<char_id>/rig_2d/`)
Every articulated 2D character rig provides transparent RGBA PNG parts with matching pivot metadata in `rig.json`:
- `hair_back.png` — Rear hair sway layer
- `torso.png` — Upper body, outfit, straps/buttons
- `arm_left.png` / `arm_right.png` — Independent pivoted arms (lantern/phone props on `arm_right` where applicable)
- `head.png` — Base face & ears with cel-shaded shadow band
- `hair_front.png` — Foreground bangs/locks swaying subtly on breathing/walk cycles
- `eyes_open.png`, `eyes_blink.png`, `eyes_wide_fear.png`, `eyes_squint.png`
- `mouth_closed.png`, `mouth_small_open.png`, `mouth_wide_open.png`, `mouth_o_shape.png`

### Supported Poses (`action_pose`)
- `idle_breathe` — Subtle vertical chest/shoulder rise & fall, gentle head sway
- `walk_loop` — Rhythmic bounce, alternating arm swing, hair bounce
- `look_over_shoulder` — Head tilt & turn, alert wide eyes, slight torso twist
- `talk_calm` — Measured head nods, gentle gesturing hand, natural blinking
- `talk_panic` — Rapid tremor, raised hand/shoulder, wide fear eyes, faster breath
- `frozen_shock` — Rigid posture, slight micro-shiver, wide fear eyes, cold rim pulse
- `hold_phone_flashlight` — Raised arm illuminating dark foreground cone
- `point_warning` — Extended arm warning toward doorway/window/viewer
- `looming_sway` — Slow hypnotic elongated sway (used by `shadow_entity`)

### Mouth Visemes (RMS Envelope Driven at 12 fps)
| Normalized RMS Openness | Viseme PNG |
|---|---|
| `< 0.12` | `mouth_closed.png` |
| `0.12 .. 0.38` | `mouth_small_open.png` |
| `0.38 .. 0.70` | `mouth_wide_open.png` |
| `>= 0.70` | `mouth_o_shape.png` |

### Eye States
- `open` (default)
- `blink` (auto-triggered every 2.8–4.2s for 2 frames at 12 fps)
- `wide_fear` (panic/shock emotions)
- `squint` (suspicion / elderly TT / eerie dread)

---

## 4. Environment Presets

Multi-layer parallax presets (far background, midground architecture, foreground frame/rain/mist):
1. `sleeper_coach` — Indian sleeper train coach at 1:15 AM, blue berths, ceiling fans, rain-streaked dark windows, flickering overhead fluorescent strip
2. `night_platform` — Empty rural railway platform, buzzing sodium lamp, rusted clock stuck at 1:15, creeping ankle fog, banyan tree silhouettes
3. `dim_corridor` — Narrow steel/concrete hallway receding into darkness, trembling latch door, ceiling pipe drips, harsh overhead light pool
4. `foggy_lane` — Rain-slicked empty Indian street lane at night, leaning electric pole, glowing amber streetlamp, layered mist banks

---

## 5. Upgrading to Custom 3D Rigs (`.blend` / `.vrm`)

Drop a rigged Blender file at:
- `assets/characters/aarav/aarav.blend`
- `assets/characters/buzurg_tt/buzurg_tt.blend`
- `assets/characters/shadow_entity/shadow_entity.blend`

When Blender is installed and the corresponding `.blend` exists, Stage 2 automatically selects `scripts/render_blender_scene.py` over `scripts/render_2d_rig.py`. See `README.md` for full VRoid Studio → Blender setup instructions.
