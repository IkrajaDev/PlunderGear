# Security

## Reporting a vulnerability

Please **don't** open a public issue for a security problem.

E-mail **PlunderHub@proton.me** with:

- what the problem is and what someone could do with it
- how to reproduce it (PlunderGear version, distro, desktop)

You'll get an answer within a few days. Once it's fixed, the fix is released and the problem is described in the release notes - with credit to you, if you'd like.

## What to look at

PlunderGear runs as your user. It changes your system, so these parts run as root and are the most interesting to check:

- **The root helper** (`plundergear/root_helper.py` and the `*_root.py` modules). The password is asked once per job through polkit (`pkexec`). The package starts it through `/usr/lib/plundergear/plundergear-root`, a root-owned file named in the polkit policy (`hu.ikraja.PlunderGear`) - never a file the user can change. It listens only to the PlunderGear process that started it, runs package-manager commands and a fixed list of system steps, and takes no commands from outside that list.
- **Package sources** (`plundergear/sources_root.py`) changes `pacman.conf` and the mirror lists. Names, addresses and keys typed by the user are checked again as root, a new repository must answer before it is added, and Arch's `core` and `extra` can't be turned off. Adding a repository means trusting it: its packages are installed as root, and if it has a keyring package of its own, that is installed too. CachyOS's packages for the processor replace most of the system's packages; turning them off puts the distribution's own back. Installing the mainline kernel (Rigging > Kernels, `firstaid_root.py`) adds the repository of its AUR maintainer, arch.miffe.org: its key is fixed in the code by its full fingerprint, and removing the kernel takes both out again.
- **Drives** can add a polkit rule (`/etc/polkit-1/rules.d/50-plundergear-drives.rules`) so an administrator at the computer mounts internal drives without a password. It is off until you turn it on, and the app says what it does first.
- **Updates of PlunderGear** download a newer release's source from this repository's GitHub releases, check its SHA-256 against GitHub's (without that checksum nothing is installed), build it with `makepkg` as your user and install it with `pkexec pacman -U` (`plundergear/self_update.py`). A git checkout just runs `git pull --ff-only`.
- **GRUB** (`plundergear/grub_root.py`) adds `/etc/grub.d/09_plundergear_menu` (hides, orders and renames entries), `99_plundergear_end` (a link to it: GRUB's own scripts are switched off only while the menu is made, this one switches them on again) and `35_plundergear_windows`. The new menu is checked before it replaces `grub.cfg`; **Back to the original menu** removes them.
- **Bad sectors** (`plundergear/sectors_root.py`) rewrites single unreadable sectors on a drive, only ones it can tell are safe, after checking it is still the same drive (serial).
- **Drive fixes** (`plundergear/drives_root.py`, Drives > Tools / Settings) does one named fix per plan: an `/etc/fstab` entry for a missing drive (a backup copy first), the owner of a mounted drive outside the system folders, NTFS's "not closed" mark (never on a hibernated Windows), Btrfs balance / scrub, a new file system ID for an unmounted copy, GPT's backup header, the USB steady mode, erasing a drive the system isn't on (same serial and size as picked), a rescue image, restarting the disk service (UDisks2), and the drives' power rules (own files in `/etc/udev/rules.d`; hard disk settings are set again after sleep by `plundergear-hdd-wake.service`, there only while one is on).
- **Clone, image and restore** (`plundergear/clone_root.py`) write over a whole drive. The drive must be the one that was picked (same serial and size), and never the one the running system is on.
- **The weekly mirror ranking** (a tweak, off by default) runs as a systemd timer from a root-owned copy of its script in `/var/lib/plundergear`, never from your home folder.

## Supported versions

Only the latest release gets fixes.
