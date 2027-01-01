"""Read installed skill metadata and edit only existing character backstories."""
from copy import deepcopy
from urllib.parse import urlencode

class InvalidEdit(ValueError):
    """Controlled message safe to return to the local user."""

MAX_BACKSTORY = 16000

def read_characters(api):
    data = api("/config")
    profiles = []
    for name, p in data["config"]["wingmen"].items():
        prompts = p.get("prompts")
        if not isinstance(prompts, dict):
            continue
        backstory = prompts.get("backstory")
        system = prompts.get("system_prompt")
        if backstory is not None and not isinstance(backstory, str):
            continue
        profiles.append({"name":name, "enabled":not bool(p.get("disabled")),
                         "backstory":backstory, "system_prompt":system if isinstance(system,str) else ""})
    return {"config_name":data["config_dir"]["name"],"profiles":profiles}

def change_backstory(api, payload):
    if not isinstance(payload,dict) or set(payload)!={"profile","config_name","expected","backstory"}:
        raise InvalidEdit("Invalid character request.")
    name, cfgname, expected, new = (payload[k] for k in ("profile","config_name","expected","backstory"))
    if not isinstance(name,str) or not isinstance(cfgname,str) or (expected is not None and not isinstance(expected,str)):
        raise InvalidEdit("Invalid character request.")
    if new is not None and (not isinstance(new,str) or len(new)>MAX_BACKSTORY):
        raise InvalidEdit("Backstory must be text of at most 16,000 characters.")
    if new == expected:
        raise InvalidEdit("The backstory has not changed.")
    data = api("/config")
    directory = data["config_dir"]
    if directory["name"]!=cfgname or directory.get("is_deleted"):
        raise InvalidEdit("The active configuration changed; reload characters.")
    original = data["config"]["wingmen"].get(name)
    if not isinstance(original,dict) or original.get("name")!=name or not isinstance(original.get("prompts"),dict):
        raise InvalidEdit("Select an existing Wingman profile.")
    if original["prompts"].get("backstory")!=expected:
        raise InvalidEdit("Backstory changed in Wingman; reload and review before saving.")
    files = api("/config/wingmen?"+urlencode({"config_name":cfgname}))
    matches = [f for f in files if f.get("name")==name and not f.get("is_deleted")]
    if len(matches)!=1:
        raise InvalidEdit("Could not identify one existing profile file.")
    updated = deepcopy(original)
    updated["prompts"]["backstory"] = new
    api("/config/save-wingman?silent=false&skip_config_validation=false&set_voice_activation_default=false",
        {"config_dir":directory,"wingman_file":matches[0],"wingman_config":updated})
    actual_data = api("/config")
    if actual_data["config_dir"]["name"]!=cfgname:
        raise InvalidEdit("The active configuration changed during the save; verify manually.")
    actual = actual_data["config"]["wingmen"][name]
    result = actual["prompts"].get("backstory")
    restored = deepcopy(actual)
    if "backstory" in original["prompts"]:
        restored["prompts"]["backstory"] = original["prompts"]["backstory"]
    else:
        restored["prompts"].pop("backstory",None)
    return {"verified":result==new,"other_settings_changed":restored!=original,
            "backstory":result,"previous":expected}

def txt(value, limit=12000):
    if isinstance(value,str):
        return value[:limit]
    if isinstance(value,dict):
        for k in ("en","en-US","en_US","en-GB","en_GB"):
            if isinstance(value.get(k),str):
                return value[k][:limit]
        return next((v[:limit] for v in value.values() if isinstance(v,str)),"")
    return ""

def strings(value):
    return [x[:250] for x in value if isinstance(x,str)][:100] if isinstance(value,list) else []

def metadata(s, enabled):
    c = s.get("config") or {}
    if not isinstance(c,dict):
        c = {}
    props = c.get("custom_properties") or []
    tools = s.get("tools") or []
    return {"name":txt(s.get("name"),250),"display_name":txt(c.get("display_name"),250),
            "folder":txt(s.get("folder_name"),250),"custom":bool(s.get("is_custom")),
            "local":bool(s.get("is_local")),"enabled":enabled,
            "description":txt(c.get("description")),"prompt":txt(c.get("prompt")),
            "author":txt(c.get("author"),250),"version":txt(str(c.get("version") or ""),100),
            "tags":strings(c.get("tags")), "requires":strings(c.get("requires")),
            "tools":[{"name":txt(t.get("name"),250),"description":txt(t.get("description"))}
                     for t in tools[:200] if isinstance(t,dict)] if isinstance(tools,list) else [],
            # No property values or full config payloads are returned.
            "properties":[{"id":txt(p.get("id"),250),"name":txt(p.get("name"),250),
                           "hint":txt(p.get("hint"),2000),"type":txt(p.get("property_type"),250)}
                          for p in props[:100] if isinstance(p,dict)] if isinstance(props,list) else []}

def read_catalog(api):
    data = api("/config")
    cfgname = data["config_dir"]["name"]
    profiles = list(data["config"]["wingmen"])
    available = api("/available-skills")
    enabled_by = {}
    for profile in profiles:
        records = api("/wingman-skills?"+urlencode({"config_name":cfgname,"wingman_name":profile}))
        enabled_by[profile] = {r["skill"]["name"]:bool(r["is_enabled"]) for r in records
                               if isinstance(r,dict) and isinstance(r.get("skill"),dict)
                               and isinstance(r["skill"].get("name"),str) and "is_enabled" in r}
    if api("/config")["config_dir"]["name"] != cfgname:
        raise InvalidEdit("The active configuration changed; reload skills.")
    return {"config_name":cfgname,"profiles":profiles,
            "skills":[metadata(s,{p:enabled_by[p].get(s.get("name")) for p in profiles})
                      for s in available if isinstance(s,dict) and isinstance(s.get("name"),str)]}
