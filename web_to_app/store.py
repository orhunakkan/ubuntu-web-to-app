"""Where web apps live on disk, and how they are registered with the desktop.

Each web app gets:

  ~/.local/share/web-to-app/apps/<slug>/app.json        name, address, icon and profile settings
  ~/.local/share/web-to-app/apps/<slug>/source.png      the picture the icon is made from
  ~/.local/share/web-to-app/apps/<slug>/icon-<hash>.png the finished icon
  ~/.local/share/web-to-app/apps/<slug>/chrome/         the app's own Chrome profile (omitted when
                                                        use_chrome_profile is True)
  ~/.cache/web-to-app/<slug>/                           Chrome's disk cache (omitted when True)
  ~/.local/share/applications/io.github.orhunakkan.WebToApp.<slug>.desktop
  ~/.config/autostart/io.github.orhunakkan.WebToApp.chrome-prewarm.desktop (optional)

A web app's window is a Google Chrome app window (see browser.py). Chrome, not
this program, picks the ID that window reports to GNOME: on Wayland it is made
from the app's address, like chrome-web.whatsapp.com__-Default. window_class()
works out that ID, and the launcher's StartupWMClass is set to it, which is how
GNOME knows which icon to put in the dock. The icon file name changes whenever
the icon does, so the dock never shows a stale cached picture.

Version 1 ran web apps in WebKit and kept their data in web/ and state.json;
migrate_from_webkit() deletes those.
"""

from __future__ import annotations

import hashlib
import json
import os
import pwd
import re
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

APP_ID = "io.github.orhunakkan.WebToApp"
APP_ID_PREFIX = APP_ID + "."

PROGRAM_DIR = Path(__file__).resolve().parent.parent
LAUNCHER = PROGRAM_DIR / "bin" / "web-to-app"
CHROME_POLICY_PATH = Path("/etc/opt/chrome/policies/managed/web-to-app.json")


def data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def cache_home() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")


def config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def apps_dir() -> Path:
    return data_home() / "web-to-app" / "apps"


def desktop_dir() -> Path:
    return data_home() / "applications"


def autostart_path() -> Path:
    return config_home() / "autostart" / f"{APP_ID}.chrome-prewarm.desktop"


@dataclass
class IconStyle:
    source: str = "image"  # "image" (source.png) or "letter"
    letter: str = ""
    shape: str = "rounded"  # "rounded", "circle", "square" or "none"
    background: str = "#ffffff"
    scale: float = 0.7  # size of the picture inside the shape, 1.0 fills it


@dataclass
class WebApp:
    slug: str
    name: str
    url: str
    icon: IconStyle = field(default_factory=IconStyle)
    icon_file: str = ""
    use_chrome_profile: bool = False

    @property
    def app_id(self) -> str:
        return APP_ID_PREFIX + self.slug

    @property
    def dir(self) -> Path:
        return apps_dir() / self.slug

    @property
    def icon_path(self) -> Path:
        return self.dir / self.icon_file

    @property
    def source_path(self) -> Path:
        return self.dir / "source.png"

    @property
    def profile_dir(self) -> Path:
        return self.dir / "chrome"

    @property
    def cache_dir(self) -> Path:
        return cache_home() / "web-to-app" / self.slug

    @property
    def desktop_path(self) -> Path:
        return desktop_dir() / f"{self.app_id}.desktop"

    @property
    def host(self) -> str:
        return urlsplit(self.url).hostname or self.url


def normalize_url(text: str) -> str:
    """Return a full http(s) address for what the user typed, or raise ValueError."""
    text = text.strip()
    if not text:
        raise ValueError("Enter a web address")
    if "://" not in text:
        text = "https://" + text
    parts = urlsplit(text)
    if parts.scheme not in ("http", "https"):
        raise ValueError("Only http and https addresses are supported")
    host = parts.hostname or ""
    if not host or (" " in host) or ("." not in host and host != "localhost"):
        raise ValueError("That doesn't look like a web address")
    if not host.isascii():
        # Chrome won't open a non-ASCII host in app mode; store its xn-- form.
        try:
            ascii_host = host.encode("idna").decode("ascii")
        except UnicodeError:
            raise ValueError("That doesn't look like a web address") from None
        userinfo, at, _ = parts.netloc.rpartition("@")
        port = f":{parts.port}" if parts.port else ""
        parts = parts._replace(netloc=f"{userinfo}{at}{ascii_host}{port}")
    if not parts.path:
        parts = parts._replace(path="/")
    # Nor a non-ASCII path: percent-encode it, as a browser's address bar does.
    return _encode_non_ascii(urlunsplit(parts))


def _encode_non_ascii(text: str) -> str:
    return re.sub(r"[^\x00-\x7f]+", lambda m: quote(m.group(), safe=""), text)


# Characters Chrome leaves alone in a URL path; it percent-encodes the rest.
_CHROME_PATH_SAFE = "/%!$&'()*+,;=:@[]~"


def window_class(app: WebApp) -> str:
    """The window ID Chrome reports for this app, and so the launcher's StartupWMClass.

    Chrome builds it from the host and path only (no port, query or fragment),
    after canonicalizing the URL, then turns / : and * into _. "Default" is the
    profile folder Chrome makes inside --user-data-dir. Measured with Chrome 159;
    see "Phase 0 results" in PLAN-switch-to-chrome.md.
    """
    parts = urlsplit(app.url)
    path = quote(parts.path.replace("\\", "/") or "/", safe=_CHROME_PATH_SAFE)
    name = re.sub(r"[/:*]", "_", f"{parts.hostname or ''}_{path}")
    return f"chrome-{name}-Default"


def find_clash(app: WebApp) -> WebApp | None:
    """Another app whose window would have the same ID, so GNOME would merge their icons."""
    wanted = window_class(app)
    return next((other for other in list_apps() if other.slug != app.slug and window_class(other) == wanted), None)


def site_of(host: str) -> str:
    """The registrable part of a host name, roughly: mail.google.com → google.com."""
    labels = (host or "").lower().removeprefix("www.").split(".")
    if len(labels) >= 3 and len(labels[-2]) <= 3 and len(labels[-1]) == 2:
        return ".".join(labels[-3:])  # example.co.uk
    return ".".join(labels[-2:])


def slugify(name: str, taken: set[str] | None = None) -> str:
    """A stable, app-ID-safe identifier: lowercase letters, digits and underscores."""
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "app"
    if not slug[0].isalpha():
        slug = "app_" + slug
    slug = slug[:40].rstrip("_")
    taken = taken if taken is not None else {a.slug for a in list_apps()}
    base, n = slug, 2
    while slug in taken:
        slug = f"{base}_{n}"
        n += 1
    return slug


def _clean_text(value: str) -> str:
    return " ".join(value.split())


def _exec_arg(arg: str) -> str:
    """Quote an argument for the Exec key of a .desktop file."""
    arg = arg.replace("%", "%%")
    if re.fullmatch(r"[A-Za-z0-9/._+=:,@-]+", arg):
        return arg
    escaped = re.sub(r'(["`$\\])', r"\\\1", arg)
    return '"' + escaped.replace("\\", "\\\\") + '"'


_AUTO = object()


def desktop_entry(app: WebApp, launcher: Path = LAUNCHER, chrome: str | None | object = _AUTO) -> str:
    from . import browser

    resolved_chrome = browser.find_chrome() if chrome is _AUTO else chrome
    if resolved_chrome:
        exec_args = browser.chrome_args(resolved_chrome, app)
    else:
        exec_args = [str(launcher), "run", app.slug]
    exec_line = " ".join(_exec_arg(a) for a in exec_args)
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        f"Name={_clean_text(app.name)}",
        f"Comment=Web app for {app.host}",
        f"Exec={exec_line}",
        f"Icon={app.icon_path}",
        "Terminal=false",
        "StartupNotify=true",
        f"StartupWMClass={window_class(app)}",
        "Categories=Network;",
        f"X-WebToApp-URL={_clean_text(app.url)}",
        "",
    ]
    return "\n".join(lines)


def prewarm_desktop_entry(chrome: str) -> str:
    from . import browser

    exec_line = " ".join(_exec_arg(a) for a in browser.prewarm_args(chrome))
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        "Name=Web to App Chrome Prewarm",
        "Comment=Keep Google Chrome ready in the background so web apps open faster",
        f"Exec={exec_line}",
        "Terminal=false",
        "NoDisplay=true",
        "X-GNOME-Autostart-enabled=true",
        "",
    ]
    return "\n".join(lines)


def is_chrome_prewarm_enabled() -> bool:
    return autostart_path().is_file()


def set_chrome_prewarm(enabled: bool, chrome: str | None | object = _AUTO) -> bool:
    path = autostart_path()
    if not enabled:
        path.unlink(missing_ok=True)
        return False
    from . import browser

    resolved_chrome = browser.find_chrome() if chrome is _AUTO else chrome
    if not resolved_chrome:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_atomic(path, prewarm_desktop_entry(resolved_chrome).encode())
    return True


def _apps_for_policy(apps: list[WebApp] | None) -> list[WebApp]:
    if apps is not None:
        return apps
    # When invoked via `sudo web-to-app sync-policy`, read the invoking user's apps.
    sudo_user = os.environ.get("SUDO_USER")
    if sudo_user and not os.environ.get("XDG_DATA_HOME") and os.geteuid() == 0:
        try:
            user_home = Path(pwd.getpwnam(sudo_user).pw_dir)
            root = user_home / ".local" / "share" / "web-to-app" / "apps"
            if root.is_dir():
                found = []
                for entry in root.iterdir():
                    try:
                        found.append(_app_from_json(entry.name, json.loads((entry / "app.json").read_text())))
                    except (OSError, ValueError, TypeError):
                        continue
                return sorted(found, key=lambda a: a.name.casefold())
        except KeyError:
            pass
    return list_apps()


def chrome_policy(apps: list[WebApp] | None = None) -> dict:
    """Chrome managed policy keeping web apps live in the background and allowing notifications."""
    origins: set[str] = set()
    for app in _apps_for_policy(apps):
        parts = urlsplit(app.url)
        if parts.scheme in ("http", "https") and parts.netloc:
            origins.add(f"{parts.scheme}://{parts.netloc}")
    sorted_origins = sorted(origins)
    return {
        "BackgroundTabFreezingEnabled": False,
        "IntensiveWakeUpThrottlingEnabled": False,
        "BackgroundModeEnabled": True,
        "TabDiscardingExceptions": [f"{origin}/*" for origin in sorted_origins],
        "NotificationsAllowedForUrls": sorted_origins,
    }


def write_chrome_policy(path: Path | None = None, apps: list[WebApp] | None = None) -> bool:
    """Write the Chrome managed policy JSON. Returns False if permission is denied."""
    target = path if path is not None else CHROME_POLICY_PATH
    payload = (json.dumps(chrome_policy(apps), indent=2) + "\n").encode()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        _write_atomic(target, payload)
        target.chmod(0o644)
        return True
    except PermissionError:
        return False


def remove_chrome_policy(path: Path | None = None) -> bool:
    """Remove the Chrome managed policy JSON. Returns False if permission is denied."""
    target = path if path is not None else CHROME_POLICY_PATH
    try:
        target.unlink(missing_ok=True)
        return True
    except PermissionError:
        return False


def _app_from_json(slug: str, data: dict) -> WebApp:
    style_fields = IconStyle.__dataclass_fields__
    icon = IconStyle(**{k: v for k, v in data.get("icon", {}).items() if k in style_fields})
    return WebApp(
        slug=slug,
        name=data.get("name", slug),
        url=data.get("url", ""),
        icon=icon,
        icon_file=data.get("icon_file", ""),
        use_chrome_profile=bool(data.get("use_chrome_profile", False)),
    )


def load_app(slug: str) -> WebApp:
    path = apps_dir() / slug / "app.json"
    return _app_from_json(slug, json.loads(path.read_text()))


def list_apps() -> list[WebApp]:
    root = apps_dir()
    if not root.is_dir():
        return []
    apps = []
    for entry in root.iterdir():
        try:
            apps.append(load_app(entry.name))
        except (OSError, ValueError, TypeError):
            continue
    return sorted(apps, key=lambda a: a.name.casefold())


def _write_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def save_app(app: WebApp, icon_png: bytes, source_png: bytes | None = None) -> WebApp:
    """Write an app's settings, pictures and .desktop file.

    source_png replaces the picture the icon is made from; leave it None to keep
    the current one (or when the icon is a letter).
    """
    app.dir.mkdir(parents=True, exist_ok=True)
    if source_png is not None:
        _write_atomic(app.source_path, source_png)

    digest = hashlib.sha256(icon_png).hexdigest()[:12]
    new_icon = f"icon-{digest}.png"
    if new_icon != app.icon_file or not app.icon_path.exists():
        _write_atomic(app.dir / new_icon, icon_png)
    for old in app.dir.glob("icon-*.png"):
        if old.name != new_icon:
            old.unlink()
    app.icon_file = new_icon

    record = {
        "name": app.name,
        "url": app.url,
        "icon": asdict(app.icon),
        "icon_file": app.icon_file,
        "use_chrome_profile": app.use_chrome_profile,
    }
    _write_atomic(app.dir / "app.json", json.dumps(record, indent=2).encode())
    write_desktop_file(app)
    return app


def write_desktop_file(app: WebApp) -> None:
    desktop_dir().mkdir(parents=True, exist_ok=True)
    _write_atomic(app.desktop_path, desktop_entry(app).encode())
    app.desktop_path.chmod(0o755)


def delete_app(app: WebApp) -> None:
    set_pinned(app, False)
    app.desktop_path.unlink(missing_ok=True)
    shutil.rmtree(app.dir, ignore_errors=True)
    shutil.rmtree(app.cache_dir, ignore_errors=True)


def migrate_from_webkit(app: WebApp) -> bool:
    """Delete what version 1's WebKit window kept for this app. True if there was any.

    The WebKit sign-ins can't be moved into Chrome, so the app starts signed out.
    The app's settings, icons and Chrome profile are kept. Safe to call again.
    """
    web = app.dir / "web"
    if not web.exists():
        return False
    shutil.rmtree(web, ignore_errors=True)
    (app.dir / "state.json").unlink(missing_ok=True)
    shutil.rmtree(app.cache_dir, ignore_errors=True)
    return True


# Dock pinning. GNOME keeps the pinned apps in org.gnome.shell favorite-apps.

def _shell_settings():
    from gi.repository import Gio

    source = Gio.SettingsSchemaSource.get_default()
    if source is None or source.lookup("org.gnome.shell", True) is None:
        return None
    return Gio.Settings.new("org.gnome.shell")


def is_pinned(app: WebApp) -> bool:
    settings = _shell_settings()
    return bool(settings) and f"{app.app_id}.desktop" in settings.get_strv("favorite-apps")


def set_pinned(app: WebApp, pinned: bool) -> None:
    settings = _shell_settings()
    if settings is None:
        return
    desktop_id = f"{app.app_id}.desktop"
    favorites = list(settings.get_strv("favorite-apps"))
    if pinned and desktop_id not in favorites:
        favorites.append(desktop_id)
    elif not pinned and desktop_id in favorites:
        favorites.remove(desktop_id)
    else:
        return
    settings.set_strv("favorite-apps", favorites)
    settings.sync()
