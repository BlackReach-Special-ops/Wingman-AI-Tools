"""Local-only Wingman AI settings bridge. Python 3 standard library only."""
import copy
import json
import secrets
import sys
import urllib.request
import urllib.error
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock, Thread
import skill_staging
import voice_profiles
import character_skills
import voice_studio
import command_studio
from urllib.parse import urlsplit, parse_qs

UPSTREAM = "http://127.0.0.1:49111"
ADDRESS = "127.0.0.1"
PORT = 49112
ORIGIN = f"http://{ADDRESS}:{PORT}"
TOKEN = secrets.token_urlsafe(32)
LOCK = Lock()
LIMIT = 32768
SKILL_LIMIT = 128000
# Only explicitly verified, non-security-sensitive settings are writable.
FIELDS = {
    "filler_responses": ("Filler responses", bool, None, None),
    "voice_activation.enabled": ("Voice activation", bool, None, None),
    "voice_activation.sensitivity": ("Microphone sensitivity", float, 0, 1),
    "voice_activation.end_pause_ms": ("End-of-speech pause (ms)", int, 100, 2000),
    "voice_activation.listen_while_speaking": ("Listen while speaking", bool, None, None),
    "decision_model.enabled": ("Fast decision model", bool, None, None),
}

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

def api(path, data=None):
    body = None if data is None else json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
    req = urllib.request.Request(UPSTREAM + path, data=body, headers={"Accept": "application/json", **({"Content-Type": "application/json"} if body is not None else {})})
    is_preview = path.startswith("/voices/preview/")
    with OPENER.open(req, timeout=45 if is_preview else 15) as response:
        raw = response.read(4 * 1024 * 1024 + 1)
        if is_preview and not raw.strip():
            return None
        return json.loads(raw)

def get_value(obj, path):
    for part in path.split("."):
        obj = obj[part]
    return obj

def set_value(obj, path, val):
    parts = path.split(".")
    for part in parts[:-1]:
        obj = obj[part]
    obj[parts[-1]] = val

def valid(path, value):
    _, typ, low, high = FIELDS[path]
    if typ is bool:
        return type(value) is bool
    if typ is int:
        return type(value) is int and low <= value <= high
    return type(value) in (float, int) and low <= value <= high

def choices(settings):
    result = {}
    for path in FIELDS:
        try:
            val = get_value(settings, path)
            if valid(path, val):
                result[path] = val
        except (KeyError, TypeError):
            pass
    return result

def safe_device(device):
    if device is None:
        return "Windows default"
    if type(device) is int:
        return f"Device index {device}"
    if isinstance(device, dict):
        return str(device.get("name", "Selected device"))[:160]
    return "Configured"

def state():
    settings = api("/settings")
    schema = api("/openapi.json")
    result = {
        "version": schema.get("info", {}).get("version", "Unknown"),
        "values": choices(settings),
        "definitions": {k: {"label": v[0], "type": "boolean" if v[1] is bool else "number", "min": v[2], "max": v[3], "step": 1 if v[1] is int else 0.05} for k, v in FIELDS.items()},
        "summary": {
            "Speech recognition": settings.get("stt", {}).get("provider", "Unknown"),
            "Input": safe_device((settings.get("audio") or {}).get("input")),
            "Output": safe_device((settings.get("audio") or {}).get("output")),
            "Decision provider": settings.get("decision_model", {}).get("provider", "Unknown"),
            "Local AI backend": settings.get("llama_cpp", {}).get("gpu_backend", "Unknown"),
        },
        "profiles": [],
        "diagnostics": {},
    }
    try:
        config = api("/config").get("config", {})
        for name, prof in (config.get("wingmen") or {}).items():
            voice_config=prof.get("pocket_tts",{})
            voice=voice_config.get("voice","")
            streaming=voice_config.get("output_streaming")
            if prof.get("features",{}).get("tts_provider")=="wingman_pro":
                if prof.get("wingman_pro",{}).get("tts_provider")=="azure":
                    voice_config=prof.get("wingman_pro",{}).get("azure",{})
                    voice=voice_config.get("voice","")
                else:
                    voice_config=prof.get("inworld",{})
                    voice=voice_config.get("voice_id","")
                streaming=voice_config.get("output_streaming")
            result["profiles"].append({
                "name": str(name)[:100],
                "enabled": not prof.get("disabled", False),
                "default": bool(prof.get("is_voice_activation_default")),
                "conversation": prof.get("features", {}).get("conversation_provider", "Unknown"),
                "tts": prof.get("features", {}).get("tts_provider", "Unknown"),
                "voice": voice,
                "streaming": streaming,
            })
    except (OSError, ValueError, KeyError, TypeError):
        result["diagnostics"]["Profiles"] = "Unavailable"
    for title, path, keys in [
        ("Microphone", "/voice-activation/status", ["state", "listening", "muted", "playing"]),
        ("Pocket TTS", "/pocket_tts/status", ["model_loaded", "is_loading", "model"]),
        ("Local AI", "/settings/local-ai/status", ["is_ready", "gpu_backend", "cuda_available"]),
        ("HUD", "/hud/profiles", ["hud_available"]),
        ("Star Citizen telemetry", "/sc-telemetry/status", ["state"]),
    ]:
        try:
            raw = api(path)
            result["diagnostics"][title] = {k: raw[k] for k in keys if k in raw and isinstance(raw[k], (bool, int, float, str))}
        except (OSError, ValueError, KeyError, TypeError):
            result["diagnostics"][title] = "Unavailable"
    return result

def apply_changes(payload):
    if not isinstance(payload, dict) or set(payload) != {"changes", "expected"}:
        raise ValueError("Invalid request.")
    changes, expected = payload["changes"], payload["expected"]
    if not isinstance(changes, dict) or not isinstance(expected, dict) or not changes or set(changes) != set(expected):
        raise ValueError("Select at least one setting.")
    if any(k not in FIELDS or not valid(k, v) or not valid(k, expected[k]) for k, v in changes.items()):
        raise ValueError("Unsupported setting or invalid value.")
    with LOCK:
        original = api("/settings")
        for key, val in expected.items():
            if get_value(original, key) != val:
                raise ValueError("Wingman settings changed since the page was loaded. Refresh before saving.")
        updated = copy.deepcopy(original)
        for key, val in changes.items():
            set_value(updated, key, val)
        api("/settings", updated)
        actual = api("/settings")
        result = {key: get_value(actual, key) for key in changes}
        unchanged = copy.deepcopy(actual)
        for key in changes:
            set_value(unchanged, key, get_value(original, key))
        return {"verified": result == changes, "values": result,
                "other_settings_changed": unchanged != original,
                "previous": expected}

HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Wingman Settings Bridge</title><style>
:root{color-scheme:dark;font-family:system-ui,sans-serif;background:#111820;color:#e8eef4}
body{max-width:960px;margin:auto;padding:24px}h1{font-size:1.75rem;margin:0}h2{font-size:1.12rem;margin:0 0 14px}p{color:#b9c7d3}
header{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:22px;flex-wrap:wrap}
section{background:#1b2631;border:1px solid #334552;border-radius:12px;padding:18px;margin-bottom:15px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:15px}.field{display:flex;justify-content:space-between;align-items:center;padding:11px 0;gap:14px;border-bottom:1px solid #344250}
.field:last-child{border-bottom:0}button{background:#4bb8a8;color:#091819;font-weight:700;border:0;border-radius:7px;padding:10px 16px;cursor:pointer}button.secondary{background:#364958;color:#edf3f8}button:disabled{opacity:.45;cursor:default}input[type=number]{max-width:100px;padding:8px;background:#101820;border:1px solid #567085;border-radius:5px;color:inherit}input[type=checkbox]{width:20px;height:20px;accent-color:#4bb8a8}dl{margin:0}dt{color:#aebecb}dd{margin:0 0 10px;font-weight:550}table{width:100%;border-collapse:collapse;text-align:left}td,th{padding:8px;border-bottom:1px solid #344250}th{color:#adc0d0;font-size:.8rem}.scroll{overflow-x:auto}.actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:18px}#status{min-height:24px;white-space:pre-wrap}.diag{white-space:pre-wrap;font-size:.88rem}.badge{color:#8be2cb}small{color:#b3bfc9}.skilllabel{display:block;margin:12px 0;color:#d1dfe8}.skilllabel textarea,.skilllabel input,.skilllabel select{display:block;width:100%;box-sizing:border-box;margin-top:6px;background:#101820;color:#e8eef4;border:1px solid #567085;border-radius:5px;padding:10px;font-family:monospace}.skilllabel textarea{resize:vertical}#stagestatus{white-space:pre-wrap}@media(max-width:650px){.grid{grid-template-columns:1fr}body{padding:14px}}
[hidden]{display:none!important}
</style></head><body>
<header><div><h1>Wingman Settings Bridge · v0.6</h1><p id="version">Connecting to Wingman Core…</p></div><button id="refresh" class="secondary">Refresh</button></header>
<section><h2>Voice and responsiveness</h2><div id="fields"></div><div class="actions"><button id="apply" disabled>Apply selected changes</button><button id="undo" class="secondary" disabled>Restore previous values</button></div><p id="status" role="status" aria-live="polite"></p><small>Only changed, supported settings are saved. All other settings are retained from the current Wingman configuration.</small></section>
<div class="grid"><section><h2>Current setup</h2><dl id="summary"></dl></section><section><h2>Diagnostics</h2><dl id="diagnostics"></dl></section></div>
<section><h2>Wingmen (read-only)</h2><div class="scroll"><table><thead><tr><th>Profile</th><th>Status</th><th>Conversation</th><th>Voice engine</th><th>Voice / streaming</th></tr></thead><tbody id="profiles"></tbody></table></div></section>
<section><h2>Profile voice diagnostics</h2>
<p>Change one variable at a time on an enabled Wingman. Cloud speech uses your existing Wingman plan and voice selection.</p>
<label class="skilllabel">Wingman<select id="voiceprofile"></select></label>
<div id="voicefields"></div>
<div class="actions"><button id="voiceapply" disabled>Apply profile voice changes</button><button id="voiceundo" class="secondary" disabled>Restore previous profile values</button><button id="voicerefresh" class="secondary">Refresh profile voice settings</button></div>
<p id="voicestatus" role="status" aria-live="polite"></p>
</section>
<section><h2>Game command workshop</h2>
<p>Inspect and optimise Wingman commands for any installed game configuration. Nothing here sends inputs or changes the game's own keyboard or HOSAS bindings. Verify new keyboard shortcuts in the game first.</p>
<div class="actions"><button class="secondary" id="cmdLoad">Load installed games</button></div>
<div class="grid"><label class="skilllabel">Game configuration<select id="cmdConfig" disabled></select></label><label class="skilllabel">Wingman profile<select id="cmdProfile" disabled></select></label></div>
<p id="cmdSummary"></p>
<div class="actions"><button class="secondary" id="cmdReload" disabled>Reload command inventory</button><button id="cmdPlan" disabled>Review Star Citizen VR recommendations</button><button class="secondary" id="cmdNew" disabled>New command</button></div>
<label class="skilllabel">Search name, category, phrase or action<input type="text" id="cmdSearch" placeholder="Landing gear, flight mode, headset…" disabled></label>
<div class="scroll"><table><thead><tr><th>Command</th><th>Actions</th><th>Instant phrases</th><th>Flags</th></tr></thead><tbody id="cmdList"></tbody></table></div>
<details id="cmdConflicts"><summary>Shared keyboard shortcuts and phrase conflicts</summary><div id="cmdConflictList"></div><small>Shared physical keys may be intentional across game contexts or SDK fallbacks; they are not automatically changed.</small></details>
<div id="cmdEditor" hidden>
<h3 id="cmdEditorTitle">Edit command</h3>
<label class="skilllabel">Command name<input id="cmdName" type="text" maxlength="100"></label>
<label class="skilllabel">Instant activation phrases (one per line)<textarea id="cmdAliases" rows="4" maxlength="1250"></textarea></label>
<label class="skilllabel"><span><input type="checkbox" id="cmdForce"> Force instant activation — only use explicit, low-risk phrases</span></label>
<label class="skilllabel"><span><input type="checkbox" id="cmdConfirm"> Require confirmation before executing</span></label>
<div id="cmdNewFields" hidden>
<label class="skilllabel">Action type<select id="cmdEngine"><option value="keyboard">Keyboard shortcut</option><option value="native">Verified Star Citizen SDK action</option></select></label>
<label class="skilllabel" id="cmdNativeLabel" hidden>Native SDK action<select id="cmdNative"></select></label>
<label class="skilllabel">Description<textarea id="cmdDescription" rows="2" maxlength="500"></textarea></label>
<label class="skilllabel">Category<select id="cmdCategory"></select></label>
</div>
<label class="skilllabel" id="cmdKeyLabel">Keyboard shortcut (e.g. alt+n)<input id="cmdKey" type="text" maxlength="60"></label>
<p id="cmdEditorHint"></p>
<div class="actions"><button id="cmdStage">Stage command change</button><button class="secondary" id="cmdCancel">Cancel edit</button></div>
</div>
<h3>Review staged changes</h3>
<div class="actions"><button class="secondary" id="cmdSelectAll" disabled>Select all</button><button class="secondary" id="cmdClear" disabled>Clear staged changes</button></div>
<p id="cmdReviewCount"></p><div id="cmdReview"></div>
<div class="actions"><button id="cmdApply" disabled>Apply selected command changes</button><button class="secondary" id="cmdUndo" disabled>Restore previous command list</button></div>
<p id="cmdStatus" role="status" aria-live="polite"></p>
<small>Only the selected Wingman command list is changed. Previous commands are backed up locally before saving. Complex macros and system commands are protected from action rewrites. New native actions are taken from Wingman's live SDK catalogue. Actual in-game response speed and game key mapping require testing.</small>
</section>
<section><h2>Voice studio</h2>
<p>Search your live local and subscription catalogues, audition a passage without changing the profile, or apply a new default voice. Cloud previews use your subscription allowance.</p>
<div class="actions"><button class="secondary" id="studioLoad">Load / refresh voice catalogues</button></div>
<div class="grid">
<label class="skilllabel">Wingman<select id="studioProfile" disabled></select></label>
<label class="skilllabel">Voice engine<select id="studioEngine" disabled><option value="pocket">Local Pocket TTS</option><option value="inworld">Wingman Inworld</option><option value="azure">Wingman Azure Neural</option></select></label>
</div>
<p id="studioCurrent"></p>
<div class="grid">
<label class="skilllabel">Search voice names, accents and descriptions<input type="text" id="studioSearch" placeholder="British, deep, witty, authoritative…" disabled></label>
<label class="skilllabel">Language<select id="studioLanguage" disabled><option value="en">English-capable</option><option value="all">All languages</option></select></label>
</div>
<label class="skilllabel">Voice<select id="studioVoice" disabled></select></label>
<p id="studioCount"></p><p id="studioDescription"></p>
<label class="skilllabel">Test passage<select id="studioSample"><option value="banter">Ship AI — banter</option><option value="alert">Shipboard alert</option><option value="radio">Radio transmission</option><option value="quote">Dramatic quotation</option><option value="custom">Custom passage</option></select></label>
<label class="skilllabel">Speak this text<textarea id="studioText" rows="3" maxlength="300">Captain, a promising idea. Allow me a moment to recover from the surprise.</textarea></label>
<label class="skilllabel"><span><input type="checkbox" id="studioEffects"> Include the selected profile's audio effects during preview</span></label>
<div class="actions"><button id="studioPreview" disabled>Audition voice · one-off playback</button></div>
<label class="skilllabel"><span><input type="checkbox" id="studioStreaming"> Enable streaming when saving this voice (off recommended while testing)</span></label>
<div class="actions"><button id="studioApply" disabled>Apply default voice</button><button class="secondary" id="studioUndo" disabled>Restore previous voice</button></div>
<p id="studioStatus" role="status" aria-live="polite"></p>
<small>Auditions play through Wingman rather than this browser. One-off playback uses non-streaming audio and does not save settings. Do not enter sensitive information into cloud test passages. Automatic voice selection in ordinary AI replies is not enabled here.</small>
</section>
<section><h2>Character workshop</h2>
<p>Review and draft a character backstory with ChatGPT or edit it yourself. The system prompt, commands, and voice settings are retained. Nothing is saved until you apply the draft.</p>
<label class="skilllabel">Wingman<select id="charprofile"></select></label>
<div class="grid">
<label class="skilllabel">Current backstory<textarea id="charcurrent" rows="12" readonly></textarea></label>
<label class="skilllabel">Proposed backstory<textarea id="chardraft" rows="12" maxlength="16000" placeholder="Write or paste a proposed backstory"></textarea></label>
</div>
<details><summary>Current system prompt (read-only context)</summary><textarea id="charsystem" rows="9" readonly></textarea></details>
<p id="charcount"></p>
<div class="actions"><button id="charapply" disabled>Apply backstory</button><button class="secondary" id="charreset" disabled>Reset draft</button><button class="secondary" id="charundo" disabled>Restore previous backstory</button><button class="secondary" id="charrefresh">Reload characters</button></div>
<p id="charstatus" role="status" aria-live="polite"></p>
</section>
<section><h2>Installed skill explorer</h2>
<p>Inspect the installed skill catalog, tool descriptions and per-profile activation. Source code and property values are not exposed. This inventory does not activate or modify skills.</p>
<div class="actions"><button class="secondary" id="skillrefresh">Load / refresh skills</button></div>
<label class="skilllabel">Wingman<select id="catalogprofile"></select></label>
<label class="skilllabel">Search skills<input type="text" id="catalogsearch" placeholder="Name, description, tag or tool"></label>
<label class="skilllabel">Filter<select id="catalogfilter"><option value="all">All installed skills</option><option value="enabled">Enabled for selected Wingman</option><option value="custom">Custom skills</option></select></label>
<p id="catalogstatus" role="status" aria-live="polite"></p>
<div class="scroll"><table><thead><tr><th>Skill</th><th>Origin</th><th>Profile status</th><th>Tools</th></tr></thead><tbody id="catalogrows"></tbody></table></div>
<div id="catalogdetail" aria-live="polite"></div>
</section>
<section><h2>Stage a new Wingman v3 skill</h2>
<p>Review Python and metadata before staging. The bridge only writes a new custom skill after you approve its unique code in the local console. Existing skills are not replaced.</p>
<form id="skillform" autocomplete="off">
<label class="skilllabel">New skill folder<input id="skillfolder" type="text" pattern="blackreach_[a-z][a-z0-9_]{1,48}" placeholder="blackreach_example" required></label>
<label class="skilllabel">Python source (main.py)<textarea id="skillsource" rows="12" placeholder="Paste reviewed, dependency-free Wingman v3 skill source" required></textarea></label>
<label class="skilllabel">Skill metadata (JSON)<textarea id="skillmeta" rows="11" required>{
  "name": "ExampleSkill",
  "display_name": "Example skill",
  "author": "BlackReach",
  "version": "1.0.0",
  "description": {"en": "Describe what the skill does."},
  "tags": ["Utility"],
  "discovery_keywords": []
}</textarea></label>
<div class="actions"><button type="submit" id="stagedeploy">Stage for local approval</button><button type="button" class="secondary" id="stagecheck">Check installation status</button></div>
</form><p id="stagestatus" role="status" aria-live="polite"></p>
<small>Staging does not execute Python. Syntax checking is not a security audit. Installed Python skills may run with your Windows account permissions. No auto-activation or dependencies are installed.</small>
</section>
<p><small>Local access only. Close the bridge console to stop access. This bridge does not run AI models or capture audio.</small></p>
<script>
const token=__TOKEN__;let current={},defs={},prior=null,busy=false;
const el=id=>document.getElementById(id);
const make=(tag,value)=>{const a=document.createElement(tag);a.textContent=String(value);return a};
function say(s){el('status').textContent=s}
function controls(){return Array.from(el('fields').querySelectorAll('input'))}
function getInput(i){return i.type==='checkbox'?i.checked:Number(i.value)}
function diff(){return Object.fromEntries(controls().filter(i=>i.validity.valid&&getInput(i)!==current[i.dataset.key]).map(i=>[i.dataset.key,getInput(i)]))}
function buttons(){el('apply').disabled=busy||!controls().every(i=>i.validity.valid)||Object.keys(diff()).length===0;el('refresh').disabled=busy;el('undo').disabled=busy||!prior;controls().forEach(i=>i.disabled=busy)}
function renderFields(){el('fields').replaceChildren();for(const [key,val] of Object.entries(current)){const d=defs[key],r=make('label',''),i=document.createElement('input');r.className='field';i.dataset.key=key;r.append(make('span',d.label));if(d.type==='boolean'){i.type='checkbox';i.checked=val}else{i.type='number';i.min=d.min;i.max=d.max;i.step=d.step;i.value=val;i.required=true}i.addEventListener('input',buttons);r.append(i);el('fields').append(r)}}
function renderList(id,rows){el(id).replaceChildren();for(const [k,v] of Object.entries(rows)){el(id).append(make('dt',k),make('dd',typeof v==='object'?Object.entries(v).map(([a,b])=>a.replaceAll('_',' ')+': '+b).join(' · '):v))}}
async function load(){busy=true;buttons();try{const r=await fetch('/api/state',{cache:'no-store'});if(!r.ok)throw Error('Wingman Core is unavailable. Make sure Wingman is running.');const s=await r.json();el('version').textContent='Connected to Wingman Core '+s.version;current=s.values;defs=s.definitions;renderFields();renderList('summary',s.summary);renderList('diagnostics',s.diagnostics);el('profiles').replaceChildren();for(const p of s.profiles){const row=make('tr','');for(const v of [p.name,p.enabled?(p.default?'Default':'Enabled'):'Disabled',p.conversation,p.tts,p.voice+(p.streaming?' / Streaming':'')])row.append(make('td',v));el('profiles').append(row)}}catch(e){say(e.message);el('version').textContent='Not connected';current={};renderFields()}finally{busy=false;buttons()}}
async function change(changes){busy=true;buttons();try{const expected=Object.fromEntries(Object.keys(changes).map(k=>[k,current[k]]));const r=await fetch('/api/apply',{method:'POST',headers:{'Content-Type':'application/json','X-Wingman-Bridge-Token':token},body:JSON.stringify({changes,expected})});const s=await r.json();if(!r.ok)throw Error(s.error||'The save failed.');prior=s.previous;await load();say(s.verified?(s.other_settings_changed?'Saved and verified. Wingman also reported other configuration differences; review before proceeding.':'Saved and verified against Wingman.'):'Wingman did not return the requested values. Review the settings.')}catch(e){say(e.message)}finally{busy=false;buttons()}}
let voiceData=null,voiceCurrent=null,voicePrior=null,voiceBusy=false;
function voiceDiff(){if(!voiceCurrent)return {};return Object.fromEntries([...el('voicefields').querySelectorAll('input,select')].map(i=>[i.dataset.key,i.type==='checkbox'?i.checked:i.value]).filter(([k,v])=>v!==voiceCurrent.values[k]))}
function voiceButtons(){el('voiceapply').disabled=voiceBusy||!Object.keys(voiceDiff()).length;el('voiceundo').disabled=voiceBusy||!voicePrior||!voiceCurrent||voicePrior.profile!==voiceCurrent.name||voicePrior.config_name!==voiceData.config_name;el('voicerefresh').disabled=voiceBusy;el('voiceprofile').disabled=voiceBusy;el('voicefields').querySelectorAll('input,select').forEach(i=>i.disabled=voiceBusy)}
function voiceRender(){el('voicefields').replaceChildren();voiceCurrent=voiceData?.profiles.find(p=>p.name===el('voiceprofile').value);if(!voiceCurrent){voiceButtons();return}for(const [key,label] of [['pocket_streaming','Pocket TTS streaming'],['ai_effect','AI sound effect'],['tts_provider','Speech engine']]){let field=make('label','');field.className='field';field.append(make('span',label));let value=voiceCurrent.values[key],i;if(key==='tts_provider'){if(!['pocket_tts','wingman_pro'].includes(value)){field.append(make('span',value+' (read-only)'));el('voicefields').append(field);continue}i=document.createElement('select');for(const [v,t] of [['pocket_tts','Pocket TTS (local)'],['wingman_pro','Wingman subscription ('+voiceCurrent.cloud_provider+')']]){let opt=make('option',t);opt.value=v;i.append(opt)}i.value=value}else{i=document.createElement('input');i.type='checkbox';i.checked=value}i.dataset.key=key;i.addEventListener('input',voiceButtons);field.append(i);el('voicefields').append(field)}el('voicefields').append(make('small','Local voice: '+voiceCurrent.voice+' · Current effects: '+(voiceCurrent.effects.join(', ')||'None')));voiceButtons()}
async function voiceLoad(){let priorName=el('voiceprofile').value;voiceBusy=true;voiceButtons();try{const r=await fetch('/api/voice-profiles',{cache:'no-store'});if(!r.ok)throw Error('Unable to read profile voice settings.');voiceData=await r.json();el('voiceprofile').replaceChildren();for(const p of voiceData.profiles){const o=make('option',p.name+(p.default?' (default)':''));o.value=p.name;el('voiceprofile').append(o)}el('voiceprofile').value=voiceData.profiles.some(p=>p.name===priorName)?priorName:(voiceData.profiles.find(p=>p.default)||voiceData.profiles[0]||{}).name||'';voiceRender()}catch(e){el('voicestatus').textContent=e.message;voiceData=null;voiceCurrent=null;el('voicefields').replaceChildren()}finally{voiceBusy=false;voiceButtons()}}
async function voiceSave(changes){voiceBusy=true;voiceButtons();try{const request={config_name:voiceData.config_name,profile:voiceCurrent.name,changes,expected:Object.fromEntries(Object.keys(changes).map(k=>[k,voiceCurrent.values[k]]))};const r=await fetch('/api/voice-profiles',{method:'POST',headers:{'Content-Type':'application/json','X-Wingman-Bridge-Token':token},body:JSON.stringify(request)});const result=await r.json();if(!r.ok)throw Error(result.error||'Profile save failed.');voicePrior={config_name:request.config_name,profile:request.profile,values:result.previous};await voiceLoad();el('voicestatus').textContent=result.verified?(result.other_settings_changed?'Saved and verified. Wingman also reported other profile differences; review before further changes.':'Profile voice settings saved and verified.'):'Wingman did not return the requested values; review before retrying.';await load()}catch(e){el('voicestatus').textContent=e.message}finally{voiceBusy=false;voiceButtons()}}
el('voiceprofile').onchange=voiceRender;el('voiceapply').onclick=()=>voiceSave(voiceDiff());el('voiceundo').onclick=()=>{if(voicePrior)voiceSave(voicePrior.values)};el('voicerefresh').onclick=voiceLoad;voiceLoad();
let cmdData=null,cmdConfigs=null,cmdBusy=false,cmdStaged=[],cmdSelected=new Set(),cmdEdit=null,cmdReasons={};
const cmdHeaders={'X-Wingman-Bridge-Token':token};
async function cmdGet(path,params={}){const q=new URLSearchParams(params).toString();const r=await fetch(path+(q?'?'+q:''),{headers:cmdHeaders,cache:'no-store'}),d=await r.json();if(!r.ok)throw Error(d.error||'Could not read commands.');return d}
function cmdSay(v){el('cmdStatus').textContent=v}
function cmdButtons(){for(const id of ['cmdConfig','cmdProfile'])el(id).disabled=cmdBusy||!cmdConfigs;el('cmdLoad').disabled=cmdBusy;for(const id of ['cmdReload','cmdNew','cmdSearch'])el(id).disabled=cmdBusy||!cmdData;el('cmdPlan').disabled=cmdBusy||!cmdData||cmdData.config_name.toLowerCase()!=='star citizen'||cmdData.commands.length<20;el('cmdApply').disabled=cmdBusy||!cmdData||!cmdSelected.size;el('cmdUndo').disabled=cmdBusy||!cmdData?.can_restore;el('cmdClear').disabled=cmdBusy||!cmdStaged.length;el('cmdSelectAll').disabled=cmdBusy||!cmdStaged.length;el('cmdStage').disabled=cmdBusy;el('cmdReviewCount').textContent=cmdSelected.size+' selected of '+cmdStaged.length+' staged changes'}
function cmdDiscard(){if(cmdStaged.length&&!confirm('Discard the un-applied command changes?'))return false;cmdStaged=[];cmdSelected.clear();cmdReasons={};cmdEdit=null;el('cmdEditor').hidden=true;cmdReview();return true}
function cmdRows(){const rows=el('cmdList');rows.replaceChildren();el('cmdConflictList').replaceChildren();if(!cmdData)return;const query=el('cmdSearch').value.toLowerCase().trim();for(const c of cmdData.commands){if(![c.name,c.category,c.description,...c.phrases,...c.actions].join(' ').toLowerCase().includes(query))continue;const tr=make('tr',''),name=make('td',''),b=make('button',c.name);b.className='secondary';b.disabled=c.system||cmdBusy;b.onclick=()=>cmdOpen(c);name.append(b,make('p',c.category));tr.append(name,make('td',c.actions.join(' → ')||'System'),make('td',c.phrases.join(' · ')||'—'),make('td',[c.system?'System (protected)':'',c.force?'Forced instant':'',c.confirm?'Confirmation':'',c.risk?'Context-sensitive':'',c.alias_conflicts.length?'Phrase conflict':''].filter(Boolean).join(' · ')||'Standard'));rows.append(tr)}const all=cmdData.commands,normal=all.filter(c=>!c.system);el('cmdSummary').textContent=cmdData.config_name+' / '+cmdData.profile+(cmdData.disabled?' (disabled)':'')+' · '+normal.length+' commands · '+normal.filter(c=>c.phrases.length).length+' with instant phrases · '+normal.filter(c=>c.force).length+' forced · '+cmdData.native.length+' native SDK actions';for(const k of cmdData.shared_keys)el('cmdConflictList').append(make('p',k.key+' → '+k.commands.join(', ')));for(const c of all.filter(x=>x.alias_conflicts.length))el('cmdConflictList').append(make('p',c.name+': duplicate phrase '+c.alias_conflicts.join(', ')));if(!el('cmdConflictList').children.length)el('cmdConflictList').append(make('p','No shared keyboard shortcuts or duplicate active phrases in this inventory.'))}
function cmdReview(){const target=el('cmdReview');target.replaceChildren();for(const e of cmdStaged){const line=make('div','');line.className='field';const details=make('div','');const old=cmdData?.commands.find(c=>c.name===e.name);details.append(make('strong',(e.op==='add'?'New: ':'Edit: ')+e.name),make('p','Phrases: '+(old?old.phrases.join(' · ')||'None':'New')+' → '+(e.phrases.join(' · ')||'None')),make('p','Forced instant: '+(old?String(old.force)+' → ':'')+e.force+' · Confirmation: '+(old?String(old.confirm)+' → ':'')+e.confirm));if(e.op==='add')details.append(make('p','Action: '+e.engine+' · '+e.value));else if(e.hotkey)details.append(make('p','Key: '+old?.hotkey+' → '+e.hotkey));else details.append(make('p','Action unchanged.'));if(cmdReasons[e.name])details.append(make('small',cmdReasons[e.name]));const box=document.createElement('input');box.type='checkbox';box.checked=cmdSelected.has(e.name);box.disabled=cmdBusy;box.setAttribute('aria-label','Include '+e.name);box.onchange=()=>{if(box.checked)cmdSelected.add(e.name);else cmdSelected.delete(e.name);cmdButtons()};line.append(details,box);target.append(line)}cmdButtons()}
async function cmdWorkspace(){cmdData=await cmdGet('/api/command-workspace',{config:el('cmdConfig').value,profile:el('cmdProfile').value});cmdRows();cmdReview()}
async function cmdProfiles(){const data=await cmdGet('/api/command-profiles',{config:el('cmdConfig').value});el('cmdProfile').replaceChildren();for(const p of data.profiles){const o=make('option',p.name+(p.disabled?' (disabled)':'')+' · '+p.commands+' commands');o.value=p.name;el('cmdProfile').append(o)}const preferred=data.profiles.find(p=>p.name==='Computer')||data.profiles.find(p=>!p.disabled)||data.profiles[0];if(preferred){el('cmdProfile').value=preferred.name;await cmdWorkspace()}else{cmdData=null;cmdRows()}}
async function cmdLoad(){if(!cmdDiscard())return;cmdBusy=true;cmdButtons();try{cmdConfigs=await cmdGet('/api/command-configs');el('cmdConfig').replaceChildren();for(const n of cmdConfigs.configs){const o=make('option',n+(n===cmdConfigs.active?' (active)':''));o.value=n;el('cmdConfig').append(o)}el('cmdConfig').value=cmdConfigs.active;await cmdProfiles();cmdSay('Loaded installed command inventory. Nothing changed.')}catch(e){cmdSay(e.message);cmdData=null}finally{cmdBusy=false;cmdRows();cmdButtons()}}
async function cmdChange(which){const old=cmdData;if(!cmdDiscard()){if(old){el('cmdConfig').value=old.config_name;el('cmdProfile').value=old.profile}return}cmdBusy=true;cmdButtons();try{if(which==='config')await cmdProfiles();else await cmdWorkspace();cmdSay('Command inventory loaded.')}catch(e){cmdSay(e.message);cmdData=null}finally{cmdBusy=false;cmdRows();cmdButtons()}}
function cmdEngineFields(){const isNew=cmdEdit==='new';el('cmdNativeLabel').hidden=!(isNew&&el('cmdEngine').value==='native');el('cmdKeyLabel').hidden=isNew?el('cmdEngine').value!=='keyboard':!cmdEdit?.key_editable;const native=cmdData?.native.find(a=>a.action_name===el('cmdNative').value);const guarded=isNew&&el('cmdEngine').value==='native'&&native?.asks_first;if(guarded)el('cmdConfirm').checked=true;el('cmdConfirm').disabled=!!guarded||(!isNew&&!!cmdEdit?.confirm);el('cmdForce').disabled=el('cmdConfirm').checked||(!isNew&&!cmdEdit?.instant_eligible);if(el('cmdForce').disabled)el('cmdForce').checked=false}
function cmdOpen(c){if(!cmdData)return;cmdEdit=c||'new';const existing=!!c;el('cmdEditor').hidden=false;el('cmdEditorTitle').textContent=existing?'Edit '+c.name:'Create a new command';el('cmdName').value=c?.name||'';el('cmdName').readOnly=existing;const staged=existing?cmdStaged.find(e=>e.name===c.name):null;el('cmdAliases').value=(staged?.phrases||c?.phrases||[]).join('\\n');el('cmdForce').checked=staged?.force??c?.force??false;el('cmdConfirm').checked=staged?.confirm??c?.confirm??false;el('cmdKey').value=staged?.hotkey||c?.hotkey||'';el('cmdNewFields').hidden=existing;el('cmdDescription').value='';el('cmdEngine').value='keyboard';el('cmdEngine').querySelector('option[value="native"]').disabled=!cmdData.native.length;el('cmdNative').replaceChildren();for(const a of cmdData.native){const o=make('option',a.action_name+' · '+a.category+(a.asks_first?' · Confirmation required':''));o.value=a.action_name;el('cmdNative').append(o)}el('cmdCategory').replaceChildren(make('option','Uncategorised'));el('cmdCategory').firstChild.value='';for(const cat of cmdData.categories){const o=make('option',cat.name);o.value=cat.id;el('cmdCategory').append(o)}el('cmdEditorHint').textContent=existing?(c.key_editable?'Plain keyboard shortcut can be edited. Recorded scan codes are cleared for the new shortcut; verify it in-game.':'Actions retained; only the phrases and permitted flags can be changed. Existing: '+c.actions.join(' → ')):'Use a known game shortcut or a live SDK action. No input is sent by this editor.';cmdEngineFields()}
function cmdStage(){if(!cmdEdit||!cmdData)return;const op=cmdEdit==='new'?'add':'edit';const e={op,name:el('cmdName').value.trim(),phrases:el('cmdAliases').value.split('\\n').map(s=>s.trim()).filter(Boolean),force:el('cmdForce').checked,confirm:el('cmdConfirm').checked};if(!e.name){cmdSay('Enter a command name.');return}if(op==='add'){e.engine=el('cmdEngine').value;e.value=e.engine==='keyboard'?el('cmdKey').value:el('cmdNative').value;e.description=el('cmdDescription').value;e.category_id=el('cmdCategory').value||null;if(!e.value){cmdSay('Choose an action or enter a game key.');return}}else if(cmdEdit.key_editable&&el('cmdKey').value!==cmdEdit.hotkey)e.hotkey=el('cmdKey').value;cmdStaged=cmdStaged.filter(x=>x.name!==e.name);cmdStaged.push(e);cmdSelected.add(e.name);delete cmdReasons[e.name];el('cmdEditor').hidden=true;cmdEdit=null;cmdReview();cmdSay('Change staged; review before applying.')}
async function cmdPlan(){if(!cmdDiscard())return;cmdBusy=true;cmdButtons();try{const r=await cmdGet('/api/command-plan',{config:cmdData.config_name,profile:cmdData.profile});if(r.expected!==cmdData.expected)throw Error('The command inventory changed. Reload before generating a plan.');cmdStaged=r.edits;cmdSelected=new Set(r.edits.map(e=>e.name));cmdReasons=r.reasons;cmdReview();cmdSay(r.edits.length+' recommendations staged, nothing saved.'+(r.skipped.length?' Skipped: '+r.skipped.join('; '):''))}catch(e){cmdSay(e.message)}finally{cmdBusy=false;cmdReview()}}
async function cmdApply(restore){if(!cmdData||(!restore&&!cmdSelected.size))return;const selected=cmdStaged.filter(e=>cmdSelected.has(e.name));if(!confirm(restore?'Restore the previous command list for '+cmdData.profile+'?':'Apply '+selected.length+' reviewed changes to '+cmdData.config_name+' / '+cmdData.profile+'? Existing HOSAS/game bindings are not modified.'))return;const data={config_name:cmdData.config_name,profile:cmdData.profile,expected:cmdData.expected};if(!restore)data.edits=selected;cmdBusy=true;cmdButtons();try{const r=await fetch(restore?'/api/command-restore':'/api/command-save',{method:'POST',headers:{...cmdHeaders,'Content-Type':'application/json'},body:JSON.stringify(data)}),result=await r.json();if(!r.ok)throw Error(result.error);cmdStaged=[];cmdSelected.clear();cmdReasons={};el('cmdEditor').hidden=true;await cmdWorkspace();cmdSay((result.verified?'Command list saved and verified.':'Command list not verified. Inspect Wingman before retrying.')+' '+result.previous_count+' → '+result.count+' commands.'+(result.other_settings_changed?' Warning: Wingman returned additional profile differences. Check the profile.':''))}catch(e){cmdSay(e.message)}finally{cmdBusy=false;cmdRows();cmdReview()}}
el('cmdLoad').onclick=cmdLoad;el('cmdConfig').onchange=()=>cmdChange('config');el('cmdProfile').onchange=()=>cmdChange('profile');el('cmdReload').onclick=()=>cmdChange('profile');el('cmdSearch').oninput=cmdRows;el('cmdNew').onclick=()=>cmdOpen(null);el('cmdEngine').onchange=cmdEngineFields;el('cmdNative').onchange=cmdEngineFields;el('cmdConfirm').onchange=cmdEngineFields;el('cmdStage').onclick=cmdStage;el('cmdCancel').onclick=()=>{el('cmdEditor').hidden=true;cmdEdit=null};el('cmdPlan').onclick=cmdPlan;el('cmdClear').onclick=()=>{cmdStaged=[];cmdSelected.clear();cmdReasons={};cmdReview()};el('cmdSelectAll').onclick=()=>{cmdSelected=new Set(cmdStaged.map(e=>e.name));cmdReview()};el('cmdApply').onclick=()=>cmdApply(false);el('cmdUndo').onclick=()=>cmdApply(true);

let studioData=null,studioBusy=false;
const studioSamples={banter:"Captain, a promising idea. Allow me a moment to recover from the surprise.",alert:"Attention. Shield integrity critical. Recommend immediate evasive action.",radio:"Command to Captain. We have your signal. Proceed to the designated rendezvous.",quote:"The stars do not decide our fate. We do, with every course we choose."};
function studioProfile(){return studioData?.profiles.find(p=>p.name===el('studioProfile').value)}
function studioFamily(p){return p?.state.engine==='wingman_pro'?p.state.cloud:'pocket'}
function studioSelected(){return studioData?.catalogues[el('studioEngine').value]?.find(v=>v.id===el('studioVoice').value&&!v.locked)}
function studioModel(){const engine=el('studioEngine').value,p=studioProfile();return engine==='pocket'?null:studioData?.models.find(m=>m.id===(engine==='azure'?'azure-neural':p?.inworld_model)&&m.provider===engine)}
function studioButtons(){const p=studioProfile(),engine=el('studioEngine').value,v=studioSelected(),model=studioModel(),available=engine==='pocket'||model?.available===true;for(const id of ['studioProfile','studioEngine','studioSearch','studioLanguage','studioVoice'])el(id).disabled=studioBusy||!p;el('studioLoad').disabled=studioBusy;el('studioSample').disabled=studioBusy;el('studioText').disabled=studioBusy;el('studioEffects').disabled=studioBusy;el('studioStreaming').disabled=studioBusy;el('studioPreview').disabled=studioBusy||!p||!v||!available||!el('studioText').value.trim();el('studioApply').disabled=studioBusy||!p||!v||!available||(studioFamily(p)===engine&&p.state[engine+'_voice']===v.id&&p.state[engine+'_stream']===el('studioStreaming').checked);el('studioUndo').disabled=studioBusy||!p?.can_undo;el('studioDescription').textContent=(v?[v.name,v.gender,v.locale||v.languages.join(', '),v.description].filter(Boolean).join(' · '):'Select an unlocked voice.')+(engine==='pocket'?' · Local, no subscription voice usage':model?' · '+model.name+' · Usage ×'+model.usage_factor+(model.available?'':' · Unavailable'):' · Subscription model unavailable')}
function studioList(preferred){const engine=el('studioEngine').value,list=studioData?.catalogues[engine]||[],search=el('studioSearch').value.toLowerCase().trim(),english=el('studioLanguage').value==='en',selected=preferred??el('studioVoice').value;const filtered=list.filter(v=>(!english||v.languages.some(l=>/^en(?:-|$)/i.test(l))||/^en(?:-|$)/i.test(v.locale))&&[v.name,v.id,v.gender,v.description,v.locale,...v.languages].join(' ').toLowerCase().includes(search)).sort((a,b)=>a.name.localeCompare(b.name));el('studioVoice').replaceChildren();const placeholder=make('option','Select a voice…');placeholder.value='';el('studioVoice').append(placeholder);for(const v of filtered){const o=make('option',v.name+' · '+(v.locale||v.languages.join(', ')||'')+(v.gender?' · '+v.gender:'')+(v.locked?' · Locked':''));o.value=v.id;o.disabled=v.locked;el('studioVoice').append(o)}if(filtered.some(v=>v.id===selected&&!v.locked))el('studioVoice').value=selected;el('studioCount').textContent=filtered.length+' matching voices of '+list.length+' · '+list.filter(v=>!v.locked).length+' unlocked';studioButtons()}
function studioCurrent(){const p=studioProfile(),engine=studioFamily(p);el('studioCurrent').textContent=p?'Current: '+p.name+' · '+engine+' · '+(p.state[engine+'_voice']||'Unspecified')+' · '+(p.state[engine+'_stream']?'Streaming':'Non-streaming'):''}
function studioSetProfile(){const p=studioProfile();studioCurrent();if(!p){studioButtons();return}const engine=studioFamily(p);el('studioEngine').value=engine;el('studioSearch').value='';el('studioStreaming').checked=!!p.state[engine+'_stream'];studioList(p.state[engine+'_voice']);}
async function studioLoad(){const selected=el('studioProfile').value;studioBusy=true;studioButtons();el('studioStatus').textContent='Reading the live catalogues…';try{const r=await fetch('/api/voice-studio',{headers:{'X-Wingman-Bridge-Token':token},cache:'no-store'}),data=await r.json();if(!r.ok)throw Error(data.error);studioData=data;el('studioProfile').replaceChildren();for(const p of data.profiles){const o=make('option',p.name+(p.default?' (default)':''));o.value=p.name;el('studioProfile').append(o)}const preferred=data.profiles.find(p=>p.name===selected)||data.profiles.find(p=>p.default)||data.profiles[0];if(preferred)el('studioProfile').value=preferred.name;studioSetProfile();el('studioStatus').textContent='Voice catalogues loaded.'+(data.errors.length?' '+data.errors.join('; ')+'.':'')}catch(e){studioData=null;el('studioStatus').textContent=e.message;studioCurrent()}finally{studioBusy=false;studioButtons()}}
async function studioAction(action){const p=studioProfile(),engine=el('studioEngine').value,v=studioSelected();if(!p||(action!=='undo'&&!v))return;const preview=action==='preview';if(preview&&engine!=='pocket'&&!confirm('Speak this passage using your Wingman subscription ('+engine+'). It may consume plan usage.'))return;if(action==='choose'&&!confirm('Set '+v.name+' as the default voice for '+p.name+'?'))return;if(action==='undo'&&!confirm('Restore the previous voice settings for '+p.name+'?'))return;const base={profile:p.name,config_name:studioData.config_name};const payload=preview?{...base,engine,voice:v.id,text:el('studioText').value,effects:el('studioEffects').checked}:action==='undo'?{...base,action,expected:p.state}:{...base,action,expected:p.state,engine,voice:v.id,streaming:el('studioStreaming').checked};studioBusy=true;studioButtons();el('studioStatus').textContent=preview?'Requesting one-off playback…':'Saving voice settings…';try{const r=await fetch(preview?'/api/voice-studio/preview':'/api/voice-studio/save',{method:'POST',headers:{'Content-Type':'application/json','X-Wingman-Bridge-Token':token},body:JSON.stringify(payload)}),data=await r.json();if(!r.ok)throw Error(data.error);if(preview){el('studioStatus').textContent=data.message}else{p.state=data.state;p.can_undo=data.can_undo;studioSetProfile();el('studioStatus').textContent=(data.verified?'Voice settings saved and verified.':'Voice settings not verified; reload before retrying.')+(data.other_settings_changed?' Warning: Wingman returned additional profile differences. Check settings.':'');voiceLoad();}}catch(e){el('studioStatus').textContent=e.message}finally{studioBusy=false;studioButtons()}}
el('studioLoad').onclick=studioLoad;el('studioProfile').onchange=studioSetProfile;el('studioEngine').onchange=()=>{el('studioStreaming').checked=false;el('studioSearch').value='';studioList('')};el('studioSearch').oninput=()=>studioList();el('studioLanguage').onchange=()=>studioList();el('studioVoice').onchange=studioButtons;el('studioStreaming').onchange=studioButtons;el('studioText').oninput=()=>{el('studioSample').value='custom';studioButtons()};el('studioSample').onchange=()=>{const sample=studioSamples[el('studioSample').value];if(sample)el('studioText').value=sample;studioButtons()};el('studioPreview').onclick=()=>studioAction('preview');el('studioApply').onclick=()=>studioAction('choose');el('studioUndo').onclick=()=>studioAction('undo');

let charData=null,charCurrent=null,charPrior=null,charBusy=false;
function charDirty(){return !!charCurrent&&el('chardraft').value!==(charCurrent.backstory??'')}
function charButtons(){el('charapply').disabled=charBusy||!charDirty()||el('chardraft').value.length>16000;el('charreset').disabled=charBusy||!charDirty();el('charundo').disabled=charBusy||!charCurrent||!charPrior||charPrior.config!==charData.config_name||charPrior.name!==charCurrent.name||charCurrent.backstory!==charPrior.applied;el('charprofile').disabled=charBusy;el('chardraft').disabled=charBusy||!charCurrent;el('charrefresh').disabled=charBusy;el('charcount').textContent=el('chardraft').value.length+' / 16,000 characters'}
function charRender(){charCurrent=charData?.profiles.find(p=>p.name===el('charprofile').value)||null;el('charcurrent').value=charCurrent?.backstory??'';el('chardraft').value=el('charcurrent').value;el('charsystem').value=charCurrent?.system_prompt??'';charButtons()}
async function charLoad(){if(charDirty()&&!confirm('Discard the unsaved backstory draft?'))return;const selected=el('charprofile').value;charBusy=true;charButtons();try{const r=await fetch('/api/characters',{headers:{'X-Wingman-Bridge-Token':token},cache:'no-store'});const data=await r.json();if(!r.ok)throw Error(data.error);charData=data;el('charprofile').replaceChildren();for(const p of data.profiles){const o=make('option',p.name+(p.enabled?'':' (disabled)'));o.value=p.name;el('charprofile').append(o)}if(data.profiles.some(p=>p.name===selected))el('charprofile').value=selected;charRender();el('charstatus').textContent='Loaded '+data.profiles.length+' characters from '+data.config_name+'.'}catch(e){el('charstatus').textContent=e.message;charData=null;charRender()}finally{charBusy=false;charButtons()}}
async function charSave(value){if(!charCurrent||!confirm('Save backstory for '+charCurrent.name+'? Review the draft first.'))return;charBusy=true;charButtons();try{const profile=charCurrent.name,cfg=charData.config_name;const r=await fetch('/api/characters',{method:'POST',headers:{'Content-Type':'application/json','X-Wingman-Bridge-Token':token},body:JSON.stringify({config_name:cfg,profile,expected:charCurrent.backstory,backstory:value})});const data=await r.json();if(!r.ok)throw Error(data.error);charPrior=data.verified?{config:cfg,name:profile,previous:data.previous,applied:data.backstory}:null;charCurrent.backstory=data.backstory;charRender();el('charstatus').textContent=(data.verified?'Backstory saved and verified.':'Save was not verified; inspect Wingman before retrying.')+(data.other_settings_changed?' Warning: Wingman returned additional profile differences. Check settings.':'')}catch(e){el('charstatus').textContent=e.message}finally{charBusy=false;charButtons()}}
el('charprofile').onchange=()=>{if(charDirty()&&!confirm('Discard the unsaved draft?')){el('charprofile').value=charCurrent.name;return}charRender();el('charstatus').textContent=''};el('chardraft').oninput=charButtons;el('charreset').onclick=()=>{el('chardraft').value=el('charcurrent').value;charButtons()};el('charapply').onclick=()=>charSave(el('chardraft').value);el('charundo').onclick=()=>{if(charPrior)charSave(charPrior.previous)};el('charrefresh').onclick=charLoad;charLoad();
let catalog=null;
function skillDetail(s){const target=el('catalogdetail');target.replaceChildren();target.append(make('h3',s.display_name||s.name),make('p',[s.name,s.custom?'Custom':'Built-in',s.version?'Version '+s.version:'',s.author,s.folder].filter(Boolean).join(' · ')),make('p',s.description||'No description supplied.'));if(s.tags.length)target.append(make('p','Tags: '+s.tags.join(', ')));if(s.requires.length)target.append(make('p','Requirements: '+s.requires.join(', ')));if(s.prompt){const d=make('details','');d.append(make('summary','Skill instructions'),make('p',s.prompt));target.append(d)}if(s.tools.length){target.append(make('h3','Tool contracts'));const list=make('dl','');for(const t of s.tools)list.append(make('dt',t.name),make('dd',t.description||'No description supplied.'));target.append(list)}if(s.properties.length){target.append(make('h3','Configuration property definitions'));const list=make('dl','');for(const p of s.properties)list.append(make('dt',p.name||p.id),make('dd',[p.type,p.hint].filter(Boolean).join(' · ')));target.append(list)}}
function skillRender(){const rows=el('catalogrows');rows.replaceChildren();el('catalogdetail').replaceChildren();if(!catalog)return;const profile=el('catalogprofile').value,query=el('catalogsearch').value.toLowerCase().trim(),filter=el('catalogfilter').value;const skills=catalog.skills.filter(s=>(filter==='all'||(filter==='enabled'&&s.enabled[profile]===true)||(filter==='custom'&&s.custom))&&([s.name,s.display_name,s.description,...s.tags,...s.tools.map(t=>t.name+' '+t.description)].join(' ').toLowerCase().includes(query)));for(const s of skills){const tr=make('tr',''),td=make('td',''),b=make('button',s.display_name||s.name);b.className='secondary';b.onclick=()=>skillDetail(s);td.append(b);tr.append(td,make('td',s.custom?'Custom':'Built-in'),make('td',s.enabled[profile]===true?'Enabled':s.enabled[profile]===false?'Disabled':'Unknown'),make('td',s.tools.length));rows.append(tr)}el('catalogstatus').textContent=skills.length+' of '+catalog.skills.length+' installed skills · '+catalog.config_name+' · '+profile}
async function skillLoad(){const selected=el('catalogprofile').value;el('skillrefresh').disabled=true;el('catalogstatus').textContent='Reading installed skills and profile status…';try{const r=await fetch('/api/skill-catalog',{headers:{'X-Wingman-Bridge-Token':token},cache:'no-store'});const data=await r.json();if(!r.ok)throw Error(data.error);catalog=data;el('catalogprofile').replaceChildren();for(const p of data.profiles){const o=make('option',p);o.value=p;el('catalogprofile').append(o)}if(data.profiles.includes(selected))el('catalogprofile').value=selected;else if(data.profiles.includes('Computer'))el('catalogprofile').value='Computer';skillRender()}catch(e){catalog=null;skillRender();el('catalogstatus').textContent=e.message}finally{el('skillrefresh').disabled=false}}
el('skillrefresh').onclick=skillLoad;el('catalogprofile').onchange=skillRender;el('catalogsearch').oninput=skillRender;el('catalogfilter').onchange=skillRender;

function showStage(s){el('stagestatus').textContent=s.message+(s.folder?'\\nFolder: '+s.folder:'')+(s.sha256?'\\nSHA-256: '+s.sha256:'')}
async function checkStage(){try{const r=await fetch('/api/skill-stage',{cache:'no-store'});if(!r.ok)throw Error('Unable to read staging status.');showStage(await r.json())}catch(e){el('stagestatus').textContent=e.message}}
el('stagecheck').onclick=checkStage;
el('skillform').onsubmit=async e=>{e.preventDefault();el('stagedeploy').disabled=true;try{const metadata=JSON.parse(el('skillmeta').value);const r=await fetch('/api/skill-stage',{method:'POST',headers:{'Content-Type':'application/json','X-Wingman-Bridge-Token':token},body:JSON.stringify({folder:el('skillfolder').value,source:el('skillsource').value,metadata})});const s=await r.json();if(!r.ok)throw Error(s.error||'Staging failed.');showStage(s)}catch(e){el('stagestatus').textContent=e.message}finally{el('stagedeploy').disabled=false}};
checkStage();
el('refresh').onclick=()=>{say('');load()};el('apply').onclick=()=>change(diff());el('undo').onclick=()=>{if(prior)change(prior)};load();
</script></body></html>"""

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # No configuration values or credentials in logs.

    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def send(self, status, data, mime="application/json; charset=utf-8"):
        if isinstance(data, dict):
            data = json.dumps(data, ensure_ascii=False).encode("utf-8")
        elif isinstance(data, str):
            data = data.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(data)

    def allowed_host(self):
        return self.headers.get("Host") == f"{ADDRESS}:{PORT}"

    def do_GET(self):
        if not self.allowed_host():
            return self.send(403, {"error": "Use the local bridge address."})
        if self.path == "/":
            return self.send(200, HTML.replace("__TOKEN__", json.dumps(TOKEN)), "text/html; charset=utf-8")
        parsed=urlsplit(self.path)
        if parsed.path in ("/api/command-configs","/api/command-profiles","/api/command-workspace","/api/command-plan"):
            if not secrets.compare_digest(self.headers.get("X-Wingman-Bridge-Token",""),TOKEN):
                return self.send(403,{"error":"Refresh the local bridge page."})
            try:
                q=parse_qs(parsed.query, max_num_fields=4)
                cfg=q.get("config",[""])[0]; profile=q.get("profile",[""])[0]
                if parsed.path=="/api/command-configs":
                    result=command_studio.cfg_dirs(api)
                elif parsed.path=="/api/command-profiles":
                    result=command_studio.profiles(api,cfg)
                elif parsed.path=="/api/command-workspace":
                    result=command_studio.read_workspace(api,cfg,profile)
                else:
                    result=command_studio.recommend(api,cfg,profile)
                return self.send(200,result)
            except command_studio.CommandError as exc:
                return self.send(400,{"error":str(exc)})
            except Exception:
                return self.send(502,{"error":"Could not read the command inventory. Check Wingman and refresh."})
        if self.path == "/api/voice-studio":
            if not secrets.compare_digest(self.headers.get("X-Wingman-Bridge-Token",""),TOKEN):
                return self.send(403,{"error":"Refresh the local bridge page."})
            try:
                return self.send(200,voice_studio.read_studio(api))
            except voice_studio.StudioError as exc:
                return self.send(400,{"error":str(exc)})
            except Exception:
                return self.send(502,{"error":"Unable to load the voice studio. Check Wingman and refresh."})
        if self.path in ("/api/characters","/api/skill-catalog"):
            if not secrets.compare_digest(self.headers.get("X-Wingman-Bridge-Token",""),TOKEN):
                return self.send(403,{"error":"Refresh the local bridge page."})
            try:
                result = character_skills.read_characters(api) if self.path == "/api/characters" else character_skills.read_catalog(api)
                return self.send(200,result)
            except character_skills.InvalidEdit as exc:
                return self.send(400,{"error":str(exc)})
            except Exception:
                return self.send(502,{"error":"Could not read this inventory from Wingman Core. Refresh and check Wingman."})
        if self.path == "/api/voice-profiles":
            try:
                return self.send(200,voice_profiles.read_profiles(api))
            except Exception:
                return self.send(502,{"error":"Unable to read profile voice settings."})
        if self.path == "/api/skill-stage":
            return self.send(200, skill_staging.status())
        if self.path == "/api/state":
            try:
                return self.send(200, state())
            except Exception:
                return self.send(502, {"error": "Unable to read Wingman Core."})
        return self.send(404, {"error": "Not found."})

    def do_POST(self):
        if not self.allowed_host() or self.headers.get("Origin") != ORIGIN or not secrets.compare_digest(self.headers.get("X-Wingman-Bridge-Token", ""), TOKEN):
            return self.send(403, {"error": "Local page verification failed. Refresh the bridge."})
        if self.path not in ("/api/apply", "/api/skill-stage", "/api/voice-profiles", "/api/characters","/api/voice-studio/save","/api/voice-studio/preview","/api/command-save","/api/command-restore"):
            return self.send(404, {"error": "Not found."})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json" or not 0 < size <= (SKILL_LIMIT if self.path in ("/api/skill-stage","/api/characters","/api/command-save","/api/command-restore") else LIMIT):
                return self.send(400, {"error": "Invalid request body."})
            payload = json.loads(self.rfile.read(size))
            if self.path == "/api/skill-stage":
                try:
                    return self.send(200, skill_staging.stage(payload))
                except ValueError as exc:
                    # Controlled stage validation messages omit source and token.
                    return self.send(400, {"error": str(exc)})
            if self.path in ("/api/command-save","/api/command-restore"):
                try:
                    with LOCK:
                        result=command_studio.save_commands(api,payload,restore=self.path.endswith("-restore"))
                    print("Command save verified:", result["verified"],flush=True)
                    return self.send(200,result)
                except command_studio.CommandError as exc:
                    return self.send(400,{"error":str(exc)})
                except Exception:
                    return self.send(502,{"error":"Wingman did not confirm the save. Reload command inventory and check current commands before retrying."})
            if self.path in ("/api/voice-studio/save","/api/voice-studio/preview"):
                try:
                    with LOCK:
                        result = voice_studio.preview(api,payload) if self.path.endswith("/preview") else voice_studio.choose(api,payload)
                    return self.send(200,result)
                except voice_studio.StudioError as exc:
                    return self.send(400,{"error":str(exc)})
                except Exception:
                    return self.send(502,{"error":"Wingman did not confirm the request. Check playback or current voice settings before retrying."})
            if self.path == "/api/characters":
                try:
                    with LOCK:
                        result=character_skills.change_backstory(api,payload)
                    print("Character backstory save verified:",result["verified"],flush=True)
                    return self.send(200,result)
                except character_skills.InvalidEdit as exc:
                    return self.send(400,{"error":str(exc)})
                except Exception:
                    return self.send(502,{"error":"Wingman did not confirm the save. Reload characters and check before retrying."})
            if self.path == "/api/voice-profiles":
                try:
                    with LOCK:
                        result=voice_profiles.change_profile(api,payload)
                    print("Saved profile voice settings:",", ".join(result["values"]),"verified:",result["verified"],flush=True)
                    return self.send(200,result)
                except ValueError as exc:
                    controlled={"Invalid profile request.","Unsupported voice setting or invalid value.","The active game configuration changed; refresh before saving.","Choose a currently enabled profile.","Voice settings changed since the page was loaded; refresh before saving.","Could not identify one existing profile file.","Configuration changed during the save; verify manually."}
                    return self.send(400,{"error":str(exc) if str(exc) in controlled else "Invalid profile data; refresh and check settings."})
                except Exception:
                    return self.send(502,{"error":"Wingman did not confirm the profile save. Refresh and check current values before retrying."})
            result = apply_changes(payload)
            print("Saved settings:", ", ".join(result["values"]), "verified:", result["verified"], flush=True)
            return self.send(200, result)
        except (ValueError, KeyError, TypeError) as exc:
            # Only show controlled validation messages; do not print upstream data.
            msg = str(exc) if isinstance(exc, ValueError) and str(exc) in {
                "Invalid request.", "Select at least one setting.", "Unsupported setting or invalid value.",
                "Wingman settings changed since the page was loaded. Refresh before saving."
            } else "Invalid settings or unsupported configuration."
            return self.send(400, {"error": msg})
        except Exception:
            return self.send(502, {"error": "Wingman did not confirm the save. Refresh and check current values before retrying."})

def main():
    try:
        server = ThreadingHTTPServer((ADDRESS, PORT), Handler)
    except OSError:
        print(f"Cannot start the bridge on {ORIGIN}. It may already be running.")
        return 1
    print(f"Local bridge: {ORIGIN}\nKeep this window open. Ctrl+C stops access.", flush=True)
    Thread(target=skill_staging.approval_loop, daemon=True).start()
    print("Skill approvals: use the local console token after reviewing the staged source.", flush=True)
    if "--no-browser" not in sys.argv:
        webbrowser.open(ORIGIN)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0

if __name__ == "__main__":
    sys.exit(main())
