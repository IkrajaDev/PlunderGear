# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Fix it > System messages (user 12-09): the errors the system wrote since it started (journalctl -b -p err),
the same ones grouped, each said in plain words with a verdict - nothing to worry about / worth a look / needs
fixing - and where PlunderGear can help, the page that does. Only reads; nothing here changes the system."""

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

OK, LOOK, FIX, UNKNOWN = "ok", "look", "fix", "unknown"


@dataclass
class Rule:
    id: str
    pattern: str                 # searched in "<program>: <message>"
    title: str
    text: str
    verdict: str
    goto: Optional[Tuple[str, str]] = None     # (section, tab) that helps
    goto_label: str = ""


# first match wins: the specific ones before the general ones
RULES = [
    Rule("discard", r"(critical target error.*DISCARD|discard.*(not supported|failed))",
         "A drive can't clear unused space",
         "The system tried to trim a drive that doesn't support it - often a USB stick or adapter. Nothing to do.",
         OK),
    Rule("fs-probe", r"couldn't mount as ext[23]",
         "The system tried older file system types first",
         "While opening a drive it checks a few types before the right one. Nothing to do.",
         OK),
    # grub-btrfsd's "Error during grub submenu creation (grub-btrfs error)" was taken for a damaged Btrfs (user
    # 12-29): it only means the snapshots' menu wasn't written
    Rule("grub-btrfs", r"^grub-btrfs\S*: .*(error|not found|failed)",
         "The start-up menu's snapshot list wasn't refreshed",
         "New snapshots aren't in the start-up menu, so they can't be started from there. The drive is fine. First "
         "aid can mend it when an older PlunderGear caused it.",
         LOOK, ("fixit", "firstaid"), "First aid"),
    Rule("no-disk", r"^kernel: .*(I/O error|blk_update_request).*\b(fd\d|sr\d)\b",
         "An empty disc or floppy drive was asked",
         "Something looked into a drive with nothing in it - many boards report a floppy drive they don't have. "
         "Nothing to do.",
         OK),
    # only what the kernel itself says about a drive: a program's own "I/O error" is not a failing drive
    Rule("disk-io", r"^kernel: .*(I/O error|blk_update_request|critical medium error|ata\d+.*(failed command|"
         r"exception Emask)|nvme\S*: .*(timeout|controller is down|I/O \d+ QID))",
         "The drive had trouble reading or writing",
         "A drive answered with an error. Once can be a loose cable or a sleeping USB drive; again and again means "
         "the drive may be failing - save what matters and check its health.",
         FIX, ("drives", "health"), "Drive health"),
    Rule("fs", r"^kernel: .*(BTRFS:? (error|critical)|EXT4-fs error|XFS .*(corruption|error)|F2FS-fs .*error)",
         "The file system found a problem",
         "Something on a drive's file system doesn't add up. Check the drive's health and keep a backup; a "
         "snapshot or a check of the drive may be needed.",
         FIX, ("drives", "health"), "Drive health"),
    Rule("oom", r"(Out of memory|oom-kill|oom_reaper|Killed process \d+|due to memory pressure|systemd-oomd.*Killed)",
         "A program was stopped because memory ran out",
         "The computer ran out of memory and closed a program to keep going. More swap (zram in Tweaks) helps, or "
         "fewer big programs at the same time.",
         LOOK, ("system", "tweaks"), "Tweaks"),
    Rule("gpu-hang", r"(amdgpu.*(ring \S+ timeout|GPU reset|page fault|\*ERROR\* .*(hang|timeout))|i915.*GPU HANG|"
         r"NVRM: Xid)",
         "The graphics card stopped answering for a moment",
         "The graphics driver had to reset the card - a game or the desktop may have frozen or flickered. Often a "
         "driver bug fixed by an update; if it keeps happening with one game, that game's settings are worth a look.",
         LOOK, ("updates", "updates"), "Updates"),
    Rule("hot", r"(temperature above threshold|cpu clock throttled|Core temperature.*above|thermal.*critical)",
         "The processor got too hot",
         "It slowed itself down to cool off. Dust in the fans or a blocked air flow is the usual reason.",
         LOOK),
    Rule("lockup", r"(soft lockup|hard LOCKUP|rcu_\w+ (self-)?detected stall|hung_task|blocked for more than \d+ "
         r"seconds)",
         "Part of the system froze for a while",
         "The kernel saw something stuck for seconds. Once after heavy disk work can happen; often it points at a "
         "driver or a failing drive.",
         LOOK, ("drives", "health"), "Drive health"),
    Rule("service", r"Failed to start (.+?)\.?$",
         "A service did not start",
         "A background program that should run did not start. The Services tab shows which, and can restart it.",
         LOOK, ("fixit", "services"), "Services"),
    # user 12-10, from their own log: three messages that showed as "not known"
    Rule("screen-format", r"(amdgpu|radeon).*Unsupported screen format",
         "The graphics driver skipped a picture format",
         "The desktop asked for a format the card doesn't offer, and used another one. Nothing to do.",
         OK),
    Rule("shutdown", r"(Failed unmounting /|ReleaseSession failed|NoSuchSession)",
         "Something was already busy or gone at shut-down",
         "While shutting down or logging out, a folder or a session couldn't be closed in order. Everything is "
         "closed safely at the end. Nothing to do.",
         OK),
    # 12-10 (user: "as few unknown ones as possible"): the usual lines of Arch / KDE logs, from forum threads,
    # kernel bug reports and the user's 47 starts
    Rule("hw-error", r"(mce: \[Hardware Error\]|Machine check|EDAC \S+: .*(CE|UE|error)|\[Hardware Error\])",
         "The processor or memory reported a hardware error",
         "The hardware caught an error. Once can happen; again and again points at the memory or overclock "
         "settings - a memory test (memtest86+) tells more.",
         LOOK),
    Rule("pcie-bad", r"(severity=Uncorrect|AER: Uncorrect|AER: .*Fatal)",
         "A PCIe device had a serious signal error",
         "A card or drive on the board lost data on its connection. If something froze or vanished, reseat that "
         "card or drive; a BIOS update can help too.",
         LOOK),
    Rule("pcie", r"(AER: Corrected|severity=Correct|PCIe Bus Error|AER: |pcieport)",
         "A PCIe device fixed a small signal error",
         "The hardware noticed and corrected it by itself. Harmless; only thousands of them a minute slow things "
         "down.",
         OK),
    Rule("kernel-bug", r"^kernel: .*(BUG: |kernel BUG|Oops|general protection fault|WARNING: CPU: |Call Trace|"
         r"RIP: |invalid opcode: )",
         "The kernel ran into a fault",
         "A part of the kernel hit a bug and carried on (or a program stopped). Once is fine; if it repeats, a "
         "kernel update or the LTS kernel helps.",
         LOOK, ("system", "kernels"), "Kernels"),
    Rule("module", r"(Unknown symbol|disagrees about version of symbol|modprobe: FATAL|Module \S+ not found|"
         r"Failed to insert module|Failed to find module)",
         "A driver couldn't load",
         "Usually right after a kernel update, before the restart. Restart; if it stays, First aid checks the "
         "kernel's start-up files.",
         LOOK, ("fixit", "firstaid"), "First aid"),
    Rule("mount", r"(Failed to mount|Dependency failed for .*(mount|Local File Systems)|wrong fs type|"
         r"can't find (UUID|LABEL)|Timed out waiting for device|fsck\S*.*(error|failed|UNEXPECTED))",
         "A drive couldn't be mounted",
         "A drive in the start-up list wasn't found or couldn't be opened. Drives shows which, and can take a "
         "removed drive's line out.",
         LOOK, ("drives", "drives"), "Drives"),
    Rule("swap", r"(Unable to find swap|swapon.*(failed|error)|Failed to activate swap)",
         "Swap couldn't be turned on",
         "The swap file or partition wasn't found. With little memory, programs may close; Tweaks can set up "
         "zram instead.",
         LOOK, ("system", "tweaks"), "Tweaks"),
    Rule("smart", r"smartd.*(FAILURE|failed|Pending|Offline uncorrectable|unreadable|Prefail|prefailure)",
         "A drive warns that it is wearing out",
         "The drive's own health check found bad spots. Copy what matters off it soon and check its health.",
         FIX, ("drives", "health"), "Drive health"),
    Rule("sleep", r"(PM: .*(failed|error|abort)|Freezing .*failed|systemd-sleep.*(Failed|failed)|"
         r"(suspend|hibernat\w*|resume).*(failed|error))",
         "Sleep or waking up went wrong",
         "If the computer didn't sleep or wake properly, this is why. A kernel update often helps; a USB device "
         "can also keep it awake.",
         LOOK),
    Rule("unclean", r"(uncleanly shut down|corrupted or uncleanly|Journal file .*(corrupted|truncated)|"
         r"recovering journal|orphan cleanup)",
         "The computer wasn't shut down cleanly",
         "A power cut, a freeze or holding the power button. The system repaired its log. If it keeps happening, "
         "The time before shows why.",
         OK),
    Rule("ethernet", r"(\b(r8169|r8125|igc|e1000e|alx|atlantic|tg3)\b|(enp\S+|eno\d+|eth\d+).*(error|failed|timeout|"
         r"can't|ASPM|transmit queue))",
         "The network card reported an error",
         "If the wired connection works, it's noise. Drops now and then? A newer kernel often helps.",
         LOOK),
    Rule("auth", r"(authentication failure|incorrect password attempt|pam_faillock|FAILED SU|Not authorized|"
         r"auth could not identify password|dismissed)",
         "A password was typed wrong or a password window closed",
         "Nothing to do, as long as it was you.",
         OK),
    Rule("tainted", r"(module verification failed|taints kernel|Lockdown: |out-of-tree module|"
         r"required key missing|Tainted: )",
         "A driver from outside the kernel was loaded",
         "Normal for NVIDIA, VirtualBox and other extra drivers. Nothing to do.",
         OK),
    Rule("virt", r"(kvm(_amd|_intel)?: |SVM: |VMX |disabled by bios|virtualization)",
         "Virtualisation is off in the BIOS",
         "Only virtual machines need it: turn on SVM or VT-x in the BIOS if you use them.",
         OK),
    Rule("tpm", r"(tpm\S*: |tpm_crb|tpm_tis|TPM )",
         "The security chip (TPM) answered oddly",
         "Common on many boards. It only matters for disk encryption tied to the TPM.",
         OK),
    Rule("watchdog", r"(sp5100[-_]tco|iTCO_wdt|watchdog\S*: .*(did not stop|disabled|failed)|wdat_wdt)",
         "The board's safety timer isn't used",
         "A hardware watchdog the board has is off or unused. Nothing to do.",
         OK),
    Rule("laptop", r"(asus[-_]\w+|thinkpad_acpi|dell[-_]\w+|hp[-_]wmi|acer[-_]wmi|ideapad[-_]laptop|msi[-_]\w+|"
         r"lenovo[-_]\w+|huawei[-_]wmi|samsung[-_]laptop|wmi_bus|intel[-_]hid|intel[-_]vbtn|surface\S*|wmi: )",
         "The laptop's extras driver reported something",
         "Special keys, fan modes or battery limits. Harmless while they work.",
         OK),
    Rule("input", r"(hid[-_]\w+|usbhid|atkbd|i8042|xpad|hidraw|input: |psmouse|elan_i2c|i2c_hid)",
         "A keyboard, mouse or controller sent something unexpected",
         "Usually extra buttons the driver doesn't know. Harmless while your devices work.",
         OK),
    Rule("sensors", r"(nct6775|nct6683|it87|k10temp|coretemp|acpitz|asus_ec_sensors|hwmon|thermal\S*: )",
         "A temperature sensor answered unusually",
         "A sensor driver didn't get the answer it expected. Harmless; the temperatures you see still work.",
         OK),
    Rule("pci", r"(pci \S+: |resource sanity check|pci_bus|PCI: |BAR \d+)",
         "A device's settings were adjusted at start",
         "The kernel moved or fixed a setting the BIOS left odd. Nothing to do.",
         OK),
    Rule("cert", r"(integrity: |X\.509|certificate|blacklist: |Loading compiled-in)",
         "A start-up security certificate couldn't be loaded",
         "Only matters for Secure Boot with your own keys. Nothing to do.",
         OK),
    Rule("security-log", r"(audit: |kauditd|apparmor=|SELinux|landlock)",
         "A security log entry",
         "The security system noted something it checked. Nothing to do.",
         OK),
    Rule("gpu-noise", r"^kernel: .*((amdgpu|i915|xe|nouveau|radeon|nvidia\S*).*(\*ERROR\*|failed|error)|\[drm|drm:|"
         r"NVRM: )",
         "The graphics driver wrote an error",
         "Very common and usually harmless while the picture is fine. Flicker, freezes or black screens? A kernel "
         "or driver update often helps.",
         OK),
    Rule("crash", r"(dumped core|segfault at|traps: .* (general protection|trap invalid opcode)|terminated abnormally|"
         r"no Qt platform plugin could be initialized)",
         "A program crashed",
         "A program closed on its own with an error. One crash is no harm; if the same program keeps crashing, "
         "update it or look for a newer version.",
         OK),
    Rule("firmware", r"(Direct firmware load for \S+ failed|firmware: failed to load|failed to load firmware|"
         r"Failed to load (DMC|GuC|HuC) firmware)",
         "A device's firmware file is missing",
         "A device asked for a small file it starts with and didn't find it. If every device works, it's harmless; "
         "if Wi-Fi, Bluetooth or sound doesn't, the linux-firmware packages may be missing a part.",
         OK),
    Rule("acpi", r"(ACPI (BIOS )?(Error|Warning)|AE_NOT_FOUND|AE_ALREADY_EXISTS|ACPI Exception|_OSC|"
         r"\[Firmware (Bug|Warn|Info)\]|efi: |DMI: .*BIOS)",
         "The computer's BIOS has small mistakes",
         "The motherboard's built-in tables have errors Linux works around. Very common, harmless; a BIOS update "
         "sometimes removes them.",
         OK),
    Rule("bluetooth", r"(Bluetooth: hci\d+|bluetoothd)",
         "Bluetooth talked back oddly",
         "The Bluetooth chip or service reported something it didn't expect. If your Bluetooth devices work, "
         "ignore it.",
         OK),
    Rule("wifi", r"(iwlwifi|ath1[01]k|mt7\d+|rtw8\d|rtw89|brcmfmac|wlan\d|wlp\S+).*(error|failed|timeout)",
         "The Wi-Fi chip reported an error",
         "If the internet drops now and then, this is why; otherwise it's noise. A newer kernel or linux-firmware "
         "often helps.",
         LOOK),
    Rule("usb", r"usb \S+: (device descriptor read|device not accepting address|unable to enumerate|"
         r"Cannot enable)",
         "A USB device couldn't connect properly",
         "A plugged-in device didn't answer. Another port or cable usually fixes it; a hub without its own power "
         "is a common cause.",
         LOOK),
    Rule("usb-noise", r"(usb \S+: |xhci\S*|usb_\w+|usbcore|uas)",
         "A USB device reported something",
         "Harmless while your USB devices work. One that drops off now and then: try another port.",
         OK),
    Rule("sound", r"(snd_hda|snd_sof|pipewire|wireplumber|pulseaudio|alsa).*(error|failed|timeout)",
         "The sound system reported an error",
         "If you hear sound, it's harmless. No sound? First aid's sound fix starts the sound system again.",
         OK, ("fixit", "firstaid"), "First aid"),
    Rule("wallet", r"(pam_kwallet|kwalletd|gkr-pam|gnome-keyring)",
         "The password wallet didn't open at login",
         "KDE's wallet keeps saved passwords (Wi-Fi, browsers). If it keeps asking for its password, First aid "
         "can fix it.",
         OK, ("fixit", "firstaid"), "First aid"),
    Rule("usb-c", r"(ucsi|UCSI|typec)",
         "The USB-C controller reported an error",
         "Very common on many laptops and boards; harmless unless a USB-C device or charger doesn't work.",
         OK),
    Rule("desktop", r"^(plasmashell|kwin\S*|kded\S*|ksmserver|kactivitymanagerd|org_kde_\w+|org\.kde\.\S+|"
         r"xdg-desktop-portal\S*|xdg-\S+|sddm\S*|plasmalogin\S*|plasma\S*|startplasma\S*|baloo\S*|dbus-broker\S*|"
         r"dbus-daemon|systemd-logind|gsd-\S+|xwaylandvideobridge|kglobalaccel\S*|kscreen\S*|ksplash\S*|kaccess|"
         r"polkit-kde\S*|kio\S*|drkonqi\S*|akonadi\S*|kdeconnectd|ksecretd|kwalletmanager\S*|Xwayland|Xorg|"
         r"gnome-\S+|gdm\S*|mutter\S*|lightdm\S*|xfce\S*|xfwm4|cinnamon\S*|muffin|at-spi\S*|ksystemstats|"
         r"kded6|kded5|kuiserver\S*|DiscoverNotifier|plasma-discover|kerneloops|systemsettings|kinfocenter): ",
         "The desktop wrote a warning",
         "KDE's parts write such lines all the time - a widget, a missing icon, a service asked twice. Harmless "
         "while the desktop works.",
         OK),
    Rule("cpu-feature", r"(TDX not supported|SGX disabled|microcode|x86/\w+|tsc:|clocksource|spectre|"
         r"mitigation|amd_pstate|intel_pstate|intel_rapl\S*|intel_pmc\S*|amd_pmc|cpufreq|perf: |RAPL|split lock|"
         r"AMD-Vi|IOMMU|DMAR)",
         "The processor said which features it has",
         "Information about the processor that the kernel marks as an error. Nothing to do.",
         OK),
    Rule("monitor", r"(check_how_unsupported_reported|ddcutil|ddcci|i2c\S*|EDID|edid)",
         "A monitor or sensor chip answered unusually",
         "Something talking to the monitor (brightness control) or a sensor chip got an answer it didn't expect. "
         "Harmless.",
         OK),
    Rule("network", r"^(NetworkManager|wpa_supplicant|iwd|systemd-networkd\S*|systemd-resolved|dhcpcd|avahi\S*|"
         r"ModemManager|nm-\S+|dnsmasq|firewalld|ufw|tailscaled|openvpn\S*|wireguard\S*|nmbd|smbd|sshd|sshd-session): ",
         "The network service wrote an error",
         "Common when a connection changes or Wi-Fi drops. Harmless while the internet works.",
         OK),
    Rule("system-noise", r"^(rtkit-daemon|upowerd|udisksd|colord|geoclue|fwupd\S*|packagekitd|accounts-daemon|"
         r"power-profiles-daemon|tuned\S*|switcheroo-control|bolt\S*|iio-sensor-proxy|fprintd|thermald|cupsd|"
         r"cups-browsed|polkitd|systemd-udevd|(\(udev-worker\))|systemd-tmpfiles|systemd-gpt-auto-generator|"
         r"systemd-hibernate-resume\S*|systemd-sysctl|systemd-modules-load|systemd-journald|systemd-homed|"
         r"systemd-userdbd|systemd-machined|systemd-fsck|systemd-remount-fs|systemd-backlight|systemd-rfkill|"
         r"systemd-ask-password\S*|systemd-cryptsetup|systemd-boot\S*|systemd-sleep|systemd-coredump|"
         r"systemd-bsod|ldconfig|bluetoothd|snapperd|snapper|grub-btrfsd|limine\S*|flatpak\S*|gamemoded|"
         r"earlyoom|systemd-oomd|irqbalance|smartd|lvm|dmeventd|cronie|crond|cron|chronyd|systemd-timesyncd|"
         r"ntpd|containerd|dockerd|docker|libvirtd|virtqemud|virtlogd|qemu\S*|vboxdrv\S*|pacman|reflector|"
         r"rate-mirrors|paccache|pkgfile|mkinitcpio|dracut|archlinux-keyring\S*|pam_\S+|\(sd-pam\)|"
         r"systemd-user-sessions|sudo|su|pkexec|login|agetty|\(systemd\)|udisks\S*): ",
         "A system service wrote an error",
         "Background services write such lines when something they look for is missing or late. Harmless while "
         "things work.",
         OK),
    Rule("games", r"^(steam\S*|pressure-vessel\S*|gamescope\S*|wine\S*|proton\S*|lutris|heroic\S*|bottles\S*|"
         r"mangohud|faugus\S*|umu\S*|plunderhub\S*|\S+\.exe): ",
         "A game or a game launcher wrote an error",
         "Launchers and games write such lines all the time. Harmless unless a game doesn't start.",
         OK),
    # any other program's own line (never the kernel's or systemd's: those stay "not known" when no rule knows them)
    Rule("app", r"^(?!kernel: |systemd: )(\S+): ",
         "A program wrote an error",
         "Programs write such lines for their own reasons. Harmless unless the program misbehaves.",
         OK),
]


@dataclass
class Group:
    rule: Optional[Rule]
    program: str
    sample: str                  # one of the messages, as written
    count: int = 1
    programs: List[str] = field(default_factory=list)

    @property
    def verdict(self) -> str:
        return self.rule.verdict if self.rule else UNKNOWN


_NUMS = re.compile(r"0x[0-9a-f]+|\b\d+\b|\[\s*\d+\.\d+\]", re.I)


def _read(boot: str = "0", limit: int = 3000, units: Optional[Dict[str, Tuple[str, bool]]] = None) \
        -> List[Tuple[str, str]]:
    """(program, message) of a start's errors (priority err and worse), newest last. boot "0" = this start, "-1" =
    the one before (a freeze: the reason is there)."""
    if boot not in ("0", "-1"):
        return []
    try:
        out = subprocess.run(["journalctl", "-b", boot, "-p", "3", "-o", "json", "--no-pager", "-q", "-n", str(limit)],
                             capture_output=True, text=True, timeout=30, env=dict(os.environ, LC_ALL="C")).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    rows = []
    for line in out.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        msg = d.get("MESSAGE")
        if isinstance(msg, list):                    # journald gives bytes as a list of numbers
            try:
                msg = bytes(msg).decode("utf-8", "replace")
            except (TypeError, ValueError):
                continue
        if not isinstance(msg, str) or not msg.strip():
            continue
        prog = d.get("SYSLOG_IDENTIFIER") or d.get("_COMM") or "?"
        rows.append((str(prog), msg.strip()))
        if units is not None and (d.get("UNIT") or d.get("USER_UNIT")):    # "Failed to start <description>"
            m = re.match(r"Failed to start (.+?)\.?$", msg.strip())
            if m:
                units[m.group(1)] = (str(d.get("UNIT") or d.get("USER_UNIT")), not d.get("UNIT"))
    return rows


# a service that failed and then started on a later try in the same start (user 12-10: pkgfile-update ran before
# the network was up, the retry 30 s later worked - it showed as "worth a look")
SERVICE_RETRIED = Rule("service-retried", r"Failed to start (.+?)\.?$",
                       "A service started on its second try",
                       "It failed once, usually because the network wasn't up yet, then started fine. Nothing to do.",
                       OK, ("fixit", "services"), "Services")


# a service that failed and was removed (or masked) since: nothing left to start (user's friend 12-16)
SERVICE_GONE = Rule("service-gone", r"Failed to start (.+?)\.?$",
                    "A removed service had failed",
                    "It failed before it was turned off and removed. Nothing to start again - nothing to do.",
                    OK)


def _gone(units: Dict[str, Tuple[str, bool]]) -> set:
    """The descriptions of the failed services whose unit file is gone or masked now."""
    out = set()
    for user in (False, True):
        names = sorted({u for u, us in units.values() if us == user and re.fullmatch(r"[\w@.:\\-]+", u)})
        if not names:
            continue
        try:
            text = subprocess.run(["systemctl"] + (["--user"] if user else []) + ["show", "-p", "Id,LoadState"] +
                                  names, capture_output=True, text=True, timeout=15,
                                  env=dict(os.environ, LC_ALL="C")).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        state, cur = {}, ""
        for line in text.splitlines():
            k, _, v = line.partition("=")
            if k == "Id":
                cur = v
            elif k == "LoadState" and cur:
                state[cur] = v
        out |= {d for d, (u, us) in units.items() if us == user and state.get(u) in ("not-found", "masked")}
    return out


def _recovered(boot: str = "0") -> set:
    """Service descriptions whose last word from systemd in that start is Started / Finished after a Failed."""
    if boot not in ("0", "-1"):
        return set()
    try:
        out = subprocess.run(["journalctl", "-b", boot, "_PID=1", "-o", "cat", "--no-pager", "-q", "-n", "30000"],
                             capture_output=True, text=True, timeout=30, env=dict(os.environ, LC_ALL="C")).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    state: Dict[str, bool] = {}
    for line in out.splitlines():
        m = re.match(r"(Failed to start|Started|Finished) (.+?)\.?$", line.strip())
        if m:
            desc = m.group(2)
            if m.group(1) == "Failed to start":
                state[desc] = False
            elif desc in state:
                state[desc] = True
    return {d for d, ok in state.items() if ok}


def classify(program: str, message: str) -> Optional[Rule]:
    line = f"{program}: {message}"
    for r in RULES:
        if re.search(r.pattern, line, re.I if r.id not in ("desktop",) else 0):
            return r
    return None


def groups(rows: Optional[List[Tuple[str, str]]] = None, boot: str = "0") -> List[Group]:
    """The messages grouped: by rule (and the service's name for "service"), the unknown ones by their text with
    the numbers taken out. Worst first, then the most frequent."""
    if os.environ.get("PLUNDERGEAR_FAKE_MESSAGES"):         # dev aid: one of each kind
        from plundergear import dryrun
        rows = list(dryrun.FAKE_MESSAGES)
    recovered, gone = set(), set()
    if rows is None:
        units: Dict[str, Tuple[str, bool]] = {}
        rows = _read(boot, units=units)
        recovered = _recovered(boot)
        gone = _gone(units)
    out: Dict[str, Group] = {}
    for prog, msg in rows:
        r = classify(prog, msg)
        if r is not None:
            if r.id == "service":
                m = re.search(r.pattern, msg)
                if m and m.group(1) in gone:
                    r = SERVICE_GONE
                elif m and m.group(1) in recovered:
                    r = SERVICE_RETRIED
            key = r.id
            if r.id in ("service", "service-retried", "service-gone"):
                m = re.search(r.pattern, msg)
                key += ":" + (m.group(1) if m else "")
        else:
            key = "?" + prog + ":" + _NUMS.sub("#", msg)[:160]
        g = out.get(key)
        if g is None:
            out[key] = Group(r, prog, msg, 1, [prog])
        else:
            g.count += 1
            if prog not in g.programs:
                g.programs.append(prog)
    order = {FIX: 0, LOOK: 1, UNKNOWN: 2, OK: 3}
    return sorted(out.values(), key=lambda g: (order[g.verdict], -g.count))


def needs_you(gs: List[Group]) -> int:
    return sum(1 for g in gs if g.verdict == FIX)


def search_url(g: Group) -> str:
    import urllib.parse
    text = _NUMS.sub(" ", g.sample)
    text = re.sub(r"\s+", " ", text).strip()[:120]
    return "https://duckduckgo.com/?q=" + urllib.parse.quote(" ".join(("arch", "linux", g.program, text)))
