"""Where web apps live on disk, and how they are registered with the desktop.

Each web app gets:

  ~/.local/share/web-to-app/apps/<slug>/app.json        name, address, icon look
  ~/.local/share/web-to-app/apps/<slug>/source.png      the picture the icon is made from
  ~/.local/share/web-to-app/apps/<slug>/icon-<hash>.png the finished icon
  ~/.local/share/web-to-app/apps/<slug>/web/            cookies and site storage
  ~/.cache/web-to-app/<slug>/                           the site's cache
  ~/.local/share/applications/io.github.orhunakkan.WebToApp.<slug>.desktop

The window of a web app reports io.github.orhunakkan.WebToApp.<slug> as its app ID, the same
name as its .desktop file, which is how GNOME knows which icon to put in the
dock. The icon file name changes whenever the icon does, so the dock never shows
a stale cached picture.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

APP_ID = "io.github.orhunakkan.WebToApp"
APP_ID_PREFIX = APP_ID + "."

PROGRAM_DIR = Path(__file__).resolve().parent.parent
LAUNCHER = PROGRAM_DIR / "bin" / "web-to-app"


def data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def cache_home() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")


def apps_dir() -> Path:
    return data_home() / "web-to-app" / "apps"


def desktop_dir() -> Path:
    return data_home() / "applications"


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
    def web_data_dir(self) -> Path:
        return self.dir / "web"

    @property
    def cache_dir(self) -> Path:
        return cache_home() / "web-to-app" / self.slug

    @property
    def state_path(self) -> Path:
        return self.dir / "state.json"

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
    if not parts.path:
        parts = parts._replace(path="/")
    return urlunsplit(parts)


def site_of(host: str) -> str:
    """The registrable part of a host name, roughly: mail.google.com → google.com."""
    labels = (host or "").lower().removeprefix("www.").split(".")
    if len(labels) >= 3 and len(labels[-2]) <= 3 and len(labels[-1]) == 2:
        return ".".join(labels[-3:])  # example.co.uk
    return ".".join(labels[-2:])


def same_site(uri: str, home: str) -> bool:
    return site_of(urlsplit(uri).hostname or "") == site_of(urlsplit(home).hostname or "")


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


def desktop_entry(app: WebApp, launcher: Path = LAUNCHER) -> str:
    exec_line = " ".join(_exec_arg(a) for a in (str(launcher), "run", app.slug))
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        f"Name={_clean_text(app.name)}",
        f"Comment=Web app for {app.host}",
        f"Exec={exec_line}",
        f"Icon={app.icon_path}",
        "Terminal=false",
        "StartupNotify=true",
        f"StartupWMClass={app.app_id}",
        "Categories=Network;",
        f"X-WebToApp-URL={_clean_text(app.url)}",
        "",
    ]
    return "\n".join(lines)


def _app_from_json(slug: str, data: dict) -> WebApp:
    style_fields = IconStyle.__dataclass_fields__
    icon = IconStyle(**{k: v for k, v in data.get("icon", {}).items() if k in style_fields})
    return WebApp(
        slug=slug,
        name=data.get("name", slug),
        url=data.get("url", ""),
        icon=icon,
        icon_file=data.get("icon_file", ""),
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

    record = {"name": app.name, "url": app.url, "icon": asdict(app.icon), "icon_file": app.icon_file}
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


def read_state(app: WebApp) -> dict:
    try:
        return json.loads(app.state_path.read_text())
    except (OSError, ValueError):
        return {}


def write_state(app: WebApp, state: dict) -> None:
    try:
        _write_atomic(app.state_path, json.dumps(state).encode())
    except OSError:
        pass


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
