# Star Director 0.3.1 — Wingman AI Skill API v3
**GhostReach • 23 December 2026 • Windows alpha**

Voice-directed Star Citizen cinematography: Wingman interprets your direction and supplies a bounded camera motion path via its regular tool calls. Star Director validates the path and performs the motion locally. A separate, deterministic camera engine generates mouse movement and, if calibrated and enabled, advanced camera keys. No manual mouse motion is needed during a take. Wingman's own configured model, speech recognition and voices are used. Ollama, additional AI accounts, special drivers and a separate camera application are not required to run the skill.

## 0. Compatibility revision

This release removes the previous secondary AI-generation and vision requests completely. The skill registers seven native Wingman tools and does not select a model, query model endpoints, request provider metadata, read provider credentials, or make extra AI calls. It expects Wingman itself to generate the numeric keyframes as ordinary tool arguments. The camera playback engine remains unchanged.

This revision addresses the unnecessary provider interactions in 0.3.0. The reported activation-time HTTP error has not been reproduced in the actual Wingman runtime: the previous custom skill's secondary requests were inside planning and frame-review tools, not its own activation hooks. If the error remains after replacing the skill, please capture the Wingman Core/terminal log immediately before and after enabling Star Director (redact secrets). No provider or model changes are needed for this skill update.

## 1. Install

1. Extract the **entire** ZIP.
2. Disable Star Director if already enabled. Exit Wingman AI and its Core completely. Copy the complete skill folder as described below.
3. Start Wingman AI 3.x (Skill API v3). Select your Star Citizen Wingman and enable **Star Director** in its Skills.
4. Check that Star Director is version 0.3.1 with native tools. Expand the skill settings. Leave **Enable live camera output** OFF until camera calibration. Native output is the default. No administrator rights or separate Python installation are required for the skill.

Back up any previous copy of the `star_director` skill outside the discovered skills directory. Do not modify other Wingmen or credentials.

Installation: close Wingman/Core and copy the extracted `star_director` folder (not the enclosing release folder) to:

```
%APPDATA%\ShipBit\WingmanAI\custom_skills\star_director\
    main.py
    default_config.yaml
    logo.png
    dependencies\stardirector_core\...
```

Restart Wingman. Versions older than Skill API v3 are not supported. The skill is intentionally not auto-enabled for all Wingmen; activate it for your Star Citizen director.

## 2. Speak to your Wingman

| Say | What happens |
|---|---|
| "Director, prepare a slow pan across the fleet over 30 seconds." | Prepares a camera path (no controls move yet). |
| "Director, prepare a subtle 25-second reveal with a rising tilt." | Uses Wingman's model to create a multi-keyframe path when the selected output supports it. |
| "Roll camera." | Starts the prepared take after the safety countdown, only after you have enabled live camera output. |
| "Cut camera." | Immediately requests stop and release, or cancels a prepared take. |
| "Repeat the last shot at half speed." | Prepares the path again at 2× duration; say Roll camera to perform it. |
| "Save this shot as Polaris Fleet Reveal." | Stores the shot in the shared local Star Director library. |
| "Show my saved camera shots." | Lists saved paths. |
| "Load Polaris Fleet Reveal." | Prepares a saved path. |
| "Camera status." | Reports real controller state. |

**Two-stage control:** prepare, then explicitly roll. A shot expires after 10 minutes and is consumed when the take begins. Planning never automatically starts a take. Start instructions require StarCitizen.exe in the foreground, correct camera mode, a successfully registered Windows emergency hotkey, and the live-output setting enabled. Native mode and OpenTrack each run the camera path relative to your existing framing.

The skill offers both AI tools and Wingman v3 Command Actions for Roll and Cut. For fastest voice control, use Wingman's command editor to bind **Roll prepared camera take** and **Cut camera (emergency stop)** to exact instant phrases "Roll camera" and "Cut camera" if your installed client supports them. The action registered by each method is visible to the command editor; we do not overwrite your command configuration. Normal natural-language tool calling works without configuring instant phrases, but introduces LLM/TTS latency.

**Ctrl+Shift+F9** is the immediate Windows stop while a take is active. This is required to register before the take; if another app owns it, the take is refused. Switching focus away from Star Citizen also stops output and releases keys. Do not close the program or hold other input during a take.

## 3. First camera calibration (outside VR)

1. On a stationary ship in a safe location, switch to the third-person external camera and frame it. Verify native mouse input rotates the camera in your selected view. Confirm expected Star Citizen camera bindings. The skill cannot determine whether you are in the right third-person mode; never start in cockpit control, menus or gameplay. Do not use this to pilot, aim or automate gameplay.
2. In Star Director settings choose Native output, leave F4 translation disabled, set counts/degree to a modest starting estimate (12), countdown 3 seconds and start rate 60 Hz.
3. When focus is in the game, say "Director, prepare a six-second Pan test." Wingman should report the prepared estimated 10° movement. Enable the live-output setting manually when ready. Return to the game and say "Roll camera."
4. Observe that software-generated relative mouse motion reaches the game and performs the test without your moving the mouse. If ignored or rejected, cut and stop testing; no anti-cheat bypass is attempted. The Windows input API can accept an event even if the game ignores it.
5. Adjust pan counts per degree and inversion in settings; repeat. Test the 10° **Tilt test** the same way. If freelook requires **holding** Z, enable Hold Z only after verifying Z's binding is hold-to-freelook. It is incompatible with translation. Mouse counts/degree are estimates, not measured camera angles.
6. For optional translation enable **Advanced camera translation**, make sure F4 + arrows and Page Up/Down are the default external camera bindings, then ask for a 6-second **Slide test**. Calibrate speeds and minimum key pulse. F4 is held while a native translation take runs. Key-based motion is digital and may be stepped, clamped, or drift. Confirm axes/reversals. Native mouse output cannot perform camera roll.
7. For OpenTrack choose its output in the skill, set the port (4242 by default), configure UDP input and appropriate FreeTrack/TrackIR output separately, disable conflicting trackers, and confirm in-game 2D tracking before rolling. The tool sends 48-byte, six-double UDP pose packets. The game may limit offsets. UDP is not an acknowledgement of game response.

If Wingman telemetry is available, the skill checks the documented read-only derived state for a player downed or in jump before rolling. It is not required and does not establish camera mode or direct camera coordinates.

## 4. AI, composition and data

- Wingman's **main conversation AI** chooses a preset or supplies numeric keyframes in its regular tool call. The skill validates the numeric axes, timing, duration and supported camera mode before playback. It makes no secondary AI calls and has no model or provider settings.
- Straightforward presets use the deterministic engine. Pan, tilt, reveal, dolly, truck, crane, arc, hero and calibration tests remain available. Complex instructions can combine motion across the supported axes.
- The custom screenshot review tool was removed in this compatibility release. Wingman's own vision capabilities, if available in the user's existing setup, are independent of Star Director.
- Motion control is local, uses only Windows SendInput and optional local OpenTrack UDP. It does not read/modify game memory, modify game files, use input hooks, call combat actions, simulate ship controls or bypass anti-cheat. The skill does not expose arbitrary shell commands or arbitrary file paths.
- The studio and Wingman use the same fixed shot library `%LOCALAPPDATA%\StarDirector\shots.json`. Names are dictionary keys, not file paths. No overwrites without another name in the skill. Close the optional studio before rolling via Wingman, because the two share the emergency hotkey; do not edit the library concurrently in both programs.

## 5. Previously installed optional Studio

The previously released v0.2.0 Windows studio remains compatible for visual timeline editing, detailed keyframe review and manual calibration. This compatibility package contains only the Wingman skill, not the standalone Studio. Its GUI is optional and requires Python 3.10+ (or the Windows EXE builder supplied with it). The native Wingman skill itself does not require Python to be separately installed.

Save a shot in the skill and open the studio to edit it; save under a new name and load that name in Wingman. Close the studio before voice playback. If you save a calibration using the editor, enable **Use saved Studio calibration** in Wingman to reuse those values from `%LOCALAPPDATA%\StarDirector\native-profile.json`. Otherwise the Wingman settings are used.

## 6. Scope and validation

This alpha is not an unrestricted game free camera. Paths are relative external-camera movements (translation and orientation), not absolute world positions, autonomous tracking of moving ships, optical FOV/DoF animation, true full orbital paths, automatic scene collision avoidance, VR-specific support, or recording/OBS control. Native mouse movement is generated continuously from a bounded eased spline, subject to the game's response. For native moves the first keyframe is the origin; the camera remains at the final view when the take ends. OpenTrack requests neutral on stop/complete.

**32 automated development tests passed**, including the previous camera playback, pose bounds, real loopback UDP, quantisation, focus loss, controller lifecycle, path validation, saved shots, and mock Wingman adapter tests. New tests exercise construction, validation, preparation, prompt, status and unload with AI, network socket creation and file reads blocked; planning has no provider access; a static import/attribute audit rejects secondary AI calls and external HTTP clients.

The harness uses the documented Wingman v3 Skill API. The actual installed Wingman runtime, Windows installer and in-game camera motion have not been tested here. The activation error therefore remains unconfirmed as fixed. Test activation with live output OFF first, then ask for a prepared six-second Pan test and confirm the reported state before testing live output.

## 7. Remove

Close Wingman and its Core, run **Remove Star Director.cmd**. It moves only this skill out of the custom skills directory to a recoverable backup, preserving your saved shots and other Wingman settings.

## Official development references

- Wingman AI Skills Developer Guide: https://github.com/ShipBit/wingman-ai/blob/main/skills/README.md
- Skill API v3 migration: https://github.com/ShipBit/wingman-ai/blob/main/skills/MIGRATING-TO-V3.md
- Wingman command and tool decorators: https://github.com/ShipBit/wingman-ai/blob/main/skills/skill_base.py
- Microsoft SendInput: https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-sendinput
- RSI Freelook: https://support.robertsspaceindustries.com/hc/en-us/articles/360009579674-FOIP-VOIP-and-Freelook-Guide
- Star Citizen camera controls: https://starcitizen.tools/Guide:Controls
- RSI Telemetry API: https://developers.robertsspaceindustries.com/sc/sdk/5.0.0/telemetry/
- OpenTrack UDP: https://github.com/opentrack/opentrack/wiki/UDP-Protocol

Unofficial companion tool. Not affiliated with Wingman AI or Cloud Imperium Games.
