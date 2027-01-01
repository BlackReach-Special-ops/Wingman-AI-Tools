# Verse Chronicles 0.4.1 — release candidate

An optional storyteller based on new Wingman Star Citizen Game.log events and optional native telemetry. It is deliberately stopped until the player asks for narration, and does not speak about historical startup events. It does not control the game.

## First run

1. Turn on the Wingman Star Citizen Game.log reader; optionally enable telemetry in Star Citizen and Wingman. The game need not be running for the labelled test.
2. Install the whole `verse_chronicles` folder in the Wingman custom skills directory and restart Wingman Core. Enable the skill for your selected Star Citizen Wingman.
3. Say “Test Verse Chronicles” for a labelled test line via normal Wingman conversation and a HUD test. Say “Start Verse Chronicles” to begin processing new events. “Verse Chronicles status” reports activity, pending events, model availability, HUD and reported output errors.
4. Narration occurs only during new game activity, not while the user is speaking or in a dangerous situation. Set frequency/style/output explicitly if desired. Pause, stop, mute and resume are available. The default minimum interval is 75 seconds, not a promise to narrate every 75 seconds.
5. The local support model must be ready. The status command diagnoses this. Main-model narration and external reference lookups are explicit opt-ins, not automatic fallback.

## Privacy and providers

By default narration is generated using the Wingman local support model, and automatic external reference queries are disabled. The local chapter file stores selected game context and generated prose; keep it private. No raw telemetry is sent to the main-model narration call. Main mode can send selected Game.log facts and player profile context to the configured main model. External reference lookups can send named log topics to configured third-party sources. Normal Wingman conversation or configured TTS may send the resulting text to a provider (including prose derived from telemetry). Use local speech and local models for a fully local narration path; do not request private data in cloud conversations. Check current game SDK terms before using external providers with game-derived information.

## Version 0.4.1 candidate

- Added explicit status and labelled test commands.
- Local model by default; no cloud fallback or automatic reference lookups.
- HUD and speech failures handled independently.
- Subscribe to telemetry even if the game has not connected yet.
- Improved stop, status, and worker error handling; persistent data location unchanged.
- Nine mocked tests passed; no live game/voice validation of this candidate yet.

## Safe upgrade

Disable the old skill and fully close Wingman/Core. Move the previous `verse_chronicles` custom skill folder to a backup location outside custom_skills. Copy the new folder in its place. Do not remove Wingman's generated_files directory (the skill name and history path are unchanged). Restart, enable, and run the labelled test/status commands. To roll back, repeat with the backup folder.
