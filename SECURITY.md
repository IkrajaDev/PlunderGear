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
- **Package sources** (`plundergear/sources_root.py`) changes `pacman.conf` and the mirror lists. Names, addresses and keys typed by the user are checked again as root, a new repository must answer before it is added, and Arch's `core` and `extra` can't be turned off. Adding a repository means trusting it: its packages are installed as root, and if it has a keyring package of its own, that is installed too. CachyOS's packages for the processor replace most of the system's packages; turning them off puts the distribution's own back.
- **Drives** can add a polkit rule (`/etc/polkit-1/rules.d/50-plundergear-drives.rules`) so an administrator at the computer mounts internal drives without a password. It is off until you turn it on, and the app says what it does first.
- **Updates of PlunderGear** download a newer release's source from this repository's GitHub releases, check its SHA-256 against GitHub's, build it with `makepkg` as your user and install it with `pkexec pacman -U` (`plundergear/self_update.py`). A git checkout just runs `git pull --ff-only`.
- **The weekly mirror ranking** (a tweak, off by default) runs as a systemd timer from a root-owned copy of its script in `/var/lib/plundergear`, never from your home folder.

## Supported versions

Only the latest release gets fixes.
