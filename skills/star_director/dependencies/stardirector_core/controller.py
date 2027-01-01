"""Independent camera service used in the Wingman Skill API v3 adapter.

No model output is ever executed as code/commands. Only validated pose paths
are accepted, and each live take needs explicit user authorization.
"""
from __future__ import annotations
import copy
import ctypes as C
import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from .engine import AXES,LIMITS,Playback,validate_shot,preset,PRESETS,sample,finite
from .native_camera import WinInput,validate_profile

ACTIVE={"COUNTDOWN","PREROLL","PLAYING","RETURNING"}
EXPIRES=600.0
LIB_LOCK=threading.RLock()

def bounded(value,low,high,label):
    v=finite(value,label)
    if not low<=v<=high:raise ValueError(f"{label} must be {low:g}–{high:g}")
    return v

def integer(value,low,high,label):
    x=bounded(value,low,high,label)
    if x!=int(x):raise ValueError(f"{label} must be a whole number")
    return int(x)

def parse_plan(text,duration):
    if not isinstance(text,str) or not text.strip() or len(text)>25000:
        raise ValueError("Wingman's AI did not return a usable shot.")
    raw=text.strip()
    fenced=re.fullmatch(r"```(?:json)?\s*(.*?)\s*```",raw,re.I|re.S)
    if fenced: raw=fenced.group(1)
    try: obj=json.loads(raw)
    except ValueError: raise ValueError("Wingman's AI returned invalid JSON. No motion prepared.")
    if not isinstance(obj,dict):raise ValueError("Shot must be a JSON object")
    if set(obj)-{"name","duration","interpolation","keyframes"}:raise ValueError("Unexpected fields in AI shot")
    if not isinstance(obj.get("keyframes"),list):raise ValueError("Missing keyframes")
    for frame in obj["keyframes"]:
        if not isinstance(frame,dict) or set(frame)!={"t",*AXES}:raise ValueError("Invalid AI keyframe fields")
    obj["duration"]=bounded(duration,2,120,"Duration")
    return validate_shot(obj)

def ranges(shot):
    return [max(k[a] for k in shot["keyframes"])-min(k[a] for k in shot["keyframes"]) for a in AXES]

def mode_warning(shot,output,profile):
    if output!="Native":return ""
    r=ranges(shot)
    problems=[]
    if any(v>.0001 for v in r[:3]) and not profile["translate"]:problems.append("F4 translation is disabled")
    if r[5]>.0001:problems.append("Native mouse output cannot reproduce roll")
    if not any(v>.0001 for v in (r[:5] if profile["translate"] else r[3:5])):
        problems.append("No playable motion for the configured output")
    return "; ".join(problems)

def preset_shot(kind,duration,intensity,reverse=False,output="Native",profile=None):
    duration=bounded(duration,2,120,"Duration"); intensity=bounded(intensity,.1,1,"Intensity")
    profile=validate_profile(profile)
    if kind in ("Pan test","Tilt test","Slide test"):
        axis,amount={"Pan test":("yaw",10),"Tilt test":("pitch",10),"Slide test":("x",30)}[kind]
        a=dict.fromkeys(AXES,0.);b=a.copy();b[axis]=amount*(-1 if reverse else 1)
        return validate_shot({"name":"Calibration · "+kind,"duration":duration,"interpolation":"Smooth",
                              "keyframes":[{"t":0,**a},{"t":1,**b}]})
    if kind not in PRESETS:raise ValueError("Unknown camera preset")
    shot=preset(kind,duration,-1 if reverse else 1,intensity)
    # Native output never promises roll. Preset previews explicitly indicate it.
    if output=="Native":
        for k in shot["keyframes"]:k["roll"]=0
    return validate_shot(shot)

class Hotkey:
    """Registered only for a live take. Never sends keyboard inputs itself."""
    def __init__(self,stop):
        self.stop=stop;self.ready=threading.Event();self.registered=False
        self.error="";self.thread=None;self.thread_id=0;self.u=None
    def open(self):
        if os.name!="nt":raise RuntimeError("Live camera output requires Windows")
        self.thread=threading.Thread(target=self._loop,daemon=True,name="StarDirector-Emergency")
        self.thread.start()
        if not self.ready.wait(2) or not self.registered:
            self.close()
            raise RuntimeError(self.error or "Ctrl+Shift+F9 unavailable. Close the standalone studio or other camera controller.")
    def _loop(self):
        try:
            from ctypes import wintypes as W
            u=C.WinDLL("user32",use_last_error=True);k=C.WinDLL("kernel32",use_last_error=True)
            self.u=u
            u.RegisterHotKey.argtypes=[W.HWND,C.c_int,W.UINT,W.UINT];u.RegisterHotKey.restype=W.BOOL
            u.UnregisterHotKey.argtypes=[W.HWND,C.c_int];u.UnregisterHotKey.restype=W.BOOL
            u.PeekMessageW.argtypes=[C.POINTER(W.MSG),W.HWND,W.UINT,W.UINT,W.UINT];u.PeekMessageW.restype=W.BOOL
            u.GetMessageW.argtypes=[C.POINTER(W.MSG),W.HWND,W.UINT,W.UINT];u.GetMessageW.restype=C.c_int
            u.PostThreadMessageW.argtypes=[W.DWORD,W.UINT,W.WPARAM,W.LPARAM];u.PostThreadMessageW.restype=W.BOOL
            k.GetCurrentThreadId.restype=W.DWORD
            msg=W.MSG();u.PeekMessageW(C.byref(msg),None,0,0,0)
            self.thread_id=k.GetCurrentThreadId()
            self.registered=bool(u.RegisterHotKey(None,7921,0x0002|0x0004|0x4000,0x78))
            if not self.registered:self.error="Ctrl+Shift+F9 is in use. Close the standalone Star Director studio or conflicting app."
            self.ready.set()
            if not self.registered:return
            try:
                while u.GetMessageW(C.byref(msg),None,0,0)>0:
                    if msg.message==0x0312 and msg.wParam==7921:self.stop()
            finally:u.UnregisterHotKey(None,7921)
        except Exception as e:self.error="Emergency hotkey registration failed: "+str(e)[:150]
        finally:self.registered=False;self.ready.set()
    def close(self):
        if self.thread and self.thread.is_alive() and self.u and self.thread_id:
            self.u.PostThreadMessageW(self.thread_id,0x0012,0,0)
            if self.thread is not threading.current_thread():self.thread.join(timeout=2.2)

class Controller:
    def __init__(self,player=None,hotkey_cls=Hotkey,input_cls=WinInput):
        self.lock=threading.RLock();self.player=player or Playback()
        self.hotkey_cls=hotkey_cls;self.input_cls=input_cls
        self.pending=None;self.last=None;self.prepared_at=0.;self.revision=0
        self.closed=False;self.guard=None;self.monitor=None
    def active(self):
        return self.player.get()["state"] in ACTIVE
    def begin_plan(self):
        with self.lock:
            if self.closed:raise ValueError("Director is unloaded")
            if self.active():raise ValueError("Cut the current take before preparing another")
            self.revision+=1;self.pending=None;self.prepared_at=0
            return self.revision
    def set_plan(self,rev,shot):
        shot=validate_shot(shot)
        with self.lock:
            if self.closed or self.active() or rev!=self.revision:raise ValueError("Planning request was superseded")
            self.pending=shot;self.last=copy.deepcopy(shot);self.prepared_at=time.monotonic()
            return copy.deepcopy(shot)
    def plan(self,shot):
        return self.set_plan(self.begin_plan(),shot)
    def repeat(self,speed=1.,reverse=False):
        speed=bounded(speed,.25,2,"Speed multiplier")
        with self.lock:
            if self.last is None:raise ValueError("No previous shot")
            s=copy.deepcopy(self.last)
        s["duration"]=bounded(s["duration"]/speed,2,120,"New duration")
        if reverse:
            s["keyframes"]=[dict(k,t=1-k["t"]) for k in reversed(s["keyframes"])]
        return self.plan(s)
    def current(self):
        with self.lock:
            return copy.deepcopy(self.pending or self.last)
    def status(self):
        with self.lock:
            p=self.player.get();pending=self.pending if time.monotonic()-self.prepared_at<=EXPIRES else None
            p["pending"]=pending["name"] if pending else None
            p["pending_seconds"]=pending["duration"] if pending else None
            return p
    def roll(self,enabled,output,profile,port,hz,countdown):
        profile=validate_profile(profile)
        if type(enabled) is not bool or not enabled:raise ValueError("Live output is disabled in the Star Director skill settings")
        if output not in ("Native","OpenTrack"):raise ValueError("Invalid camera output")
        port=integer(port,1024,65535,"UDP port");hz=integer(hz,30,120,"Update rate")
        if hz not in (30,60,90,120):raise ValueError("Use update rate 30, 60, 90 or 120")
        countdown=integer(countdown,3,15,"Countdown")
        with self.lock:
            if self.closed:raise ValueError("Director unloaded")
            if self.active() or (self.monitor and self.monitor.is_alive()):raise ValueError("A take is active or shutting down")
            if self.pending is None or time.monotonic()-self.prepared_at>EXPIRES:raise ValueError("Prepare a fresh shot before rolling camera")
            shot=copy.deepcopy(self.pending)
            warning=mode_warning(shot,output,profile)
            if warning:raise ValueError(warning+". Replan or explicitly change the calibrated output settings.")
            # Require that the game is in the foreground BEFORE a voice
            # command can arm live movement. No focus stealing.
            focus=self.input_cls()
            if not focus.foreground():raise ValueError("Star Citizen must be foreground in the correct external camera")
            guard=self.hotkey_cls(self.player.stop)
            guard.open()
            self.guard=guard
            self.player.hotkey_available=True
            try:
                self.player.start(shot,True,port,hz,countdown,output,profile)
                self.pending=None;self.prepared_at=0
                self.monitor=threading.Thread(target=self._watch,args=(focus,guard),daemon=True,name="StarDirector-TakeMonitor")
                self.monitor.start()
            except BaseException:
                self.player.stop();self.player.hotkey_available=False;guard.close();self.guard=None
                raise
            return f"Camera rolling in {countdown} seconds: {shot['name']}, {shot['duration']:g} seconds. Cut camera or Ctrl+Shift+F9 stops it."
    def _watch(self,focus,guard):
        try:
            worker=self.player.thread
            while worker and worker.is_alive():
                if not focus.foreground():
                    self.player.stop()
                    self.player._set(message="Star Citizen lost foreground focus; output stopped and released.")
                    break
                worker.join(.05)
        except Exception:
            self.player.stop()
            self.player._set(message="Foreground check failed; camera stopped.")
        finally:
            guard.close()
            self.player.hotkey_available=False
    def cut(self):
        with self.lock:
            self.revision+=1;self.pending=None;self.prepared_at=0
        self.player.stop()
        status=self.player.get()
        if self.active():return "Stop requested; camera is still releasing input. Do not start another take."
        return "Cut. Camera output stopped. "+status["message"]
    def unload(self):
        with self.lock:self.closed=True
        self.cut()
        monitor=self.monitor
        if monitor and monitor is not threading.current_thread():monitor.join(timeout=3)
        if self.guard:self.guard.close()

class ShotLibrary:
    """Same fixed local library as the optional Star Director studio.
    The AI supplies only shot names, never file paths.
    """
    def __init__(self,folder=None):
        self.folder=Path(folder or (Path(os.environ.get("LOCALAPPDATA",str(Path.home()/".local"/"share")))/"StarDirector"))
        self.file=self.folder/"shots.json"
    def read(self):
        with LIB_LOCK:
            try:
                if self.file.stat().st_size>2_000_000:raise ValueError("Shot library too large")
                obj=json.loads(self.file.read_text(encoding="utf-8"))
            except FileNotFoundError:return {}
            if not isinstance(obj,dict) or len(obj)>200:raise ValueError("Invalid shot library")
            return {k:validate_shot(v) for k,v in obj.items() if isinstance(k,str)}
    def get(self,name):
        library=self.read()
        if name not in library:raise ValueError("Saved shot not found")
        return library[name]
    def save(self,shot,name):
        with LIB_LOCK:
            s=copy.deepcopy(shot);s["name"]=name;s=validate_shot(s)
            content=self.read()
            if s["name"] in content:raise ValueError("Shot name already exists; choose a different name")
            if len(content)>=200:raise ValueError("Shot library full")
            content[s["name"]]=s;self.folder.mkdir(parents=True,exist_ok=True)
            # Same-directory, unique temporary file; no partial JSON writes.
            fd,temp=tempfile.mkstemp(prefix="shot-",suffix=".tmp",dir=self.folder)
            try:
                with os.fdopen(fd,"w",encoding="utf-8") as f:json.dump(content,f,indent=2)
                os.replace(temp,self.file)
            finally:
                try:os.unlink(temp)
                except FileNotFoundError:pass
            return s
