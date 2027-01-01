# BlackReach Wingman AI Tools

Experimental community add-ons for Wingman AI Skill API v3 (tested discovery on Core 3.3.5 unstable). Independent from ShipBit and Cloud Imperium Games.

| Component | Version | Status |
| --- | --- | --- |
| Settings Bridge | 0.6 | Used on a Windows installation; scoped local browser controls |
| Star Director | 0.3.1 | 32 offline checks pass; Windows/game camera calibration required |
| BlackReach Voice Director | 1.0.0 | Mocked voice switching/restoration checks pass; supported subscription voices required |
| Verse Chronicles | 0.4.1 candidate | 9 offline checks pass; runtime verification pending |

## Installation

- Bridge: follow [connector instructions](connector/README.txt). Requires Python 3 and Wingman running; it binds only to localhost. This is a configuration tool, not a replacement for Wingman.
- Skills: fully exit Wingman and Core. Copy the chosen entire skill folder from `skills/` into `%APPDATA%\ShipBit\WingmanAI\custom_skills\` on Windows. Back up any same-named existing skill outside the custom-skills directory before replacing it. Restart Core and enable the desired skill on the appropriate Wingman profile.
- Never overwrite unrelated skills, profiles, settings or generated history.
- Start with the status/test commands, especially for Star Director. Keep live camera output off until deliberately calibrated.
- See the [Star Director guide](skills/star_director/README.md) and [Verse Chronicles guide](skills/verse_chronicles/README.md).

## Testing

Run each in a separate Python process; the tests stub the documented Wingman v3 facade. The Star Director manifest test requires PyYAML for testing only.
```
python -m unittest discover -s tests/star_director -q
python tests/voice_director/test_skill.py
python tests/verse_chronicles/test_chronicles.py -q
```
No tests contact a real AI provider, send actual gameplay input, or play audio. A normal bridge and game session has been used with the previous installed versions; this candidate still needs a live test.

## Privacy and safety

The bridge is loopback-only, with per-session request token and local-console approval for a new custom skill. It is not a sandbox for arbitrary Python. Closing the bridge stops it. Do not expose the port to a network or approve untrusted code. The source release excludes personal profiles, API credentials, logs, game telemetry, session data and private projects.

Verse Chronicles uses local Wingman generation by default and disables external reference lookup. Configured speech synthesis, normal conversation and explicit main-model or external reference options can use third-party services. See its guide before enabling these options. No direct external game telemetry stream is created by these tools.
Star Director is an experimental external-camera utility. Use only after explicitly preparing a shot and authorising a take. Verify current game rules before using any generated inputs; we do not claim CIG approval.

## Licence

The standalone connector is MIT-licensed; Wingman runtime skills and their tests are GPL-3.0-only. See [LICENSE.md](LICENSE.md) and [NOTICE.md](NOTICE.md).
