"""Camera-only Windows input adapter and deterministic, testable movement planner.
Uses documented SendInput; never bypasses input rejection or reads game memory.
"""
from __future__ import annotations
import ctypes as C
import math
import os
from pathlib import Path
from .engine import finite

DEFAULT_PROFILE={
    "mouse_x":12.0, "mouse_y":12.0, "invert_x":False, "invert_y":True,
    "translate":False, "hold_z":False, "x_speed":50.0,"y_speed":50.0,"z_speed":50.0,
    "pulse_ms":90, "invert_tx":False, "invert_ty":False, "invert_tz":False
}
VKEY={"F4":0x73,"Z":0x5A,"LEFT":0x25,"RIGHT":0x27,"UP":0x26,"DOWN":0x28,"PGUP":0x21,"PGDN":0x22}
DIRECTION=(("LEFT","RIGHT"),("PGDN","PGUP"),("DOWN","UP"))
MODIFIERS={"F4","Z"}
def validate_profile(raw=None):
    if raw is None: raw={}
    if not isinstance(raw,dict):raise ValueError("Invalid native calibration")
    p=DEFAULT_PROFILE.copy()
    for key,base in DEFAULT_PROFILE.items():
        value=raw.get(key,base)
        if isinstance(base,bool):
            if type(value) is not bool:raise ValueError("Invalid "+key)
        else:
            value=finite(value,key)
            bounds=(.1,200) if key.startswith("mouse") else (10,300) if key=="pulse_ms" else (1,500)
            if not bounds[0]<=value<=bounds[1]:raise ValueError(f"{key} must be within {bounds}")
        p[key]=value
    if p["translate"] and p["hold_z"]:
        raise ValueError("Hold-Z mode is mouse-only. Use external-camera mouse mode for combined translation.")
    return p

class NativePlan:
    """Converts desired relative poses into incremental camera input.

    Position is an open-loop estimate; digital key motion can step, drift, or
    be clamped by the game. Mouse deltas accumulate integer rounding error
    against each absolute planned offset, rather than rounding each frame.
    """
    def __init__(self,profile,initial,hz=60):
        self.p=validate_profile(profile);self.initial=tuple(initial);self.hz=hz
        self.sent=[0,0];self.estimated=[0.,0.,0.]
        self.held=[0,0,0];self.since=[0.,0.,0.];self.last_t=None
        self.cooldown=[0.,0.,0.]
    def step(self,pose,t):
        if self.last_t is None:dt=0.0
        else:dt=max(0.,t-self.last_t)
        self.last_t=t
        # Accumulated target counts keep very slow motion from disappearing.
        out=[]
        for i,(angle,base,key,invert) in enumerate(zip(pose[3:5],self.initial[3:5],("mouse_x","mouse_y"),("invert_x","invert_y"))):
            target=round((angle-base)*self.p[key]*(-1 if self.p[invert] else 1))
            cap=max(1,min(100,round(2400/self.hz)))
            diff=max(-cap,min(cap,target-self.sent[i]))
            self.sent[i]+=diff;out.append(diff)
        keys=set()
        if self.p["translate"]:
            for i,(key,inv) in enumerate(zip(("x_speed","y_speed","z_speed"),("invert_tx","invert_ty","invert_tz"))):
                speed=self.p[key];period=self.p["pulse_ms"]/1000.0
                self.estimated[i]+=self.held[i]*speed*dt
                error=(pose[i]-self.initial[i])-self.estimated[i]
                current=self.held[i]
                if current and t-self.since[i]>=period and (current*error<=speed*period*.2):
                    self.held[i]=0;self.cooldown[i]=t+period*.4
                if not self.held[i] and t>=self.cooldown[i] and abs(error)>=speed*period*.6:
                    self.held[i]=1 if error>0 else -1;self.since[i]=t
                if self.held[i]:
                    direction=self.held[i]*(-1 if self.p[inv] else 1)
                    keys.add(DIRECTION[i][direction>0])
            keys.add("F4") # Hold modifier for entire take; never repeatedly toggle camera.
        if self.p["hold_z"]:keys.add("Z")
        return keys,out[0],out[1]
    def residual(self,pose):
        return tuple(round((pose[i]-self.initial[i])-v,2) for i,v in enumerate(self.estimated))

U32=C.c_uint32;I32=C.c_int32;U16=C.c_uint16;UPTR=C.c_size_t
class MOUSEINPUT(C.Structure):
    _fields_=[("dx",I32),("dy",I32),("mouseData",U32),("dwFlags",U32),("time",U32),("dwExtraInfo",UPTR)]
class KEYBDINPUT(C.Structure):
    _fields_=[("wVk",U16),("wScan",U16),("dwFlags",U32),("time",U32),("dwExtraInfo",UPTR)]
class HARDWAREINPUT(C.Structure):
    _fields_=[("uMsg",U32),("wParamL",U16),("wParamH",U16)]
class INPUTUNION(C.Union):
    _fields_=[("mi",MOUSEINPUT),("ki",KEYBDINPUT),("hi",HARDWAREINPUT)]
class INPUT(C.Structure):
    _anonymous_=("u",);_fields_=[("type",U32),("u",INPUTUNION)]

class WinInput:
    def __init__(self):
        if os.name!="nt":raise RuntimeError("Native camera output requires Windows")
        from ctypes import wintypes as W
        self.u=C.WinDLL("user32",use_last_error=True);self.k=C.WinDLL("kernel32",use_last_error=True)
        self.u.SendInput.argtypes=[U32,C.POINTER(INPUT),C.c_int];self.u.SendInput.restype=U32
        self.u.MapVirtualKeyW.argtypes=[U32,U32];self.u.MapVirtualKeyW.restype=U32
        self.u.GetForegroundWindow.restype=W.HWND
        self.u.GetWindowThreadProcessId.argtypes=[W.HWND,C.POINTER(U32)];self.u.GetWindowThreadProcessId.restype=U32
        self.u.GetAsyncKeyState.argtypes=[C.c_int];self.u.GetAsyncKeyState.restype=C.c_short
        self.k.OpenProcess.argtypes=[U32,W.BOOL,U32];self.k.OpenProcess.restype=W.HANDLE
        self.k.QueryFullProcessImageNameW.argtypes=[W.HANDLE,U32,W.LPWSTR,C.POINTER(U32)];self.k.QueryFullProcessImageNameW.restype=W.BOOL
        self.k.CloseHandle.argtypes=[W.HANDLE];self.k.CloseHandle.restype=W.BOOL
        self.held=set();self.count=0;self.target=None
    def foreground(self):
        hwnd=self.u.GetForegroundWindow()
        if not hwnd:return False
        pid=U32();self.u.GetWindowThreadProcessId(hwnd,C.byref(pid))
        if self.target is not None:return (hwnd,pid.value)==self.target
        handle=self.k.OpenProcess(0x1000,False,pid.value)
        if not handle:return False
        try:
            buf=C.create_unicode_buffer(32768);n=U32(len(buf))
            if not self.k.QueryFullProcessImageNameW(handle,0,buf,C.byref(n)):return False
            if Path(buf.value).name.lower()!="starcitizen.exe":return False
            self.target=(hwnd,pid.value);return True
        finally:self.k.CloseHandle(handle)
    def ensure_ready(self):
        if not self.foreground():raise RuntimeError("Star Citizen is not the foreground window; no input sent")
        if any(self.u.GetAsyncKeyState(v)&0x8000 for v in VKEY.values()):
            raise RuntimeError("A camera key is already held; release it and try again")
    def _key(self,key,up):
        sc=self.u.MapVirtualKeyW(VKEY[key],4)
        if not sc:raise RuntimeError("Unable to map camera key")
        flags=0x0008 | (0x0001 if sc&0xFF00 else 0) | (0x0002 if up else 0)
        x=INPUT();x.type=1;x.ki=KEYBDINPUT(0,sc&0xff,flags,0,0);return x
    def _mouse(self,dx,dy):
        x=INPUT();x.type=0;x.mi=MOUSEINPUT(dx,dy,0,0x0001|0x2000,0,0);return x
    def _send(self,event):
        if self.u.SendInput(1,C.byref(event),C.sizeof(INPUT))!=1:
            raise RuntimeError("Windows rejected a camera input; no workaround attempted")
        self.count+=1
    def apply(self,keys,dx,dy):
        # Evaluate focus before every event, including Z/F4 modifier changes.
        if not self.foreground():raise RuntimeError("Game lost foreground focus; take stopped")
        for key in sorted(self.held-keys,key=lambda k:k in MODIFIERS):
            self._send(self._key(key,True));self.held.discard(key)
        for key in sorted(keys-self.held,key=lambda k:k not in MODIFIERS):
            if not self.foreground():raise RuntimeError("Game lost foreground focus; take stopped")
            self._send(self._key(key,False));self.held.add(key)
        if dx or dy:
            if not self.foreground():raise RuntimeError("Game lost foreground focus; take stopped")
            self._send(self._mouse(dx,dy))
    def release(self):
        # Only release keys this process successfully pressed; release is
        # necessary even if focus already changed because key state is global.
        failed=[]
        for key in sorted(self.held,key=lambda k:k in MODIFIERS):
            try:self._send(self._key(key,True));self.held.discard(key)
            except RuntimeError:failed.append(key)
        if failed:raise RuntimeError("Could not release "+", ".join(failed)+"; physically tap/release those keys")
