"""Mocked facade checks. No Wingman installation or speech requests."""
import asyncio
import importlib.util
import sys
from types import SimpleNamespace as N, ModuleType
from pathlib import Path

class Skill:
    def __init__(self, config, settings, wingman):
        self.wingman = wingman
        self.log = N(warning=lambda *a, **k: None, error=lambda *a, **k: None)

m = ModuleType("skills.skill_base")
m.Skill = Skill
m.tool = lambda **kw: lambda f: f
sys.modules["skills.skill_base"] = m
spec = importlib.util.spec_from_file_location("guest_skill", Path(__file__).resolve().parents[2]/"skills/blackreach_voice_director/main.py")
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)

class TTS:
    def __init__(self, fault=None):
        self.voice = "Victoria"
        self.calls = []
        self.fault = fault
    async def set_voice(self, voice):
        self.calls.append(("switch", voice))
        if self.fault == "restore" and voice == "Victoria":
            return "Voice change failed"
        self.voice = voice
        if self.fault == "switch" and voice != "Victoria":
            return "Voice change failed"
        return "Switched Computer's voice"
    async def speak(self, line, interrupt):
        self.calls.append(("speak", self.voice, line, interrupt))
        if self.fault == "speech":
            raise RuntimeError("speech failure")
        return True

def instance(fault=None, busy=False, provider="wingman_pro"):
    tts = TTS(fault)
    ctx = N(tts=tts,audio=N(is_playing=busy),
            config=N(features=N(tts_provider=provider),wingman_pro=N(tts_provider="inworld")))
    return s.BlackReachVoiceDirector(None,None,ctx), tts

async def main():
    x,t=instance()
    result,instant=await x.perform_guest_voice(quote_key="trek", requested=True)
    assert "Played once in Rupert" in result and "{SKIP-TTS}" in instant
    assert t.calls == [("switch","Rupert"),("speak","Rupert","Make it so.",False),("switch","Victoria")]
    assert t.voice=="Victoria"
    assert "cooldown" in (await x.perform_guest_voice("dry",requested=True))[0]
    x,t=instance("speech")
    assert "not completed" in (await x.perform_guest_voice("dry"))[0]
    assert t.voice=="Victoria"
    x,t=instance("switch")
    assert "not completed" in (await x.perform_guest_voice("dry"))[0] and t.voice=="Victoria"
    x,t=instance("restore")
    assert "restoration failed" in (await x.perform_guest_voice("dry"))[0]
    assert "paused" in (await x.perform_guest_voice("dry"))[0]
    x,t=instance(busy=True)
    assert "busy" in (await x.perform_guest_voice("dry"))[0] and not t.calls
    x,t=instance(provider="pocket_tts")
    assert "requires" in (await x.perform_guest_voice("dry"))[0] and not t.calls
    x,t=instance()
    assert "not in the verified" in (await x.perform_guest_voice(quote_key="fake"))[0] and not t.calls
    x,t=instance()
    assert "plain text" in (await x.perform_guest_voice(line="{SKIP-TTS}"))[0] and not t.calls
    print("PASS: native voice restore, speech/switch error restore, restore-failure pause, no overlapping playback at entry, cooldown, engine and text checks, quote validation")

asyncio.run(main())
