#!/bin/sh
# Install Web to App for the current user, or remove it.
#
#   ./install.sh               install (or update)
#   ./install.sh --uninstall   remove the program and every web app's launcher
#
# Nothing here needs root. Uninstalling keeps your web apps' settings, icons and
# sign-ins, so installing again brings them all back.
set -eu

ROOT="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
ID="io.github.orhunakkan.WebToApp"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
DEST="$DATA/web-to-app/program"
APPLICATIONS="$DATA/applications"
BIN="$HOME/.local/bin"

if [ "${1:-}" = "--uninstall" ]; then
    if [ -x "$DEST/bin/web-to-app" ]; then
        "$DEST/bin/web-to-app" unregister || true
    fi
    rm -rf "$DEST"
    rm -f "$APPLICATIONS/$ID.desktop"
    if [ -L "$BIN/web-to-app" ]; then
        rm -f "$BIN/web-to-app"
    fi
    echo "Removed Web to App."
    echo "Your web apps' data is still in $DATA/web-to-app/apps; delete that folder to remove it too."
    exit 0
fi

missing=""
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null || missing="$missing python3>=3.11"
python3 -c 'import gi' 2>/dev/null || missing="$missing python3-gi"
python3 -c 'import gi; gi.require_version("Gtk", "4.0"); from gi.repository import Gtk' 2>/dev/null || missing="$missing gir1.2-gtk-4.0"
python3 -c 'import gi, sys; gi.require_version("Adw", "1"); from gi.repository import Adw; sys.exit(Adw.get_minor_version() < 6)' 2>/dev/null || missing="$missing gir1.2-adw-1(libadwaita>=1.6)"
python3 -c 'import PIL' 2>/dev/null || missing="$missing python3-pil"
# Web apps open in Google Chrome. Ask the program itself where it would find it.
chrome_missing=""
python3 -c "import sys; sys.path.insert(0, '$ROOT'); from web_to_app import browser; sys.exit(browser.find_chrome() is None)" 2>/dev/null || chrome_missing=1
if [ -n "$missing" ]; then
    echo "Missing:$missing" >&2
    echo "Install them with: sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 python3-pil" >&2
fi
if [ -n "$chrome_missing" ]; then
    # Chrome isn't in Ubuntu's archive, so apt alone can't install it.
    cat >&2 <<'MSG'
Google Chrome is missing. Web apps open in it. Install it with:
  wget -O ~/Downloads/google-chrome.deb https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb
  sudo apt install ~/Downloads/google-chrome.deb
MSG
fi
if [ -n "$missing" ] || [ -n "$chrome_missing" ]; then
    exit 1
fi

# Installing deletes the WebKit data of version 1's web apps, so none may be
# open. A web app's "web-to-app run" turns into Chrome as it starts, so only
# old WebKit windows still show up here.
if pgrep -f "bin/web-to-app run " >/dev/null 2>&1; then
    echo "Close your open web apps first, then run ./install.sh again." >&2
    exit 1
fi

mkdir -p "$DEST" "$APPLICATIONS" "$BIN"
rm -rf "${DEST:?}/web_to_app" "${DEST:?}/bin" "${DEST:?}/data"
cp -r "$ROOT/web_to_app" "$ROOT/bin" "$ROOT/data" "$DEST/"
find "$DEST" -name __pycache__ -type d -prune -exec rm -rf {} +
chmod +x "$DEST/bin/web-to-app"
ln -sf "$DEST/bin/web-to-app" "$BIN/web-to-app"

cat > "$APPLICATIONS/$ID.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Web to App
Comment=Turn websites into apps with a dock icon you choose
Exec="$DEST/bin/web-to-app"
Icon=$DEST/data/$ID.svg
Terminal=false
StartupNotify=true
StartupWMClass=$ID
Categories=Utility;
Keywords=web;website;app;pwa;icon;dock;launcher;
EOF

# Point every existing web app's launcher at this copy of the program.
"$DEST/bin/web-to-app" refresh
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPLICATIONS" 2>/dev/null || true
fi

echo "Installed Web to App. Open it from the app grid, or run: web-to-app"
case ":$PATH:" in
    *":$BIN:"*) ;;
    *) echo "($BIN is not on your PATH yet; it will be after you log in again.)" ;;
esac
