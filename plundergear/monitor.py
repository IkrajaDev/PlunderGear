# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Live numbers for Deck's small system monitor - read from /proc and /sys (no root, no extra tools;
nvidia-smi only when an NVIDIA card is there). Sampler.sample() is cheap: call it once a second."""

import glob
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


def _read(path: str) -> str:
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


def _int(path: str) -> Optional[int]:
    try:
        return int(_read(path).strip())
    except ValueError:
        return None


@dataclass
class Gpu:
    name: str
    busy: Optional[int] = None          # %
    vram_used: Optional[int] = None     # bytes
    vram_total: Optional[int] = None
    temp: Optional[float] = None        # °C (edge)
    power: Optional[float] = None       # W
    temp_hot: Optional[float] = None    # °C hotspot (junction)
    temp_mem: Optional[float] = None    # °C video memory
    clock: Optional[float] = None       # MHz graphics core
    clock_mem: Optional[float] = None   # MHz video memory


@dataclass
class Sample:
    cpu: float = 0.0                    # % of all cores
    cpu_temp: Optional[float] = None
    cpu_mhz: Optional[float] = None
    cores: List[float] = field(default_factory=list)       # % per thread
    mem_cache: int = 0
    modules: List[float] = field(default_factory=list)     # °C per memory module that has a sensor
    mem_used: int = 0
    mem_total: int = 0
    swap_used: int = 0
    swap_total: int = 0
    gpus: List[Gpu] = field(default_factory=list)
    net_down: float = 0.0               # bytes/s
    net_up: float = 0.0
    net_name: str = ""
    disk_read: float = 0.0              # bytes/s
    disk_write: float = 0.0
    uptime: float = 0.0


def _cpu_hwmon() -> Optional[str]:
    """temp input of the processor's sensor: k10temp (AMD Tctl), zenpower, coretemp (Intel package)."""
    for hw in glob.glob("/sys/class/hwmon/hwmon*"):
        name = _read(os.path.join(hw, "name")).strip()
        if name in ("k10temp", "zenpower", "coretemp", "cpu_thermal"):
            for i in range(1, 12):
                label = _read(os.path.join(hw, f"temp{i}_label")).strip()
                if label in ("Tctl", "Tdie", "Package id 0", "") or name == "cpu_thermal":
                    p = os.path.join(hw, f"temp{i}_input")
                    if os.path.exists(p):
                        return p
    return None


def _module_sensors() -> List[str]:
    """temp inputs of memory modules (DDR5 spd5118, DDR4 jc42), in slot order."""
    found = []
    for hw in glob.glob("/sys/class/hwmon/hwmon*"):
        if _read(os.path.join(hw, "name")).strip() in ("spd5118", "jc42"):
            p = os.path.join(hw, "temp1_input")
            if os.path.exists(p):
                found.append((os.path.realpath(os.path.join(hw, "device")), p))
    return [p for _d, p in sorted(found)]


def _amd_cards() -> List[str]:
    """/sys/class/drm/cardN/device folders of cards that tell their load (amdgpu)."""
    out = []
    for c in sorted(glob.glob("/sys/class/drm/card[0-9]")):
        dev = os.path.join(c, "device")
        if os.path.exists(os.path.join(dev, "gpu_busy_percent")):
            out.append(dev)
    return out


def _real_ifaces() -> List[str]:
    """Network cards with hardware behind them (not lo, docker, bridges, VPN tunnels)."""
    out = []
    for p in glob.glob("/sys/class/net/*"):
        if os.path.exists(os.path.join(p, "device")):
            out.append(os.path.basename(p))
    return out


def _whole_disks() -> List[str]:
    return [os.path.basename(p) for p in glob.glob("/sys/block/*")
            if not os.path.basename(p).startswith(("loop", "zram", "ram", "sr", "dm-", "md"))]


class Sampler:
    def __init__(self, gpu_names: Optional[List[str]] = None):
        self._cpu_prev: Optional[Tuple[int, int]] = None
        self._core_prev: Dict[str, Tuple[int, int]] = {}
        self._modules = _module_sensors()
        self._net_prev: Optional[Tuple[float, int, int]] = None
        self._disk_prev: Optional[Tuple[float, int, int]] = None
        self._cpu_temp = _cpu_hwmon()
        self._amd = _amd_cards()
        self._nvidia = bool(shutil.which("nvidia-smi")) and any("nvidia" in (n or "").lower()
                                                                 for n in (gpu_names or []))
        self._names = gpu_names or []
        self._ifaces = _real_ifaces()
        self._disks = _whole_disks()
        self._nv_cache: Tuple[float, List[Gpu]] = (0.0, [])

    # -- pieces
    def _cpu(self, s: Sample):
        stat = _read("/proc/stat")
        for line in stat.splitlines()[1:]:
            if not line.startswith("cpu"):
                break
            w = line.split()
            try:
                v = [int(x) for x in w[1:9]]
            except ValueError:
                continue
            idle, total = v[3] + v[4], sum(v)
            prev = self._core_prev.get(w[0])
            if prev and total > prev[0]:
                s.cores.append(max(0.0, min(100.0, 100.0 * (1 - (idle - prev[1]) / (total - prev[0])))))
            else:
                s.cores.append(0.0)
            self._core_prev[w[0]] = (total, idle)
        parts = stat.split("\n", 1)[0].split()[1:]
        try:
            vals = [int(x) for x in parts]
        except ValueError:
            return
        idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
        total = sum(vals[:8])
        if self._cpu_prev:
            dt, di = total - self._cpu_prev[0], idle - self._cpu_prev[1]
            s.cpu = max(0.0, min(100.0, 100.0 * (dt - di) / dt)) if dt > 0 else 0.0
        self._cpu_prev = (total, idle)
        if self._cpu_temp:
            v = _int(self._cpu_temp)
            s.cpu_temp = v / 1000 if v is not None else None
        mhz = [float(l.split(":")[1]) for l in _read("/proc/cpuinfo").splitlines() if l.startswith("cpu MHz")]
        s.cpu_mhz = sum(mhz) / len(mhz) if mhz else None

    @staticmethod
    def _mem(s: Sample):
        m = {}
        for line in _read("/proc/meminfo").splitlines():
            k, _, v = line.partition(":")
            try:
                m[k] = int(v.split()[0]) * 1024
            except (ValueError, IndexError):
                pass
        s.mem_total = m.get("MemTotal", 0)
        s.mem_used = s.mem_total - m.get("MemAvailable", 0)
        s.swap_total = m.get("SwapTotal", 0)
        s.swap_used = s.swap_total - m.get("SwapFree", 0)
        s.mem_cache = m.get("Cached", 0) + m.get("Buffers", 0)

    def _modules_temp(self, s: Sample):
        for p in self._modules:
            v = _int(p)
            if v is not None:
                s.modules.append(v / 1000)

    def _gpu(self, s: Sample):
        for i, dev in enumerate(self._amd):
            g = Gpu(self._names[i] if i < len(self._names) else "Graphics card")
            g.busy = _int(os.path.join(dev, "gpu_busy_percent"))
            g.vram_used = _int(os.path.join(dev, "mem_info_vram_used"))
            g.vram_total = _int(os.path.join(dev, "mem_info_vram_total"))
            for hw in glob.glob(os.path.join(dev, "hwmon", "hwmon*")):
                for i in range(1, 4):
                    t = _int(os.path.join(hw, f"temp{i}_input"))
                    if t is None:
                        continue
                    label = _read(os.path.join(hw, f"temp{i}_label")).strip() or "edge"
                    if label == "edge":
                        g.temp = t / 1000
                    elif label == "junction":
                        g.temp_hot = t / 1000
                    elif label == "mem":
                        g.temp_mem = t / 1000
                for i in range(1, 3):
                    f = _int(os.path.join(hw, f"freq{i}_input"))
                    label = _read(os.path.join(hw, f"freq{i}_label")).strip()
                    if f is not None and label == "sclk":
                        g.clock = f / 1e6
                    elif f is not None and label == "mclk":
                        g.clock_mem = f / 1e6
                p = _int(os.path.join(hw, "power1_average")) or _int(os.path.join(hw, "power1_input"))
                g.power = p / 1e6 if p is not None else None
            s.gpus.append(g)
        if self._nvidia:
            at, cached = self._nv_cache
            if time.monotonic() - at > 2:          # nvidia-smi is slow-ish: every 2 s
                cached = []
                try:
                    out = subprocess.run(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,"
                                          "temperature.gpu,power.draw,clocks.gr,clocks.mem",
                                          "--format=csv,noheader,nounits"],
                                         capture_output=True, text=True, timeout=3).stdout
                    for line in out.strip().splitlines():
                        w = [x.strip() for x in line.split(",")]

                        def num(x):
                            try:
                                return float(x)
                            except ValueError:
                                return None
                        g = Gpu(w[0], int(num(w[1]) or 0), int((num(w[2]) or 0) * 2**20),
                                int((num(w[3]) or 0) * 2**20), num(w[4]), num(w[5]))
                        g.clock, g.clock_mem = num(w[6]), num(w[7])
                        cached.append(g)
                except (OSError, subprocess.SubprocessError, IndexError):
                    pass
                self._nv_cache = (time.monotonic(), cached)
            s.gpus += cached
        if not s.gpus:
            s.gpus = [Gpu(n) for n in self._names]      # name only (Intel: no load numbers in /sys)

    def _net(self, s: Sample):
        rx = tx = 0
        for line in _read("/proc/net/dev").splitlines()[2:]:
            name, _, rest = line.partition(":")
            if name.strip() in self._ifaces:
                v = rest.split()
                rx += int(v[0])
                tx += int(v[8])
        now = time.monotonic()
        if self._net_prev:
            dt = now - self._net_prev[0]
            if dt > 0:
                s.net_down = max(0.0, (rx - self._net_prev[1]) / dt)
                s.net_up = max(0.0, (tx - self._net_prev[2]) / dt)
        self._net_prev = (now, rx, tx)
        up = [i for i in self._ifaces if _read(f"/sys/class/net/{i}/operstate").strip() == "up"]
        s.net_name = up[0] if up else (self._ifaces[0] if self._ifaces else "")

    def _disk(self, s: Sample):
        rd = wr = 0
        for line in _read("/proc/diskstats").splitlines():
            w = line.split()
            if len(w) > 9 and w[2] in self._disks:
                rd += int(w[5]) * 512
                wr += int(w[9]) * 512
        now = time.monotonic()
        if self._disk_prev:
            dt = now - self._disk_prev[0]
            if dt > 0:
                s.disk_read = max(0.0, (rd - self._disk_prev[1]) / dt)
                s.disk_write = max(0.0, (wr - self._disk_prev[2]) / dt)
        self._disk_prev = (now, rd, wr)

    def sample(self) -> Sample:
        s = Sample()
        self._cpu(s)
        self._mem(s)
        self._modules_temp(s)
        self._gpu(s)
        self._net(s)
        self._disk(s)
        try:
            s.uptime = float(_read("/proc/uptime").split()[0])
        except (ValueError, IndexError):
            pass
        return s


class TopProcs:
    """The programs using the most processor right now (by name, all their processes together)."""

    def __init__(self):
        self._prev: Dict[int, int] = {}
        self._at = time.monotonic()
        self._hz = os.sysconf("SC_CLK_TCK")
        self._page = os.sysconf("SC_PAGE_SIZE")
        self._ncpu = os.cpu_count() or 1

    def top(self, n: int = 6) -> List[Tuple[str, float, int]]:
        """[(name, cpu % of the whole machine, memory bytes)]"""
        now = time.monotonic()
        dt = max(now - self._at, 0.001)
        self._at = now
        cur: Dict[int, int] = {}
        by: Dict[str, List[float]] = {}
        for pid in os.listdir("/proc"):
            if not pid.isdigit():
                continue
            st = _read(f"/proc/{pid}/stat")
            if not st:
                continue
            try:
                name = st[st.index("(") + 1:st.rindex(")")]
                rest = st[st.rindex(")") + 2:].split()
                if int(rest[6]) & 0x00200000:     # PF_KTHREAD: a kernel thread (kworker…), not a program
                    continue
                ticks = int(rest[11]) + int(rest[12])
                rss = int(rest[21]) * self._page
            except (ValueError, IndexError):
                continue
            p = int(pid)
            cur[p] = ticks
            cpu = 0.0
            if p in self._prev:
                cpu = 100.0 * (ticks - self._prev[p]) / self._hz / dt / self._ncpu
            e = by.setdefault(name, [0.0, 0])
            e[0] += max(cpu, 0.0)
            e[1] += rss
        self._prev = cur
        rows = sorted(((k, v[0], int(v[1])) for k, v in by.items()), key=lambda r: (-r[1], -r[2]))
        return rows[:n]


def mounted_space() -> List[Tuple[str, str, int, int]]:
    """[(mount point, label, used, total)] for the real file systems people care about."""
    out, seen = [], set()
    skip = ("/boot", "/efi", "/var", "/tmp", "/proc", "/sys", "/dev", "/run", "/snap", "/.snapshots")
    for line in _read("/proc/self/mounts").splitlines():
        w = line.split()
        if len(w) < 3:
            continue
        dev, mp, fs = w[0], w[1].replace("\\040", " "), w[2]
        if not dev.startswith("/dev/") or fs in ("squashfs", "iso9660", "vfat") and mp != "/":
            continue
        if mp != "/" and mp.startswith(skip):
            continue
        if dev in seen:                 # btrfs subvolumes of one drive: once
            continue
        try:
            st = os.statvfs(mp)
        except OSError:
            continue
        seen.add(dev)
        total = st.f_blocks * st.f_frsize
        used = total - st.f_bavail * st.f_frsize
        if total > 0:
            out.append((mp, os.path.basename(mp) or "System", used, total))
    return out


@dataclass
class DiskNow:
    name: str                       # sda, nvme0n1
    model: str
    size: int                       # bytes
    kind: str                       # "NVMe SSD", "SSD", "Hard disk", "USB drive"
    temp: Optional[float] = None
    read: float = 0.0               # bytes/s
    write: float = 0.0
    busy: float = 0.0               # % of the time the drive was working
    read_total: int = 0             # since the computer started
    write_total: int = 0


def _disk_temp_path(name: str) -> Optional[str]:
    dev = f"/sys/block/{name}/device"
    for pat in ("hwmon*/temp1_input", "hwmon/hwmon*/temp1_input"):      # nvme / drivetemp (SATA)
        hits = sorted(glob.glob(os.path.join(dev, pat)))
        if hits:
            return hits[0]
    return None


class DiskSampler:
    """Every whole drive on its own: speed, how busy, temperature, totals since start."""

    def __init__(self):
        self._prev: Dict[str, Tuple[float, int, int, int]] = {}
        self.disks: List[DiskNow] = []
        for n in sorted(_whole_disks()):
            size = (_int(f"/sys/block/{n}/size") or 0) * 512
            if size <= 0:
                continue
            model = (_read(f"/sys/block/{n}/device/model").strip() or
                     _read(f"/sys/block/{n}/device/name").strip() or n)
            usb = "/usb" in os.path.realpath(f"/sys/block/{n}")
            rot = _int(f"/sys/block/{n}/queue/rotational")
            kind = ("USB drive" if usb else "NVMe SSD" if n.startswith("nvme") else
                    "Hard disk" if rot == 1 else "SSD")
            d = DiskNow(n, " ".join(model.split()), size, kind)
            d._temp = _disk_temp_path(n)        # type: ignore[attr-defined]
            self.disks.append(d)

    def sample(self) -> List[DiskNow]:
        stats = {}
        for line in _read("/proc/diskstats").splitlines():
            w = line.split()
            if len(w) > 12:
                stats[w[2]] = (int(w[5]) * 512, int(w[9]) * 512, int(w[12]))
        now = time.monotonic()
        for d in self.disks:
            st = stats.get(d.name)
            if not st:
                continue
            rd, wr, ticks = st
            d.read_total, d.write_total = rd, wr
            prev = self._prev.get(d.name)
            if prev:
                dt = now - prev[0]
                if dt > 0:
                    d.read = max(0.0, (rd - prev[1]) / dt)
                    d.write = max(0.0, (wr - prev[2]) / dt)
                    d.busy = max(0.0, min(100.0, (ticks - prev[3]) / (dt * 10)))
            self._prev[d.name] = (now, rd, wr, ticks)
            p = getattr(d, "_temp", None)
            if p is None and int(now) % 5 == 0:      # a sensor can appear later (drivetemp switched on)
                p = d._temp = _disk_temp_path(d.name)   # type: ignore[attr-defined]
            v = _int(p) if p else None
            d.temp = v / 1000 if v is not None else None
        return self.disks


def network_details() -> Dict[str, object]:
    """Everything about the computer's own network connection (no internet asked)."""
    import ipaddress
    import json
    out: Dict[str, object] = {}

    def ipj(*args):
        try:
            return json.loads(subprocess.run(["ip", "-j", *args], capture_output=True, text=True,
                                             timeout=3).stdout or "[]")
        except (OSError, subprocess.SubprocessError, ValueError):
            return []
    route = next(iter(ipj("route", "show", "default")), {})
    dev = route.get("dev") or next(iter(_real_ifaces()), "")
    out["iface"] = dev
    out["gateway"] = route.get("gateway", "")
    v4, v6 = [], []
    for link in ipj("addr", "show", "dev", dev) if dev else []:
        out["mac"] = link.get("address", "")
        out["mtu"] = link.get("mtu")
        for a in link.get("addr_info", []):
            if a.get("family") == "inet":
                net = ipaddress.ip_network(f"{a['local']}/{a['prefixlen']}", strict=False)
                v4.append((a["local"], a["prefixlen"], str(net.netmask), str(net.network_address),
                           a.get("broadcast", ""), bool(a.get("dynamic"))))
            elif a.get("family") == "inet6" and a.get("scope") == "global":
                v6.append(f"{a['local']}/{a['prefixlen']}")
    out["v4"], out["v6"] = v4, v6
    wifi = os.path.isdir(f"/sys/class/net/{dev}/wireless")
    out["type"] = "Wi-Fi" if wifi else "Wired (Ethernet)"
    sp = _int(f"/sys/class/net/{dev}/speed")
    out["speed"] = f"{sp} Mbit/s" if sp and sp > 0 else ""
    dns: List[str] = []
    if shutil.which("resolvectl") and dev:
        try:
            r = subprocess.run(["resolvectl", "dns", dev], capture_output=True, text=True, timeout=3).stdout
            dns = r.split(":", 1)[1].split() if ":" in r else []
        except (OSError, subprocess.SubprocessError):
            pass
    if not dns:
        dns = [l.split()[1] for l in _read("/etc/resolv.conf").splitlines()
               if l.startswith("nameserver") and len(l.split()) > 1]
    out["dns"] = dns
    out["ssid"] = out["signal"] = ""
    if wifi and shutil.which("nmcli"):
        try:
            r = subprocess.run(["nmcli", "-t", "-f", "ACTIVE,SSID,SIGNAL", "dev", "wifi"],
                               capture_output=True, text=True, timeout=5,
                               env={**os.environ, "LC_ALL": "C.UTF-8"}).stdout
            for line in r.splitlines():
                if line.startswith("yes:"):
                    _a, ssid, sig = (line.split(":") + ["", ""])[:3]
                    out["ssid"], out["signal"] = ssid, f"{sig}%"
        except (OSError, subprocess.SubprocessError):
            pass
    out["hostname"] = _read("/proc/sys/kernel/hostname").strip()
    return out


def public_ip() -> str:
    """Asks a public service which address the internet sees (ONLY called after the user clicks)."""
    import urllib.request
    for url in ("https://api.ipify.org", "https://ifconfig.me/ip"):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "PlunderGear"}),
                                        timeout=6) as r:
                ip = r.read(64).decode().strip()
                if ip and len(ip) < 46:
                    return ip
        except Exception:
            continue
    return ""
