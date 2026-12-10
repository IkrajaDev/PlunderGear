# Maintainer: Ikraja
pkgname=plundergear
pkgver=0.1.1
pkgrel=1
# the upstream git tag, spelled out next to pkgver (PlunderGearTools/make_release_asset.sh checks both)
_tag="v0.1.1"
pkgdesc="PlunderGear (Beta) - setup and upkeep for Arch-family Linux with KDE Plasma"
arch=('any')
url="https://github.com/IkrajaDev/PlunderGear"
license=('GPL-3.0-or-later')
# python-cairo: Garuda comes without it (VM round 12-06); librsvg: the SVG icons; polkit: pkexec, the one
# password window for installs and system changes; pacman-contrib: checkupdates (the update count);
# libayatana-appindicator: the tray icon (tray_icon.py)
depends=('python' 'python-gobject' 'python-cairo' 'gtk3' 'librsvg' 'polkit' 'pacman-contrib' 'libayatana-appindicator')
optdepends=(
    'plasma-workspace: the panel buttons and the PlunderOS look (KDE Plasma 6)'
    'snapper: snapshots before big changes (PlunderGear can set it up)'
    'flatpak: programs from Flathub'
    'base-devel: AUR programs and the in-app update of PlunderGear (makepkg)'
)
options=('!strip' '!debug')
_srcdir_name="PlunderGear-${_tag#v}"

# In a source checkout the tree next to this file is packed and built (also before a version is on GitHub);
# on its own (AUR later) the release is downloaded.
_local_tarball="$startdir/$pkgname-$pkgver.tar.gz"
if [[ -f "$startdir/tools/make-local-tarball.sh" && -f "$startdir/plundergear/constants.py" ]]; then
    echo "==> Packing the local source tree into $pkgname-$pkgver.tar.gz"
    sh "$startdir/tools/make-local-tarball.sh" >/dev/null || {
        echo "==> ERROR: tools/make-local-tarball.sh failed - see the message above." >&2
        return 1
    }
fi
if [[ -f "$_local_tarball" ]]; then
    source=("$pkgname-$pkgver.tar.gz")
else
    source=("$pkgname-$pkgver.tar.gz::$url/archive/refs/tags/$_tag.tar.gz")
fi
sha256sums=('SKIP')

package() {
    cd "$srcdir/$_srcdir_name"
    local app=/usr/lib/plundergear

    # the app: plundergear/ with everything in it (code, assets, the Plasma widgets and their scripts)
    find plundergear -type f ! -name '*.pyc' ! -path '*/__pycache__/*' -print0 |
    while IFS= read -r -d '' f; do
        if [[ "$f" == *.sh || -x "$f" ]]; then
            install -Dm755 "$f" "$pkgdir$app/$f"
        else
            install -Dm644 "$f" "$pkgdir$app/$f"
        fi
    done
    install -Dm755 plundergear.py "$pkgdir$app/plundergear.py"
    # compiled here, owned by the package: the root helper (python as root) would otherwise leave
    # __pycache__ behind in /usr/lib/plundergear that pacman -R doesn't take away
    python -m compileall -q -o 0 -o 1 -d "$app/plundergear" "$pkgdir$app/plundergear"
    install -d "$pkgdir/usr/bin"
    ln -s "$app/plundergear.py" "$pkgdir/usr/bin/plundergear"

    # what pkexec starts (root-owned, named in the polkit policy): never a file the user can change
    sed "s|@APPDIR@|$app|" packaging/plundergear-root.in > plundergear-root
    install -Dm755 plundergear-root "$pkgdir$app/plundergear-root"
    install -Dm644 packaging/hu.ikraja.PlunderGear.policy "$pkgdir/usr/share/polkit-1/actions/hu.ikraja.PlunderGear.policy"

    install -Dm644 packaging/hu.ikraja.PlunderGear.desktop "$pkgdir/usr/share/applications/hu.ikraja.PlunderGear.desktop"
    install -Dm644 plundergear/assets/plundergear.svg "$pkgdir/usr/share/icons/hicolor/scalable/apps/plundergear.svg"
    install -Dm644 LICENSE "$pkgdir/usr/share/licenses/$pkgname/LICENSE"
}
