"""Star Director: bounded relative camera paths, never game/ship input."""
import os
import math
import re
import struct
import socket
import threading
import time
from dataclasses import dataclass, asdict

AXES = ("x", "y", "z", "yaw", "pitch", "roll")
LIMITS = (150.0, 150.0, 150.0, 60.0, 35.0, 25.0)
ZERO = (0.0,) * 6
PRESETS = {
    "Reveal": ("Low-angle rising reveal", [(0, -80,-90,-45,-18,12,-6),(.40,-40,-20,-20,-8,5,-2),(.76,35,55,15,8,-4,1),(1,80,95,45,18,-12,4)]),
    "Pan": ("Slow lateral panoramic sweep", [(0,0,0,0,-45,0,0),(.5,0,0,0,0,0,0),(1,0,0,0,45,0,0)]),
    "Dolly": ("Dolly towards subject", [(0,0,0,-125,0,0,0),(.55,0,0,-22,0,0,0),(1,0,0,110,0,0,0)]),
    "Truck": ("Sideways tracking-style glide", [(0,-125,0,0,-12,0,0),(.5,0,0,0,0,0,0),(1,125,0,0,12,0,0)]),
    "Crane": ("Vertical pedestal rise", [(0,0,-120,-35,0,15,0),(.55,0,0,0,0,0,0),(1,0,120,30,0,-15,0)]),
    "Arc": ("Relative arc around camera pivot (not a full orbit)", [(0,-110,0,-35,-35,0,-3),(.5,0,18,85,0,-5,0),(1,110,0,-35,35,0,3)]),
    "Tilt": ("Tilt upwards across the subject", [(0,0,0,0,0,-28,0),(.5,0,0,0,0,0,0),(1,0,0,0,0,28,0)]),
    "Hero": ("Subtle hero shot with gentle roll", [(0,-45,-30,-95,-10,8,-5),(.5,0,10,-10,0,0,0),(1,45,35,65,10,-5,4)]),
}
MODES = ("Smooth", "Linear", "Ease")
def finite(v, label):
    if isinstance(v, bool) or not isinstance(v,(int,float)) or not math.isfinite(v):
        raise ValueError(f"{label} must be a finite number")
    return float(v)

def validate_shot(raw):
    if not isinstance(raw,dict): raise ValueError("Shot must be an object")
    name = raw.get("name","Untitled")
    if not isinstance(name,str) or not name.strip() or len(name)>100: raise ValueError("Name must be 1–100 characters")
    duration = finite(raw.get("duration"),"Duration")
    if not 2 <= duration <= 120: raise ValueError("Duration must be 2–120 seconds")
    mode = raw.get("interpolation","Smooth")
    if mode not in MODES: raise ValueError("Invalid interpolation")
    keys = raw.get("keyframes")
    if not isinstance(keys,list) or not 2 <= len(keys) <= 32: raise ValueError("Use 2–32 keyframes")
    out = []
    for k in keys:
        if not isinstance(k,dict): raise ValueError("Keyframe must be an object")
        t = finite(k.get("t"),"Keyframe time")
        if not 0 <= t <= 1 or (out and t-out[-1]["t"] < .0001):
            raise ValueError("Keyframes must be in strictly increasing time order")
        v = {"t":t}
        for field, lim in zip(AXES,LIMITS):
            n=finite(k.get(field),field)
            if abs(n)>lim: raise ValueError(f"{field} must be within ±{lim:g}")
            v[field]=n
        out.append(v)
    if out[0]["t"]!=0 or out[-1]["t"]!=1: raise ValueError("First and last keyframes must be at 0% and 100%")
    return {"name":name.strip(),"duration":duration,"interpolation":mode,"keyframes":out}

def preset(name, duration=20, direction=1, intensity=1.0):
    if name not in PRESETS: raise ValueError("Unknown preset")
    keys = []
    for row in PRESETS[name][1]:
        values = [max(-lim,min(lim,val*intensity*direction)) for val,lim in zip(row[1:],LIMITS)]
        keys.append(dict(zip(("t",)+AXES,(row[0],)+tuple(values))))
    return validate_shot({"name":PRESETS[name][0],"duration":duration,"interpolation":"Smooth","keyframes":keys})

def offline_direction(prompt, duration=20):
    """Deterministic instruction parser; not an LLM."""
    p=prompt.lower().strip()
    if not p: raise ValueError("Enter a camera direction")
    d=re.search(r"(\d+(?:\.\d+)?)\s*(?:seconds?|secs?|s\b)",p)
    if d: duration=max(2,min(120,float(d.group(1))))
    elif "slow" in p or "gentle" in p: duration=max(25,duration)
    elif "fast" in p or "quick" in p: duration=min(8,duration)
    patterns=[("Reveal",r"reveal|emerge"),("Arc",r"orbit|arc|circle"),("Crane",r"crane|rise|rising|pedestal|descend|vertical"),
              ("Dolly",r"dolly|push|pull|closer|zoom"),("Truck",r"truck|track|slide|sideways|flyby|fly-by"),
              ("Tilt",r"tilt"),("Pan",r"pan|sweep"),("Hero",r"hero|dramatic|cinematic|epic")]
    name=next((n for n,pat in patterns if re.search(pat,p)),"Hero")
    reverse=bool(re.search(r"\b(reverse|left|backwards?|away|descend|down|outward|counterclockwise)\b",p) or "pull back" in p)
    intensity=.45 if re.search(r"subtle|gentle|small|slight",p) else 1
    shot=preset(name,duration,-1 if reverse else 1,intensity)
    # A single direction is intentionally only a template; unmatched complex instructions are not invented.
    return shot, f"Offline template: {name}. Review six-axis keyframes; compound instructions and absolute world targeting require AI or manual editing."

def smoothstep(x): return x*x*(3-2*x)
def _slope(k, axis, i):
    if i<=0 or i>=len(k)-1: return 0.0
    m0=(k[i][axis]-k[i-1][axis])/(k[i]["t"]-k[i-1]["t"])
    m1=(k[i+1][axis]-k[i][axis])/(k[i+1]["t"]-k[i]["t"])
    if m0*m1<=0: return 0.0
    # Monotone harmonic slope, no overshoot.
    h0=k[i]["t"]-k[i-1]["t"]; h1=k[i+1]["t"]-k[i]["t"]
    w1=2*h1+h0; w2=h1+2*h0
    return (w1+w2)/(w1/m0+w2/m1)

def sample(shot, fraction):
    k=shot["keyframes"]; f=max(0,min(1,fraction))
    if f<=0: return tuple(k[0][a] for a in AXES)
    if f>=1: return tuple(k[-1][a] for a in AXES)
    i=next(j for j in range(len(k)-1) if f<=k[j+1]["t"])
    a,b=k[i:i+2]; h=b["t"]-a["t"]; u=(f-a["t"])/h
    result=[]
    for axis,limit in zip(AXES,LIMITS):
        lo,hi=a[axis],b[axis]
        if shot["interpolation"]=="Linear": v=lo+(hi-lo)*u
        elif shot["interpolation"]=="Ease": v=lo+(hi-lo)*smoothstep(u)
        else:
            v=(2*u**3-3*u*u+1)*lo+(u**3-2*u*u+u)*h*_slope(k,axis,i)+(-2*u**3+3*u*u)*hi+(u**3-u*u)*h*_slope(k,axis,i+1)
            v=max(min(lo,hi),min(max(lo,hi),v))
        result.append(max(-limit,min(limit,v)))
    return tuple(result)

def packet(pose):
    if len(pose)!=6: raise ValueError("Expected 6 pose values")
    for value, lim in zip(pose,LIMITS):
        if not math.isfinite(value) or abs(value)>lim: raise ValueError("Pose out of bounds")
    return struct.pack("<6d",*pose)

@dataclass
class Status:
    state: str="IDLE"
    mode: str="Preview"
    time: float=0
    duration: float=0
    pose: tuple=ZERO
    frames: int=0
    countdown: float=0
    message: str="Ready"
    shot: str=""

class Playback:
    def __init__(self):
        self.lock=threading.RLock()
        self.stop_event=threading.Event()
        self.status=Status()
        self.thread=None
        self.hotkey_available=False
    def get(self):
        with self.lock: return asdict(self.status)|{"hotkey_available":self.hotkey_available}
    def _set(self,**kwargs):
        with self.lock:
            for k,v in kwargs.items(): setattr(self.status,k,v)
    def start(self,shot,live=False,port=4242,hz=60,countdown=3,output="OpenTrack",profile=None):
        shot=validate_shot(shot)
        if type(live) is not bool: raise ValueError("Invalid live setting")
        if type(port) is not int or not 1024<=port<=65535: raise ValueError("UDP port must be 1024–65535")
        if hz not in (30,60,90,120): raise ValueError("Unsupported output frequency")
        if type(countdown) is not int or not 0<=countdown<=15: raise ValueError("Countdown must be 0–15 seconds")
        if output not in ("OpenTrack","Native"):raise ValueError("Unknown camera output")
        native=live and output=="Native"
        if native:
            from .native_camera import validate_profile
            profile=validate_profile(profile)
            if os.name!="nt":raise ValueError("Native Windows camera output requires Windows")
            if not self.hotkey_available:raise ValueError("The emergency hotkey could not register. Native output is disabled.")
            if countdown<3:raise ValueError("Native output needs at least 3 seconds to switch into Star Citizen")
        with self.lock:
            if self.thread and self.thread.is_alive(): raise ValueError("Stop current playback first")
            self.stop_event=threading.Event()
            self.status=Status(state="COUNTDOWN" if countdown else "PLAYING",mode="Native input" if native else "OpenTrack UDP" if live else "Preview",duration=shot["duration"],countdown=countdown,shot=shot["name"],message="Preparing shot")
            self.thread=threading.Thread(target=self._run_native if native else self._run,args=(shot,profile,hz,countdown) if native else (shot,live,port,hz,countdown),daemon=True)
            self.thread.start()
    def stop(self):
        with self.lock:
            self.stop_event.set()
            if self.thread and self.thread.is_alive(): self.status.message="Stopping"
        if self.thread and self.thread is not threading.current_thread(): self.thread.join(timeout=2)
    def _run(self,shot,live,port,hz,countdown):
        sock=None; frames=0; result="COMPLETE"; msg="Shot complete; neutral restored"
        try:
            if live:
                sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
                sock.settimeout(.12)
            def send(p):
                nonlocal frames
                if sock:
                    sock.sendto(packet(p),("127.0.0.1",port)); frames+=1
            def ramp(start,end,seconds,label):
                self._set(state=label)
                begin=time.monotonic()
                while not self.stop_event.is_set():
                    u=min(1,(time.monotonic()-begin)/seconds)
                    p=tuple(a+(b-a)*smoothstep(u) for a,b in zip(start,end))
                    send(p); self._set(pose=p,frames=frames)
                    if u>=1: return True
                    self.stop_event.wait(1/hz)
                return False
            start=time.monotonic()
            while not self.stop_event.is_set() and time.monotonic()-start<countdown:
                self._set(countdown=max(0,countdown-(time.monotonic()-start)),message="Switch to the game now")
                self.stop_event.wait(.05)
            self._set(countdown=0)
            if not self.stop_event.is_set():
                ramp(ZERO,sample(shot,0),.8,"PREROLL")
            if not self.stop_event.is_set():
                self._set(state="PLAYING",message="Sending head-tracking offsets" if live else "Offline playback (no UDP)")
                start=time.monotonic()
                while not self.stop_event.is_set():
                    elapsed=min(shot["duration"],time.monotonic()-start)
                    p=sample(shot,elapsed/shot["duration"])
                    send(p); self._set(time=elapsed,pose=p,frames=frames)
                    if elapsed>=shot["duration"]: break
                    nexttick=start+(math.floor(elapsed*hz)+1)/hz
                    self.stop_event.wait(max(0,nexttick-time.monotonic()))
            if not self.stop_event.is_set(): ramp(sample(shot,1),ZERO,.8,"RETURNING")
            if self.stop_event.is_set(): result="STOPPED"; msg="Stopped; neutral requested"
        except Exception as e:
            result="ERROR"; msg=f"Playback failed: {type(e).__name__}: {e}"
        finally:
            if sock:
                # Repeat neutral a few times; UDP is unacknowledged.
                try:
                    for _ in range(3):
                        sock.sendto(packet(ZERO),("127.0.0.1",port)); frames+=1
                        time.sleep(.01)
                except OSError:
                    result="ERROR"; msg="Unable to send neutral pose; stop OpenTrack manually"
                sock.close()
            self._set(state=result,pose=ZERO,frames=frames,countdown=0,message=msg)


    def _run_native(self,shot,profile,hz,countdown):
        from .native_camera import NativePlan, WinInput
        driver=None;result="COMPLETE";msg="Native take complete; camera remains at final view. Keys released."
        try:
            plan=NativePlan(profile,sample(shot,0),hz)
            driver=WinInput()
            start=time.monotonic()
            while not self.stop_event.is_set() and time.monotonic()-start<countdown:
                self._set(countdown=max(0,countdown-(time.monotonic()-start)),message="Switch to Star Citizen external camera now")
                self.stop_event.wait(.05)
            self._set(countdown=0)
            if not self.stop_event.is_set():
                driver.ensure_ready()
                self._set(state="PLAYING",message="Software-generated camera movement; no manual mouse movement needed")
                start=time.monotonic()
                while not self.stop_event.is_set():
                    elapsed=min(shot["duration"],time.monotonic()-start)
                    pose=sample(shot,elapsed/shot["duration"])
                    keys,dx,dy=plan.step(pose,elapsed)
                    driver.apply(keys,dx,dy)
                    self._set(time=elapsed,pose=pose,frames=driver.count)
                    if elapsed>=shot["duration"]:break
                    nexttick=start+(math.floor(elapsed*hz)+1)/hz
                    self.stop_event.wait(max(0,nexttick-time.monotonic()))
                if profile["translate"]:
                    msg+=" Estimated translation residual (cm): "+str(plan.residual(sample(shot,1)))+"."
            if self.stop_event.is_set():result="STOPPED";msg="Native take stopped; camera left in place. Keys released."
        except Exception as e:
            result="ERROR";msg=str(e)
        finally:
            if driver:
                try:driver.release()
                except Exception as e: result="ERROR";msg+=" "+str(e)
                self._set(frames=driver.count)
            self._set(state=result,countdown=0,message=msg)
