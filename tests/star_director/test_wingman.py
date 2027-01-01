import asyncio
import copy
import importlib.util
import json
import os
import pathlib
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parents[2]/"skills"
sys.path.insert(0,str(ROOT/"star_director"/"dependencies"))
from stardirector_core.engine import *
from stardirector_core.native_camera import *
from stardirector_core.controller import *

# Test harness for the documented Skill API v3 decorator and capability
# boundaries. It is intentionally not a substitute for the real Wingman runtime.
class Skill:
    def __init__(self,config,settings,wingman):
        self.config=config;self.wingman=wingman
        self.log=types.SimpleNamespace(warning=lambda *a,**k:None)
    async def validate(self):return []
    async def prepare(self):pass
    async def unload(self):pass
    def retrieve_custom_property_value(self,key,errors):
        if key not in self.config:errors.append(key);return None
        return self.config[key]
def decorator(**kw):
    def wrap(f):
        f._test_tool=True
        return f
    return wrap
m=types.ModuleType("skills.skill_base");m.Skill=Skill;m.tool=decorator
def command(**kw):
    def wrap(f):
        f._test_command=True
        return f
    return wrap
m.command_action=command
api=types.ModuleType("api.interface")
api.SettingsConfig=dict;api.SkillConfig=dict;api.WingmanInitializationError=str
sys.modules["skills"]=types.ModuleType("skills")
sys.modules["skills.skill_base"]=m
sys.modules["api"]=types.ModuleType("api")
sys.modules["api.interface"]=api
spec=importlib.util.spec_from_file_location("mock_wingman_star_director",ROOT/"star_director/main.py")
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
StarDirector=mod.StarDirector

class FakePlayer:
    def __init__(self):
        self.current={"state":"IDLE","mode":"Preview","time":0,"duration":0,"message":"Ready","frames":0}
        self.hotkey_available=False;self.thread=None;self.event=threading.Event();self.calls=[]
    def get(self):return dict(self.current)
    def _set(self,**kwargs):self.current.update(kwargs)
    def start(self,shot,live,port,hz,countdown,output,profile):
        self.calls.append((shot,live,port,hz,countdown,output,profile))
        self.current.update(state="PLAYING",duration=shot["duration"],message="Playing")
        self.event.clear()
        self.thread=threading.Thread(target=lambda:self.event.wait(4),daemon=True);self.thread.start()
    def stop(self):
        self.event.set()
        if self.thread and self.thread.is_alive():self.thread.join(1)
        self.current.update(state="STOPPED",message="Stopped")
class FakeGuard:
    def __init__(self,stop):self.stop=stop;self.closed=False;self.opened=False
    def open(self):self.opened=True
    def close(self):self.closed=True
class FakeFocus:
    ok=True
    def foreground(self):return self.ok
class FakeWingman:
    @property
    def ai(self):raise AssertionError("The skill must never access AI providers")
    @property
    def local_ai(self):raise AssertionError("The skill must never access secondary AI")
    @property
    def screen(self):raise AssertionError("The skill must never access screen capture")
    @property
    def secrets(self):raise AssertionError("The skill must never access credentials")

def config():
    import yaml
    manifest=yaml.safe_load((ROOT/"star_director/default_config.yaml").read_text())
    return {prop["id"]:prop["value"] for prop in manifest["custom_properties"]}
def fake_skill():
    skill=StarDirector(config(),{},FakeWingman())
    skill.controller=Controller(FakePlayer(),FakeGuard,FakeFocus)
    return skill

class MotionTests(unittest.TestCase):
    def test_spline_bounds_and_exact_waypoints(self):
        for name in PRESETS:
            for mode in MODES:
                s=preset(name);s["interpolation"]=mode
                for i in range(501):
                    for v,l in zip(sample(s,i/500),LIMITS):self.assertLessEqual(abs(v),l)
                for k in s["keyframes"]:
                    for v,a in zip(sample(s,k["t"]),AXES):self.assertAlmostEqual(v,k[a],places=6)
    def test_mouse_quantisation(self):
        shot=preset_shot("Pan test",10,.5)
        n=NativePlan({"mouse_x":12},sample(shot,0),120)
        events=[n.step(sample(shot,i/1200),i/120) for i in range(1201)]
        self.assertEqual(sum(e[1] for e in events),120)
        self.assertEqual(sum(e[2] for e in events),0)
        self.assertEqual(events[0],(set(),0,0))
    def test_real_loopback_UDP_and_neutral(self):
        import socket,struct
        sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);sock.bind(("127.0.0.1",0));sock.settimeout(.15)
        p=Playback()
        try:
            p.start(preset("Pan",2),True,sock.getsockname()[1],60,0)
            time.sleep(.25);p.stop();poses=[]
            while True:
                try:poses.append(struct.unpack("<6d",sock.recv(100)))
                except socket.timeout:break
            self.assertTrue(any(any(v!=0 for v in pose) for pose in poses))
            self.assertEqual(poses[-1],ZERO)
        finally:p.stop();sock.close()
    def test_udp_layout(self):
        self.assertEqual(len(packet(ZERO)),48)
    def test_reject_out_of_bounds_ai(self):
        shot=preset("Pan");shot["keyframes"][0]["yaw"]=1000
        with self.assertRaises(ValueError):parse_plan(json.dumps(shot),20)
    def test_reject_extra_ai_commands(self):
        shot=preset("Pan");shot["commands"]=["anything"]
        with self.assertRaises(ValueError):parse_plan(json.dumps(shot),20)
    def test_parse_fenced_json(self):
        shot=parse_plan("```json\n"+json.dumps(preset("Pan"))+"\n```",15)
        self.assertEqual(shot["duration"],15)
    def test_mode_warning(self):
        self.assertIn("translation",mode_warning(preset("Dolly"),"Native",validate_profile()))
        self.assertEqual(mode_warning(preset("Dolly"),"OpenTrack",validate_profile()),"")
    def test_translation_modifier_hold(self):
        shot=preset_shot("Slide test",6,.5)
        n=NativePlan({"translate":True},sample(shot,0),60)
        events=[n.step(sample(shot,i/360),i/60) for i in range(361)]
        self.assertTrue(all("F4" in x[0] for x in events))
        self.assertTrue(any("RIGHT" in x[0] for x in events))
    def test_profile_validation(self):
        with self.assertRaises(ValueError):validate_profile({"translate":True,"hold_z":True})

class ControllerTests(unittest.TestCase):
    def setUp(self):
        FakeFocus.ok=True
        self.p=FakePlayer();self.c=Controller(self.p,FakeGuard,FakeFocus)
    def tearDown(self):
        self.c.unload();FakeFocus.ok=True
    def test_no_live_by_default(self):
        self.c.plan(preset("Pan"))
        with self.assertRaises(ValueError):self.c.roll(False,"Native",{},4242,60,3)
        self.assertFalse(self.p.calls)
    def test_needs_prepared_take(self):
        with self.assertRaises(ValueError):self.c.roll(True,"Native",{},4242,60,3)
    def test_stale_take(self):
        self.c.plan(preset("Pan"));self.c.prepared_at-=601
        with self.assertRaises(ValueError):self.c.roll(True,"Native",{},4242,60,3)
    def test_invalid_focus(self):
        self.c.plan(preset("Pan"));FakeFocus.ok=False
        with self.assertRaises(ValueError):self.c.roll(True,"Native",{},4242,60,3)
        self.assertFalse(self.p.calls)
    def test_unsupported_path_blocks(self):
        self.c.plan(preset("Dolly"))
        with self.assertRaises(ValueError):self.c.roll(True,"Native",{},4242,60,3)
    def test_roll_consumes_plan(self):
        self.c.plan(preset("Pan"))
        self.assertIn("rolling",self.c.roll(True,"Native",{},4242,60,3))
        self.assertEqual(len(self.p.calls),1)
        self.assertIsNone(self.c.status()["pending"])
        self.c.cut();self.c.monitor.join(1)
        self.assertTrue(self.c.guard.closed)
        with self.assertRaises(ValueError):self.c.roll(True,"Native",{},4242,60,3)
    def test_focus_lost_stops(self):
        self.c.plan(preset("Pan"));self.c.roll(True,"Native",{},4242,60,3)
        FakeFocus.ok=False;self.c.monitor.join(1)
        self.assertEqual(self.p.get()["state"],"STOPPED")
        self.assertIn("focus",self.p.get()["message"])
    def test_repeat_half_speed(self):
        self.c.plan(preset("Pan",15));s=self.c.repeat(.5,True)
        self.assertEqual(s["duration"],30)
        self.assertEqual(s["keyframes"][0]["yaw"],45)
    def test_cancel_new_plan_invalidates_previous(self):
        r=self.c.begin_plan();self.c.begin_plan()
        with self.assertRaises(ValueError):self.c.set_plan(r,preset("Pan"))
    def test_calibration_without_game_input(self):
        s=preset_shot("Pan test",6,.6)
        self.c.plan(s);self.assertFalse(self.p.calls)
    def test_shot_library(self):
        with tempfile.TemporaryDirectory() as d:
            L=ShotLibrary(d);L.save(preset("Pan"),"Polaris pan")
            self.assertIn("Polaris pan",L.read());self.assertEqual(L.get("Polaris pan")["name"],"Polaris pan")
            with self.assertRaises(ValueError):L.save(preset("Tilt"),"Polaris pan")
            with self.assertRaises(ValueError):L.get("not present")
class AdapterTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.skill=fake_skill();FakeFocus.ok=True
    async def asyncTearDown(self):
        await self.skill.unload()
    async def test_validate_and_tools(self):
        self.assertEqual(await self.skill.validate(),[])
        self.assertTrue(self.skill.director_roll._test_command)
        self.assertTrue(self.skill.director_cut._test_command)
        for name in ("director_plan","director_preset","director_roll","director_cut","director_status","director_repeat","director_library"):
            self.assertTrue(getattr(self.skill,name)._test_tool)
    async def test_activation_no_ai_no_network(self):
        # Instantiate and exercise actual lifecycle with provider access, network
        # sockets, and local file reads blocked, using the real camera controller.
        import socket
        with patch.object(socket,"socket",side_effect=AssertionError("Unexpected socket")), \
             patch.object(pathlib.Path,"read_text",side_effect=AssertionError("Unexpected file read")):
            skill=StarDirector(self.skill.config,{},FakeWingman())
            self.assertEqual(await skill.validate(),[])
            await skill.prepare()
            self.assertIn("yaw and pitch only",await skill.get_prompt())
            self.assertIn("IDLE",await skill.director_status())
            await skill.unload()
    async def test_ai_plans_no_play(self):
        r=await self.skill.director_plan("Cinematic pan", "[[0,0,0,0,0,0,0],[0.5,0,0,0,12,-3,0],[1,0,0,0,24,0,0]]",9)
        self.assertIn("Prepared",r);self.assertIn("No input sent",r)
        self.assertEqual(self.skill.controller.status()["pending_seconds"],9)
        self.assertFalse(self.skill.controller.player.calls)
    async def test_invalid_ai_never_plays(self):
        await self.skill.director_preset("Pan",6)
        for invalid in ['{"commands":["wrong"]}', '[[0,0,0,0,0,0,0],[1,0,0,0,999,0,0]]','[[0,0,0,0,1,0,0],[1,0,0,0,10,0,0]]','[[0,0,0,0,0,0,0],[1,0,0,0,true,0,0]]']:
            r=await self.skill.director_plan("Cinematic pan",invalid,9)
            self.assertIn("Not prepared",r);self.assertIsNone(self.skill.controller.status()["pending"])
        self.assertFalse(self.skill.controller.player.calls)
    async def test_custom_translation_blocked_until_calibrated(self):
        path="[[0,0,0,0,0,0,0],[1,20,0,0,10,0,0]]"
        self.assertIn("translation",await self.skill.director_plan("Truck",path,12))
        self.skill.config["sd_translate"]=True
        self.assertIn("calibrated",await self.skill.get_prompt())
        self.assertIn("Prepared",await self.skill.director_plan("Truck",path,12))
        self.assertFalse(self.skill.controller.player.calls)
    async def test_live_switch_fresh(self):
        await self.skill.director_preset("Pan",6)
        self.assertIn("not started",await self.skill.director_roll())
        self.skill.config["sd_live"]=True
        self.assertIn("rolling",await self.skill.director_roll())
        self.assertIn("Cut.",await self.skill.director_cut())
    async def test_telemetry_jump_blocks_take(self):
        await self.skill.director_preset("Pan",6)
        self.skill.config["sd_live"]=True
        self.skill.wingman.sc_telemetry=types.SimpleNamespace(live=True,state=lambda:{"derived":{"in_jump":True}})
        self.assertIn("jump",await self.skill.director_roll())
        self.assertFalse(self.skill.controller.player.calls)
    async def test_studio_profile_shared(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"StarDirector";p.mkdir();(p/"native-profile.json").write_text(json.dumps({"mouse_x":22}))
            self.skill.config["sd_studio_calibration"]=True
            with patch.dict(os.environ,{"LOCALAPPDATA":d}):
                self.assertEqual(self.skill._profile()["mouse_x"],22)
    async def test_save_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            self.skill.library=ShotLibrary(d)
            await self.skill.director_preset("Pan",6)
            self.assertIn("Saved",await self.skill.director_library("save","Polaris"))
            self.assertIn("Polaris",await self.skill.director_library("list"))
            self.assertIn("Prepared",await self.skill.director_library("load","Polaris"))
class ProviderIsolationTests(unittest.TestCase):
    def test_no_ai_provider_adapter_or_network_clients(self):
        import ast
        for source in (ROOT/"star_director").rglob("*.py"):
            tree=ast.parse(source.read_text(encoding="utf8"))
            for node in ast.walk(tree):
                if isinstance(node,ast.Attribute):
                    self.assertNotIn(node.attr,{"ai","local_ai","sees_images","secrets","screen","generate","converse"}, str(source))
                if isinstance(node,(ast.Import,ast.ImportFrom)):
                    names=[n.name for n in node.names] if isinstance(node,ast.Import) else [node.module or ""]
                    for name in names:
                        self.assertNotIn(name.split(".")[0],{"openai","openrouter","ollama","requests","httpx","urllib","http","aiohttp"})
    def test_manifest_matches_settings(self):
        self.assertEqual(set(config()),set(mod.SETTINGS))

if __name__=="__main__":unittest.main()

