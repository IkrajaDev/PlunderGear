# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Cargo's own picks: what most people need, with today's best source for each.

Every source was checked on 2026-11-23 (pacman -Sl, Flathub AppStream, AUR RPC) - and each
program was looked up in ALL THREE (a first version missed LibreWolf, Obsidian, Bitwarden...
in Arch's own repos). Order rule (user 11-23, again 12-07): the official package, then a ready-made
AUR package (-bin, or one in AUR_PREBUILT), Flathub last; an AUR package that is compiled on the
user's machine comes after Flathub. Exception: VS Code (Arch's "code" is the open-source Code - OSS
build, not Microsoft's). `sources` lists them in that order; which one is RECOMMENDED is worked out by
cargo_index.source_rank, the user may pick any. Kinds: "pacman" (official repos), "aur" (AUR package),
"flatpak" (Flathub app id). `group` = several packages installed together.
"""

from dataclasses import dataclass, field
from typing import List, Tuple

Source = Tuple[str, str]   # (kind, name)


# AUR packages without -bin in their name that still bring the maker's ready-made program (nothing is compiled)
AUR_PREBUILT = {"google-chrome", "spotify", "plex-desktop", "jetbrains-toolbox", "photogimp", "quickemu"}


def aur_prebuilt(name: str) -> bool:
    return name.endswith("-bin") or name in AUR_PREBUILT


@dataclass
class Pick:
    id: str
    name: str
    summary: str
    category: str
    sources: List[Source]
    extra: List[str] = field(default_factory=list)   # extra pacman packages installed with it
    note: str = ""                                    # one plain sentence shown on the card if needed
    also: List[str] = field(default_factory=list)     # more categories it shows up in
    icon: str = ""                                    # icon-theme name, for picks AppStream has no picture of
    extra_aur: List[str] = field(default_factory=list)  # more AUR packages built with it (lib32-vkbasalt...)
    multilib: bool = False                            # needs the 32-bit repo (switched on first if it's off)
    headers: bool = False                             # a DKMS kernel driver: the running kernel's headers first
    # for programs AppStream doesn't describe (PlunderHub): the program page's About, pictures, maker, website
    description: str = ""
    screenshots: List[str] = field(default_factory=list)
    developer: str = ""
    homepage: str = ""


CATEGORIES = [
    ("browsers", "Browsers"),
    ("chat", "Chat & calls"),
    ("mail", "Mail & calendar"),
    ("music", "Music & audio"),
    ("video", "Films & series"),
    ("graphics", "Photos & graphics"),
    ("editing", "Video & sound editing"),
    ("design3d", "3D & design"),
    ("office", "Office & documents"),
    ("notes", "Notes & to-do"),
    ("security", "Passwords & security"),
    ("sync", "Files & sharing"),
    ("dev", "Development"),
    ("containers", "Containers & VMs"),
    ("remote", "Remote desktop"),
    ("terminal", "Terminal & system"),
    ("tools", "Everyday tools"),
    ("science", "Learning & science"),
    ("packages", "Package tools"),
]

# key -> the category card's picture (a Lucide file in assets/lucide, user 12-15: pictures find the way faster)
CATEGORY_ICONS = {
    "browsers": "globe", "chat": "message-square", "mail": "mail", "music": "headphones",
    "video": "tv-minimal-play", "graphics": "image", "editing": "clapperboard", "design3d": "box",
    "office": "file-text", "notes": "notebook-pen", "security": "key-round", "sync": "folder-sync",
    "dev": "code-xml", "containers": "container", "remote": "screen-share", "terminal": "square-terminal",
    "tools": "toolbox", "science": "graduation-cap", "packages": "package",
}

# key -> (one line on the category card,
#         AppStream categories for "More in ..." on its page,
#         words that also put an app there when found in its name / summary / keywords -
#         for kinds AppStream has no category for, like notes or virtual machines)
CATEGORY_INFO = {
    "browsers": ("Get around the web", ["WebBrowser"], []),
    "chat": ("Messages, voice and video calls", ["InstantMessaging", "Chat", "VideoConference", "Telephony",
                                                  "IRCClient"], []),
    "mail": ("E-mail, calendar and contacts", ["Email", "Calendar", "ContactManagement"], []),
    "music": ("Listen to music and podcasts", ["Music", "Audio"], ["podcast"]),
    "video": ("Watch films, series and streams", ["Video", "TV", "Player"], []),
    "graphics": ("Edit photos, paint and draw", ["Photography", "RasterGraphics", "VectorGraphics", "2DGraphics",
                                                  "Scanning"], []),
    "editing": ("Cut videos, record your screen, edit sound", ["AudioVideoEditing", "Recorder"], ["screen recorder"]),
    "design3d": ("3D models, CAD and 3D printing", ["3DGraphics", "Engineering"], ["3d printing", "slicer"]),
    "office": ("Documents, spreadsheets, slides and PDFs", ["Office", "WordProcessor", "Spreadsheet",
                                                            "Presentation", "Publishing"], ["pdf"]),
    "notes": ("Notes, to-do lists and journals", ["ProjectManagement"], ["note taking", "notes", "to-do",
                                                                         "todo", "notebook"]),   # not "journal": systemd log viewers
    "security": ("Passwords, two-factor codes and privacy", ["Security"], ["password", "authenticator"]),
    "sync": ("Share files between devices and the cloud", ["FileTransfer", "P2P"], ["sync", "file sharing"]),
    "dev": ("Code editors and developer tools", ["Development", "IDE", "Debugger", "RevisionControl",
                                                 "WebDevelopment"], []),
    "containers": ("Run other systems and containers", [], ["virtual machine", "virtualization",
                                                             "container", "docker", "distrobox"]),
    "remote": ("Reach other computers' desktops", ["RemoteAccess"], []),   # Emulator = game consoles -> Gun deck
    "terminal": ("Terminals and looking after the system", ["TerminalEmulator", "System", "Monitor"], []),
    "tools": ("Handy helpers for every day", ["Utility", "Archiving", "Compression", "Calculator", "Clock",
                                              "Accessibility", "FileManager"], []),
    "science": ("Learn languages, maths, stars and more", ["Education", "Science", "Math", "Astronomy",
                                                            "Languages", "Geography"], []),
    "packages": ("Tools for installing programs", [], []),   # AppStream PackageManager = game launchers too
}

# extra search words for our picks of a category ("browser" finds every browser pick);
# not the category title - "Passwords & sync" would make "password" find Syncthing
CATEGORY_WORDS = {
    "browsers": "browser web internet",
    "chat": "chat messenger message call",
    "mail": "mail email calendar",
    "music": "music audio",
    "video": "video player movie film series stream",
    "graphics": "photo image picture paint draw graphics",
    "editing": "edit editor record recording video audio",
    "design3d": "3d cad model print",
    "office": "office document documents pdf",
    "notes": "note notes todo",
    "security": "password security",
    "sync": "sync cloud share",
    "dev": "development developer programming code coding",
    "containers": "virtual machine vm container",
    "remote": "remote desktop",
    "terminal": "terminal console system monitor",
    "tools": "tool utility",
    "science": "learn learning education science",
    "packages": "aur helper package",
}

# Gun deck's groups: picks here are found by Cargo's search but have no card on Cargo's home.
GUNDECK_GROUPS = [
    ("g-perf", "Performance", "Faster games, and seeing how fast they run"),
    ("g-graphics", "Graphics & overlay", "Sharper picture and an on-screen overlay"),
    ("g-windows", "Windows games", "Proton and Wine helpers"),
    ("g-controllers", "Controllers", "Xbox and other gamepads"),
    ("g-gpu", "Graphics card control", "Fan curves, clocks and power"),
    ("g-record", "Recording & streaming", "Capture and share your games"),
]
# what "Recommended kit" picks
RECOMMENDED_KIT = ["gamemode", "mangohud", "gamescope", "winedeps"]

P, F, A, G = "pacman", "flatpak", "aur", "github"

PICKS: List[Pick] = [
    # browsers
    Pick("firefox", "Firefox", "Fast, private browser from Mozilla", "browsers", [(P, "firefox"), (F, "org.mozilla.firefox")]),
    Pick("zen", "Zen Browser", "Calm, Firefox-based browser with side tabs", "browsers", [(A, "zen-browser-bin"), (F, "app.zen_browser.zen")]),
    Pick("brave", "Brave", "Chromium-based browser that blocks ads", "browsers", [(A, "brave-bin"), (F, "com.brave.Browser")]),
    Pick("librewolf", "LibreWolf", "Firefox made stricter about privacy", "browsers", [(P, "librewolf"), (F, "io.gitlab.librewolf-community")]),
    Pick("chromium", "Chromium", "The open browser Chrome is built on", "browsers", [(P, "chromium"), (F, "org.chromium.Chromium")]),
    Pick("vivaldi", "Vivaldi", "Browser you can shape to your liking", "browsers", [(P, "vivaldi"), (F, "com.vivaldi.Vivaldi")]),
    # chat
    Pick("discord", "Discord", "Voice, video and text chat for communities", "chat", [(P, "discord"), (F, "com.discordapp.Discord")]),
    Pick("vesktop", "Vesktop", "Discord with better screen sharing on Linux", "chat", [(A, "vesktop-bin"), (F, "dev.vencord.Vesktop")]),
    Pick("telegram", "Telegram", "Fast messaging with big groups and channels", "chat", [(P, "telegram-desktop"), (F, "org.telegram.desktop")]),
    Pick("signal", "Signal", "Private messaging, encrypted end to end", "chat", [(P, "signal-desktop"), (F, "org.signal.Signal")]),
    Pick("element", "Element", "Chat on Matrix, the open network", "chat", [(P, "element-desktop"), (F, "im.riot.Riot")]),
    Pick("thunderbird", "Thunderbird", "Mail, calendar and contacts", "mail", [(P, "thunderbird"), (F, "org.mozilla.thunderbird")]),
    # media
    Pick("vlc", "VLC", "Plays almost any video or music file", "video", [(P, "vlc"), (F, "org.videolan.VLC")]),
    Pick("mpv", "mpv", "Light, fast video player", "video", [(P, "mpv"), (F, "io.mpv.Mpv")]),
    Pick("haruna", "Haruna", "KDE's video player, built on mpv", "video", [(P, "haruna"), (F, "org.kde.haruna")]),
    Pick("spotify", "Spotify", "Music streaming", "music", [(P, "spotify-launcher"), (A, "spotify"), (F, "com.spotify.Client")]),
    Pick("jellyfin", "Jellyfin Desktop", "Watch your own Jellyfin media server", "video", [(F, "org.jellyfin.JellyfinDesktop"), (A, "jellyfin-desktop")]),
    Pick("plex", "Plex", "Watch your Plex media server", "video", [(A, "plex-desktop"), (F, "tv.plex.PlexDesktop")]),
    # creating
    Pick("obs", "OBS Studio", "Record and stream your screen", "editing", [(P, "obs-studio"), (F, "com.obsproject.Studio")], also=["g-record"]),
    Pick("kdenlive", "Kdenlive", "Video editor", "editing", [(P, "kdenlive"), (F, "org.kde.kdenlive")]),
    Pick("gimp", "GIMP", "Photo editing", "graphics", [(P, "gimp"), (F, "org.gimp.GIMP")]),
    Pick("krita", "Krita", "Digital painting", "graphics", [(P, "krita"), (F, "org.kde.krita")]),
    Pick("inkscape", "Inkscape", "Vector drawing", "graphics", [(P, "inkscape"), (F, "org.inkscape.Inkscape")], also=["design3d"]),
    Pick("blender", "Blender", "3D modelling, animation and rendering", "design3d", [(P, "blender"), (F, "org.blender.Blender")], also=["editing"]),
    # installs all of ArtCraft's apps (getartcraft.com/apps, 17 on 12-07) -> in every category they cover (user 12-07):
    # graphics PhotoCraft VectorCraft LightCraft | editing FilmCraft EffectCraft AniCraft SoundCraft | design3d CADCraft
    # TextureCraft MaterialCraft FigCraft | office WordCraft GridCraft DeckCraft PdfCraft DesignCraft | dev Craft Anything
    Pick("artcraft", "ArtCraft Launcher", "Free creative apps in one place: photo, video, sound, 3D, office", "graphics", [(A, "artcraft-launcher-bin")],
         also=["editing", "design3d", "office", "dev"], icon="ai.storyteller.artcraft-launcher"),
    # office
    Pick("libreoffice", "LibreOffice", "Documents, spreadsheets and slides", "office", [(P, "libreoffice-fresh"), (F, "org.libreoffice.LibreOffice")]),
    Pick("onlyoffice", "ONLYOFFICE", "Office suite that looks like Microsoft Office", "office", [(A, "onlyoffice-bin"), (F, "org.onlyoffice.desktopeditors")]),
    Pick("okular", "Okular", "Read and mark up PDFs", "tools", [(P, "okular"), (F, "org.kde.okular")]),
    Pick("obsidian", "Obsidian", "Notes that link to each other", "notes", [(P, "obsidian"), (F, "md.obsidian.Obsidian")]),
    Pick("joplin", "Joplin", "Notes and to-dos that sync everywhere", "notes", [(A, "joplin-bin"), (F, "net.cozic.joplin_desktop")]),
    # passwords & sync
    Pick("keepassxc", "KeePassXC", "Password manager, kept on your computer", "security", [(P, "keepassxc"), (F, "org.keepassxc.KeePassXC")]),
    Pick("bitwarden", "Bitwarden", "Password manager that syncs", "security", [(P, "bitwarden"), (A, "bitwarden-bin"), (F, "com.bitwarden.desktop")]),
    Pick("gufw", "Gufw", "Firewall with one switch: blocks what comes in from the network", "security", [(P, "gufw")],
         note="Also makes the firewall start with the computer once you switch it on."),
    Pick("protonpass", "Proton Pass", "Password manager from Proton", "security", [(A, "proton-pass-bin"), (F, "me.proton.Pass")]),
    Pick("nextcloud", "Nextcloud", "Sync files with your Nextcloud", "sync", [(P, "nextcloud-client"), (F, "com.nextcloud.desktopclient.nextcloud")]),
    Pick("syncthing", "Syncthing", "Sync folders between your devices, no cloud", "sync", [(P, "syncthing")]),
    Pick("localsend", "LocalSend", "Send files to nearby phones and computers", "sync", [(A, "localsend-bin"), (F, "org.localsend.localsend_app")]),
    # development
    Pick("vscode", "Visual Studio Code", "Microsoft's code editor", "dev", [(A, "visual-studio-code-bin"), (F, "com.visualstudio.code")]),
    Pick("vscodium", "VSCodium", "VS Code without Microsoft's tracking", "dev", [(A, "vscodium-bin"), (F, "com.vscodium.codium")]),
    Pick("zed", "Zed", "Very fast code editor", "dev", [(P, "zed"), (F, "dev.zed.Zed")]),
    Pick("kate", "Kate", "KDE's text and code editor", "dev", [(P, "kate"), (F, "org.kde.kate")]),
    Pick("git", "Git", "Version control", "dev", [(P, "git")]),
    Pick("docker", "Docker", "Run containers - the engine, Compose and Buildx", "containers", [(P, "docker")],
         extra=["docker-compose", "docker-buildx"], note="Starts the Docker service and lets you use it without sudo.",
         also=["dev"]),
    Pick("podman", "Podman Desktop", "Run containers without a background service", "containers", [(P, "podman-desktop"), (F, "io.podman_desktop.PodmanDesktop")], extra=["podman"], also=["dev"]),
    Pick("jetbrains", "JetBrains Toolbox", "Installs IntelliJ, PyCharm and the rest", "dev", [(A, "jetbrains-toolbox")],
         icon="jetbrains-toolbox"),
    # tools
    Pick("kitty", "kitty", "Fast terminal", "terminal", [(P, "kitty")]),
    Pick("filelight", "Filelight", "See what fills your disk", "terminal", [(P, "filelight"), (F, "org.kde.filelight")], also=["tools"]),
    Pick("kdeconnect", "KDE Connect", "Your phone and computer, together", "tools", [(P, "kdeconnect")], also=["sync"]),
    Pick("missioncenter", "Mission Center", "See what uses your CPU, memory and GPU", "terminal", [(P, "mission-center"), (F, "io.missioncenter.MissionCenter")]),
    Pick("qbittorrent", "qBittorrent", "Torrent downloads", "sync", [(P, "qbittorrent"), (F, "org.qbittorrent.qBittorrent")], also=["tools"]),
    Pick("flatseal", "Flatseal", "Change what Flatpak apps are allowed to do", "tools", [(P, "flatseal"), (F, "com.github.tchx84.Flatseal")]),
    Pick("warehouse", "Warehouse", "Manage Flatpak apps and their data", "tools", [(P, "warehouse"), (F, "io.github.flattool.Warehouse")]),
    Pick("bottles", "Bottles", "Windows programs and games in tidy bottles", "tools", [(F, "com.usebottles.bottles"), (A, "bottles")],
         also=["launchers"]),
    # remote & VMs
    Pick("rustdesk", "RustDesk", "Remote desktop, like TeamViewer", "remote", [(P, "rustdesk"), (A, "rustdesk-bin"), (F, "com.rustdesk.RustDesk")]),
    Pick("krdc", "KRDC", "Connect to other computers' desktops", "remote", [(P, "krdc"), (F, "org.kde.krdc")]),
    Pick("remmina", "Remmina", "Remote desktop for RDP, VNC and SSH", "remote", [(P, "remmina"), (F, "org.remmina.Remmina")]),
    Pick("virtmanager", "Virtual Machine Manager", "Run other systems in a window", "containers", [(P, "virt-manager")],
         extra=["qemu-desktop", "libvirt", "dnsmasq"], note="Also starts the virtualisation service."),
    Pick("boxes", "GNOME Boxes", "The simplest way to try another system", "containers", [(P, "gnome-boxes"), (F, "org.gnome.Boxes")]),
    Pick("quickemu", "Quickemu", "Ready-made virtual machines in one step", "containers", [(A, "quickemu")]),
    # added 11-23 with the finer categories (sources checked in all three)
    Pick("betterbird", "Betterbird", "Thunderbird with extra fixes and features", "mail", [(A, "betterbird-bin"), (F, "eu.betterbird.Betterbird")]),
    Pick("kontact", "Kontact", "KDE's mail, calendar and contacts in one", "mail", [(P, "kontact")], extra=["kmail"]),
    Pick("elisa", "Elisa", "KDE's music player", "music", [(P, "elisa"), (F, "org.kde.elisa")]),
    Pick("gpuscreen", "GPU Screen Recorder", "Record games and the screen with almost no slowdown", "editing", [(P, "gpu-screen-recorder-ui"), (F, "com.dec05eba.gpu_screen_recorder")], also=["g-record"]),
    Pick("upscayl", "Upscayl", "Make small pictures bigger and sharper with AI", "graphics", [(A, "upscayl-bin"), (F, "org.upscayl.Upscayl")]),
    Pick("freecad", "FreeCAD", "Design real-life objects in 3D", "design3d", [(P, "freecad"), (F, "org.freecad.FreeCAD")]),
    Pick("orcaslicer", "OrcaSlicer", "Prepare models for your 3D printer", "design3d", [(A, "orca-slicer-bin"), (F, "com.orcaslicer.OrcaSlicer")]),
    Pick("sweethome3d", "Sweet Home 3D", "Plan your home and furniture in 3D", "design3d", [(P, "sweethome3d"), (F, "com.sweethome3d.Sweethome3d")]),
    Pick("distrobox", "Distrobox", "Other Linux systems in a terminal, side by side", "containers", [(P, "distrobox")], also=["terminal"]),
    Pick("alacritty", "Alacritty", "Very fast, simple terminal", "terminal", [(P, "alacritty")]),
    Pick("ghostty", "Ghostty", "Fast, modern terminal", "terminal", [(P, "ghostty")]),
    Pick("ark", "Ark", "Open and make zip and other archives", "tools", [(P, "ark"), (F, "org.kde.ark")]),
    Pick("kcalc", "KCalc", "Calculator", "tools", [(P, "kcalc"), (F, "org.kde.kcalc")]),
    Pick("anki", "Anki", "Learn anything with flash cards", "science", [(P, "anki"), (F, "net.ankiweb.Anki")]),
    Pick("geogebra", "GeoGebra", "Maths: graphs, geometry and more", "science", [(P, "geogebra"), (F, "org.geogebra.GeoGebra")]),
    # added 11-23 late (user's list; sources checked in pacman / Flathub / AUR)
    Pick("teamspeak3", "TeamSpeak 3", "Voice chat for gaming groups and clans", "chat",
         [(P, "teamspeak3"), (F, "com.teamspeak.TeamSpeak3")]),
    Pick("easyeffects", "EasyEffects", "Equalizer and sound effects for everything you hear", "music",
         [(P, "easyeffects"), (F, "com.github.wwmm.easyeffects")]),
    Pick("jamesdsp", "JamesDSP", "Sound effects and bass boost for your speakers and headphones", "music",
         [(F, "me.timschneeberger.jdsp4linux"), (A, "jamesdsp")]),
    Pick("fladder", "Fladder", "A good-looking player for your Jellyfin server", "video",
         [(A, "fladder-bin"), (F, "nl.jknaapen.fladder")]),
    Pick("kodi", "Kodi", "Media centre for films, series and music - great on a TV", "video",
         [(P, "kodi"), (F, "tv.kodi.Kodi")]),
    Pick("opentubex", "OpenTubeX", "YouTube without ads and tracking, your way", "video", [(A, "opentubex-bin")]),
    Pick("photogimp", "PhotoGIMP", "GIMP that looks and works like Photoshop", "graphics", [(A, "photogimp")],
         note="Starts as its own program - your normal GIMP stays as it is."),
    Pick("cura", "UltiMaker Cura", "Prepare models for your 3D printer", "design3d",
         [(A, "cura-bin"), (F, "com.ultimaker.cura")]),
    Pick("virtualbox", "VirtualBox", "Run other systems in a window - the well-known one", "containers",
         [(P, "virtualbox")], extra=["virtualbox-host-dkms"], headers=True,
         note="Also builds its kernel module for your kernel."),
    Pick("partitionmanager", "KDE Partition Manager", "Change the partitions on your drives", "terminal",
         [(P, "partitionmanager")]),
    # Everyday tools (11-23: what the big "essential apps" lists keep naming, minus what PlunderGear
    # already does itself - snapshots are in Dry dock, boot sticks in Holds)
    Pick("flameshot", "Flameshot", "Screenshots with arrows, boxes and text", "tools",
         [(P, "flameshot"), (F, "org.flameshot.Flameshot")]),
    Pick("czkawka", "Czkawka", "Find duplicate files, big files and empty folders", "tools",
         [(A, "czkawka-gui-bin"), (F, "com.github.qarmin.czkawka")]),
    Pick("pikabackup", "Pika Backup", "Back up your own files - simple and safe", "tools",
         [(P, "pika-backup"), (F, "org.gnome.World.PikaBackup")]),
    Pick("calibre", "calibre", "Your e-book library: read, convert, send to a reader", "tools",
         [(P, "calibre"), (F, "com.calibre_ebook.calibre")], also=["office"]),
    Pick("stellarium", "Stellarium", "The night sky, live on your screen", "science", [(P, "stellarium"), (F, "org.stellarium.Stellarium")]),
    # added 12-07 (the user's choice from PlunderGearNotes/our-picks-research-2026-12; sources checked that day).
    # Parabolic, Gear Lever: no ready-made AUR package, and the compiled ones are behind -> Flathub only.
    Pick("chrome", "Google Chrome", "Google's browser, with your Google account built in", "browsers", [(A, "google-chrome"), (F, "com.google.Chrome")]),
    Pick("tor", "Tor Browser", "Browse without being tracked, over the Tor network", "browsers", [(P, "torbrowser-launcher"), (F, "org.torproject.torbrowser-launcher")]),
    Pick("whatsie", "Whatsie", "WhatsApp in its own window", "chat", [(F, "com.ktechpit.whatsie"), (A, "whatsie")],
         note="Not made by WhatsApp: it shows WhatsApp Web, linked to your phone."),
    Pick("protonmail", "Proton Mail", "Encrypted mail and calendar from Proton", "mail", [(A, "proton-mail-bin"), (F, "me.proton.Mail")]),
    Pick("protonbridge", "Proton Mail Bridge", "Your Proton Mail in Thunderbird and other mail programs", "mail",
         [(P, "protonmail-bridge"), (F, "ch.protonmail.protonmail-bridge")], note="Needs a paid Proton plan."),
    Pick("shortwave", "Shortwave", "Internet radio from all over the world", "music", [(P, "shortwave"), (F, "de.haeckerfelix.Shortwave")]),
    Pick("tauon", "Tauon", "Player for your own music collection", "music", [(P, "tauon-music-box"), (F, "com.github.taiko2k.tauonmb")]),
    Pick("parabolic", "Parabolic", "Download video and sound from websites", "video", [(F, "org.nickvision.tubeconverter")]),
    Pick("losslesscut", "LosslessCut", "Cut videos in seconds, without losing quality", "editing", [(A, "losslesscut-bin"), (F, "no.mifi.losslesscut")]),
    Pick("audacity", "Audacity", "Record and edit sound", "editing", [(P, "audacity"), (F, "org.audacityteam.Audacity")]),
    Pick("bambustudio", "Bambu Studio", "Prepare models for Bambu Lab 3D printers", "design3d", [(A, "bambustudio-bin"), (F, "com.bambulab.BambuStudio")]),
    Pick("prusaslicer", "PrusaSlicer", "Prepare models for your 3D printer", "design3d", [(P, "prusa-slicer"), (F, "com.prusa3d.PrusaSlicer")]),
    Pick("kicad", "KiCad", "Design circuits and circuit boards", "design3d", [(P, "kicad"), (F, "org.kicad.KiCad")], extra=["kicad-library"]),
    Pick("pdfarranger", "PDF Arranger", "Merge, split, rotate and reorder PDF pages", "office", [(P, "pdfarranger"), (F, "com.github.jeromerobert.pdfarranger")]),
    Pick("simplescan", "Document Scanner", "Scan papers and photos, straight to PDF", "office", [(P, "simple-scan"), (F, "org.gnome.SimpleScan")]),
    Pick("planify", "Planify", "To-do lists and plans for your day", "notes", [(P, "planify"), (F, "io.github.alainm23.planify")]),
    Pick("notesnook", "Notesnook", "Encrypted notes that sync with your phone", "notes", [(A, "notesnook-bin"), (F, "com.notesnook.Notesnook")]),
    Pick("protonvpn", "Proton VPN", "VPN with a free plan, from Proton", "security", [(P, "proton-vpn-gtk-app"), (F, "com.protonvpn.www")]),
    Pick("cryptomator", "Cryptomator", "Locks your files before they go to the cloud", "security", [(A, "cryptomator-bin"), (F, "org.cryptomator.Cryptomator")]),
    Pick("filezilla", "FileZilla", "Copy files to and from servers (FTP, SFTP)", "sync", [(P, "filezilla"), (F, "org.filezillaproject.Filezilla")]),
    Pick("neovim", "Neovim", "Text editor for the terminal, all from the keyboard", "dev", [(P, "neovim"), (F, "io.neovim.nvim")]),
    Pick("lazygit", "lazygit", "Git made easy, in the terminal", "dev", [(P, "lazygit")]),
    Pick("dbeaver", "DBeaver", "Look into and edit almost any database", "dev", [(P, "dbeaver"), (F, "io.dbeaver.DBeaverCommunity")]),
    Pick("godot", "Godot", "Make your own 2D and 3D games", "dev", [(P, "godot"), (F, "org.godotengine.Godot")]),
    Pick("distroshelf", "DistroShelf", "Manage your Distrobox containers with a window", "containers", [(P, "distroshelf"), (F, "com.ranfdev.DistroShelf")], extra=["distrobox"]),
    Pick("moonlight", "Moonlight", "Play your PC's games on another device", "remote", [(P, "moonlight-qt"), (F, "com.moonlight_stream.Moonlight")],
         note="The PC with the games needs Sunshine."),
    Pick("sunshine", "Sunshine", "Stream this PC's games to Moonlight", "remote", [(A, "sunshine-bin"), (F, "dev.lizardbyte.app.Sunshine")],
         note="The Flathub version needs an extra setup step - the AUR package doesn't."),
    Pick("btop", "btop", "Good-looking system monitor in the terminal", "terminal", [(P, "btop")]),
    Pick("fastfetch", "fastfetch", "Your system's details in the terminal, at a glance", "terminal", [(P, "fastfetch")]),
    Pick("yazi", "Yazi", "Fast file manager in the terminal, with previews", "terminal", [(P, "yazi")]),
    Pick("gearlever", "Gear Lever", "Put AppImages in your menu and keep them updated", "tools", [(F, "it.mijorus.gearlever")]),
    Pick("openrgb", "OpenRGB", "Control the RGB lights of almost any brand", "tools", [(P, "openrgb"), (F, "org.openrgb.OpenRGB")]),
    Pick("piper", "Piper", "Set up gaming mice: buttons, DPI and lights", "tools", [(P, "piper"), (F, "org.freedesktop.Piper")]),
    Pick("isoimagewriter", "ISO Image Writer", "Write a system's ISO file to a USB stick", "tools", [(P, "isoimagewriter"), (F, "org.kde.isoimagewriter")]),
    Pick("zotero", "Zotero", "Collect sources and cite them in your papers", "science", [(P, "zotero"), (F, "org.zotero.Zotero")]),
    # Gun deck (gaming) - sources checked 11-23 in pacman / Flathub / AUR
    Pick("plunderhub", "PlunderHub", "One ship for all your plunder.", "launchers",
         [(G, "plunderhub")], icon="plunderhub", developer="IkrajaDev",
         homepage="https://github.com/IkrajaDev/PlunderHub",
         description="A Linux game launcher for your Steam, Heroic, Lutris, Bottles and Faugus games.",
         screenshots=[f"https://raw.githubusercontent.com/IkrajaDev/PlunderHub/main/docs/screenshots/{n}.png"
                      for n in ("01-library-grid", "03-game-overview", "02-treasure-map-card", "04-console-mode",
                                "12-shipwright", "11-proton-versions", "14-captains-dashboard")]),
    Pick("steam", "Steam", "The biggest PC game store", "launchers", [(P, "steam"), (F, "com.valvesoftware.Steam")],
         multilib=True),
    Pick("heroic", "Heroic", "Epic, GOG and Amazon games", "launchers",
         [(A, "heroic-games-launcher-bin"), (F, "com.heroicgameslauncher.hgl")]),
    Pick("lutris", "Lutris", "Games from everywhere, set up for you", "launchers", [(P, "lutris"), (F, "net.lutris.Lutris")]),
    Pick("faugus", "Faugus Launcher", "Simple launcher for Windows games", "launchers",
         [(A, "faugus-launcher-bin"), (F, "io.github.Faugus.faugus-launcher")]),
    Pick("gamemode", "GameMode", "Gives the game the computer's full power while it runs", "g-perf",
         [(P, "gamemode")], extra=["lib32-gamemode"], multilib=True),
    Pick("mangohud", "MangoHud", "Shows FPS, temperatures and load over the game", "g-perf",
         [(P, "mangohud")], extra=["lib32-mangohud"], multilib=True),
    Pick("gamescope", "gamescope", "Runs a game in its own screen: scaling, HDR, frame limit", "g-perf", [(P, "gamescope")]),
    Pick("vkbasalt", "vkBasalt", "Sharper, more colourful picture in games", "g-graphics", [(A, "vkbasalt")],
         extra_aur=["lib32-vkbasalt"], multilib=True),
    Pick("goverlay", "GOverlay", "Set up MangoHud and vkBasalt in a window", "g-graphics",
         [(P, "goverlay"), (F, "io.github.benjamimgois.goverlay")]),
    Pick("protonplus", "ProtonPlus", "Install Proton-GE and other Proton versions", "g-windows",
         [(F, "com.vysp3r.ProtonPlus"), (A, "protonplus")]),
    Pick("protonupqt", "ProtonUp-Qt", "Install Proton-GE and other Proton versions", "g-windows",
         [(F, "net.davidotek.pupgui2"), (A, "protonup-qt")]),
    Pick("protontricks", "Protontricks", "Fix a Steam game with Windows add-ons", "g-windows",
         [(P, "protontricks"), (F, "com.github.Matoking.protontricks")]),
    Pick("winetricks", "Winetricks", "Windows add-ons for Wine games", "g-windows", [(P, "winetricks")]),
    Pick("wine", "Wine", "Runs Windows programs and games", "g-windows", [(P, "wine")], multilib=True),
    Pick("winedeps", "Wine dependencies", "The 32-bit parts Windows games expect (sound, video, fonts)", "g-windows",
         [(P, "lib32-alsa-plugins")], extra=["lib32-gtk3", "lib32-gnutls", "lib32-libpulse", "lib32-libva",
                                             "lib32-libjpeg-turbo"], multilib=True),
    Pick("umu", "umu-launcher", "Runs games with Proton outside Steam", "g-windows", [(P, "umu-launcher")]),
    Pick("gamedevices", "Game devices", "Many gamepads and wheels work without setup", "g-controllers",
         [(A, "game-devices-udev")]),
    Pick("xpadneo", "xpadneo", "Xbox controllers over Bluetooth, with rumble", "g-controllers",
         [(A, "xpadneo-dkms")], headers=True),
    Pick("xone", "xone", "Xbox controllers with the wireless dongle", "g-controllers",
         [(A, "xone-dkms")], extra_aur=["xone-dongle-firmware"], headers=True),
    Pick("lact", "LACT", "Fan curves, clocks and power for AMD, NVIDIA and Intel cards", "g-gpu",
         [(P, "lact"), (F, "io.github.ilya_zlobintsev.LACT")], note="Also starts its background service."),
    Pick("corectrl", "CoreCtrl", "Profiles for your graphics card and processor", "g-gpu", [(P, "corectrl")]),
    # package tools
    Pick("yay", "yay", "Install programs from the AUR", "packages", [(P, "yay"), (A, "yay-bin")],
         note="Needed for AUR programs."),
    Pick("paru", "paru", "Install programs from the AUR", "packages", [(P, "paru"), (A, "paru-bin")],
         note="Needed for AUR programs."),
    Pick("flatpak", "Flatpak", "Install apps from Flathub - sandboxed, the same on every distro", "packages",
         [(P, "flatpak")], icon="application-vnd.flatpak.ref", note="Needed for Flathub apps."),
]
