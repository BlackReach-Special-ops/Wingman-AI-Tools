"""Catalog-based voice selection and one-off playback through Wingman Core.
Only documented providers are accepted; no arbitrary URLs, models or credentials.
"""
from copy import deepcopy
from urllib.parse import urlencode

class StudioError(ValueError):
    """A controlled user-visible error."""

CATALOG = {
    "pocket": "/voices/pocket-tts",
    "inworld": "/voices/inworld/wingman-pro",
    "azure": "/voices/azure/wingman-pro",
}
PREVIEW = {
    "pocket": "/voices/preview/pocket-tts",
    "inworld": "/voices/preview/wingman-pro/inworld",
    "azure": "/voices/preview/wingman-pro/azure",
}
PATHS = {
    "engine": ("features","tts_provider"),
    "cloud": ("wingman_pro","tts_provider"),
    "pocket_voice": ("pocket_tts","voice"),
    "pocket_stream": ("pocket_tts","output_streaming"),
    "inworld_voice": ("inworld","voice_id"),
    "inworld_stream": ("inworld","output_streaming"),
    "azure_voice": ("wingman_pro","azure","voice"),
    "azure_stream": ("wingman_pro","azure","output_streaming"),
}
UNDO = {}  # only changed voice field values, no full profiles or credentials

def get(p,path):
    for k in path:
        p=p[k]
    return p

def put(p,path,value):
    for k in path[:-1]:
        p=p[k]
    p[path[-1]]=value

def view(p):
    return {k:get(p,v) for k,v in PATHS.items()}

def clean_voice(v):
    if not isinstance(v,dict) or not isinstance(v.get("id"),str) or not v["id"]:
        return None
    def st(k,lim):
        return v[k][:lim] if isinstance(v.get(k),str) else ""
    languages=v.get("languages")
    return {"id":v["id"],"name":st("name",250) or v["id"],"description":st("description",3000),
            "gender":st("gender",50),"locale":st("locale",80),
            "languages":[x[:80] for x in languages if isinstance(x,str)] if isinstance(languages,list) else [],
            "locked":v.get("locked") is not False,"clone_state":st("clone_state",80)}

def catalog(api,engine):
    if engine not in CATALOG:
        raise StudioError("Select a supported voice engine.")
    rows=api(CATALOG[engine])
    if not isinstance(rows,list):
        raise StudioError("Voice catalogue unavailable.")
    return [x for v in rows if (x:=clean_voice(v)) is not None]

def models(api):
    data=api("/models/wingman-pro/tts")
    return [{"id":m["id"],"name":m.get("name",""),"provider":m.get("provider",""),
             "available":m.get("available") is True,"usage_factor":m.get("usage_factor")}
            for m in data.get("models",[]) if isinstance(m,dict) and isinstance(m.get("id"),str)]

def read_studio(api):
    data=api("/config")
    profiles=[]
    for name,p in data["config"]["wingmen"].items():
        if p.get("disabled"): continue
        try:
            state=view(p)
        except (KeyError,TypeError):
            continue
        if state["engine"] not in ("pocket_tts","wingman_pro"):
            continue
        if state["cloud"] not in ("inworld","azure"):
            continue
        profiles.append({"name":name,"default":bool(p.get("is_voice_activation_default")),
                         "state":state,"inworld_model":p["inworld"]["model_id"],
                         "can_undo":(data["config_dir"]["name"],name) in UNDO})
    result={"profiles":profiles,"config_name":data["config_dir"]["name"],"catalogues":{},"models":[],"errors":[]}
    for engine in CATALOG:
        try: result["catalogues"][engine]=catalog(api,engine)
        except Exception:
            result["catalogues"][engine]=[]
            result["errors"].append(engine+" catalogue unavailable")
    try: result["models"]=models(api)
    except Exception: result["errors"].append("Subscription model information unavailable")
    if api("/config")["config_dir"]["name"]!=result["config_name"]:
        raise StudioError("The active configuration changed. Reload voices.")
    return result

def identify(api,payload):
    name,cfg=payload.get("profile"),payload.get("config_name")
    if not isinstance(name,str) or not isinstance(cfg,str):
        raise StudioError("Select a current Wingman profile.")
    d=api("/config"); directory=d["config_dir"]
    if directory["name"]!=cfg or directory.get("is_deleted"):
        raise StudioError("The active configuration changed. Reload voices.")
    p=d["config"]["wingmen"].get(name)
    if not isinstance(p,dict) or p.get("disabled") or p.get("name")!=name:
        raise StudioError("Select a current enabled Wingman profile.")
    return directory,p

def validated_voice(api,p,engine,voice):
    if engine not in CATALOG or not isinstance(voice,str) or not 0<len(voice)<=250:
        raise StudioError("Select a supported voice from the live catalogue.")
    matches=[v for v in catalog(api,engine) if v["id"]==voice and not v["locked"]]
    if not matches:
        raise StudioError("That voice is locked or no longer in the catalogue. Reload voices.")
    if engine!="pocket":
        model_id="azure-neural" if engine=="azure" else p["inworld"]["model_id"]
        if not any(m["id"]==model_id and m["provider"]==engine and m["available"] for m in models(api)):
            raise StudioError("The selected subscription engine/model is not available. Check Wingman.")
    return voice

def choose(api,payload):
    if not isinstance(payload,dict):
        raise StudioError("Invalid voice request.")
    action=payload.get("action")
    expected_keys={"action","profile","config_name","expected"}
    if action=="choose": expected_keys|={"engine","voice","streaming"}
    elif action!="undo": raise StudioError("Invalid voice action.")
    if set(payload)!=expected_keys or not isinstance(payload["expected"],dict):
        raise StudioError("Invalid voice request.")
    directory,p=identify(api,payload)
    state=view(p); key=(directory["name"],p["name"])
    if state!=payload["expected"]:
        raise StudioError("Voice settings changed in Wingman. Reload voices before saving.")
    if action=="choose":
        engine=payload["engine"]; voice=validated_voice(api,p,engine,payload["voice"])
        if type(payload["streaming"]) is not bool:
            raise StudioError("Invalid streaming selection.")
        edits={"engine":"pocket_tts" if engine=="pocket" else "wingman_pro",
               engine+"_voice":voice,engine+"_stream":payload["streaming"]}
        if engine!="pocket": edits["cloud"]=engine
        edits={k:v for k,v in edits.items() if state[k]!=v}
        if not edits:
            raise StudioError("The selected voice and streaming settings are already active.")
    else:
        prior=UNDO.get(key)
        if not prior or any(state[k]!=v for k,v in prior["applied"].items()):
            raise StudioError("No safe previous voice to restore. Reload and choose a voice instead.")
        edits=prior["previous"]
    # Catalog calls may take time: fetch the latest profile again before writing.
    directory,p=identify(api,payload)
    if view(p)!=state:
        raise StudioError("Voice settings changed while selecting a voice. Reload voices.")
    files=api("/config/wingmen?"+urlencode({"config_name":directory["name"]}))
    matches=[f for f in files if f.get("name")==p["name"] and not f.get("is_deleted")]
    if len(matches)!=1:
        raise StudioError("Could not identify one existing Wingman file.")
    updated=deepcopy(p)
    for k,v in edits.items(): put(updated,PATHS[k],v)
    api("/config/save-wingman?silent=false&skip_config_validation=false&set_voice_activation_default=false",
        {"config_dir":directory,"wingman_file":matches[0],"wingman_config":updated})
    _,actual=identify(api,payload)
    result=view(actual)
    verified=all(result[k]==v for k,v in edits.items())
    restored=deepcopy(actual)
    for k in edits: put(restored,PATHS[k],state[k])
    if verified:
        if action=="choose":
            UNDO[key]={"previous":{k:state[k] for k in edits},"applied":edits}
        else: UNDO.pop(key,None)
    return {"verified":verified,"other_settings_changed":restored!=p,"state":result,
            "can_undo":key in UNDO}

def preview(api,payload):
    if not isinstance(payload,dict) or set(payload)!={"profile","config_name","engine","voice","text","effects"}:
        raise StudioError("Invalid preview request.")
    _,p=identify(api,payload)
    engine=payload["engine"]
    text=payload["text"]
    if not isinstance(text,str) or not 0<len(text.strip())<=300 or type(payload["effects"]) is not bool:
        raise StudioError("Enter a test passage of 1–300 characters.")
    if len(text)>300:
        raise StudioError("Enter a test passage of 1–300 characters.")
    voice=validated_voice(api,p,engine,payload["voice"])
    if engine=="pocket":
        config=deepcopy(p["pocket_tts"]); config["voice"]=voice
    elif engine=="azure":
        config=deepcopy(p["wingman_pro"]["azure"]); config["voice"]=voice
    else:
        config=deepcopy(p["inworld"]); config["voice_id"]=voice
    config["output_streaming"]=False
    sound=deepcopy(p["sound"])
    sound["play_beep"]=False; sound["play_beep_apollo"]=False
    if not payload["effects"]: sound["effects"]=[]
    # Never save the profile for a preview. Text goes only through the
    # documented provider endpoint; it may consume subscription usage.
    api(PREVIEW[engine]+"?"+urlencode({"text":text,"as_written":"true"}),
        {"config":config,"sound_config":sound})
    return {"accepted":True,"message":"Wingman accepted the playback request. Listen on the configured output device; your profile has not changed."}
