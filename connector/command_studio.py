"""Review-first Wingman command optimisation. Does not execute game inputs."""
import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path
from copy import deepcopy
from urllib.parse import urlencode

class CommandError(ValueError):
    """Controlled validation error."""

BACKUPS = Path(__file__).resolve().parent / "command_backups"
MAX_COMMANDS = 600
MAX_EDITS = 160
ACTION_FIELDS = ("audio","joystick","keyboard","mouse","sc_action","skill_action","wait","write")
# Commands that can be destructive or context-dependent: never force them.
RISK = re.compile(r"eject|self\s*destruct|emergency\s*exit|jettison|launch\s+sequence|landing\s+sequence|autoland|autodock|quantum\s+jump|open\s+jump\s+gate|main\s+power\s+off|thrusters\s+off|shields\s+off|open\s+all\s+doors|toggle\s+helmet|unlock\s+(all\s+)?(ports|doors)", re.I)
RISK_NATIVE = {"v_eject","v_emergency_exit","v_self_destruct","v_jettison_volatile_cargo","v_power_set_off","v_power_set_thrusters_off","v_power_set_shields_off","v_open_all_doors","v_unlock_all_ports","v_unlock_all_doors","toggleEquipHelmet","v_toggle_qdrive_engagement"}

def normalized(s):
    return " ".join(re.findall(r"\w+",s.casefold(),flags=re.UNICODE))

def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()

def cfg_dirs(api):
    d=api("/configs")
    return {"active":d["current_config_dir"]["name"],
            "configs":[c["name"] for c in d["config_dirs"] if not c.get("is_deleted") and isinstance(c.get("name"),str)]}

def config(api,name):
    if not isinstance(name,str) or name not in cfg_dirs(api)["configs"]:
        raise CommandError("Choose an installed configuration.")
    d=api("/config?"+urlencode({"config_name":name}))
    if d["config_dir"]["name"]!=name or d["config_dir"].get("is_deleted"):
        raise CommandError("Configuration is no longer available; reload.")
    return d

def profiles(api,name):
    d=config(api,name)
    return {"config_name":name,"profiles":[{"name":n,"disabled":bool(p.get("disabled")),
            "commands":len(p.get("commands") or [])} for n,p in d["config"]["wingmen"].items()]}

def target(api,cfg,profile):
    d=config(api,cfg)
    p=d["config"]["wingmen"].get(profile) if isinstance(profile,str) else None
    if not isinstance(p,dict) or p.get("name")!=profile:
        raise CommandError("Choose an existing Wingman profile.")
    commands=p.get("commands") or []
    if not isinstance(commands,list) or len(commands)>MAX_COMMANDS:
        raise CommandError("Unsupported command list size.")
    if len({c.get("name") for c in commands})!=len(commands):
        raise CommandError("Duplicate command names require manual review in Wingman.")
    return d,p,commands

def action_catalog(api,cfg,p):
    # Native actions are offered only in a verified Star Citizen profile.
    if cfg.casefold()!="star citizen" and not any(a.get("sc_action") for c in p.get("commands") or [] for a in c.get("actions") or []):
        return []
    rows=api("/sc-telemetry/actions")
    return [{"action_name":a["action_name"],"category":a.get("category",""),"holdable":bool(a.get("holdable")),
             "asks_first":bool(a.get("asks_first"))} for a in rows if isinstance(a,dict) and isinstance(a.get("action_name"),str)]

def simple_keyboard(c):
    acts=c.get("actions") or []
    if len(acts)!=1 or not isinstance(acts[0].get("keyboard"),dict): return False
    a=acts[0]; k=a["keyboard"]
    return all(a.get(t) is None for t in ACTION_FIELDS if t!="keyboard") and not any(k.get(x) is not None for x in ("hold","press","release"))

def risk(c):
    return bool(RISK.search(c.get("name",""))) or any((a.get("sc_action") or {}).get("action_name") in RISK_NATIVE for a in c.get("actions") or [])

def safe_instant(c):
    # Strictly limited to one non-risk native action or plain key action.
    # Existing mixed keyboard/native fallback is preserved, not rewritten.
    if risk(c) or c.get("confirm") or c.get("is_system_command"): return False
    acts=c.get("actions") or []
    if len(acts)!=1: return False
    a=acts[0]
    if isinstance(a.get("sc_action"),dict):
        return all(a.get(k) is None for k in ACTION_FIELDS if k not in ("sc_action","keyboard")) and not any((a.get("keyboard") or {}).get(x) is not None for x in ("press","release"))
    return simple_keyboard(c)

def action_text(a):
    out=[]
    if isinstance(a.get("sc_action"),dict):
        sc=a["sc_action"]; out.append("SDK: "+str(sc.get("action_name",""))+(f" ({sc['hold_ms']} ms)" if sc.get("hold_ms") is not None else ""))
    if isinstance(a.get("keyboard"),dict):
        k=a["keyboard"]; out.append("Key: "+str(k.get("hotkey",""))+(f" ({k['hold']} s)" if k.get("hold") is not None else "")+(" [press]" if k.get("press") else "")+(" [release]" if k.get("release") else ""))
    for k,label in [("joystick","Joystick"),("mouse","Mouse"),("skill_action","Skill action"),("audio","Audio"),("write","Text entry")]:
        if a.get(k) is not None:
            val=a[k]; out.append(label+(": "+str(val.get("name") or val.get("button") or val.get("function_name") or "") if isinstance(val,dict) else ""))
    if a.get("wait") is not None:out.append("Wait: "+str(a["wait"])+" s")
    return " / ".join(out)

def owner_map(d):
    result={}
    for name,p in d["config"]["wingmen"].items():
        if p.get("disabled"): continue
        for c in p.get("commands") or []:
            for phrase in c.get("instant_activation") or []:
                if isinstance(phrase,str) and normalized(phrase):
                    result.setdefault(normalized(phrase),[]).append((name,c.get("name")))
    return result

def backup_path(cfg,profile):
    return BACKUPS/(digest([cfg,profile])+".json")

def load_backup(cfg,profile):
    try:
        with backup_path(cfg,profile).open("r",encoding="utf-8") as f:
            d=json.load(f)
        if d.get("config_name")==cfg and d.get("profile")==profile and isinstance(d.get("commands"),list):
            return d
    except (OSError,ValueError,TypeError): pass
    return None

def persist_backup(d):
    BACKUPS.mkdir(exist_ok=True)
    # Keep a dated copy of an earlier recoverable backup; fail closed on disk error.
    path=backup_path(d["config_name"],d["profile"])
    if path.exists():
        previous=path.read_bytes()
        with (BACKUPS/(path.stem+"-"+str(time.time_ns())+".json")).open("xb") as f: f.write(previous)
    fd,temp=tempfile.mkstemp(prefix="command-",suffix=".tmp",dir=BACKUPS)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(d,f,ensure_ascii=False,indent=2,allow_nan=False)
        os.replace(temp,path)
    finally:
        if os.path.exists(temp):os.unlink(temp)

def read_workspace(api,cfg,profile):
    d,p,commands=target(api,cfg,profile)
    categories=p.get("command_categories") or []
    names={c["id"]:c["name"] for c in categories}
    owners=owner_map(d)
    keys={}
    for c in commands:
        for a in c.get("actions") or []:
            if isinstance(a.get("keyboard"),dict) and a["keyboard"].get("hotkey"):
                keys.setdefault(a["keyboard"]["hotkey"].casefold(),set()).add(c["name"])
    backup=load_backup(cfg,profile)
    rows=[]
    for c in commands:
        aliases=c.get("instant_activation") or []
        rows.append({"name":c["name"],"category":names.get(c.get("category_id"),"Uncategorised"),
                     "description":c.get("description") or "","phrases":aliases,
                     "force":bool(c.get("force_instant_activation")),"confirm":bool(c.get("confirm")),
                     "system":bool(c.get("is_system_command")),"risk":risk(c),
                     "instant_eligible":safe_instant(c),"key_editable":simple_keyboard(c) and not c.get("is_system_command"),
                     "hotkey":c["actions"][0]["keyboard"]["hotkey"] if simple_keyboard(c) else "",
                     "actions":[action_text(a) for a in c.get("actions") or []],
                     "alias_conflicts":[a for a in aliases if len(set(owners.get(normalized(a),[])))>1]})
    try: native=action_catalog(api,cfg,p)
    except Exception: native=[]
    return {"config_name":cfg,"profile":profile,"disabled":bool(p.get("disabled")),"expected":digest(commands),
            "commands":rows,"categories":categories,"native":native,
            "shared_keys":[{"key":k,"commands":sorted(v)} for k,v in keys.items() if len(v)>1],
            "can_restore":bool(backup and backup.get("applied_hash")==digest(commands)),
            "has_backup":bool(backup)}

KEY = re.compile(r"^(?:(?:left |right )?(?:ctrl|alt|shift)\+){0,3}(?:[a-z0-9]|f(?:[1-9]|1[0-2])|space|tab|enter|return|escape|esc|backspace|delete|insert|home|end|page up|page down|up|down|left|right|num [0-9]|num add|num subtract|num multiply|num divide|num decimal|comma|period|minus|equals)$")
def validate_key(value):
    if not isinstance(value,str):raise CommandError("Enter one keyboard shortcut.")
    k=value.strip().lower()
    if not KEY.fullmatch(k) or k in {"alt+f4","alt+tab","ctrl+alt+delete","ctrl+shift+esc","ctrl+shift+escape","ctrl+esc","ctrl+escape","alt+escape","alt+esc","alt+space","alt+enter","alt+return"} or "f4"==k.split("+")[-1] and "alt" in k:
        raise CommandError("Unsupported or system-level shortcut; enter an ordinary in-game key/chord.")
    mods=[x.split()[-1] for x in k.split("+")[:-1]]
    base=k.split("+")[-1]
    if ("alt" in mods and base in {"f4","tab","escape","esc","space","enter","return"}) or ("ctrl" in mods and base in {"escape","esc"}) or ({"ctrl","alt"}<=set(mods) and base=="delete"):
        raise CommandError("System-level shortcut is not supported.")
    if len(mods)!=len(set(mods)):raise CommandError("Duplicate keyboard modifier.")
    return k

def phrases(value):
    if not isinstance(value,list) or len(value)>12 or any(not isinstance(x,str) or not 3<=len(x.strip())<=100 or not normalized(x) for x in value):
        raise CommandError("Use 0–12 distinct phrases, each 3–100 characters.")
    cleaned=[x.strip() for x in value]
    if len({normalized(x) for x in cleaned})!=len(cleaned):
        raise CommandError("Duplicate or punctuation-only equivalent phrases in one command.")
    return cleaned

def plain_action(engine,value):
    a=dict.fromkeys(ACTION_FIELDS)
    if engine=="keyboard":
        a["keyboard"]={"hotkey":value,"hold":None,"hotkey_codes":None,"hotkey_extended":None,"keys":None,"press":None,"release":None}
    else: a["sc_action"]={"action_name":value,"hold_ms":None}
    return a

def fresh_command(name,description,category,engine,value,aliases,confirm,force):
    return {"name":name,"description":description,"category_id":category,"actions":[plain_action(engine,value)],
            "additional_context":None,"confirm":confirm,"force_instant_activation":force,"instant_activation":aliases,
            "is_system_command":False,"responses":None}

def validate_edits(d,p,commands,edits,native):
    if not isinstance(edits,list) or not 0<len(edits)<=MAX_EDITS:
        raise CommandError("Select at least one change (up to 160).")
    updated=deepcopy(commands); byname={c["name"]:c for c in updated}
    edited=set(); seen_native={a["sc_action"]["action_name"] for c in commands for a in c.get("actions") or [] if isinstance(a.get("sc_action"),dict)}
    catids={c["id"] for c in p.get("command_categories") or []}
    native_by={a["action_name"]:a for a in native}
    for e in edits:
        if not isinstance(e,dict) or not isinstance(e.get("name"),str) or e["name"] in edited:
            raise CommandError("Duplicate or invalid command edit.")
        op=e.get("op");name=e["name"];edited.add(name)
        alias=phrases(e.get("phrases"))
        force=e.get("force");confirm=e.get("confirm")
        if type(force) is not bool or type(confirm) is not bool or (confirm and force):
            raise CommandError("Confirmation and forced instant execution cannot be combined.")
        if force and not alias:raise CommandError("Forced instant requires at least one explicit phrase.")
        if op=="edit":
            if not set(e)<= {"op","name","phrases","force","confirm","hotkey"}:
                raise CommandError("Unsupported existing-command change.")
            c=byname.get(name)
            if c is None or c.get("is_system_command"):
                raise CommandError("System or missing commands cannot be modified.")
            if c.get("confirm") and not confirm:
                raise CommandError("Existing confirmations cannot be disabled.")
            if force and not safe_instant(c):
                raise CommandError("Forced instant is limited to simple, non-risk commands.")
            if "hotkey" in e:
                if not simple_keyboard(c):raise CommandError("Complex bindings are read-only.")
                key=validate_key(e["hotkey"])
                # Build from a plain keyboard action to avoid stale recorded scan codes.
                c["actions"]=[plain_action("keyboard",key)]
            c.update(instant_activation=alias,force_instant_activation=force,confirm=confirm)
        elif op=="add":
            if set(e)!={"op","name","phrases","force","confirm","engine","value","description","category_id"}:
                raise CommandError("Invalid new command fields.")
            if name in byname or not 3<=len(name.strip())<=100 or len(updated)>=MAX_COMMANDS:
                raise CommandError("A new command needs a unique name of 3–100 characters.")
            if any(normalized(c["name"])==normalized(name) for c in updated):
                raise CommandError("New command name duplicates an existing command.")
            engine=e["engine"];value=e["value"];description=e["description"];category=e["category_id"]
            if not isinstance(description,str) or len(description)>500 or (category is not None and category not in catids):
                raise CommandError("Invalid description or category.")
            if engine=="keyboard":value=validate_key(value)
            elif engine=="native":
                a=native_by.get(value) if isinstance(value,str) else None
                if not a:raise CommandError("Native action unavailable in this installed profile.")
                if value in seen_native:raise CommandError("That native action already exists in this Wingman.")
                if (a["asks_first"] or value in RISK_NATIVE) and (not confirm or force):
                    raise CommandError("That native action requires confirmation.")
                seen_native.add(value)
            else:raise CommandError("Choose keyboard or a verified native Star Citizen action.")
            c=fresh_command(name,description,category,engine,value,alias,confirm,force)
            if force and not safe_instant(c):raise CommandError("Forced instant is limited to simple, non-risk commands.")
            updated.append(c);byname[name]=c
        else:raise CommandError("Unsupported edit operation.")
    # Compare new/modified phrase owners; pre-existing unrelated duplicates are not altered.
    # Include enabled siblings, and the edited profile even if disabled.
    owners={}
    for sibling,sp in d["config"]["wingmen"].items():
        if sibling==p["name"]: rows=updated
        elif sp.get("disabled"):continue
        else: rows=sp.get("commands") or []
        for c in rows:
            for a in c.get("instant_activation") or []:
                if isinstance(a,str) and normalized(a):owners.setdefault(normalized(a),set()).add((sibling,c["name"]))
    old=owner_map(d)
    for alias,group in owners.items():
        if len(group)>1 and any(n==p["name"] and c in edited for n,c in group) and not group<=set(old.get(alias,[])):
            raise CommandError("Phrase conflict with another command: "+alias[:100])
    return updated

def save_commands(api,payload,restore=False):
    keys={"config_name","profile","expected"}|({"edits"} if not restore else set())
    if not isinstance(payload,dict) or set(payload)!=keys:
        raise CommandError("Invalid command save request.")
    cfg,name=payload["config_name"],payload["profile"]
    d,p,commands=target(api,cfg,name)
    if digest(commands)!=payload["expected"]:
        raise CommandError("Commands changed in Wingman. Reload and review again.")
    if restore:
        backup=load_backup(cfg,name)
        if not backup or backup.get("applied_hash")!=digest(commands):
            raise CommandError("No matching backup; current commands differ from the last saved edit.")
        updated=backup["commands"]
    else:
        native=action_catalog(api,cfg,p) if any(isinstance(e,dict) and e.get("op")=="add" and e.get("engine")=="native" for e in payload.get("edits",[])) else []
        updated=validate_edits(d,p,commands,payload["edits"],native)
    if updated==commands:raise CommandError("No changes to save.")
    # Re-read all profile fields after catalog validation to preserve concurrent character/voice edits.
    d,p,current=target(api,cfg,name)
    if current!=commands:raise CommandError("Commands changed while reviewing. Reload and review again.")
    if not restore:
        updated=validate_edits(d,p,current,payload["edits"],native)
    files=api("/config/wingmen?"+urlencode({"config_name":cfg}))
    matches=[f for f in files if f.get("name")==name and not f.get("is_deleted")]
    if len(matches)!=1:raise CommandError("Could not identify exactly one existing Wingman file.")
    persist_backup({"config_name":cfg,"profile":name,"commands":commands,"applied_hash":digest(updated),"created":time.strftime("%Y-%m-%d %H:%M:%S")})
    new=deepcopy(p);new["commands"]=updated
    api("/config/save-wingman?silent=false&skip_config_validation=false&set_voice_activation_default=false",
        {"config_dir":d["config_dir"],"wingman_file":matches[0],"wingman_config":new})
    _,actual,actual_commands=target(api,cfg,name)
    restored=deepcopy(actual);restored["commands"]=commands
    return {"verified":actual_commands==updated,"other_settings_changed":restored!=p,
            "previous_count":len(commands),"count":len(actual_commands),"can_restore":actual_commands==updated}

# Tested against the installed Core 3.3.5 command inventory. Suggestions are
# generated only for matching existing native actions/keys, not blindly imported.
SC_EXISTING = {
 "Flight Ready": (None, ["Prepare ship for departure"], False, False, "Keep the existing multi-step sequence; readiness is not take-off."),
 "Landing Gear Down": ("v_deploy_landing_system", ["Landing gear down","Deploy landing gear"], False, False, "Explicit deploy; existing SDK/keyboard fallback retained."),
 "Landing Gear Up": ("v_retract_landing_system", ["Retract landing gear"], False, False, "Explicit retract; existing fallback retained."),
 "VToL On": ("v_vtol_on", ["VTOL on","Enable vertical thrust"], False, False, "Explicit VTOL state."),
 "VToL Off": ("v_vtol_off", ["VTOL off","Disable vertical thrust"], False, False, "Explicit VTOL state."),
 "Switch to NAV Mode": ("v_master_mode_set_nav", ["Set nav mode","Switch to navigation mode"], False, False, "Unambiguous master mode."),
 "Switch to SCM Mode": ("v_master_mode_set_scm", ["Set SCM mode","Switch to combat mode"], False, False, "Unambiguous master mode."),
 "Headlights On": ("v_lights_on", ["Headlights on","Ship lights on"], False, False, "Explicit light state."),
 "Headlights Off": ("v_lights_off", ["Headlights off","Ship lights off"], False, False, "Explicit light state."),
 "Main Power On": ("v_power_set_on", ["Main power on"], False, False, "Distinct from flight-ready."),
 "Thrusters On": ("v_power_set_thrusters_on", ["Thrusters on","Enable thrusters"], False, False, "Explicit subsystem power."),
 "Shields On": ("v_power_set_shields_on", ["Shields on","Raise shields"], False, False, "Explicit shield power."),
 "Weapons On": ("v_power_set_weapons_on", ["Weapons power on"], False, False, "Explicit weapon power, never firing."),
 "G-Safe On": ("v_ifcs_gsafe_on", ["Enable G safe","G safe on"], True, False, "Direct native protection enable."),
 "Gravity Compensation On": ("v_ifcs_gravity_compensation_on", ["Enable gravity compensation"], True, False, "Direct native state."),
 "Gravity Compensation Off": ("v_ifcs_gravity_compensation_off", ["Disable gravity compensation"], False, False, "Context-sensitive flight setting; no force."),
 "Proximity Assist On": ("v_ifcs_proximity_assist_on", ["Enable proximity assist"], True, False, "Direct native assistance."),
 "Speed Limiter On": ("v_ifcs_speed_limiter_on", ["Enable speed limiter","Speed limiter on"], True, False, "Direct native speed limiter."),
 "Speed Limiter Off": ("v_ifcs_speed_limiter_off", ["Disable speed limiter","Speed limiter off"], False, False, "No forced removal of speed cap."),
 "Advanced HUD On": ("v_flight_advanced_hud_on", ["Advanced HUD on","Enable advanced HUD"], True, False, "Direct native display setting."),
 "Advanced HUD Off": ("v_flight_advanced_hud_off", ["Advanced HUD off","Disable advanced HUD"], True, False, "Direct native display setting."),
 "Precision Lines On": ("v_weapon_pip_prec_line_on", ["Precision lines on"], True, False, "Direct native HUD setting."),
 "Precision Lines Off": ("v_weapon_pip_prec_line_off", ["Precision lines off"], True, False, "Direct native HUD setting."),
 "Show Lead Pips": ("v_weapon_pip_set_lead", ["Show lead pips"], True, False, "Direct native aiming display."),
 "Show Lag Pips": ("v_weapon_pip_set_lag", ["Show lag pips"], True, False, "Direct native aiming display."),
 "Lock Weapon Gimbals": ("v_weapon_gimbals_state_set_locked", ["Lock weapon gimbals"], False, False, "Explicit gimbal state."),
 "Unlock Weapon Gimbals": ("v_weapon_gimbals_state_set_unlocked", ["Unlock weapon gimbals"], False, False, "Explicit gimbal state."),
 "Ping Area for Resources and Vehicles": ("tab", ["Radar ping","Ping radar"], False, False, "Remove ambiguous single-word scan; keep current key."),
 "Cycle Camera View": ("f4", ["Cycle camera view"], False, False, "Keep existing view cycling; context-sensitive key."),
 "Clear Target": ("alt+t", ["Clear target","Clear selected target"], False, False, "Existing key; no forced action."),
 "Cycle Hostile": ("5", ["Next hostile target"], False, False, "Existing context-dependent target key."),
 "Cycle Attacker": ("4", ["Next attacking target"], False, False, "Existing context-dependent target key."),
 "Launch Countermeasure Decoy": ("h", ["Launch decoy","Deploy countermeasure decoy"], False, False, "Existing in-game key; no forced accidental expenditure."),
 "Launch Countermeasure Noise": ("j", ["Deploy noise countermeasure"], False, False, "Existing in-game key; no forced accidental expenditure."),
 "Toggle Light Amplification": (None, ["Toggle light amplification"], False, False, "Remove misleading 'on' from a toggle."),
 "Autodock": ("n", ["Autodock the ship"], False, True, "Remove ambiguous 'dock'; guarded autopilot macro."),
 "Autoland": ("n", ["Autoland the ship"], False, True, "Guard autopilot activation."),
 "Launch Sequence": (None, [], False, True, "Timed multi-step macro; require confirmation."),
 "Landing Sequence": (None, [], False, True, "Timed multi-step macro; require confirmation."),
 "Jettison Cargo": ("alt+j", [], False, True, "Guard irreversible in-game cargo loss."),
 "Main Power Off": ("v_power_set_off", [], False, True, "Guard complete ship power-off."),
 "Thrusters Off": ("v_power_set_thrusters_off", [], False, True, "Guard engine shutdown."),
 "Open All Doors": ("v_open_all_doors", [], False, True, "Guard opening ship access in an unsafe situation."),
 "Open Jump Gate": (None, [], False, True, "Guard context-dependent mouse macro."),
 "Initiate Quantum Jump": (None, [], False, True, "Guard context-dependent mouse macro."),
}
SC_REMOVE = {
 "Toggle Light Amplification":{"light amplification on"},
 "Ping Area for Resources and Vehicles":{"scan"},
 "Autodock":{"dock"},
}
SC_NEW = [
 ("Close All Doors","v_close_all_doors",["Close all doors","Seal all doors"],False,"Vehicles - Cockpit"),
 ("Lock All Doors","v_lock_all_doors",["Lock all ship doors"],False,"Vehicles - Cockpit"),
 ("Decoupled Mode On","v_ifcs_vector_decoupling_on",["Enable decoupled mode","Decoupled mode on"],False,"Flight - Movement"),
 ("Decoupled Mode Off","v_ifcs_vector_decoupling_off",["Disable decoupled mode","Coupled mode on"],False,"Flight - Movement"),
 ("Light Amplification On","v_light_amplification_on",["Light amplification on","Enable night vision"],True,"Vehicles - Seats and Operator Modes"),
 ("Light Amplification Off","v_light_amplification_off",["Light amplification off","Disable night vision"],True,"Vehicles - Seats and Operator Modes"),
 ("Set Flight Operator Mode","v_set_flight_mode",["Set flight operator mode","Flight operator mode"],True,"Vehicles - Seats and Operator Modes"),
 ("Set Mining Operator Mode","v_set_mining_mode",["Set mining operator mode","Mining operator mode"],True,"Vehicles - Mining"),
 ("Set Salvage Operator Mode","v_set_salvage_mode",["Set salvage operator mode","Salvage operator mode"],True,"Vehicles - Salvage"),
 ("Set Refuel Operator Mode","v_set_refuel_mode",["Set refuel operator mode","Refuel operator mode"],True,"Vehicles - Seats and Operator Modes"),
 ("Set Scan Operator Mode","v_set_scan_mode",["Set scan operator mode"],True,"Vehicles - Scanning"),
 ("Set Guns Operator Mode","v_set_guns_mode",["Set guns operator mode"],False,"Vehicles - Seats and Operator Modes"),
 ("Set Quantum Operator Mode","v_set_quantum_mode",["Set quantum operator mode"],False,"Vehicles - Seats and Operator Modes"),
 ("Recenter VR Headset","hmd_recenter",["Recenter VR headset","Recenter virtual reality"],True,"Voip, Foip and Head Tracking"),
 ("Open Star Map","v_starmap",["Open star map","Show star map"],True,"Vehicle - Mobiglas"),
 ("Wipe Visor","visor_wipe",["Wipe visor","Clean visor"],True,"On Foot - All"),
]

def recommend(api,cfg,profile):
    d,p,commands=target(api,cfg,profile)
    if cfg.casefold()!="star citizen" or len(commands)<20:
        raise CommandError("The curated VR plan is for a Star Citizen cockpit profile. Use the individual editor for other games.")
    native=action_catalog(api,cfg,p);catalogue={a["action_name"]:a for a in native}
    names={c["name"]:c for c in commands}
    categories={c["name"]:c["id"] for c in p.get("command_categories") or []}
    edits=[]; reasons={}; skipped=[]
    for name,(expected,extra,force,confirm,reason) in SC_EXISTING.items():
        c=names.get(name)
        if not c or c.get("is_system_command"):continue
        if expected:
            acts=c.get("actions") or []
            candidates=[(a.get("sc_action") or {}).get("action_name") for a in acts]+[(a.get("keyboard") or {}).get("hotkey") for a in acts]
            if expected not in candidates:
                skipped.append(name+": action differs from the inspected binding");continue
        current=c.get("instant_activation") or []
        aliases=[]; seen=set()
        for alias in current+extra:
            if isinstance(alias,str) and normalized(alias) not in seen and normalized(alias) not in SC_REMOVE.get(name,set()):
                aliases.append(alias);seen.add(normalized(alias))
        force=bool(force and safe_instant(c) and not confirm)
        confirm=bool(confirm or c.get("confirm"))
        if confirm:force=False
        if aliases!=current or force!=bool(c.get("force_instant_activation")) or confirm!=bool(c.get("confirm")):
            edits.append({"op":"edit","name":name,"phrases":aliases,"force":force,"confirm":confirm})
            reasons[name]=reason
    used={a["sc_action"]["action_name"] for c in commands for a in c.get("actions") or [] if isinstance(a.get("sc_action"),dict)}
    for name,action,alias,force,category in SC_NEW:
        if name in names or action in used:continue
        if action not in catalogue or catalogue[action]["asks_first"]:
            skipped.append(name+": SDK action unavailable");continue
        edits.append({"op":"add","name":name,"phrases":alias,"force":force,"confirm":False,
                      "engine":"native","value":action,"description":"Request "+name.lower()+" through the installed Star Citizen SDK action. Report execution only when confirmed by Wingman.","category_id":categories.get(category)})
        reasons[name]="New state-specific native action, no guessed keyboard binding."
    # Remove newly suggested phrases that conflict with another command in an enabled profile.
    # Validate the full plan together after edits, including removal of ambiguous aliases.
    adjusted=deepcopy(edits)
    existing_owners=owner_map(d)
    edit_names={e["name"] for e in adjusted}
    for e in adjusted:
        original=names.get(e["name"],{}).get("instant_activation") or []
        drop=[]
        for alias in e["phrases"]:
            group=existing_owners.get(normalized(alias),[])
            conflict=False
            for owner,command in group:
                if (owner,command)==(profile,e["name"]):continue
                other=next((x for x in adjusted if owner==profile and x["name"]==command),None)
                if other is not None and normalized(alias) not in {normalized(a) for a in other["phrases"]}:continue
                if normalized(alias) not in {normalized(a) for a in original}:conflict=True
            if conflict:drop.append(alias)
        if drop:
            e["phrases"]=[a for a in e["phrases"] if a not in drop]
            skipped.extend(e["name"]+": conflicting phrase omitted ("+a+")" for a in drop)
            if not e["phrases"]:e["force"]=False
    adjusted=[e for e in adjusted if e["op"]!="add" or e["phrases"]]
    validate_edits(d,p,commands,adjusted,native) if adjusted else None
    return {"expected":digest(commands),"edits":adjusted,"reasons":reasons,"skipped":skipped}
