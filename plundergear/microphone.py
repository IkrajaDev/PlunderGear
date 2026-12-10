# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Microphone: pick the microphone, RNNoise noise filter, programs can't turn it down, keep it at full.

Noise filter = PipeWire's filter-chain with the RNNoise LADSPA plugin (package noise-suppression-for-voice), run as
its OWN small PipeWire client (user service plundergear-noise-filter) - switching it, a new microphone or a new
strength restarts only that, never the sound system. It always takes the sound from the picked microphone and gives
a new microphone "Microphone (noise filter)" (node rnnoise_source, same name as the older installer used), which
becomes the default one, so every program gets the clean sound.
Guard = pipewire-pulse rules: EVERY program gets block-source-volume (Discord's / browsers' auto gain turned the
microphone down while you spoke), then the volume controls (KDE's panel + keys, System Settings, pavucontrol...)
get it taken off again (a later rule's quirks replace an earlier one's - VM-verified). So nothing needs putting
back and your own setting stays. Needs pipewire-pulse restarted once. (An earlier "keeper" service that put the
volume back to 100% is gone: it fought your own setting - switching the guard cleans it up.)

An older setup made by the user's own installer (noise-suppression.conf in pipewire.conf.d, a block-source-volume
file, mic-max-volume.service) counts as switched on; changing that thing here replaces it by ours (the old file
goes to ~/.local/share/plundergear/backup)."""

import json
import math
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

HOME = Path.home()
DATA = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share") / "plundergear"
CONF = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config")
UNITS = CONF / "systemd/user"
BACKUP = DATA / "backup"
SETTINGS = DATA / "microphone.json"

PACKAGES = ["noise-suppression-for-voice", "swh-plugins"]
PLUGIN = "/usr/lib/ladspa/librnnoise_ladspa.so"
# the noise gate: Steve Harris' LADSPA gate (swh-plugins). PipeWire 1.6's own "noisegate" can't be used: its
# Level control has no range, gets clamped to 0 and the gate then never opens (no sound at all - tested 11-24)
GATE_PLUGIN = "/usr/lib/ladspa/gate_1410.so"
COMP_PLUGIN = "/usr/lib/ladspa/sc4m_1916.so"                     # swh-plugins: SC4 mono compressor
LIMIT_PLUGIN = "/usr/lib/ladspa/fast_lookahead_limiter_1913.so"   # swh-plugins: never louder than -1 dB
DFN_PLUGIN = "/usr/lib/ladspa/libdeep_filter_ladspa.so"           # deepfilternet-ladspa: the "Best" engine
DFN_PACKAGE = "deepfilternet-ladspa"
LSP_PLUGIN = "/usr/lib/ladspa/lsp-plugins-ladspa.so"              # lsp-plugins-ladspa: Auto level
LSP_PACKAGE = "lsp-plugins-ladspa"
AEC_NODE = "plundergear_echo_source"
FILTER_NODE = "rnnoise_source"
FILTER_TITLE = "Microphone (noise filter)"
FILTER_CONF = DATA / "noise-filter.conf"
FILTER_UNIT = "plundergear-noise-filter.service"
GUARD_CONF = CONF / "pipewire/pipewire-pulse.conf.d/plundergear-mic-guard.conf"
KEEPER_SCRIPT = DATA / "mic-keeper.sh"
KEEPER_UNIT = "plundergear-mic-keeper.service"
LEGACY_KEEPER = "mic-max-volume.service"

# Fine tuning (all change live, no restart):
#   vad   RNNoise "voice probability" (%) below which a frame is silenced - higher cuts more
#   grace how long (ms) the sound stays open after the voice stops - shorter = noise gone sooner
#   gate  a noise gate after RNNoise (dB, swh gate): what is quieter than this is silenced (GATE_OFF = off)
#   hum   a low cut (Hz) before RNNoise: fan / desk rumble (HUM_OFF = off)
GATE_OFF = -70
HUM_OFF = 10
#   engine 0 = RNNoise (light), 1 = DeepFilterNet (best: cleaner, more CPU and delay)
#   tone   voice colour: 0 natural, 1 clear, 2 warm, 3 radio (EQ: low shelf, presence, de-ess)
#   even   0-100 compressor: quiet words up, shouts down (0 = off)
#   auto   0/1 auto level (LSP autogain): the same loudness near or far from the microphone
#   echo   0/1 echo removal (WebRTC, listens to what the speakers play) - only needed without headphones
TUNE_DEFAULT = {"vad": 75, "grace": 200, "gate": GATE_OFF, "hum": HUM_OFF, "engine": 0, "tone": 0, "even": 0,
                "auto": 0, "echo": 0}
TUNE_RANGE = {"vad": (0, 99), "grace": (0, 1000), "gate": (GATE_OFF, -10), "hum": (HUM_OFF, 300),
              "engine": (0, 1), "tone": (0, 3), "even": (0, 100), "auto": (0, 1), "echo": (0, 1)}
TONES = [("Natural", "as it is"), ("Clear", "crisper words, less boom"), ("Warm", "fuller, softer s sounds"),
         ("Radio", "close and present, like a streamer")]
#        low shelf 180 Hz, presence 3.5 kHz, de-ess 7 kHz (dB)
TONE_EQ = [(0, 0, 0), (-2, 4, -3), (3, 1, -4), (2, 5, -3)]
PRESETS = {             # each sets everything but the engine and echo removal - those are the user's own pick
    # cut quiet sounds: a real room's hum sits around -40..-30 dB (user 11-24: -25 dB cuts it properly)
    "gentle": {"vad": 50, "grace": 300, "gate": -45, "tone": 0, "even": 0, "auto": 0, "hum": HUM_OFF},
    # the first start's (user 12-09): natural voice, Auto level on
    "normal": {"vad": 75, "grace": 200, "gate": -35, "tone": 0, "even": 30, "auto": 1, "hum": HUM_OFF},
    "strong": {"vad": 90, "grace": 150, "gate": -30, "tone": 1, "even": 50, "auto": 1, "hum": HUM_OFF},
    "strongest": {"vad": 97, "grace": 60, "gate": -25, "tone": 3, "even": 70, "auto": 1, "hum": HUM_OFF},
}
STRENGTH_TEXT = [("gentle", "Gentle"), ("normal", "Normal"), ("strong", "Strong"), ("strongest", "Strongest")]

# may still change the microphone's volume: the volume controls (plasmashell = the panel's audio icon, kded6 = the
# volume keys, System Settings, pavucontrol, pactl for scripts...)
MIXERS = ("plasmashell", "kded6", "systemsettings", "kcmshell6", "kmix", "pavucontrol", "pavucontrol-qt", "pactl",
          "pamixer", "ncpamixer", "pasystray", "pulsemixer")


@dataclass
class Mic:
    name: str            # PipeWire node name
    title: str
    icon: str
    plugged: bool = True
    usb: bool = False


@dataclass
class State:
    filter: Optional[str]        # "ours" / "legacy" / None
    filter_mic: str              # the microphone the filter listens to
    strength: str                # the preset the tuning matches, or "custom"
    tune: Dict[str, float]
    live: bool                   # the running filter is ours and new enough to be tuned without a restart
    guard: Optional[str]
    default: str                 # the default microphone now
    running: bool                # the filtered microphone exists now
    volume: Optional[int] = None # the picked microphone's volume (%), None = not plugged in


# ---------------------------------------------------------------- small helpers
def _run(cmd: List[str], timeout: float = 15) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                              env={**os.environ, "LC_ALL": "C.UTF-8"})
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(cmd, 1, "", str(e))


def _user(*args: str) -> subprocess.CompletedProcess:
    return _run(["systemctl", "--user", *args], timeout=30)


def available() -> bool:
    return bool(shutil.which("pactl")) and _run(["pactl", "info"], 5).returncode == 0


def packages_for(tune: Optional[Dict[str, float]] = None) -> List[str]:
    """What the filter needs: the base parts, DeepFilterNet for the Best engine, LSP for Auto level."""
    t = clamp(tune or {})
    return PACKAGES + ([DFN_PACKAGE] if t["engine"] >= 0.5 else []) + ([LSP_PACKAGE] if t["auto"] >= 0.5 else [])


ALL_PACKAGES = PACKAGES + [DFN_PACKAGE, LSP_PACKAGE]


def missing_all() -> List[str]:
    """Everything any setting may use (Best engine, Auto level too) - installed in one go with the filter."""
    from plundergear import pkgdb          # pacman's record read: no pacman -T on the window's thread
    return pkgdb.missing(ALL_PACKAGES)


def missing(tune: Optional[Dict[str, float]] = None) -> List[str]:
    from plundergear import pkgdb
    return pkgdb.missing(packages_for(tune))


def _settings() -> Dict[str, str]:
    try:
        return json.loads(SETTINGS.read_text())
    except (OSError, ValueError):
        return {}


def _save(**kw):
    s = _settings()
    s.update(kw)
    DATA.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(s, indent=1))


def _to_backup(path: Path):
    BACKUP.mkdir(parents=True, exist_ok=True)
    dst = BACKUP / path.name
    if dst.exists():
        dst = BACKUP / f"{path.name}.{int(time.time())}"
    shutil.move(str(path), str(dst))


# ---------------------------------------------------------------- what is there
def _sources() -> list:
    p = _run(["pactl", "-f", "json", "list", "sources"], 10)
    try:
        return json.loads(p.stdout) if p.returncode == 0 else []
    except ValueError:
        return []


def _clean_title(desc: str) -> str:
    for tail in (" Mono", " Analog Stereo", " Digital Stereo", " Multichannel", " Stereo"):
        if desc.endswith(tail) and len(desc) > len(tail) + 3:
            return desc[: -len(tail)]
    return desc


def mics(extra: str = "") -> List[Mic]:
    """The real microphones (no speaker monitors, no filters). `extra` = a saved one that isn't plugged in now."""
    out: List[Mic] = []
    for s in _sources():
        pr = s.get("properties", {})
        if s.get("monitor_source") or pr.get("device.class") == "monitor":
            continue
        if not pr.get("device.api") or pr.get("node.virtual") in ("true", True) or s.get("name") == FILTER_NODE:
            continue
        bus = pr.get("device.bus", "")
        ff = pr.get("device.form_factor", "")
        icon = ("audio-headset" if ff in ("headset", "headphone") else
                "audio-input-microphone")
        title = next((t.replace(" (null)", "").strip() for t in (s.get("description"), pr.get("node.nick"),
                      pr.get("device.nick"), pr.get("alsa.card_name")) if t and "(null)" != t.strip()), "Microphone")
        out.append(Mic(s["name"], _clean_title(title), icon, True, bus == "usb"))
    if extra and extra != FILTER_NODE and all(m.name != extra for m in out):
        title = extra
        m = re.match(r"alsa_input\.(?:usb|pci)-(.+?)(?:-\d\d)?\.[\w-]+$", extra)
        if m:
            title = re.sub(r"_[A-Z0-9]{8,}$", "", m.group(1)).replace("_", " ")
            title = re.sub(r"^(\w+) Inc ", r"\1 ", title)
        out.append(Mic(extra, title, "audio-input-microphone", False, extra.startswith("alsa_input.usb")))
    return out


def _legacy_filter_files() -> List[Path]:
    found = []
    for d in ("pipewire/pipewire.conf.d", "pipewire/filter-chain.conf.d"):
        for f in sorted((CONF / d).glob("*.conf")):
            try:
                if "librnnoise_ladspa" in f.read_text(errors="replace"):
                    found.append(f)
            except OSError:
                pass
    return found


def _legacy_guard_files() -> List[Path]:
    out = []
    for f in sorted((CONF / "pipewire/pipewire-pulse.conf.d").glob("*.conf")):
        if f == GUARD_CONF:
            continue
        try:
            if "block-source-volume" in f.read_text(errors="replace"):
                out.append(f)
        except OSError:
            pass
    return out


def _conf_target(text: str) -> str:
    m = re.search(r'target\.object\s*=\s*"([^"]+)"', text)
    return m.group(1) if m else ""


_CONF_KEYS = {"vad": "VAD Threshold (%)", "grace": "VAD Grace Period (ms)", "gate": "Threshold (dB)",
              "hum": "Freq"}


def clamp(tune: Dict[str, float]) -> Dict[str, float]:
    out = dict(TUNE_DEFAULT)
    for k, (lo, hi) in TUNE_RANGE.items():
        try:
            out[k] = min(hi, max(lo, float(tune.get(k, out[k]))))
        except (TypeError, ValueError):
            pass
    return out


def _conf_tune(text: str) -> Dict[str, float]:
    m = re.search(r"^# tune: (\{.*\})$", text, re.M)          # our newer files carry the whole tuning
    if m:
        try:
            return clamp(json.loads(m.group(1)))
        except ValueError:
            pass
    t = {}
    for k, name in _CONF_KEYS.items():
        m = re.search(r'"' + re.escape(name) + r'"\s*=\s*([-\d.eE]+)', text)
        if m:
            t[k] = float(m.group(1))
        elif k == "gate":                 # an older file with PipeWire's own gate (linear open threshold)
            m = re.search(r'"Open Threshold"\s*=\s*([-\d.eE]+)', text)
            if m:
                v = float(m.group(1))
                t[k] = round(20 * math.log10(v), 1) if v > 0 else GATE_OFF
    return clamp(t)


def preset_of(tune: Dict[str, float]) -> str:
    for k, p in PRESETS.items():
        if all(abs(tune.get(x, 0) - v) < 0.6 for x, v in p.items()):
            return k
    return "custom"


def strong_hardware(cpuinfo: Optional[str] = None, meminfo: Optional[str] = None,
                    threads: Optional[int] = None) -> bool:
    """Enough for DeepFilterNet (the Best engine) all day (user 12-09): AVX2 (its maths), at least 8 threads and
    8 GB of memory, and not a low-power chip (Celeron, Pentium, Atom, Athlon Silver/Gold, N100-style)."""
    try:
        info = cpuinfo if cpuinfo is not None else Path("/proc/cpuinfo").read_text()
    except OSError:
        return False
    model = (re.search(r"^model name\s*:\s*(.*)$", info, re.M) or [None, ""])[1]
    if re.search(r"Celeron|Pentium|Atom|Athlon (Silver|Gold)|\bN\d{2,3}\b|\bN\d{4}\b", model or "", re.I):
        return False
    if not re.search(r"^flags\s*:.*\bavx2\b", info, re.M):
        return False
    if (threads if threads is not None else (os.cpu_count() or 1)) < 8:
        return False
    try:
        mem = meminfo if meminfo is not None else Path("/proc/meminfo").read_text()
        mem_kb = int(re.search(r"^MemTotal:\s*(\d+)", mem, re.M).group(1))
    except (OSError, AttributeError, ValueError):
        return False
    return mem_kb >= 7.5 * 1024 * 1024          # "8 GB" machines show a little less


def first_tune() -> Dict[str, float]:
    """The very first switch-on (user 12-09): Normal (natural voice, Auto level), DeepFilterNet on a strong
    machine, RNNoise on a weaker one."""
    t = dict(PRESETS["normal"])
    t["engine"] = 1 if strong_hardware() else 0
    return clamp(t)


def saved_tune() -> Dict[str, float]:
    st = _settings()
    if isinstance(st.get("tune"), dict):
        return clamp(st["tune"])
    if st.get("strength") in PRESETS:
        return clamp(PRESETS[st["strength"]])
    return first_tune()


def _enabled(unit: str) -> bool:
    return _user("is-enabled", "--quiet", unit).returncode == 0


def state() -> State:
    st = _settings()
    filt, fmic, tune, live = None, st.get("mic", ""), saved_tune(), False
    if _enabled(FILTER_UNIT) and FILTER_CONF.exists():
        filt = "ours"
        text = FILTER_CONF.read_text(errors="replace")
        fmic, tune, live = _conf_target(text) or fmic, _conf_tune(text), "# graph: " in text
        if _conf_target(text) == AEC_NODE:
            fmic = st.get("mic", "") or fmic
    else:
        leg = _legacy_filter_files()
        if leg:
            filt = "legacy"
            text = leg[0].read_text(errors="replace")
            fmic, tune = _conf_target(text) or fmic, _conf_tune(text)
    guard = "ours" if GUARD_CONF.exists() else ("legacy" if _legacy_guard_files() else None)
    default = _run(["pactl", "get-default-source"], 5).stdout.strip()
    running = any(s.get("name") == FILTER_NODE for s in _sources())
    if not fmic and default and default != FILTER_NODE:
        fmic = default
    global _echo_allowed
    _echo_allowed = echo_ok(fmic)
    return State(filt, fmic, preset_of(tune), tune, live, guard, default, running, volume(fmic))


def echo_ok(mic: str) -> bool:
    """Echo removal only works when the microphone and the speakers are on the SAME sound card: two USB
    devices run on two clocks and WebRTC's echo removal then gives only hiss (PipeWire issue 2165;
    11-24: Seiren Mini mic + BlackShark headset)."""
    def card(kind, name):
        p = _run(["pactl", "-f", "json", "list", kind], 10)
        try:
            for s in json.loads(p.stdout or "[]"):
                if s.get("name") == name:
                    return (s.get("properties") or {}).get("alsa.card")
        except ValueError:
            pass
        return None
    sink = _run(["pactl", "get-default-sink"], 5).stdout.strip()
    a, b = card("sources", mic), card("sinks", sink)
    return a is not None and a == b


VOLUME_MAX = 150        # above 100% PipeWire adds gain in software: a quiet microphone gets louder (and its hiss too)


def volume(name: str) -> Optional[int]:
    """The microphone's volume in % (the loudest channel), None = no such microphone now."""
    if not name:
        return None
    p = _run(["pactl", "get-source-volume", name], 5)
    vals = [int(v) for v in re.findall(r"(\d+)%", p.stdout)] if p.returncode == 0 else []
    return max(vals) if vals else None


def set_volume(name: str, pct: int) -> bool:
    """pactl is one of the volume controls the guard lets through."""
    pct = max(0, min(VOLUME_MAX, int(pct)))
    return _run(["pactl", "set-source-volume", name, f"{pct}%"], 5).returncode == 0


# ---------------------------------------------------------------- noise filter
def gate_ok() -> bool:
    return os.path.exists(GATE_PLUGIN)


_echo_allowed = True          # set from echo_ok() when the filter is written for a microphone


def stages(tune: Dict[str, float]) -> List[str]:
    """The parts of the filter chain for this tuning (only what is installed). Changing these needs a restart
    of the filter; everything else changes live."""
    t = clamp(tune)
    best = t["engine"] >= 0.5 and os.path.exists(DFN_PLUGIN)
    out = (["echo"] if t["echo"] >= 0.5 and _echo_allowed else []) + ["hum", "deepfilter" if best else "rnnoise"]
    if gate_ok():
        out.append("gate")
    out.append("tone")
    if os.path.exists(COMP_PLUGIN):
        out.append("even")
    if os.path.exists(LSP_PLUGIN):
        out.append("auto")
    if os.path.exists(LIMIT_PLUGIN):
        out.append("limit")
    return out


def _params(tune: Dict[str, float], st: Optional[List[str]] = None) -> Dict[str, float]:
    """The live controls of the chain for this tuning."""
    t = clamp(tune)
    st = stages(t) if st is None else st
    p: Dict[str, float] = {"hum:Freq": float(round(t["hum"]))}
    if "rnnoise" in st:
        p["rnnoise:VAD Threshold (%)"] = float(round(t["vad"]))
        p["rnnoise:VAD Grace Period (ms)"] = float(round(t["grace"]))
    if "deepfilter" in st:                       # how many dB of noise it may take away
        p["deepfilter:Attenuation Limit (dB)"] = float(round(t["vad"]))
    if "gate" in st:
        p["gate:Threshold (dB)"] = float(round(t["gate"]))
    low, pres, ess = TONE_EQ[int(round(t["tone"]))]
    p.update({"low:Gain": float(low), "presence:Gain": float(pres), "deess:Gain": float(ess)})
    if "even" in st:
        e = t["even"] / 100.0
        p.update({"even:Threshold level (dB)": round(-8 - 16 * e, 1), "even:Ratio (1:n)": round(1 + 5 * e, 2),
                  "even:Makeup gain (dB)": round(9 * e, 1)})
    if "auto" in st:
        p["auto:Bypass"] = 0.0 if t["auto"] >= 0.5 else 1.0
    return p


def _node(name: str, kind: str, label: str, plugin: str = "", controls: Optional[Dict[str, float]] = None) -> str:
    ctl = " ".join(f'"{k}" = {v}' for k, v in (controls or {}).items())
    return (f"                    {{ type = {kind} name = {name}" + (f" plugin = {plugin}" if plugin else "") +
            f' label = "{label}"' + (f" control = {{ {ctl} }}" if ctl else "") + " }\n")


# (node, its input port, its output port)
_PORTS = {"hum": ("In", "Out"), "rnnoise": ("Input", "Output"), "deepfilter": ("Audio In", "Audio Out"),
          "gate": ("Input", "Output"), "low": ("In", "Out"), "presence": ("In", "Out"), "deess": ("In", "Out"),
          "even": ("Input", "Output"), "auto": ("Input", "Output"), "limit": ("Input 1", "Output 1")}


def filter_conf(mic: str, tune: Dict[str, float], node: str = FILTER_NODE, title: str = FILTER_TITLE) -> str:
    """The filter's own PipeWire client: [echo removal] -> low cut -> RNNoise / DeepFilterNet -> gate ->
    voice colour (EQ) -> even volume (compressor) -> auto level -> limiter -> "Microphone (noise filter)"."""
    t = clamp(tune)
    st = stages(t)
    p = _params(t, st)
    def c(prefix):
        return {k.split(":", 1)[1]: v for k, v in p.items() if k.startswith(prefix + ":")}
    nodes, chain = "", []
    nodes += _node("hum", "builtin", "bq_highpass", controls={"Freq": p["hum:Freq"], "Q": 0.707})
    chain.append("hum")
    if "deepfilter" in st:
        nodes += _node("deepfilter", "ladspa", "deep_filter_mono", DFN_PLUGIN, c("deepfilter"))
        chain.append("deepfilter")
    else:
        nodes += _node("rnnoise", "ladspa", "noise_suppressor_mono", PLUGIN,
                       dict(c("rnnoise"), **{"Retroactive VAD Grace (ms)": 30}))
        chain.append("rnnoise")
    if "gate" in st:
        nodes += _node("gate", "ladspa", "gate", GATE_PLUGIN, dict(c("gate"), **{
            "Attack (ms)": 3, "Hold (ms)": 150, "Decay (ms)": 80, "Range (dB)": -90,
            "Output select (-1 = key listen, 0 = gate, 1 = bypass)": 0}))
        chain.append("gate")
    nodes += _node("low", "builtin", "bq_lowshelf", controls={"Freq": 180.0, "Q": 0.707, "Gain": p["low:Gain"]})
    nodes += _node("presence", "builtin", "bq_peaking", controls={"Freq": 3500.0, "Q": 0.9,
                                                                   "Gain": p["presence:Gain"]})
    nodes += _node("deess", "builtin", "bq_peaking", controls={"Freq": 7000.0, "Q": 2.0, "Gain": p["deess:Gain"]})
    chain += ["low", "presence", "deess"]
    if "even" in st:
        nodes += _node("even", "ladspa", "sc4m", COMP_PLUGIN, dict(c("even"), **{
            "RMS/peak": 0.3, "Attack time (ms)": 8, "Release time (ms)": 160, "Knee radius (dB)": 6}))
        chain.append("even")
    if "auto" in st:
        nodes += _node("auto", "ladspa", "http://lsp-plug.in/plugins/ladspa/autogain_mono", LSP_PLUGIN,
                       dict(c("auto"), **{"Desired loudness level (LUFS)": -20,
                                          "The level of silence (LUFS)": -60,
                                          "Enable maximum amplification gain limitation": 1,
                                          "The maximum amplification gain (dB)": 18}))
        chain.append("auto")
    if "limit" in st:
        nodes += _node("limit", "ladspa", "fastLookaheadLimiter", LIMIT_PLUGIN,
                       {"Input gain (dB)": 0, "Limit (dB)": -1, "Release time (s)": 0.08})
        chain.append("limit")
    links = "".join(f'                    {{ output = "{a}:{_PORTS[a][1]}" input = "{b}:{_PORTS[b][0]}" }}\n'
                    for a, b in zip(chain, chain[1:]))
    source = mic
    echo = ""
    if "echo" in st:
        # WebRTC echo removal before everything: it hears what the speakers play (their monitor) and takes it
        # out of the microphone; the chain then listens to its output instead of the microphone
        source = AEC_NODE if node == FILTER_NODE else node + "_echo"
        echo = f"""    {{ name = libpipewire-module-echo-cancel
        args = {{
            library.name = aec/libspa-aec-webrtc
            monitor.mode = true
            # WebRTC works in 10 ms blocks; at the usual 1024 the source ran dry ~25 times a second (the
            # stutter); 1920 = 40 ms blocks: no gaps (VM: 0 errors in 5 s), a little more delay
            node.latency = 1920/48000
            audio.rate = 48000
            audio.channels = 1
            audio.position = [ MONO ]
            capture.props = {{ node.name = "capture.{source}" target.object = "{mic}" node.passive = true }}
            source.props = {{ node.name = "{source}" node.description = "PlunderGear echo removal"
                             node.virtual = true }}
        }}
    }}
"""
    return f"""# PlunderGear: microphone filter - its own small PipeWire client
# {mic} -> {" -> ".join(st)} -> "{title}" ({node})
# graph: {",".join(st)}
# tune: {json.dumps(t)}
context.properties = {{
    log.level = 0
}}
context.spa-libs = {{
    audio.convert.* = audioconvert/libspa-audioconvert
    support.*       = support/libspa-support
}}
context.modules = [
    {{ name = libpipewire-module-rt
        args = {{ }}
        flags = [ ifexists nofail ]
    }}
    {{ name = libpipewire-module-protocol-native }}
    {{ name = libpipewire-module-client-node }}
    {{ name = libpipewire-module-adapter }}
{echo}    {{ name = libpipewire-module-filter-chain
        args = {{
            node.description = "{title}"
            media.name = "{title}"
            filter.graph = {{
                nodes = [
{nodes}                ]
                links = [
{links}                ]
                inputs = [ "{chain[0]}:{_PORTS[chain[0]][0]}" ]
                outputs = [ "{chain[-1]}:{_PORTS[chain[-1]][1]}" ]
            }}
            capture.props = {{
                node.name = "capture.{node}"
                node.passive = true
                audio.rate = 48000
                audio.channels = 1
                audio.position = [ MONO ]
                target.object = "{source}"
            }}
            playback.props = {{
                node.name = "{node}"
                media.class = "Audio/Source"
                audio.rate = 48000
                audio.channels = 1
                audio.position = [ MONO ]
            }}
        }}
    }}
]
"""


def _graph_of(text: str) -> str:
    m = re.search(r"^# graph: (.*)$", text, re.M)
    return m.group(1).strip() if m else ""


def _node_id(name: str) -> Optional[int]:
    p = _run(["pw-dump", "Node"], 10)
    try:
        for o in json.loads(p.stdout or "[]"):
            if ((o.get("info") or {}).get("props") or {}).get("node.name") == name:
                return o["id"]
    except (ValueError, KeyError, TypeError):
        pass
    return None


def live_set(tune: Dict[str, float], node: str = FILTER_NODE) -> bool:
    """Change a running filter's tuning at once (no restart): its controls sit on its capture node."""
    nid = _node_id("capture." + node)
    if nid is None:
        return False
    pod = " ".join(f'"{k}" {v}' for k, v in _params(tune).items())
    return _run(["pw-cli", "set-param", str(nid), "Props", "{ params = [ " + pod + " ] }"], 5).returncode == 0


def save_tune(tune: Dict[str, float], st: "State") -> str:
    """Keep the tuning: the running filter gets it live and its file is rewritten for the next start (no
    restart); an older filter without the new parts is started again once."""
    tune = clamp(tune)
    _save(tune=tune, strength=preset_of(tune))
    if not st.filter:
        return ""
    if missing(tune):
        return "parts"
    running = FILTER_CONF.read_text(errors="replace") if FILTER_CONF.exists() else ""
    if st.filter == "ours" and st.live and _graph_of(running) == ",".join(stages(tune)):
        try:
            FILTER_CONF.write_text(filter_conf(st.filter_mic, tune))
        except OSError as e:
            return str(e)
        live_set(tune)
        return ""
    return filter_on(st.filter_mic, tune)          # a part comes or goes (engine, echo...): started again once


def _filter_unit() -> str:
    return f"""[Unit]
Description=PlunderGear microphone noise filter (RNNoise)
After=pipewire.service wireplumber.service
PartOf=pipewire.service

[Service]
ExecStart=/usr/bin/pipewire -c {FILTER_CONF}
Restart=always
RestartSec=2

[Install]
WantedBy=pipewire.service
"""


def _wait_node(node: str, present: bool = True, tries: int = 40) -> bool:
    for _ in range(tries):
        if any(s.get("name") == node for s in _sources()) == present:
            return True
        time.sleep(0.25)
    return False


def _drop_legacy_filter() -> bool:
    """Our filter replaces an older one: its file to the backup, PipeWire restarted once so it is gone."""
    leg = _legacy_filter_files()
    for f in leg:
        _to_backup(f)
    if leg:
        _user("restart", "pipewire.service", "pipewire-pulse.service", "wireplumber.service")
        _wait_node(FILTER_NODE, present=False, tries=20)
        time.sleep(1.0)
    return bool(leg)


def set_default(name: str) -> bool:
    for _ in range(20):
        if _run(["pactl", "set-default-source", name], 5).returncode == 0 and \
                _run(["pactl", "get-default-source"], 5).stdout.strip() == name:
            return True
        time.sleep(0.25)
    return False


def filter_on(mic: str, tune: Dict[str, float]) -> str:
    """Switch on (or change the microphone / tuning of) the filter. Returns an error text or ""."""
    global _echo_allowed
    _echo_allowed = echo_ok(mic)
    if missing(tune):
        return "parts"
    tune = clamp(tune)
    _save(mic=mic, tune=tune, strength=preset_of(tune))
    _drop_legacy_filter()
    DATA.mkdir(parents=True, exist_ok=True)
    UNITS.mkdir(parents=True, exist_ok=True)
    FILTER_CONF.write_text(filter_conf(mic, tune))
    (UNITS / FILTER_UNIT).write_text(_filter_unit())
    _user("daemon-reload")
    _user("enable", FILTER_UNIT)
    _user("restart", FILTER_UNIT)
    if not _wait_node(FILTER_NODE):
        log = _run(["journalctl", "--user", "-u", FILTER_UNIT, "-n", "5", "--no-pager", "-o", "cat"]).stdout.strip()
        return "The filtered microphone didn't appear." + (" " + log.splitlines()[-1] if log else "")
    if not set_default(FILTER_NODE):
        return "The filter runs, but it couldn't become the default microphone."
    return ""


def filter_off(mic: str) -> str:
    _user("disable", "--now", FILTER_UNIT)
    try:
        (UNITS / FILTER_UNIT).unlink()
    except OSError:
        pass
    _user("daemon-reload")
    _drop_legacy_filter()
    _wait_node(FILTER_NODE, present=False, tries=12)
    if mic and any(m.name == mic and m.plugged for m in mics()):
        set_default(mic)
    return ""


def pick(mic: str, st: State) -> str:
    """Use this microphone: the filter listens to it (if on), else it becomes the default."""
    _save(mic=mic)
    if st.filter:
        return filter_on(mic, st.tune)
    return "" if set_default(mic) else "It didn't become the default microphone."


# ---------------------------------------------------------------- programs can't turn it down
def _guard_text() -> str:
    mixers = "|".join(MIXERS)
    return f"""# PlunderGear: no program may change the microphone's volume (their auto gain turned it down while you spoke) -
# only the volume controls below: KDE's panel and volume keys, System Settings, pavucontrol...
# A later rule's quirks replace an earlier one's: everybody blocked first, then the volume controls freed again.
pulse.rules = [
    {{
        matches = [ {{ application.process.binary = "~.*" }} ]
        actions = {{ quirks = [ block-source-volume ] }}
    }}
    {{
        matches = [ {{ application.process.binary = "~^({mixers})$" }} ]
        actions = {{ quirks = [ ] }}
    }}
]
"""


def _drop_keepers():
    """The older "put it back to 100%" services (ours from before, the own installer's) - not needed any more."""
    for unit in (KEEPER_UNIT, LEGACY_KEEPER):
        if _enabled(unit) or _user("is-active", "--quiet", unit).returncode == 0:
            _user("disable", "--now", unit)
    try:
        (UNITS / KEEPER_UNIT).unlink()
    except OSError:
        pass
    try:
        KEEPER_SCRIPT.unlink()
    except OSError:
        pass
    _user("daemon-reload")


def guard_set(on: bool) -> str:
    _drop_keepers()
    if on:
        GUARD_CONF.parent.mkdir(parents=True, exist_ok=True)
        GUARD_CONF.write_text(_guard_text())
        for f in _legacy_guard_files():          # the older list-of-programs rule: ours covers it
            _to_backup(f)
    else:
        for f in [GUARD_CONF] + _legacy_guard_files():
            if f.exists():
                (_to_backup(f) if f != GUARD_CONF else f.unlink())
    _user("restart", "pipewire-pulse.service")
    return ""


def refresh_files():
    """An older copy of our rule (switched on earlier): bring it up to date, take over an older keeper."""
    try:
        if GUARD_CONF.exists() and GUARD_CONF.read_text() != _guard_text():
            GUARD_CONF.write_text(_guard_text())
            _user("restart", "pipewire-pulse.service")
        if KEEPER_SCRIPT.exists():
            _drop_keepers()
    except OSError:
        pass


# ---------------------------------------------------------------- test it: hear yourself live
TRY_DIR = Path(tempfile.gettempdir()) / f"plundergear-mic-{os.getuid()}"
TRY_NODE = "plundergear_try_source"
LISTEN_NODE = "plundergear_listen"


def _die_with_us():
    """A helper never outlives PlunderGear (also when it is killed)."""
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").prctl(1, signal.SIGTERM)       # PR_SET_PDEATHSIG
    except (OSError, AttributeError):
        pass


_spawn_q = None


def _popen(cmd: List[str], **kw) -> subprocess.Popen:
    """Started from ONE thread that lives as long as the app: the kernel's "die with the parent" signal follows
    the thread that started a child, so a helper started from a short worker thread would end with it."""
    global _spawn_q
    import queue
    import threading
    if _spawn_q is None:
        _spawn_q = queue.Queue()

        def spawner():
            while True:
                args, kwargs, box, done = _spawn_q.get()
                try:
                    box.append(subprocess.Popen(args, stdout=kwargs.pop("stdout", subprocess.DEVNULL),
                                                stderr=subprocess.DEVNULL, preexec_fn=_die_with_us, **kwargs))
                except OSError as e:
                    box.append(e)
                done.set()
        threading.Thread(target=spawner, daemon=True, name="plundergear-mic-spawner").start()
    box, done = [], threading.Event()
    _spawn_q.put((cmd, kw, box, done))
    done.wait()
    if isinstance(box[0], Exception):
        raise box[0]
    return box[0]


def _end(p: Optional[subprocess.Popen]):
    if p is not None and p.poll() is None:
        p.terminate()
        try:
            p.wait(timeout=2)
        except subprocess.TimeoutExpired:
            p.kill()


class Listen:
    """Hear yourself live through the headphones: the microphone (or the filter's output) looped back to the
    speakers. With the filter on and tunable, its own output is heard (and tuned live - every program hears the
    same); otherwise a short-lived own copy of the filter runs while the test is open. Also measures two levels
    (the plain microphone, what others hear) for the meter."""

    def __init__(self, mic: str, st: State, tune: Dict[str, float]):
        self.mic, self.tune = mic, clamp(tune)
        self.own = bool(st.filter == "ours" and st.live and st.running)
        self.node = FILTER_NODE if self.own else TRY_NODE
        self.helper = self.loop = None
        self.meters: List[subprocess.Popen] = []
        self.level = {"raw": -90.0, "clean": -90.0}
        self.filtered = True
        self.alive = True

    def start(self) -> str:
        if not self.own:
            if missing():
                self.node = None
            else:
                TRY_DIR.mkdir(parents=True, exist_ok=True)
                conf = TRY_DIR / "try-filter.conf"
                conf.write_text(filter_conf(self.mic, self.tune, TRY_NODE, "PlunderGear test filter"))
                self.helper = _popen(["pipewire", "-c", str(conf)])
                if not _wait_node(TRY_NODE, tries=24):
                    self.node = None
        if self.node is None:
            self.filtered = False
        self._meter("raw", self.mic)
        if self.node:
            self._meter("clean", self.node)
        self.route(self.filtered)
        return "" if self.loop is not None else "pw-loopback is missing."

    def route(self, filtered: bool):
        """Which sound goes to the headphones: with the filter or without."""
        self.filtered = bool(filtered and self.node)
        _end(self.loop)
        src = self.node if self.filtered else self.mic
        try:
            self.loop = _popen(["pw-loopback", "-n", LISTEN_NODE, "-c", "1", "-m", "[ MONO ]", "-l", "10",
                                # the target inside -i: -i replaces what -C would set
                                "-i", f'target.object="{src}" node.dont-reconnect=true',
                                "-o", 'media.name="PlunderGear: hear yourself" '
                                      'node.description="PlunderGear: hear yourself"'])
        except OSError:
            self.loop = None

    def set_tune(self, tune: Dict[str, float]):
        self.tune = clamp(tune)
        if self.node:
            live_set(self.tune, self.node)

    def _meter(self, key: str, target: str):
        try:
            p = _popen(["pw-record", "--target", target, "--rate", "16000", "--channels", "1", "--format", "s16",
                        "--latency", "30ms", "--raw", "-"], stdout=subprocess.PIPE)
        except OSError:
            return
        self.meters.append(p)

        def read():
            import array
            chunk = 16000 // 25 * 2                     # 40 ms
            while self.alive and p.poll() is None:
                data = p.stdout.read(chunk)
                if not data:
                    break
                a = array.array("h", data[: len(data) // 2 * 2])
                peak = max((abs(x) for x in a), default=0)
                db = 20 * math.log10(peak / 32768) if peak else -90.0
                old = self.level[key]
                self.level[key] = db if db > old else max(db, old - 2.5)      # falls slowly, like a meter
        import threading
        threading.Thread(target=read, daemon=True).start()

    def stop(self):
        self.alive = False
        for p in [self.loop, self.helper] + self.meters:
            _end(p)
        self.loop = self.helper = None
        self.meters = []


_listen: Optional[Listen] = None


def listen_start(mic: str, st: State, tune: Dict[str, float]) -> str:
    global _listen
    listen_stop()
    _listen = Listen(mic, st, tune)
    err = _listen.start()
    if err:
        listen_stop()
    return err


def listening() -> Optional[Listen]:
    return _listen


def listen_stop():
    global _listen
    if _listen is not None:
        _listen.stop()
    _listen = None


import atexit                                                        # noqa: E402
atexit.register(listen_stop)
