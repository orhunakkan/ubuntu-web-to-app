#!/bin/sh
# Install Web to App for the current user, or remove it.
#
#   ./install.sh               install (or update)
#   ./install.sh --no-prewarm  install without Chrome login prewarm
#   ./install.sh --uninstall   remove the program and every web app's launcher
#
# Nothing here needs root. Uninstalling keeps your web apps' settings, icons and
# sign-ins, so installing again brings them all back.
set -eu

ROOT="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
ID="io.github.orhunakkan.WebToApp"
EXT_UUID="web-to-app@orhunakkan.github.io"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}"
DEST="$DATA/web-to-app/program"
APPLICATIONS="$DATA/applications"
AUTOSTART="$CONFIG/autostart"
CHROME_POLICY="/etc/opt/chrome/policies/managed/web-to-app.json"
EXT_DIR="$DATA/gnome-shell/extensions/$EXT_UUID"
BIN="$HOME/.local/bin"

if [ "${1:-}" = "--uninstall" ]; then
    if [ -x "$DEST/bin/web-to-app" ]; then
        "$DEST/bin/web-to-app" unregister || true
    fi
    if command -v gnome-extensions >/dev/null 2>&1; then
        gnome-extensions disable "$EXT_UUID" 2>/dev/null || true
    fi
    python3 - "$EXT_UUID" <<'PY' 2>/dev/null || true
import sys
from gi.repository import Gio
uuid = sys.argv[1]
source = Gio.SettingsSchemaSource.get_default()
if source and source.lookup("org.gnome.shell", True):
    s = Gio.Settings.new("org.gnome.shell")
    enabled = list(s.get_strv("enabled-extensions"))
    if uuid in enabled:
        enabled.remove(uuid)
        s.set_strv("enabled-extensions", enabled)
        s.sync()
PY
    rm -rf "$DEST" "$EXT_DIR"
    rm -f "$APPLICATIONS/$ID.desktop" "$AUTOSTART/$ID.chrome-prewarm.desktop"
    if [ -f "$CHROME_POLICY" ]; then
        if rm -f "$CHROME_POLICY" 2>/dev/null; then
            :
        elif command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
            sudo -n rm -f "$CHROME_POLICY" || true
        else
            echo "Note: run 'sudo rm -f $CHROME_POLICY' to remove the Chrome background/notification policy."
        fi
    fi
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

# Point every existing web app's launcher directly at Google Chrome.
"$DEST/bin/web-to-app" refresh
if [ "${1:-}" = "--no-prewarm" ]; then
    "$DEST/bin/web-to-app" prewarm off
else
    "$DEST/bin/web-to-app" prewarm on
fi
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPLICATIONS" 2>/dev/null || true
fi

# Install Chrome managed policy so backgrounded web apps stay live (no freezing/throttling)
# and desktop notifications are allowed globally across all Web to App sites.
policy_needs_sudo=""
if "$DEST/bin/web-to-app" sync-policy 2>/dev/null; then
    :
elif command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
    sudo -n mkdir -p "$(dirname "$CHROME_POLICY")"
    "$DEST/bin/web-to-app" sync-policy --print | sudo -n tee "$CHROME_POLICY" >/dev/null
    sudo -n chmod 644 "$CHROME_POLICY"
else
    policy_needs_sudo=1
fi

# Install and enable the GNOME Shell helper that starts Web to App windows maximized
# even when Chrome opens them inside an already-running browser session.
ext_needs_relogin=""
if [ -d "$ROOT/gnome-extension/$EXT_UUID" ]; then
    mkdir -p "$DATA/gnome-shell/extensions"
    rm -rf "$EXT_DIR"
    cp -r "$ROOT/gnome-extension/$EXT_UUID" "$EXT_DIR"
    if command -v gnome-extensions >/dev/null 2>&1 && gnome-extensions enable "$EXT_UUID" 2>/dev/null; then
        :
    else
        ext_needs_relogin=1
        python3 - "$EXT_UUID" <<'PY' 2>/dev/null || true
import sys
from gi.repository import Gio
uuid = sys.argv[1]
source = Gio.SettingsSchemaSource.get_default()
if source and source.lookup("org.gnome.shell", True):
    s = Gio.Settings.new("org.gnome.shell")
    enabled = list(s.get_strv("enabled-extensions"))
    if uuid not in enabled:
        enabled.append(uuid)
        s.set_strv("enabled-extensions", enabled)
    disabled = list(s.get_strv("disabled-extensions"))
    if uuid in disabled:
        disabled.remove(uuid)
        s.set_strv("disabled-extensions", disabled)
    s.sync()
PY
    fi
fi

echo "Installed Web to App. Open it from the app grid, or run: web-to-app"
if [ -n "$policy_needs_sudo" ]; then
    echo "Optional: run 'sudo $BIN/web-to-app sync-policy' so Chrome keeps background web apps live and allows notifications."
fi
if [ -n "$ext_needs_relogin" ]; then
    echo "Log out and back in once so GNOME loads the Web to App window-maximize helper."
fi
case ":$PATH:" in
    *":$BIN:"*) ;;
    *) echo "($BIN is not on your PATH yet; it will be after you log in again.)" ;;
esac
