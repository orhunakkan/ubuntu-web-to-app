"""The window a web app runs in.

Each web app is its own process whose application ID matches its .desktop file,
so GNOME shows the app's own icon in the dock and keeps its windows apart from
the browser's. Cookies and site storage are kept per app, so you stay signed in.

This uses GTK 3 and WebKitGTK 4.1, which Ubuntu installs by default; the
manager window uses GTK 4. The two never share a process.
"""

from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import urlsplit

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gdk, Gio, GLib, Gtk, WebKit2  # noqa: E402

from . import store  # noqa: E402
from .store import same_site  # noqa: E402

ZOOM_STEPS = (0.5, 0.67, 0.75, 0.8, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0)

PERMISSION_TEXT = {
    "camera and microphone": "use your camera and microphone",
    "camera": "use your camera",
    "microphone": "use your microphone",
    "location": "know your location",
    "clipboard": "read your clipboard",
    "screen": "share your screen",
}


def _set_icon(window: Gtk.Window | None, app: store.WebApp) -> None:
    """Give a window (or, with None, every window) the app's icon. A missing or
    damaged icon file must never stop the app from opening."""
    try:
        if window is None:
            Gtk.Window.set_default_icon_from_file(str(app.icon_path))
        else:
            window.set_icon_from_file(str(app.icon_path))
    except GLib.Error:
        pass


def _prefers_dark() -> bool:
    source = Gio.SettingsSchemaSource.get_default()
    if source and source.lookup("org.gnome.desktop.interface", True):
        settings = Gio.Settings.new("org.gnome.desktop.interface")
        if "color-scheme" in settings.list_keys():
            return settings.get_string("color-scheme") == "prefer-dark"
    return False


class WebAppWindow(Gtk.ApplicationWindow):
    def __init__(self, application: Gtk.Application, app: store.WebApp, context: WebKit2.WebContext):
        super().__init__(application=application, title=app.name)
        self.app = app
        self.state = store.read_state(app)
        self.granted: dict[str, bool] = {}

        self.set_default_size(self.state.get("width", 1200), self.state.get("height", 800))
        if self.state.get("maximized"):
            self.maximize()
        _set_icon(self, app)

        self.view = WebKit2.WebView.new_with_context(context)
        self._setup_view(self.view)
        self.view.set_zoom_level(self.state.get("zoom", 1.0))

        self.header = Gtk.HeaderBar(show_close_button=True, title=app.name, subtitle=app.host)
        nav = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        nav.get_style_context().add_class("linked")
        self.back_button = self._button("go-previous-symbolic", "Back (Alt+Left)", "win.back")
        self.forward_button = self._button("go-next-symbolic", "Forward (Alt+Right)", "win.forward")
        nav.add(self.back_button)
        nav.add(self.forward_button)
        self.header.pack_start(nav)
        self.header.pack_start(self._button("view-refresh-symbolic", "Reload (Ctrl+R)", "win.reload"))

        menu = Gio.Menu()
        section = Gio.Menu()
        section.append("Go to Start Page", "win.home")
        section.append("Open in Browser", "win.open-browser")
        section.append("Copy Link", "win.copy-link")
        menu.append_section(None, section)
        zoom = Gio.Menu()
        zoom.append("Zoom In", "win.zoom-in")
        zoom.append("Zoom Out", "win.zoom-out")
        zoom.append("Actual Size", "win.zoom-reset")
        menu.append_section(None, zoom)
        other = Gio.Menu()
        other.append("Full Screen", "win.fullscreen")
        menu.append_section(None, other)
        menu_button = Gtk.MenuButton(menu_model=menu, image=Gtk.Image.new_from_icon_name("open-menu-symbolic", Gtk.IconSize.BUTTON))
        menu_button.set_tooltip_text("Menu")
        self.header.pack_end(menu_button)

        self.progress = Gtk.ProgressBar(visible=False)
        self.progress.get_style_context().add_class("osd")
        overlay = Gtk.Overlay()
        overlay.add(self.view)
        self.progress.set_valign(Gtk.Align.START)
        overlay.add_overlay(self.progress)

        self.set_titlebar(self.header)
        self.add(overlay)

        self._add_actions()
        self.connect("delete-event", self._on_delete)
        self.connect("window-state-event", self._on_window_state)
        self.connect("button-press-event", self._on_mouse_button)
        self.view.get_back_forward_list().connect("changed", lambda *a: self._update_nav())
        self.view.connect("notify::title", self._on_title)
        self.view.connect("notify::estimated-load-progress", self._on_progress)
        self.view.connect("load-changed", lambda *a: self._update_nav())
        self._update_nav()

        self.view.load_uri(app.url)
        self.show_all()
        self.progress.hide()

    # Building

    def _button(self, icon: str, tooltip: str, action: str) -> Gtk.Button:
        button = Gtk.Button.new_from_icon_name(icon, Gtk.IconSize.BUTTON)
        button.set_tooltip_text(tooltip)
        button.set_action_name(action)
        return button

    def _setup_view(self, view: WebKit2.WebView) -> None:
        settings = view.get_settings()
        settings.set_enable_developer_extras(True)
        settings.set_javascript_can_open_windows_automatically(True)
        settings.set_enable_back_forward_navigation_gestures(True)
        settings.set_enable_smooth_scrolling(True)
        view.connect("decide-policy", self._on_decide_policy)
        view.connect("create", self._on_create)
        view.connect("permission-request", self._on_permission)
        view.connect("web-process-terminated", lambda v, reason: v.reload())

    def _add_actions(self) -> None:
        application = self.get_application()
        actions = {
            "back": (lambda: self.view.go_back(), ["<Alt>Left"]),
            "forward": (lambda: self.view.go_forward(), ["<Alt>Right"]),
            "reload": (lambda: self.view.reload(), ["<Control>r", "F5"]),
            "home": (lambda: self.view.load_uri(self.app.url), ["<Alt>Home"]),
            "open-browser": (lambda: self.open_external(self.view.get_uri() or self.app.url), []),
            "copy-link": (self._copy_link, []),
            "zoom-in": (lambda: self._zoom(+1), ["<Control>plus", "<Control>equal", "<Control>KP_Add"]),
            "zoom-out": (lambda: self._zoom(-1), ["<Control>minus", "<Control>KP_Subtract"]),
            "zoom-reset": (lambda: self._zoom(0), ["<Control>0", "<Control>KP_0"]),
            "fullscreen": (self._toggle_fullscreen, ["F11"]),
        }
        for name, (callback, accels) in actions.items():
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda a, p, cb=callback: cb())
            self.add_action(action)
            if accels:
                application.set_accels_for_action(f"win.{name}", accels)

    # Navigation and links

    def open_external(self, uri: str) -> None:
        try:
            Gtk.show_uri_on_window(self, uri, Gdk.CURRENT_TIME)
        except GLib.Error as error:
            print(f"Could not open {uri}: {error.message}", file=sys.stderr)

    def _on_decide_policy(self, view, decision, kind):
        if kind == WebKit2.PolicyDecisionType.RESPONSE:
            if not decision.is_mime_type_supported():
                decision.download()
                return True
            return False

        action = decision.get_navigation_action()
        uri = action.get_request().get_uri() or ""
        scheme = urlsplit(uri).scheme
        if scheme not in ("http", "https", "about", "data", "blob", "file", ""):
            # mailto:, tel:, zoommtg: and friends belong to other apps.
            self.open_external(uri)
            decision.ignore()
            return True

        if kind == WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION:
            if action.get_navigation_type() == WebKit2.NavigationType.LINK_CLICKED:
                # A link meant to open in a new tab: stay here if it's this
                # site, otherwise hand it to the browser.
                if same_site(uri, self.app.url):
                    view.load_uri(uri)
                else:
                    self.open_external(uri)
                decision.ignore()
                return True
            # A window opened by the page itself (a sign-in popup, say): let
            # "create" open it, so it can talk back to the page.
        return False

    def _on_create(self, view, action):
        popup = WebKit2.WebView.new_with_related_view(view)
        self._setup_view(popup)
        window = Gtk.Window(title=self.app.name, transient_for=self)
        window.set_default_size(520, 680)
        _set_icon(window, self.app)
        window.add(popup)
        self.get_application().add_window(window)

        def ready(popup):
            geometry = popup.get_window_properties().get_geometry()
            if geometry.width > 100 and geometry.height > 100:
                window.resize(geometry.width, geometry.height)
            window.show_all()

        popup.connect("ready-to-show", ready)
        popup.connect("close", lambda p: window.destroy())
        popup.connect("notify::title", lambda p, _: window.set_title(p.get_title() or self.app.name))
        return popup

    def _update_nav(self) -> None:
        self.back_button.set_sensitive(self.view.can_go_back())
        self.forward_button.set_sensitive(self.view.can_go_forward())

    def _on_title(self, view, _):
        title = view.get_title() or self.app.name
        self.header.set_title(title)
        self.set_title(title)

    def _on_progress(self, view, _):
        progress = view.get_estimated_load_progress()
        if progress >= 1.0:
            self.progress.hide()
        else:
            self.progress.show()
            self.progress.set_fraction(progress)

    def _on_mouse_button(self, widget, event):
        # The side buttons on a mouse: back and forward.
        if event.button == 8:
            self.view.go_back()
            return True
        if event.button == 9:
            self.view.go_forward()
            return True
        return False

    def _copy_link(self) -> None:
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        clipboard.set_text(self.view.get_uri() or self.app.url, -1)

    def _zoom(self, direction: int) -> None:
        current = self.view.get_zoom_level()
        if direction == 0:
            level = 1.0
        elif direction > 0:
            level = next((z for z in ZOOM_STEPS if z > current + 0.001), ZOOM_STEPS[-1])
        else:
            level = next((z for z in reversed(ZOOM_STEPS) if z < current - 0.001), ZOOM_STEPS[0])
        self.view.set_zoom_level(level)

    def _toggle_fullscreen(self) -> None:
        if self.state.get("_fullscreen"):
            self.unfullscreen()
        else:
            self.fullscreen()

    # Permissions

    def _on_permission(self, view, request):
        if isinstance(request, WebKit2.NotificationPermissionRequest):
            request.allow()
            return True
        if isinstance(request, WebKit2.DeviceInfoPermissionRequest):
            # Only lists the devices; the camera itself is asked for separately.
            request.allow()
            return True
        if isinstance(request, WebKit2.UserMediaPermissionRequest):
            audio = WebKit2.user_media_permission_is_for_audio_device(request)
            video = WebKit2.user_media_permission_is_for_video_device(request)
            display = WebKit2.user_media_permission_is_for_display_device(request)
            kind = "screen" if display else "camera and microphone" if audio and video else "camera" if video else "microphone"
        elif isinstance(request, WebKit2.GeolocationPermissionRequest):
            kind = "location"
        elif isinstance(request, WebKit2.ClipboardPermissionRequest):
            kind = "clipboard"
        else:
            request.deny()
            return True

        if kind in self.granted:
            request.allow() if self.granted[kind] else request.deny()
            return True

        host = urlsplit(view.get_uri() or self.app.url).hostname or self.app.name
        dialog = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.NONE,
            text=f"Allow {host} to {PERMISSION_TEXT[kind]}?",
        )
        dialog.format_secondary_text("You'll be asked again the next time this app starts.")
        dialog.add_buttons("Deny", Gtk.ResponseType.REJECT, "Allow", Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(Gtk.ResponseType.ACCEPT)

        def on_response(dialog, response):
            allowed = response == Gtk.ResponseType.ACCEPT
            self.granted[kind] = allowed
            request.allow() if allowed else request.deny()
            dialog.destroy()

        dialog.connect("response", on_response)
        dialog.show()
        return True

    # Window state

    def _on_window_state(self, window, event):
        state = event.new_window_state
        fullscreen = bool(state & Gdk.WindowState.FULLSCREEN)
        self.state["_fullscreen"] = fullscreen
        self.header.set_visible(not fullscreen)
        self.state["maximized"] = bool(state & Gdk.WindowState.MAXIMIZED)
        return False

    def _on_delete(self, *args):
        if not self.state.get("maximized") and not self.state.get("_fullscreen"):
            width, height = self.get_size()
            self.state["width"], self.state["height"] = width, height
        self.state["zoom"] = self.view.get_zoom_level()
        store.write_state(self.app, {k: v for k, v in self.state.items() if not k.startswith("_")})
        return False


class WebAppApplication(Gtk.Application):
    def __init__(self, app: store.WebApp):
        super().__init__(application_id=app.app_id, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.app = app
        self.window = None
        self.context = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", _prefers_dark())
        _set_icon(None, self.app)

        data = self.app.web_data_dir
        cache = self.app.cache_dir
        data.mkdir(parents=True, exist_ok=True)
        cache.mkdir(parents=True, exist_ok=True)
        manager = WebKit2.WebsiteDataManager(base_data_directory=str(data), base_cache_directory=str(cache))
        self.context = WebKit2.WebContext.new_with_website_data_manager(manager)
        self.context.get_cookie_manager().set_persistent_storage(
            str(data / "cookies.sqlite"), WebKit2.CookiePersistentStorage.SQLITE
        )
        self.context.connect("download-started", self._on_download)

    def do_activate(self):
        if self.window is None:
            self.window = WebAppWindow(self, self.app, self.context)
        self.window.present()

    def _on_download(self, context, download):
        def decide(download, suggested):
            folder = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or str(Path.home())
            name = Path(suggested or "download").name or "download"
            target = Path(folder) / name
            n = 1
            while target.exists():
                target = Path(folder) / f"{Path(name).stem} ({n}){Path(name).suffix}"
                n += 1
            download.set_destination(str(target))
            return True

        failed = []

        def finished(download):
            if failed:
                return
            target = download.get_destination() or ""
            note = Gio.Notification.new("Download complete")
            note.set_body(Path(target).name)
            self.send_notification(None, note)

        download.connect("decide-destination", decide)
        download.connect("failed", lambda d, error: failed.append(error))
        download.connect("finished", finished)


def run(slug: str) -> int:
    try:
        app = store.load_app(slug)
    except (OSError, ValueError) as error:
        print(f"No web app called {slug!r}: {error}", file=sys.stderr)
        return 1
    GLib.set_prgname(app.app_id)
    GLib.set_application_name(app.name)
    return WebAppApplication(app).run([sys.argv[0]])
