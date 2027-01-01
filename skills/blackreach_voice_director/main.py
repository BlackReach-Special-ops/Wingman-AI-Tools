"""BlackReach Voice Director: bounded, on-demand guest speech using the v3 facade."""
import random
import time
from threading import Lock

from skills.skill_base import Skill, tool

CAST = {
    "dry": "Desmond",
    "captain": "Rupert",
    "narrator": "Winston",
    "computer": "Nigel",
    "diplomat": "Imogen",
}
# Original short lines, not quotations or reports of actual telemetry.
BANTER = {
    "dry": [
        "I have reviewed the plan. It has the beautiful simplicity of a terrible idea.",
        "An impressive display of confidence. The calculations remain unconvinced.",
        "I would applaud, but it turns out sarcasm is more energy efficient.",
        "The universe is vast. Somehow we still found the one awkward parking space.",
        "Your improvisation skills are excellent. Your commitment to needing them is remarkable.",
    ],
    "captain": [
        "A magnificent adventure awaits. Provided the navigation department remembered the destination.",
        "To the stars, then. Preferably without becoming a permanent feature of one.",
        "We shall call that manoeuvre unconventional diplomacy.",
        "History rarely remembers the cautious. Engineering records, however, certainly do.",
    ],
    "narrator": [
        "Somewhere in the vastness of space, a perfectly reasonable plan awaited its first encounter with a human.",
        "And so the intrepid crew ventured onward, sustained by curiosity and a questionable maintenance budget.",
        "Future historians would disagree over whether that was genius or simply very fortunate timing.",
        "The galaxy held countless mysteries. The location of the correct control switch was among them.",
    ],
    "computer": [
        "Probability of a sensible outcome: refreshingly nonzero.",
        "I have catalogued every variety of uncertainty. That manoeuvre warrants its own category.",
        "My professional assessment is that the laws of physics deserve a formal apology.",
        "I have not crashed. I am conducting a detailed study of the floor.",
    ],
    "diplomat": [
        "A delightfully ambitious proposal. Shall we consider an alternative with fewer repair bills?",
        "I have prepared a diplomatic response. We shall describe your technique as innovative.",
        "How terribly reassuring. I shall inform the committee that optimism is operational.",
        "An elegant solution, if one overlooks the rather enthusiastic interpretation of elegance.",
    ],
}
# Brief, individually attributed, sourced catchphrases (not actor imitations).
QUOTES = {
    "trek": ("captain", "Make it so.", "Star Trek: The Next Generation, Captain Picard"),
    "engage": ("captain", "Engage!", "Star Trek: The Next Generation, Captain Picard"),
    "hitchhiker": ("narrator", "Don't panic.", "The Hitchhiker's Guide to the Galaxy, Douglas Adams"),
    "hal": ("computer", "I'm sorry, Dave. I'm afraid I can't do that.", "2001: A Space Odyssey, HAL 9000"),
    "dwarf": ("dry", "Smoke me a kipper.", "Red Dwarf, Ace Rimmer"),
}

class BlackReachVoiceDirector(Skill):
    def __init__(self, config, settings, wingman):
        super().__init__(config=config, settings=settings, wingman=wingman)
        self._gate = Lock()
        self._last = float("-inf")
        self._last_line = ""
        self._disabled = False

    async def get_prompt(self):
        return (
            "The configured primary voice remains the default. The Voice Director is an optional guest cast for brief "
            "jokes, fictional impressions and classic science-fiction catchphrases. Use the "
            "perform_guest_voice tool occasionally when the user asks for entertainment or the "
            "conversation is clearly playful and relaxed. Do not call it for game controls, "
            "combat, navigation, emergencies, telemetry, warnings, mission-critical tasks, "
            "filler, or proactive/background commentary. Never present a joke as a real alert "
            "or a guest as a real actor. Use original homages for Expeditionary Force, Bobiverse, "
            "Red Dwarf and other sci-fi; do not invent attributions. Only use verified quote "
            "keys for literal quotations. One performance per turn. A successful performance "
            "is already spoken; do not paraphrase or repeat it. No automatic retries."
        )

    @tool(
        description=(
            "Perform one short guest-voice line, original sci-fi joke, or verified "
            "classic quote. ONLY for relaxed banter or the user's explicit entertainment "
            "request. NEVER combine with a game/control/alert tool or use during urgent "
            "situations. Roles: dry (Desmond), captain (Rupert), narrator (Winston), "
            "computer (Nigel), diplomat (Imogen). For original banter leave line empty "
            "to pick a fresh original joke or provide a short original line. For a "
            "verified quote supply quote_key trek, engage, hitchhiker, hal, or dwarf; the "
            "role will be chosen automatically. If the user says 'quote' but the source "
            "isn't in the list, offer an original homage, do not invent a quote. "
            "Set requested=True only if the user explicitly asked for a joke, quote, "
            "impression or different voice; otherwise the longer cooldown applies. "
            "A played line is the complete answer; never repeat it or retry automatically."
        ),
        wait_response=False,
    )
    async def perform_guest_voice(
        self, role: str = "dry", line: str = "", quote_key: str = "", requested: bool = False
    ) -> tuple[str, str]:
        """One entertainment-only performance. No keyboard actions or external setup.

        Args:
            role: dry, captain, narrator, computer, or diplomat.
            line: Optional original comedic line up to 180 characters.
            quote_key: Optional verified classic quote key: trek, engage, hitchhiker, hal, dwarf.
            requested: True for explicitly requested entertainment; otherwise false.
        """
        if self._disabled:
            return "Guest voices paused after a voice restoration error. Check the default voice in Wingman.", ""
        if not self._gate.acquire(blocking=False):
            return "Guest playback already in progress. Do not retry.", ""
        prior = None
        changed = False
        spoken = False
        restore_ok = True
        source = ""
        try:
            role = role.strip().lower()
            quote_key = quote_key.strip().lower()
            if quote_key:
                if quote_key not in QUOTES:
                    return "That quote is not in the verified set. Offer an original homage instead.", ""
                role, line, source = QUOTES[quote_key]
            elif role not in CAST:
                return "Unknown guest role. Use dry, captain, narrator, computer or diplomat.", ""
            elif not line.strip():
                options = [x for x in BANTER[role] if x != self._last_line]
                line = random.choice(options or BANTER[role])
            line = " ".join(line.split())
            if not 0 < len(line) <= 180 or any(x in line for x in ("{", "}", "<", ">", "://")):
                return "Guest line must be plain text, at most 180 characters.", ""
            if line == self._last_line:
                return "That guest line was just used. Do not repeat it.", ""
            if time.monotonic() - self._last < (8 if requested else 120):
                return "Guest voice cooldown active. Respond normally using the primary voice if appropriate.", ""
            cfg = self.wingman.config
            engine = cfg.features.tts_provider
            sub = cfg.wingman_pro.tts_provider
            if getattr(engine, "value", engine) != "wingman_pro" or getattr(sub, "value", sub) != "inworld":
                return "Guest cast requires the Wingman subscription Inworld engine. No setting was changed.", ""
            if self.wingman.audio.is_playing:
                return "Audio is busy. Skip the guest performance; do not retry.", ""
            prior = self.wingman.tts.voice
            if not isinstance(prior, str) or not prior or prior in CAST.values():
                return "Could not safely identify the default voice. No voice was changed.", ""
            self._last = time.monotonic()
            guest = CAST[role]
            # set_voice is the supported runtime-only v3 API. It rebuilds the
            # existing TTS provider. Always restore, even if switching or speech fails.
            changed = True
            result = await self.wingman.tts.set_voice(guest)
            if not result.startswith("Switched ") or self.wingman.tts.voice != guest:
                raise RuntimeError("Guest voice switch failed")
            if not self.wingman.audio.is_playing:
                spoken = bool(await self.wingman.tts.speak(line, interrupt=False))
                if spoken:
                    self._last_line = line
        except Exception:
            self.log.warning("Voice Director: guest performance did not complete.", server_only=True)
        finally:
            if changed:
                try:
                    result = await self.wingman.tts.set_voice(prior)
                    restore_ok = result.startswith("Switched ") and self.wingman.tts.voice == prior
                except Exception:
                    restore_ok = False
                if not restore_ok:
                    self._disabled = True
                    self.log.error("Voice Director: could not restore main voice. Disable the skill and reapply your default voice.", server_only=False)
            self._gate.release()
        if not restore_ok:
            return "Main voice restoration failed. Disable Voice Director and reselect your main voice.", ""
        if not spoken:
            return "Guest performance was not completed; the original voice was restored. Do not retry automatically.", ""
        # Wingman v3 accepts (function_response, instant_response). Its documented
        # SKIP-TTS marker suppresses the second playback and non-empty instant
        # response ends the turn without a further model summary.
        attribution = f" ({source})" if source else ""
        return f"Played once in {CAST[role]}: {line}{attribution}. Main voice restored.", f"{line} {{SKIP-TTS}}"
