"""The Web to App window: your web apps, and the dialog that makes and edits them."""

from __future__ import annotations

import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import __version__, browser, icons, store  # noqa: E402
from .fetch import fetch_site  # noqa: E402

CHROME_DOWNLOAD_URL = "https://www.google.com/chrome/"

SHAPE_LABELS = {"rounded": "Rounded Square", "circle": "Circle", "square": "Square", "none": "No Background"}

CSS = """
.icon-preview { padding: 18px 12px 6px 12px; }
.dock-chip { border-radius: 16px; padding: 10px; }
.dock-chip.dark { background-color: #262626; }
.dock-chip.light { background-color: #ececec; }
.icon-tiles { padding: 6px; }
.icon-tiles flowboxchild { border-radius: 12px; padding: 6px; }
.tile-text { font-size: 22px; font-weight: 800; }
.swatches { padding: 8px 12px; }
.swatch { min-width: 20px; min-height: 20px; border-radius: 10px; box-shadow: inset 0 0 0 1px alpha(currentColor, 0.3); }
.swatch-button.selected { box-shadow: 0 0 0 2px @accent_color; }
.swatch.none { background-image: linear-gradient(135deg, transparent 44%, alpha(currentColor, 0.75) 44%, alpha(currentColor, 0.75) 56%, transparent 56%); }
""" + "".join(f".swatch.c{hex_color[1:]} {{ background-color: {hex_color}; }}\n" for hex_color, _ in icons.SWATCHES)


def texture(image) -> Gdk.Texture:
    return Gdk.Texture.new_from_bytes(GLib.Bytes.new(icons.to_png(image)))


def rgba(hex_color: str) -> Gdk.RGBA:
    color = Gdk.RGBA()
    color.parse(hex_color)
    return color


def hex_of(color: Gdk.RGBA) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(round(c * 255) for c in (color.red, color.green, color.blue)))


class Tile:
    """One choice in the icon picker: a picture, or the letter icon."""

    def __init__(self, kind: str, image=None, caption: str = ""):
        self.kind = kind
        self.image = image
        self.child = Gtk.FlowBoxChild()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, width_request=76)
        if kind == "letter":
            picture = Gtk.Label(label="Aa", height_request=48)
            picture.add_css_class("tile-text")
        else:
            thumb = image.copy()
            thumb.thumbnail((96, 96))
            picture = Gtk.Image.new_from_paintable(texture(thumb))
            picture.set_pixel_size(48)
        label = Gtk.Label(label=caption, ellipsize=3)
        label.add_css_class("caption")
        label.add_css_class("dim-label")
        box.append(picture)
        box.append(label)
        self.child.set_child(box)
        self.child.set_tooltip_text(caption)


class EditorDialog(Adw.Dialog):
    def __init__(self, app: store.WebApp | None, on_saved):
        super().__init__(title="Edit Web App" if app else "New Web App", content_width=560, content_height=760)
        self.app = app
        self.on_saved = on_saved
        self.tiles: list[Tile] = []
        self.source_image = None
        self.source_changed = False
        self.style = store.IconStyle(**vars(app.icon)) if app else icons.letter_style("")
        self.user_picked = app is not None
        self.name_auto = app is None
        self.fetch_generation = 0
        self.fetched_url = app.url if app else ""
        self._syncing = False
        self._setting_name = False
        self._auto_selecting = False
        self.letters_auto = app is None or app.icon.source != "letter"
        # The shape a color swatch brings back after No Background.
        self.plate_shape = self.style.shape if self.style.shape != "none" else "rounded"

        self.toasts = Adw.ToastOverlay()
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar(show_start_title_buttons=False, show_end_title_buttons=False)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda b: self.close())
        self.save_button = Gtk.Button(label="Save" if app else "Create")
        self.save_button.add_css_class("suggested-action")
        self.save_button.connect("clicked", self._on_save)
        header.pack_start(cancel)
        header.pack_end(self.save_button)
        toolbar.add_top_bar(header)

        page = Adw.PreferencesPage()
        page.add(self._build_preview())
        page.add(self._build_website())
        page.add(self._build_icon_picker())
        page.add(self._build_look())
        page.add(self._build_options())
        toolbar.set_content(page)
        self.toasts.set_child(toolbar)
        self.set_child(self.toasts)

        if app:
            self.url_row.set_text(app.url)
            self._setting_name = True
            self.name_row.set_text(app.name)
            self._setting_name = False
            if app.source_path.is_file():
                try:
                    image = icons.load_image(app.source_path.read_bytes())
                    self.source_image = image
                    self._add_tile(Tile("image", image, "Current"), first=True)
                except (OSError, ValueError):
                    pass
            self.pin_row.set_active(store.is_pinned(app))
            self.chrome_profile_row.set_active(app.use_chrome_profile)
            if self.style.source == "image" and self.tiles:
                self._select_quietly(self.tiles[0])
            else:
                self._select_quietly(self.letter_tile)
        else:
            self._select_quietly(self.letter_tile)
        self._sync_controls()
        self._update_preview()
        self._update_valid()

    # Layout

    def _build_preview(self) -> Gtk.Widget:
        group = Adw.PreferencesGroup()
        box = Gtk.Box(spacing=28, halign=Gtk.Align.CENTER)
        box.add_css_class("icon-preview")
        self.preview_big = Gtk.Image(pixel_size=128)
        box.append(self.preview_big)
        self.preview_chips = []
        chips = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, valign=Gtk.Align.CENTER)
        for shade, caption in (("dark", "Dark dock"), ("light", "Light dock")):
            row = Gtk.Box(spacing=10)
            chip = Gtk.Box()
            chip.add_css_class("dock-chip")
            chip.add_css_class(shade)
            image = Gtk.Image(pixel_size=48)
            chip.append(image)
            self.preview_chips.append(image)
            label = Gtk.Label(label=caption)
            label.add_css_class("caption")
            label.add_css_class("dim-label")
            row.append(chip)
            row.append(label)
            chips.append(row)
        box.append(chips)
        group.add(box)
        return group

    def _build_website(self) -> Gtk.Widget:
        group = Adw.PreferencesGroup(title="Website")
        self.url_row = Adw.EntryRow(title="Address", show_apply_button=True, input_purpose=Gtk.InputPurpose.URL)
        self.url_row.connect("apply", lambda r: self._start_fetch())
        self.url_row.connect("changed", self._on_url_changed)
        focus = Gtk.EventControllerFocus()
        focus.connect("leave", lambda c: self._fetch_if_new())
        self.url_row.add_controller(focus)
        self.spinner = Adw.Spinner(visible=False)
        self.url_row.add_suffix(self.spinner)

        self.name_row = Adw.EntryRow(title="Name")
        self.name_row.connect("changed", self._on_name_changed)

        find = Adw.ButtonRow(title="Find Icons on Website", start_icon_name="system-search-symbolic")
        find.connect("activated", lambda r: self._start_fetch())
        group.add(self.url_row)
        group.add(self.name_row)
        group.add(find)
        return group

    def _build_icon_picker(self) -> Gtk.Widget:
        self.icon_group = Adw.PreferencesGroup(
            title="Icon", description="Enter an address to see the website's icons, or use your own picture."
        )
        choose = Gtk.Button(icon_name="document-open-symbolic", tooltip_text="Use a Picture From Your Computer")
        choose.set_child(Adw.ButtonContent(icon_name="document-open-symbolic", label="Choose File…"))
        choose.add_css_class("flat")
        choose.connect("clicked", self._on_choose_file)
        self.icon_group.set_header_suffix(choose)

        frame = Gtk.Frame()
        frame.add_css_class("card")
        self.flow = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.SINGLE,
            homogeneous=True,
            min_children_per_line=3,
            max_children_per_line=6,
            column_spacing=4,
            row_spacing=4,
        )
        self.flow.add_css_class("icon-tiles")
        self.flow.connect("selected-children-changed", self._on_tile_selected)
        self.letter_tile = Tile("letter", caption="Letters")
        self.flow.append(self.letter_tile.child)
        frame.set_child(self.flow)
        self.icon_group.add(frame)
        return self.icon_group

    def _build_look(self) -> Gtk.Widget:
        group = Adw.PreferencesGroup(title="Look")
        self.shape_row = Adw.ComboRow(title="Shape", model=Gtk.StringList.new(list(SHAPE_LABELS.values())))
        self.shape_row.connect("notify::selected", self._on_shape)

        self.color_row = Adw.ActionRow(title="Background")
        self.color_button = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False), valign=Gtk.Align.CENTER)
        self.color_button.connect("notify::rgba", self._on_color)
        self.color_row.add_suffix(self.color_button)

        # The one-click colors get a row of their own: they don't fit beside the title.
        swatches = Gtk.Box(spacing=4, halign=Gtk.Align.START)
        swatches.add_css_class("swatches")
        self.swatches: dict[str, Gtk.Button] = {}
        # "none" comes first: it turns the background off (Shape: No Background).
        for color, name in (("none", "No Background"), *icons.SWATCHES):
            swatch = Gtk.Button(tooltip_text=name, valign=Gtk.Align.CENTER)
            swatch.update_property([Gtk.AccessibleProperty.LABEL], [name])
            dot = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
            dot.add_css_class("swatch")
            dot.add_css_class("none" if color == "none" else f"c{color[1:]}")
            swatch.set_child(dot)
            for css_class in ("flat", "circular", "swatch-button"):
                swatch.add_css_class(css_class)
            swatch.connect("clicked", lambda b, c=color: self._on_swatch(c))
            swatches.append(swatch)
            self.swatches[color] = swatch
        self.swatch_row = Adw.PreferencesRow(activatable=False, focusable=False, child=swatches)

        self.size_row = Adw.ActionRow(title="Size", subtitle="How much of the shape the picture fills")
        self.size_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 20, 160, 1)
        self.size_scale.set_size_request(200, -1)
        self.size_scale.set_draw_value(True)
        self.size_scale.set_value_pos(Gtk.PositionType.LEFT)
        self.size_scale.set_format_value_func(lambda s, v: f"{round(v)}%")
        self.size_scale.add_mark(100, Gtk.PositionType.BOTTOM, None)
        self.size_scale.connect("value-changed", self._on_size)
        self.size_row.add_suffix(self.size_scale)

        self.letter_row = Adw.EntryRow(title="Letters")
        self.letter_row.connect("changed", self._on_letters)

        group.add(self.shape_row)
        group.add(self.letter_row)
        group.add(self.color_row)
        group.add(self.swatch_row)
        group.add(self.size_row)
        return group

    def _build_options(self) -> Gtk.Widget:
        group = Adw.PreferencesGroup()
        self.pin_row = Adw.SwitchRow(title="Pin to Dock", active=True)
        self.chrome_profile_row = Adw.SwitchRow(
            title="Use Your Google Chrome Profile",
            subtitle="Share sign-ins with your main Google Chrome profile",
            active=False,
        )
        group.add(self.pin_row)
        group.add(self.chrome_profile_row)
        return group

    # Icon choices

    def _add_tile(self, tile: Tile, first: bool = False) -> None:
        if first:
            self.flow.insert(tile.child, 0)
            self.tiles.insert(0, tile)
        else:
            # Keep the letter tile last.
            self.flow.insert(tile.child, len(self.tiles))
            self.tiles.append(tile)

    def _selected_tile(self) -> Tile | None:
        selected = self.flow.get_selected_children()
        if not selected:
            return None
        if selected[0] is self.letter_tile.child:
            return self.letter_tile
        return next((t for t in self.tiles if t.child is selected[0]), None)

    def _on_tile_selected(self, flow) -> None:
        tile = self._selected_tile()
        if tile is None or self._syncing:
            return
        if not self._auto_selecting:
            self.user_picked = True
        shape = self.style.shape
        if tile.kind == "letter":
            letter = self.style.letter if self.style.source == "letter" else ""
            self.style = icons.letter_style(self.name_row.get_text())
            if letter and not self.letters_auto:
                self.style.letter = letter
        else:
            if tile.image is not self.source_image:
                self.source_image = tile.image
                self.source_changed = True
            self.style = icons.suggest_style(tile.image)
        self.style.shape = shape
        self._sync_controls()
        self._update_preview()

    def _select_quietly(self, tile: Tile) -> None:
        """Mark a tile as chosen without changing the icon's look."""
        self._syncing = True
        self.flow.select_child(tile.child)
        self._syncing = False

    def _auto_select(self, tile: Tile) -> None:
        """Choose a tile for the user; a later fetch may still replace it."""
        self._auto_selecting = True
        self.flow.select_child(tile.child)
        self._auto_selecting = False

    def _on_choose_file(self, button) -> None:
        dialog = Gtk.FileDialog(title="Choose an Icon")
        images = Gtk.FileFilter(name="Images")
        images.add_mime_type("image/*")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(images)
        dialog.set_filters(filters)
        dialog.set_default_filter(images)
        dialog.open(self.get_root(), None, self._on_file_chosen)

    def _on_file_chosen(self, dialog, result) -> None:
        try:
            file = dialog.open_finish(result)
        except GLib.Error:
            return  # cancelled
        try:
            ok, data, _ = file.load_contents(None)
            image = icons.load_image(data)
        except (GLib.Error, ValueError, OSError):
            self.toasts.add_toast(Adw.Toast(title="That file couldn't be opened as an image"))
            return
        tile = Tile("image", image, file.get_basename() or "Your file")
        self._add_tile(tile, first=True)
        self.flow.select_child(tile.child)

    # Fetching from the website

    def _on_url_changed(self, row) -> None:
        row.remove_css_class("error")
        self._update_valid()

    def _fetch_if_new(self) -> None:
        try:
            url = store.normalize_url(self.url_row.get_text())
        except ValueError:
            return
        if url != self.fetched_url:
            self._start_fetch()

    def _start_fetch(self) -> None:
        try:
            url = store.normalize_url(self.url_row.get_text())
        except ValueError as error:
            self.url_row.add_css_class("error")
            self.icon_group.set_description(str(error))
            return
        self.fetched_url = url
        self.fetch_generation += 1
        generation = self.fetch_generation
        self.spinner.set_visible(True)
        self.icon_group.set_description(f"Looking for icons on {store.WebApp('', '', url).host}…")

        def work():
            try:
                info, error = fetch_site(url), None
            except Exception as exc:  # network errors come in many shapes
                info, error = None, exc
            GLib.idle_add(self._on_fetched, generation, info, error)

        threading.Thread(target=work, daemon=True).start()

    def _on_fetched(self, generation, info, error) -> bool:
        if generation != self.fetch_generation:
            return False
        self.spinner.set_visible(False)
        if error is not None:
            reason = getattr(error, "reason", None) or error
            self.icon_group.set_description(f"Couldn't reach the website ({reason}). You can still use your own picture or letters.")
            return False

        if self.name_auto and info.name:
            self._setting_name = True
            self.name_row.set_text(info.name)
            self._setting_name = False

        known = {t.image.tobytes() for t in self.tiles if t.image is not None}
        new = [c for c in info.candidates if c.image.tobytes() not in known]
        for candidate in new:
            self._add_tile(Tile("image", candidate.image, candidate.label))

        count = len(info.candidates)
        if count:
            self.icon_group.set_description(
                f"Found {count} icon{'s' if count != 1 else ''}. Pick one, then adjust its look below."
            )
        else:
            self.icon_group.set_description("This website has no icons. Use letters or your own picture.")

        if new and not self.user_picked:
            self._auto_select(next(t for t in self.tiles if t.image is new[0].image))
        return False

    # Look

    def _sync_controls(self) -> None:
        self._syncing = True
        style = self.style
        self.shape_row.set_selected(list(SHAPE_LABELS).index(style.shape) if style.shape in SHAPE_LABELS else 0)
        self.color_button.set_rgba(rgba(style.background))
        self.size_scale.set_value(round(style.scale * 100))
        if self.letter_row.get_text() != style.letter:
            self.letter_row.set_text(style.letter)
        letter = style.source == "letter"
        self.letter_row.set_visible(letter)
        no_plate = style.shape == "none"
        self.color_row.set_visible(letter or not no_plate)
        self.color_row.set_title("Letter Color" if letter and no_plate else "Background")
        self._mark_swatch()
        self._syncing = False

    def _mark_swatch(self) -> None:
        current = "none" if self.style.shape == "none" else self.style.background.lower()
        for color, swatch in self.swatches.items():
            if color == current:
                swatch.add_css_class("selected")
            else:
                swatch.remove_css_class("selected")

    def _on_shape(self, row, _) -> None:
        if self._syncing:
            return
        self.style.shape = list(SHAPE_LABELS)[row.get_selected()]
        if self.style.shape != "none":
            self.plate_shape = self.style.shape
        self._sync_controls()
        self._update_preview()

    def _on_swatch(self, color: str) -> None:
        """No Background turns the plate off; a color sets it and brings the shape back."""
        if color == "none":
            self.style.shape = "none"
        else:
            self.style.background = color
            if self.style.shape == "none":
                self.style.shape = self.plate_shape
        self._sync_controls()
        self._update_preview()

    def _on_color(self, button, _) -> None:
        if self._syncing:
            return
        self.style.background = hex_of(button.get_rgba())
        self._mark_swatch()
        self._update_preview()

    def _on_size(self, scale) -> None:
        if self._syncing:
            return
        self.style.scale = round(scale.get_value()) / 100
        self._update_preview()

    def _on_letters(self, row) -> None:
        if self._syncing:
            return
        self.style.letter = row.get_text()[:3]
        self.letters_auto = False
        self._update_preview()

    def _on_name_changed(self, row) -> None:
        if not self._setting_name:
            self.name_auto = False
        # Letter icons follow the name until the user types their own letters.
        if self.style.source == "letter" and self.letters_auto:
            self.style.letter = icons.letter_style(row.get_text()).letter
            self._sync_controls()
            self._update_preview()
        self._update_valid()

    def _current_source(self):
        return self.source_image if self.style.source == "image" else None

    def _update_preview(self) -> None:
        image = icons.render(self.style, self._current_source(), 256)
        paintable = texture(image)
        self.preview_big.set_from_paintable(paintable)
        for chip in self.preview_chips:
            chip.set_from_paintable(paintable)
        self._update_valid()

    def _update_valid(self) -> None:
        try:
            store.normalize_url(self.url_row.get_text())
            url_ok = True
        except ValueError:
            url_ok = False
        has_icon = self.style.source == "letter" or self.source_image is not None
        self.save_button.set_sensitive(url_ok and bool(self.name_row.get_text().strip()) and has_icon)

    # Saving

    def _on_save(self, button) -> None:
        try:
            url = store.normalize_url(self.url_row.get_text())
        except ValueError as error:
            self.url_row.add_css_class("error")
            self.toasts.add_toast(Adw.Toast(title=str(error)))
            return
        name = " ".join(self.name_row.get_text().split())
        style = store.IconStyle(**vars(self.style))
        source = self._current_source()
        icon_png = icons.to_png(icons.render(style, source))
        source_png = icons.to_png(source) if source is not None and self.source_changed else None

        created = self.app is None
        slug = self.app.slug if self.app else store.slugify(name)
        other = store.find_clash(store.WebApp(slug=slug, name=name, url=url))
        if other is not None:
            self.url_row.add_css_class("error")
            self.toasts.add_toast(Adw.Toast(title=f"“{other.name}” already opens this address. Use a different address."))
            return
        app = self.app or store.WebApp(slug=slug, name=name, url=url)
        app.name, app.url, app.icon = name, url, style
        app.use_chrome_profile = self.chrome_profile_row.get_active()
        try:
            store.save_app(app, icon_png, source_png)
        except OSError as error:
            self.toasts.add_toast(Adw.Toast(title=f"Couldn't save: {error.strerror or error}"))
            return
        store.set_pinned(app, self.pin_row.get_active())
        self.close()
        self.on_saved(app, created)


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, application):
        super().__init__(application=application, title="Web to App", default_width=640, default_height=600)
        self.set_size_request(360, 400)
        self.toasts = Adw.ToastOverlay()
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        add = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="New Web App (Ctrl+N)", action_name="win.new")
        header.pack_start(add)
        menu = Gio.Menu()
        menu.append("Keep Chrome Ready at Login", "app.prewarm")
        menu.append("About Web to App", "app.about")
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text="Menu", primary=True))
        toolbar.add_top_bar(header)
        self.chrome_banner = Adw.Banner(
            title="Web apps open in Google Chrome, which isn't installed.", button_label="Get Chrome"
        )
        self.chrome_banner.connect("button-clicked", self._get_chrome)
        toolbar.add_top_bar(self.chrome_banner)
        # Check again whenever the window comes back, so the banner goes once Chrome is installed.
        self.connect("notify::is-active", lambda w, p: self.is_active() and self._check_chrome())

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        new_button = Gtk.Button(label="New Web App", halign=Gtk.Align.CENTER, action_name="win.new")
        new_button.add_css_class("pill")
        new_button.add_css_class("suggested-action")
        empty = Adw.StatusPage(
            icon_name=store.APP_ID,
            title="No Web Apps Yet",
            description="Turn any website into an app with its own window and a dock icon you choose.",
            child=new_button,
        )
        self.stack.add_named(empty, "empty")
        self.page = Adw.PreferencesPage()
        self.group = None
        self.stack.add_named(self.page, "list")
        toolbar.set_content(self.stack)
        self.toasts.set_child(toolbar)
        self.set_content(self.toasts)

        action = Gio.SimpleAction.new("new", None)
        action.connect("activate", lambda *a: self.open_editor(None))
        self.add_action(action)
        self.refresh()

    def _check_chrome(self) -> None:
        self.chrome_banner.set_revealed(browser.find_chrome() is None)

    def _get_chrome(self, banner) -> None:
        Gtk.UriLauncher.new(CHROME_DOWNLOAD_URL).launch(self, None, None, None)

    def refresh(self) -> None:
        self._check_chrome()
        if self.group is not None:
            self.page.remove(self.group)
        apps = store.list_apps()
        self.group = Adw.PreferencesGroup(title="Your Web Apps")
        for app in apps:
            self.group.add(self._row(app))
        self.page.add(self.group)
        self.stack.set_visible_child_name("list" if apps else "empty")

    def _row(self, app: store.WebApp) -> Gtk.Widget:
        row = Adw.ActionRow(title=GLib.markup_escape_text(app.name), subtitle=GLib.markup_escape_text(app.url), activatable=True)
        row.set_subtitle_lines(1)
        row.set_tooltip_text("Edit")
        image = Gtk.Image(pixel_size=48)
        if app.icon_path.is_file():
            image.set_from_file(str(app.icon_path))
        else:
            image.set_from_icon_name("web-browser-symbolic")
        row.add_prefix(image)
        row.connect("activated", lambda r: self.open_editor(app))

        open_button = Gtk.Button(label="Open", valign=Gtk.Align.CENTER)
        open_button.connect("clicked", lambda b: self.launch(app))
        delete = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Remove")
        delete.add_css_class("flat")
        delete.connect("clicked", lambda b: self.confirm_delete(app))
        row.add_suffix(open_button)
        row.add_suffix(delete)
        return row

    def open_editor(self, app: store.WebApp | None) -> None:
        EditorDialog(app, self._on_saved).present(self)

    def _on_saved(self, app: store.WebApp, created: bool) -> None:
        self.refresh()
        toast = Adw.Toast(title=f"{app.name} is ready" if created else f"Saved {app.name}", button_label="Open")
        toast.connect("button-clicked", lambda t: self.launch(app))
        self.toasts.add_toast(toast)

    def launch(self, app: store.WebApp) -> None:
        info = Gio.DesktopAppInfo.new_from_filename(str(app.desktop_path))
        try:
            if info is None:
                raise GLib.Error("its launcher is missing")
            info.launch([], self.get_display().get_app_launch_context())
        except GLib.Error as error:
            self.toasts.add_toast(Adw.Toast(title=f"Couldn't open {app.name}: {error.message}"))

    def confirm_delete(self, app: store.WebApp) -> None:
        dialog = Adw.AlertDialog(
            heading=f"Remove {app.name}?",
            body=(
                "Its launcher and icon are deleted. Your Google Chrome profile and sign-ins aren't affected."
                if app.use_chrome_profile
                else "Its launcher, icon and saved sign-ins are deleted. The website itself isn't affected."
            ),
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("remove", "Remove")
        dialog.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def on_response(dialog, response):
            if response == "remove":
                store.delete_app(app)
                self.refresh()
                self.toasts.add_toast(Adw.Toast(title=f"Removed {app.name}"))

        dialog.connect("response", on_response)
        dialog.present(self)


class ManagerApplication(Adw.Application):
    def __init__(self):
        super().__init__(application_id=store.APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_startup(self):
        Adw.Application.do_startup(self)
        GLib.set_application_name("Web to App")
        display = Gdk.Display.get_default()
        Gtk.IconTheme.get_for_display(display).add_search_path(str(store.PROGRAM_DIR / "data"))
        provider = Gtk.CssProvider()
        provider.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        for name, callback, accels in (
            ("about", self._about, []),
            ("quit", lambda: self.quit(), ["<Control>q"]),
        ):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda a, p, cb=callback: cb())
            self.add_action(action)
            if accels:
                self.set_accels_for_action(f"app.{name}", accels)
        prewarm = Gio.SimpleAction.new_stateful(
            "prewarm", None, GLib.Variant.new_boolean(store.is_chrome_prewarm_enabled())
        )
        prewarm.connect("change-state", self._on_prewarm)
        self.add_action(prewarm)
        self.set_accels_for_action("win.new", ["<Control>n"])

    def _on_prewarm(self, action, value) -> None:
        enabled = store.set_chrome_prewarm(value.get_boolean())
        action.set_state(GLib.Variant.new_boolean(enabled))

    def do_activate(self):
        window = self.get_active_window() or MainWindow(self)
        window.present()

    def _about(self):
        Adw.AboutDialog(
            application_name="Web to App",
            application_icon=store.APP_ID,
            version=__version__,
            developer_name="Orhun Akkan",
            license_type=Gtk.License.MIT_X11,
            website="https://github.com/orhunakkan/ubuntu-web-to-app",
            comments="Turn websites into apps with a dock icon you choose.",
        ).present(self.get_active_window())


def run() -> int:
    GLib.set_prgname(store.APP_ID)
    return ManagerApplication().run(None)
