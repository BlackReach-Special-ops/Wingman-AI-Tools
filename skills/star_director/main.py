"""Star Director v0.3.1 — Wingman AI Skill API v3."""
import asyncio
import json
import os
from pathlib import Path
from typing import Literal, TYPE_CHECKING
from api.interface import SettingsConfig, SkillConfig, WingmanInitializationError
from skills.skill_base import Skill, tool, command_action
from stardirector_core.controller import (
    Controller, ShotLibrary, parse_plan, preset_shot, mode_warning,
    ACTIVE,
)
from stardirector_core.native_camera import DEFAULT_PROFILE, validate_profile
from stardirector_core.engine import AXES
if TYPE_CHECKING:
    from wingmen.wingman_context import WingmanContext

PROFILE_KEYS={a:"sd_"+a for a in DEFAULT_PROFILE}
SETTINGS=("sd_live","sd_output","sd_hz","sd_countdown","sd_port","sd_studio_calibration",*PROFILE_KEYS.values())
PresetName=Literal["Pan","Tilt","Dolly","Truck","Crane","Arc","Reveal","Hero","Pan test","Tilt test","Slide test"]
DIRECTOR_PROMPT=(
    "You are a film camera director. The user is in a Star Citizen external camera. "
    "Use director_preset for straightforward moves, director_plan for multi-axis cinematic direction. "
    "For director_plan you must supply the numeric keyframes yourself as tool arguments, not a natural-language instruction. "
    "Use 2–8 gentle keyframes as JSON arrays of seven numbers in order [t,x,y,z,yaw,pitch,roll]. "
    "t runs strictly from 0 to 1, x/y/z are relative centimetres within ±150, yaw ±60, pitch ±35, roll ±25 degrees. "
    "Start at the existing framing with all motion axes zero; end at t=1. Positive x is right, y up, z forward. "
    "Do not promise screenshot analysis by Star Director; use an existing Wingman vision capability only if the user asks. "
    "Preparing a shot never plays it. Describe the proposed motion and ask the user to say Roll camera. "
    "Call director_roll only when the user explicitly says roll camera, action, or start the prepared take. "
    "Do not call it in response to 'prepare', 'design', 'give me a shot', or a hypothetical request. "
    "Call director_cut immediately on explicit cut camera or stop camera. "
    "No ship controls, firing, gameplay automation or unsupported camera features. "
    "Camera positions are relative, not world-space tracking. Do not claim recording or successful in-game movement."
)

class StarDirector(Skill):
    def __init__(self,config:SkillConfig,settings:SettingsConfig,wingman:"WingmanContext"):
        super().__init__(config=config,settings=settings,wingman=wingman)
        self.controller=Controller()
        self.library=ShotLibrary()

    async def validate(self)->list[WingmanInitializationError]:
        errors=await super().validate()
        for key in SETTINGS:self.retrieve_custom_property_value(key,errors)
        return errors

    async def prepare(self)->None:
        await super().prepare()

    async def get_prompt(self)->str:
        try:
            output=self._output()
            if output=="OpenTrack": axes="OpenTrack: relative six-axis tracking offsets are permitted."
            elif self._read("sd_studio_calibration") is True: axes="Native: yaw and pitch; translations require the saved Studio calibration to enable them. Roll must be zero."
            elif self._read("sd_translate") is True: axes="Native: yaw, pitch and calibrated x/y/z translation. Roll must be zero."
            else: axes="Native: yaw and pitch only. x, y, z and roll must all be zero."
        except (ValueError,OSError):
            axes="Use only yaw and pitch until the camera settings are configured."
        return DIRECTOR_PROMPT+" "+axes

    async def unload(self)->None:
        await asyncio.to_thread(self.controller.unload)
        await super().unload()

    def _read(self,key):
        errors=[]
        val=self.retrieve_custom_property_value(key,errors)
        if errors or val is None:raise ValueError("Missing setting "+key+"; reload the skill configuration.")
        return val

    def _profile(self):
        if self._read("sd_studio_calibration") is True:
            p=Path(os.environ.get("LOCALAPPDATA",str(Path.home()/".local"/"share")))/"StarDirector"/"native-profile.json"
            if not p.is_file():raise ValueError("No saved Studio calibration. Save one in the optional editor or switch this setting off.")
            if p.stat().st_size>32768:raise ValueError("Studio calibration is too large")
            return validate_profile(json.loads(p.read_text(encoding="utf-8")))
        return validate_profile({key:self._read(prop) for key,prop in PROFILE_KEYS.items()})

    def _output(self):
        output=self._read("sd_output")
        if output not in ("Native","OpenTrack"):raise ValueError("Choose Native or OpenTrack in Star Director settings")
        return output

    def _describe(self,shot,output,profile):
        warning=mode_warning(shot,output,profile)
        result=f"Prepared {shot['name']}, {shot['duration']:g} seconds, {len(shot['keyframes'])} smooth camera keyframes. No input sent. "
        if warning:return result+"Cannot roll with current settings: "+warning+". Replan or calibrate the output."
        return result+"Say Roll camera when the external camera is correctly framed and ready."

    @tool(description="Prepare a custom cinematic camera path. Generate the numeric keyframes in the current Wingman tool call, using the supported axes from the skill prompt. Use for combined pans/tilts or multi-axis cinematic requests. Never starts motion or makes an additional AI request.")
    async def director_plan(self,name:str,keyframes_json:str,duration_seconds:float=20)->str:
        """Args:
            name: Short descriptive title for the shot.
            keyframes_json: JSON array of 2–8 arrays [t,x,y,z,yaw,pitch,roll], e.g. [[0,0,0,0,0,0,0],[0.5,0,0,0,12,-3,0],[1,0,0,0,24,0,0]]. Time t is 0–1, translation ±150 cm, yaw ±60, pitch ±35, roll ±25 degrees. Start at zero offsets and use only the currently supported axes.
            duration_seconds: Length of take in seconds (2–120).
        """
        try:
            rev=self.controller.begin_plan()
            output=self._output();profile=self._profile()
            if not isinstance(keyframes_json,str) or len(keyframes_json)>10000:
                raise ValueError("Provide a JSON array of numeric keyframes")
            try:rows=json.loads(keyframes_json)
            except ValueError:raise ValueError("Invalid keyframes JSON")
            if not isinstance(rows,list) or not 2<=len(rows)<=8:
                raise ValueError("Provide 2–8 keyframe arrays")
            frames=[]
            for row in rows:
                if not isinstance(row,list) or len(row)!=7:
                    raise ValueError("Each keyframe must contain exactly seven numbers: t,x,y,z,yaw,pitch,roll")
                frames.append(dict(zip(("t",)+AXES,row)))
            shot=parse_plan(json.dumps({"name":name,"interpolation":"Smooth","keyframes":frames}),duration_seconds)
            if any(shot["keyframes"][0][axis]!=0 for axis in AXES):
                raise ValueError("First keyframe must start at zero relative offsets")
            warning=mode_warning(shot,output,profile)
            if warning:raise ValueError(warning)
            self.controller.set_plan(rev,shot)
            return self._describe(shot,output,profile)
        except (ValueError,RuntimeError,OSError) as e:return "Not prepared: "+str(e)

    @tool(description="Prepare an established cinematic camera preset or small calibration shot. Use for a simple pan, tilt, slide, dolly, crane, reveal, relative arc, hero shot or calibration. Never starts camera output.")
    async def director_preset(self,kind:PresetName,duration_seconds:float=20,intensity:float=.6,reverse:bool=False)->str:
        """Args:
            kind: Pan, Tilt, Dolly, Truck, Crane, Arc, Reveal, Hero, or Pan/Tilt/Slide test. Arc is a relative sweep, not a full orbit.
            duration_seconds: 2–120 seconds; choose 6–10 for a calibration test.
            intensity: 0.1–1, a fraction of the preset range (calibration tests use fixed small motions).
            reverse: Reverse direction of the preset.
        """
        try:
            output=self._output();profile=self._profile()
            s=preset_shot(kind,duration_seconds,intensity,reverse,output,profile)
            return self._describe(self.controller.plan(s),output,profile)
        except (ValueError,RuntimeError) as e:return "Not prepared: "+str(e)

    @tool(description="Start the most recently PREPARED Star Director take once. Use ONLY after the user EXPLICITLY instructs Roll camera, Action, or start the take. Never auto-start after planning. Requires the configured live-output switch, correct Star Citizen foreground external view, and the emergency hotkey. Does not record video.")
    @command_action(label="Roll prepared camera take",description="Start the prepared take after a safety countdown. Requires live output enabled and StarCitizen.exe foreground.",respond="speak")
    async def director_roll(self)->str:
        try:
            enabled=self._read("sd_live")
            # Extra read-only safeguard if Wingman's Star Citizen telemetry is
            # configured. It does not establish the camera mode.
            telemetry=getattr(self.wingman,"sc_telemetry",None)
            if telemetry is not None and getattr(telemetry,"live",False):
                state=telemetry.state()
                derived=state.get("derived",{}) if isinstance(state,dict) else {}
                if derived and (derived.get("in_jump") or derived.get("player_down")):
                    return "Camera not started: game telemetry indicates a jump or downed player."
            return await asyncio.to_thread(self.controller.roll,enabled,self._output(),self._profile(),
                                          self._read("sd_port"),self._read("sd_hz"),self._read("sd_countdown"))
        except (ValueError,RuntimeError,OSError) as e:return "Camera not started: "+str(e)
        except Exception as e:
            self.log.warning("Star Director start refused: "+type(e).__name__,server_only=True)
            return "Camera not started: a safety check failed."

    @tool(description="Immediately stop Star Director camera output, cancel countdown, and release any keys held by the tool. WHEN TO USE: user explicitly says cut camera or stop camera.")
    @command_action(label="Cut camera (emergency stop)",description="Immediately stop a take or cancel a prepared shot.",respond="speak")
    async def director_cut(self)->str:
        return await asyncio.to_thread(self.controller.cut)

    @tool(description="Report Star Director's actual state, current take elapsed time, remaining prepared shot, and output message. Does not claim game movement or recording.")
    async def director_status(self)->str:
        s=self.controller.status()
        msg=f"Camera director: {s['state']}. {s['message']}. "
        if s["state"] in ACTIVE:msg+=f"{s['time']:.1f} of {s['duration']:g} seconds; {s['frames']} output events. "
        if s["pending"]:msg+=f"Prepared shot: {s['pending']}, {s['pending_seconds']:g} seconds. "
        msg+=f"Live output switch: {'on' if self._read('sd_live') is True else 'off'}."
        return msg

    @tool(description="Prepare the previous camera path again at a different speed or in reverse. WHEN TO USE: repeat the previous take, slower/faster, reverse that camera movement. Does not start it.")
    async def director_repeat(self,speed_multiplier:float=1,reverse:bool=False)->str:
        """Args:
            speed_multiplier: 0.25–2; 0.5 is half speed (twice the duration).
            reverse: Reverse playback direction by reversing the keyframe path.
        """
        try:return self._describe(self.controller.repeat(speed_multiplier,reverse),self._output(),self._profile())
        except (ValueError,RuntimeError) as e:return "Not prepared: "+str(e)

    @tool(description="List, save, or load named Star Director camera paths in the local shot library shared with the optional standalone studio. Loading only prepares, never starts. Never accepts file paths.")
    async def director_library(self,operation:Literal["list","save","load"],name:str="")->str:
        """Args:
            operation: list saved shots, save current shot with a new name, or load a saved shot by exact name.
            name: Nonempty shot name for save or load; ordinary names, not filenames or paths.
        """
        try:
            if operation=="list":
                names=await asyncio.to_thread(self.library.read)
                return "Saved shots: "+(", ".join(names) if names else "none.")
            if not isinstance(name,str) or not name.strip() or len(name)>100:raise ValueError("Choose a name from 1 to 100 characters")
            if operation=="save":
                shot=self.controller.current()
                if not shot:raise ValueError("No shot to save")
                saved=await asyncio.to_thread(self.library.save,shot,name.strip())
                return "Saved camera shot "+saved["name"]+"."
            if operation=="load":
                shot=await asyncio.to_thread(self.library.get,name.strip())
                return self._describe(self.controller.plan(shot),self._output(),self._profile())
            raise ValueError("Unknown library operation")
        except (ValueError,RuntimeError,OSError) as e:return "Library operation failed: "+str(e)

