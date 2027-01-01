"""Narrow per-Wingman voice edits through documented Core endpoints."""
from copy import deepcopy
from urllib.parse import urlencode

CHOICES = {
    "pocket_streaming": ("Pocket TTS streaming", (True, False)),
    "ai_effect": ("AI sound effect", (True, False)),
    "tts_provider": ("Speech engine", ("pocket_tts", "wingman_pro")),
}

def view(profile):
    return {
        "pocket_streaming": profile["pocket_tts"]["output_streaming"],
        "ai_effect": "AI" in profile["sound"]["effects"],
        "tts_provider": profile["features"]["tts_provider"],
    }

def read_profiles(api):
    data=api("/config")
    directory=data["config_dir"]
    profiles=[]
    for name, p in data["config"]["wingmen"].items():
        if p.get("disabled"):
            continue
        try:
            fields=view(p)
        except (KeyError,TypeError):
            continue
        profiles.append({"name":name,"default":bool(p.get("is_voice_activation_default")),
                         "values":fields, "voice":p.get("pocket_tts",{}).get("voice",""),
                         "effects":p.get("sound",{}).get("effects",[]),
                         "cloud_provider":p.get("wingman_pro",{}).get("tts_provider","")})
    return {"config_name":directory["name"],"profiles":profiles}

def change_profile(api, payload):
    if not isinstance(payload,dict) or set(payload)!={"config_name","profile","changes","expected"}:
        raise ValueError("Invalid profile request.")
    name, cfgname, changes, expected=(payload[k] for k in ("profile","config_name","changes","expected"))
    if not isinstance(name,str) or not isinstance(cfgname,str) or not isinstance(changes,dict) or not isinstance(expected,dict) or not changes or set(changes)!=set(expected):
        raise ValueError("Invalid profile request.")
    for k,v in changes.items():
        if k not in CHOICES or any(type(x) is not type(CHOICES[k][1][0]) or x not in CHOICES[k][1] for x in (v,expected[k])):
            raise ValueError("Unsupported voice setting or invalid value.")
    data=api("/config")
    directory=data["config_dir"]
    if directory["name"]!=cfgname or directory["is_deleted"]:
        raise ValueError("The active game configuration changed; refresh before saving.")
    original=data["config"]["wingmen"].get(name)
    if not isinstance(original,dict) or original.get("name")!=name or original.get("disabled"):
        raise ValueError("Choose a currently enabled profile.")
    if any(view(original)[k]!=v for k,v in expected.items()):
        raise ValueError("Voice settings changed since the page was loaded; refresh before saving.")
    files=api("/config/wingmen?"+urlencode({"config_name":cfgname}))
    matches=[f for f in files if f.get("name")==name and not f.get("is_deleted")]
    if len(matches)!=1:
        raise ValueError("Could not identify one existing profile file.")
    updated=deepcopy(original)
    if "pocket_streaming" in changes:
        updated["pocket_tts"]["output_streaming"]=changes["pocket_streaming"]
    if "ai_effect" in changes:
        effects=updated["sound"]["effects"]
        updated["sound"]["effects"]=[e for e in effects if e!="AI"]+(["AI"] if changes["ai_effect"] else [])
    if "tts_provider" in changes:
        updated["features"]["tts_provider"]=changes["tts_provider"]
    # Server receives its own current directory and file identities, never browser paths.
    # Use complete existing config to preserve commands, skill/MCP discovery, and memory.
    api("/config/save-wingman?silent=false&skip_config_validation=false&set_voice_activation_default=false",
        {"config_dir":directory,"wingman_file":matches[0],"wingman_config":updated})
    actual_data=api("/config")
    if actual_data["config_dir"]["name"]!=cfgname:
        raise ValueError("Configuration changed during the save; verify manually.")
    actual=actual_data["config"]["wingmen"][name]
    result={k:view(actual)[k] for k in changes}
    restored=deepcopy(actual)
    if "pocket_streaming" in changes:
        restored["pocket_tts"]["output_streaming"]=original["pocket_tts"]["output_streaming"]
    if "ai_effect" in changes:
        restored["sound"]["effects"]=original["sound"]["effects"]
    if "tts_provider" in changes:
        restored["features"]["tts_provider"]=original["features"]["tts_provider"]
    return {"verified":result==changes,"other_settings_changed":restored!=original,
            "values":result,"previous":expected}
