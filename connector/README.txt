WINGMAN SETTINGS BRIDGE — v0.6
=========================================

Purpose: local browser access to Wingman AI Core 3.3.5 settings, without relying
on its Swagger UI's advertised 0.0.0.0 server address.

1. Extract all files to a folder on the Windows PC running Wingman.
2. Start Wingman. Double-click Start Wingman Settings Bridge.cmd.
   This requires Python 3 already installed; no extra packages or administrator
   privileges are needed. If Python is missing, do not install it solely for
   this test without deciding whether the bridge is worth using.
3. The page opens at http://127.0.0.1:49112/ (open in connected Brave if needed).
   Keep the console open while accessing it.
4. Refresh to read settings. Review any change before Apply selected changes.
   Restore previous values reverses the latest verified edit in that tab.
5. Close the console or press Ctrl+C to disable the bridge.

Scope
- Read current audio selection, Wingman profiles and key diagnostics.
- Edit filler responses, voice activation, sensitivity, speech pause,
  listening while speaking, and fast decisions.
- Other settings beyond the explicitly supported controls remain read-only.
  No settings are changed at startup.
- A save retrieves the latest complete settings, alters only the supported
  fields selected, then checks the returned values. Concurrent selected-field
  changes are rejected. Use Refresh after any error.
- Loopback only, no internet or third-party services, no external dependencies.
  No firewall changes, remote access, automatic startup or game controls.
  Local Host, Origin and per-session token checks protect browser writes.
- There is no general shell or file access, and no secret API exposure.
- Tested against a mock Wingman Core API; actual Windows/Wingman use still
  needs verification. API changes in future builds may require adaptation.

This is a scoped configuration bridge, not a replacement for Wingman AI.

v0.2 — REVIEW-FIRST SKILL STAGING
================================
Stop v0.1 and extract this version into a fresh folder, then run its launcher.
Existing Wingman settings and installed skills are not changed by startup.

The new "Stage a new Wingman v3 skill" section accepts a BlackReach-prefixed
folder, Python source, and JSON metadata. The JSON is saved as a valid
default_config.yaml (JSON is a YAML subset). An icon is generated automatically.
The bridge syntax-checks Python without importing it, and verifies the declared
Skill class and metadata. It does not audit code or certify runtime compatibility.

Staged content is held in memory. The browser cannot install it. Each stage
prints a one-time approval command in the bridge console. Review the source
and the fingerprint, then type that exact command in the console yourself
if you want to install it. Type reject to discard; closing the console also
discards staged content. Do not approve code you have not reviewed.
Python skills can execute with your Windows user permissions after Wingman
loads them. No arbitrary file paths, deletion, replacement of existing skills,
automatic activation, package dependencies, or shell execution are provided.

A confirmed installation writes only main.py, default_config.yaml and logo.png
into one NEW blackreach_... directory in the documented Windows custom_skills
folder (%APPDATA%\ShipBit\WingmanAI\custom_skills). The bridge refuses an existing
folder. It checks the resulting bytes. Then check Wingman itself, refresh or
restart it if necessary, and explicitly enable the skill for the intended
profile. No profile toggling is automated in this build.

The metadata API version is forced to 3, and auto_activate and
discoverable_by_default are forced off. No skill has been installed by this
upgrade. Only approve a real skill with a specific value to you.

Tested with a mock Wingman API and temporary directory. Actual Windows skill
discovery and runtime execution remain unverified.
Official skill docs:
https://github.com/ShipBit/wingman-ai/blob/main/skills/README.md

v0.3 — PROFILE VOICE DIAGNOSTICS
===============================
Adds per-profile diagnostic controls for Pocket TTS streaming, the AI sound
effect and switching between the existing local Pocket TTS and Wingman
subscription voice engine. Only enabled profiles may be changed. Changing
the subscription provider uses the existing voice configuration; it does not
purchase a plan or configure a new voice. The API validates the entire saved
profile, including the existing voice, and the bridge re-reads it afterward.

No change occurs at startup. Apply only one test setting at a time.
The bridge reads the current config and exact profile file metadata itself,
copies the complete settings, modifies the selected voice fields, and checks
the result. It warns if Wingman reports additional differences. Existing
commands, skills, MCP discovery, default profile and telemetry/HUD settings
are not deliberately modified. Original profile values can be restored in
the same browser tab. If Wingman's UI overwrites a change, refresh/reload
the settings in Wingman and check again.

Validated against the installed Core 3.3.5 API schema and a simulated API.
Live profile-write and playback testing require the Windows installation.

v0.4 — SKILL EXPLORER AND CHARACTER WORKSHOP
===========================================
Stop the old bridge, extract the new archive to a fresh folder and run its
launcher. No Wingman settings are changed on startup.

Skill explorer: choose Load / refresh skills, select a Wingman, search
the catalog, filter custom or enabled skills, and select a skill to inspect
its description, instructions, tool contracts and property definitions.
The inventory uses Wingman's installed API; it excludes property values,
credentials, source file contents and arbitrary file access. It does not
enable, disable, replace or execute a skill. The existing approval-first
new-skill staging workflow remains available.

Character workshop: choose a profile (including disabled profiles),
review its current backstory and read-only system prompt, and edit the
proposed backstory. ChatGPT or another assistant can help draft text via
the connected browser; the bridge itself neither calls nor hosts models.
Apply backstory requires an explicit confirmation and modifies only
prompts.backstory in the freshly read full profile. Core validates the
save and the bridge reads it back. If other fields differ, it warns.
Restore previous backstory reverses the most recent verified character
edit in that browser tab; it is not a persistent backup or undo history.
Drafts are held in the browser and discarded on reload. Existing voice
settings, system prompt, commands, enabled status and skills are not
deliberately modified. No network exposure, API keys or extra subscription
are required to use these local features.

The installed Core 3.3.5 schema and live read endpoints were verified.
Character writes and catalog transformation were tested with simulated Core
data. Actual character writing on Windows remains to be verified; test one
existing profile before relying on it. Installation of a new skill still
requires a unique approval command typed into the local console.

v0.5 — VOICE STUDIO
==================
Stop the prior bridge, extract into a fresh folder and launch as before.
The new studio reads the installed Core's live Pocket TTS, Wingman Inworld
and Wingman Azure Neural catalogues. It shows locked status, languages,
names, available voice descriptions and subscription model usage factors.
No new credentials, provider account, API subscription or dependencies are
required. Cloud voices and preview requests use your existing plan allowance.

Choose Load / refresh voice catalogues, select the Wingman and engine,
filter by language or search the voice metadata. Choose a voice, then use
Audition voice for one-off playback of the supplied passage (1-300 chars).
Wingman plays it to the configured output device. The preview explicitly
uses non-streaming speech and does not save any configuration. Effects are
optional, using the selected profile's existing effects. For cloud previews
only the selected spoken passage and existing provider configuration are
passed to Wingman's provider-specific preview API. Do not preview secrets.
No audio is sent automatically or at startup.

Apply default voice changes only the selected profile's TTS provider,
subprovider (when applicable), voice identifier and selected engine's
streaming switch. The bridge rechecks the live catalogue, model availability,
current configuration and current profile values before saving and reads
the result back. The other providers' settings, character backstory, system
prompt, commands, skills and sound effects are preserved. A detected extra
difference from Core is displayed as a warning. Restore previous voice
reverses the latest verified studio edit for that profile during this bridge
session. It refuses a stale restore; no permanent configuration backup
is provided. Restarting the bridge clears the undo record.

All voices were unlocked when inspected on the user's Core 3.3.5; catalogues
and plan entitlements may change. Preview, save, and restore were tested
with simulated Core API responses; actual voice playback and cloud voice
writes require testing on the user's Windows machine. One-off playback is
manual: automatic voice routing within AI replies/telemetry alerts would
require a distinct, reviewed Wingman skill or integration. No automatic
speech generation, alert changes or model queries are installed here.

v0.6 — GAME COMMAND WORKSHOP (integrated feature build)
======================================================
Stop the old bridge, extract to a fresh folder and launch as before. This
includes v0.3 voice diagnostics, v0.4 character/skill tools, and the v0.5 voice
studio. No profile, game setting or device changes are made automatically.

Load installed games to browse Wingman configuration directories and profiles.
New game configurations created in Wingman appear when the list is refreshed.
Reading an inactive configuration does not activate it. Command edits are
limited to the exact selected existing profile and verified on re-read.

The workshop shows installed command actions, existing phrases, confirmation
and forced instant flags, and shared keys/duplicate phrases. Shared keys may
be intentional across game contexts or native/keyboard fallback mappings;
they are not automatically resolved.

Edit explicit voice phrases and permitted flags of existing commands. A
single plain keyboard shortcut may be replaced with an in-game shortcut you
have verified. When a recorded shortcut is changed, recorded scan codes are
cleared; it needs to be tested in the game. Complex input/mouse/hold sequences
and built-in system commands cannot be rewritten. New commands can use
a simple keyboard shortcut or a native action from the installed Star Citizen
SDK action catalogue. No input is ever executed by the bridge.

Star Citizen VR recommendations are generated against the actual current
cockpit profile, match existing verified action identifiers/key shortcuts,
and never rewrite the existing bindings. The plan suggests explicit gear,
VTOL, flight mode, light, shield and HUD phrases; new state-specific operator
modes, headset recenter and other supported actions. Forced instant is
reserved for selected simple, non-risk actions. Ambiguous phrases such as
"scan" and "dock" are narrowed. Timed launch/landing and sensitive commands
are recommended for confirmation, preserving existing safety confirmations.
Existing game-native actions and keyboard fallbacks are retained. Review
every selected recommendation before applying; no recommendations are
applied at startup. The plan uses Wingman's own instant-activation fields;
actual matching behaviour, speed and game focus require testing in-game.

Before each command save, the bridge creates a local JSON backup of the
original command list in command_backups beside the launcher. Backups can
contain the selected profile's command data, so keep that folder local.
Restore previous command list compares the current command list hash against
the saved edit, refuses a stale restore and keeps dated older backups. Copy
that folder if upgrading the bridge again and you want to retain backups.
No credentials, general file browser, command execution API, game XML writes,
or HOSAS/Joystick Gremlin configuration changes are added.

Live audit basis: Core 3.3.5, Star Citizen/Computer 96 commands (95 non-system),
12 non-system commands with instant phrases, zero non-system forced instant
commands, 53 existing commands with an SDK action; 191 SDK actions exposed.
General/Clippy is also present (12 commands). The sample test generated a
61-change proposal (45 edits and 16 additions) from representative observed
command structures; the actual proposal is regenerated against the live
profile because commands/aliases may have changed.

Validated Python/JavaScript syntax and simulated Core profile inventory,
curated plan, alias conflicts, stale writes, protected commands, new key
commands, inactive profile editing and backup/restore. All prior character
and voice functions remain available; new cloud speech and command save
functionality must still be tested on the user's Windows installation.
