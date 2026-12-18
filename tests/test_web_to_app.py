"""Tests for everything that doesn't need a window. Run: python3 -m unittest"""

import configparser
import functools
import http.server
import io
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from web_to_app import browser, cli, fetch, icons, store


def png(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


class TempHome(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        patcher = mock.patch.dict(
            os.environ,
            {
                "XDG_DATA_HOME": str(root / "data"),
                "XDG_CACHE_HOME": str(root / "cache"),
                "XDG_CONFIG_HOME": str(root / "config"),
            },
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        # Never touch the real dock while testing.
        shell = mock.patch.object(store, "_shell_settings", return_value=None)
        shell.start()
        self.addCleanup(shell.stop)
        self.addCleanup(self.tmp.cleanup)


class NormalizeUrl(unittest.TestCase):
    def test_adds_https_and_slash(self):
        self.assertEqual(store.normalize_url("  gmail.com "), "https://gmail.com/")

    def test_keeps_path_and_query(self):
        self.assertEqual(store.normalize_url("http://a.example.org/x?y=1"), "http://a.example.org/x?y=1")

    def test_localhost_with_port(self):
        self.assertEqual(store.normalize_url("http://localhost:8080"), "http://localhost:8080/")

    def test_non_ascii_becomes_ascii(self):
        # Chrome refuses app mode for a raw non-ASCII host or path (Phase 0).
        self.assertEqual(store.normalize_url("bücher.example/é?q=ü"), "https://xn--bcher-kva.example/%C3%A9?q=%C3%BC")
        self.assertEqual(store.normalize_url("https://u@Bücher.example:8443/"), "https://u@xn--bcher-kva.example:8443/")

    def test_rejects_bad_input(self):
        for text in ("", "   ", "ftp://example.com", "not a url", "javascript:alert(1)", "hello"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                store.normalize_url(text)


class Slugify(unittest.TestCase):
    def test_makes_safe_ids(self):
        self.assertEqual(store.slugify("Google Mail!", taken=set()), "google_mail")
        self.assertEqual(store.slugify("9GAG", taken=set()), "app_9gag")
        self.assertEqual(store.slugify("Ünïcode ✓", taken=set()), "n_code")
        self.assertEqual(store.slugify("!!!", taken=set()), "app")

    def test_avoids_taken(self):
        self.assertEqual(store.slugify("Mail", taken={"mail", "mail_2"}), "mail_3")

    def test_result_is_a_valid_app_id_element(self):
        from gi.repository import Gio

        for name in ("Google Mail!", "9GAG", "a" * 100, "--x--"):
            slug = store.slugify(name, taken=set())
            self.assertTrue(Gio.Application.id_is_valid(store.APP_ID_PREFIX + slug), slug)


class DesktopFile(TempHome):
    def test_entry_uses_chrome_directly_when_installed(self):
        app = store.WebApp(
            slug="mail",
            name="Mail\nInjected=1",
            url="https://mail.example.com/",
            icon_file="icon-abc.png",
            use_chrome_profile=True,
        )
        text = store.desktop_entry(app, chrome="/usr/bin/google-chrome-stable")
        parser = configparser.ConfigParser(interpolation=None)
        parser.optionxform = str
        parser.read_string(text)
        entry = parser["Desktop Entry"]
        self.assertEqual(entry["Name"], "Mail Injected=1")
        self.assertNotIn("Injected", entry.keys())
        self.assertEqual(entry["StartupWMClass"], store.window_class(app))
        self.assertEqual(entry["StartupWMClass"], "chrome-mail.example.com__-Default")
        self.assertEqual(entry["StartupNotify"], "true")
        self.assertEqual(
            entry["Exec"],
            "/usr/bin/google-chrome-stable --app=https://mail.example.com/ "
            "--profile-directory=Default --class=io.github.orhunakkan.WebToApp.mail "
            "--start-maximized --no-first-run --no-default-browser-check "
            "--disable-background-timer-throttling --disable-backgrounding-occluded-windows "
            "--disable-renderer-backgrounding",
        )
        self.assertTrue(entry["Icon"].endswith("/web-to-app/apps/mail/icon-abc.png"))

    def test_entry_uses_isolated_chrome_args_when_profile_flag_is_false(self):
        app = store.WebApp(slug="docs", name="Docs", url="https://docs.example.com/a%20b/?q=1&r=2", icon_file="icon-1.png")
        text = store.desktop_entry(app, chrome="/opt/my chrome/google-chrome")
        parser = configparser.ConfigParser(interpolation=None)
        parser.optionxform = str
        parser.read_string(text)
        exec_line = parser["Desktop Entry"]["Exec"]
        self.assertTrue(exec_line.startswith('"/opt/my chrome/google-chrome" '))
        self.assertIn('"--app=https://docs.example.com/a%%20b/?q=1&r=2"', exec_line)
        self.assertIn(f"--user-data-dir={app.profile_dir}", exec_line)
        self.assertIn(f"--disk-cache-dir={app.cache_dir}", exec_line)

    def test_entry_falls_back_to_launcher_when_chrome_missing(self):
        app = store.WebApp(slug="mail", name="Mail", url="https://mail.example.com/", icon_file="icon-abc.png")
        text = store.desktop_entry(app, launcher=Path("/opt/my apps/web-to-app"), chrome=None)
        parser = configparser.ConfigParser(interpolation=None)
        parser.optionxform = str
        parser.read_string(text)
        self.assertEqual(parser["Desktop Entry"]["Exec"], '"/opt/my apps/web-to-app" run mail')

    def test_window_class_matches_what_chrome_reported(self):
        # Every row is a URL and the app ID Chrome 159 set on Wayland (Phase 0 results).
        measured = [
            ("https://web.whatsapp.com/", "chrome-web.whatsapp.com__-Default"),
            ("https://teams.live.com/v2/", "chrome-teams.live.com__v2_-Default"),
            ("https://github.com/", "chrome-github.com__-Default"),
            ("https://github.com/orhunakkan", "chrome-github.com__orhunakkan-Default"),
            ("http://localhost:8765/a/b?x=1", "chrome-localhost__a_b-Default"),
            ("https://agenticlibrary.app/", "chrome-agenticlibrary.app__-Default"),
            ("https://www.linkedin.com/", "chrome-www.linkedin.com__-Default"),
            ("https://Example.COM:8443/A%20b/c~d.e:f/#frag", "chrome-example.com__A%20b_c~d.e_f_-Default"),
            ("https://example.com:443/", "chrome-example.com__-Default"),
            ("https://example.com/p#x/y", "chrome-example.com__p-Default"),
            ("https://example.com/a*b?c", "chrome-example.com__a_b-Default"),
            ("https://example.com/a&b=c,d;e!f@g$h+i'j(k)l", "chrome-example.com__a&b=c,d;e!f@g$h+i'j(k)l-Default"),
            ('https://example.com/a"b<c>d|e\\f', "chrome-example.com__a%22b%3Cc%3Ed%7Ce_f-Default"),
            ("https://example.com/a`b{c}d^e[f]g", "chrome-example.com__a%60b%7Bc%7Dd%5Ee[f]g-Default"),
            ("https://example.com/__x__/", "chrome-example.com____x___-Default"),
            ("https://example.com/%7e%41", "chrome-example.com__%7e%41-Default"),
            ("https://example.com/caf%C3%A9?q=%C3%A9", "chrome-example.com__caf%C3%A9-Default"),
            ("https://xn--bcher-kva.example/", "chrome-xn--bcher-kva.example__-Default"),
        ]
        for url, expected in measured:
            with self.subTest(url=url):
                self.assertEqual(store.window_class(store.WebApp(slug="x", name="X", url=url)), expected)

    def test_exec_quoting(self):
        self.assertEqual(store._exec_arg("/usr/bin/x"), "/usr/bin/x")
        self.assertEqual(store._exec_arg("100%"), '"100%%"')
        self.assertEqual(store._exec_arg('a"b'), '"a\\\\"b"')


class SaveLoadDelete(TempHome):
    def test_round_trip_and_icon_rename(self):
        app = store.WebApp(slug="docs", name="Docs", url="https://docs.example.com/")
        app.icon = store.IconStyle(shape="circle", background="#123456", scale=0.9)
        store.save_app(app, b"first", source_png=b"source")
        first = app.icon_file
        self.assertTrue(app.icon_path.is_file())
        self.assertTrue(app.desktop_path.is_file())

        loaded = store.load_app("docs")
        self.assertEqual(loaded.icon, app.icon)
        self.assertEqual(loaded.icon_file, first)
        self.assertEqual([a.slug for a in store.list_apps()], ["docs"])

        # A new picture gets a new file name, so the dock can't show a stale one.
        store.save_app(loaded, b"second")
        self.assertNotEqual(loaded.icon_file, first)
        self.assertEqual(sorted(p.name for p in loaded.dir.glob("icon-*.png")), [loaded.icon_file])
        self.assertIn(loaded.icon_file, loaded.desktop_path.read_text())
        self.assertEqual(loaded.source_path.read_bytes(), b"source")

        loaded.profile_dir.mkdir()
        loaded.cache_dir.mkdir(parents=True)
        store.delete_app(loaded)
        self.assertFalse(loaded.dir.exists())
        self.assertFalse(loaded.profile_dir.exists())
        self.assertFalse(loaded.cache_dir.exists())
        self.assertFalse(loaded.desktop_path.exists())
        self.assertEqual(store.list_apps(), [])

    def test_chrome_profile_round_trip_and_default(self):
        app = store.WebApp(slug="gmail", name="Gmail", url="https://mail.google.com/", use_chrome_profile=True)
        store.save_app(app, b"icon")
        loaded = store.load_app("gmail")
        self.assertTrue(loaded.use_chrome_profile)

        # Older app.json files without the key default to False.
        raw = json.loads((loaded.dir / "app.json").read_text())
        raw.pop("use_chrome_profile")
        (loaded.dir / "app.json").write_text(json.dumps(raw))
        self.assertFalse(store.load_app("gmail").use_chrome_profile)

    def test_slugify_sees_existing_apps(self):
        store.save_app(store.WebApp(slug="mail", name="Mail", url="https://m.example.com/"), b"x")
        self.assertEqual(store.slugify("Mail"), "mail_2")

    def test_list_skips_broken_apps(self):
        (store.apps_dir() / "broken").mkdir(parents=True)
        (store.apps_dir() / "broken" / "app.json").write_text("{not json")
        self.assertEqual(store.list_apps(), [])



class FindClash(TempHome):
    def test_same_window_class_clashes(self):
        store.save_app(store.WebApp(slug="github", name="GitHub", url="https://github.com/"), b"x")
        store.save_app(store.WebApp(slug="me", name="Me", url="https://github.com/orhunakkan"), b"x")
        # A new app for the same address, even with a different query, would share GitHub's window ID.
        for url in ("https://github.com/", "https://GitHub.com:443/?tab=1"):
            with self.subTest(url=url):
                self.assertEqual(store.find_clash(store.WebApp(slug="github_2", name="G", url=url)).name, "GitHub")
        # Saving an app over itself is fine, and other paths are separate windows.
        self.assertIsNone(store.find_clash(store.WebApp(slug="github", name="GitHub", url="https://github.com/")))
        self.assertIsNone(store.find_clash(store.WebApp(slug="new", name="N", url="https://github.com/new")))


class MigrateFromWebKit(TempHome):
    def make_app(self, webkit: bool) -> store.WebApp:
        app = store.save_app(store.WebApp(slug="s", name="S", url="https://s.example.com/"), b"icon", source_png=b"src")
        app.profile_dir.mkdir()
        (app.profile_dir / "Local State").write_text("{}")
        if webkit:
            (app.dir / "web" / "cookies").mkdir(parents=True)
            (app.dir / "state.json").write_text('{"zoom": 1.25}')
            app.cache_dir.mkdir(parents=True)
            (app.cache_dir / "blob").write_text("x")
        return app

    def kept(self, app: store.WebApp) -> list[str]:
        return sorted(p.name for p in app.dir.iterdir())

    def test_removes_webkit_data_only(self):
        app = self.make_app(webkit=True)
        self.assertTrue(store.migrate_from_webkit(app))
        self.assertEqual(self.kept(app), sorted(["app.json", "source.png", app.icon_file, "chrome"]))
        self.assertEqual((app.profile_dir / "Local State").read_text(), "{}")
        self.assertFalse(app.cache_dir.exists())
        self.assertFalse(store.migrate_from_webkit(app))

    def test_leaves_chrome_apps_alone(self):
        app = self.make_app(webkit=False)
        app.cache_dir.mkdir(parents=True)
        before = self.kept(app)
        self.assertFalse(store.migrate_from_webkit(app))
        self.assertEqual(self.kept(app), before)
        self.assertTrue(app.cache_dir.exists())


class Render(unittest.TestCase):
    def logo(self, size=40, opaque=False):
        image = Image.new("RGBA", (100, 100), (255, 0, 0, 255) if opaque else (0, 0, 0, 0))
        image.paste(Image.new("RGBA", (size, size), (20, 120, 220, 255)), (10, 10))
        return image

    def test_rounded_has_transparent_corners_and_colored_plate(self):
        out = icons.render(store.IconStyle(shape="rounded", background="#ff00ff", scale=0.5), self.logo())
        self.assertEqual(out.size, (512, 512))
        self.assertEqual(out.getpixel((0, 0))[3], 0)
        self.assertEqual(out.getpixel((45, 45))[3], 0)  # rounded corner of the plate
        self.assertEqual(out.getpixel((256, 70)), (255, 0, 255, 255))  # plate edge
        self.assertEqual(out.getpixel((256, 256)), (20, 120, 220, 255))  # centred logo

    def test_trim_centres_off_centre_logos(self):
        out = icons.render(store.IconStyle(shape="none", scale=1.0), self.logo())
        box = out.getchannel("A").getbbox()
        self.assertEqual(box, (41, 41, 471, 471))

    def test_circle_and_square(self):
        circle = icons.render(store.IconStyle(shape="circle", background="#000000", scale=0.5), None)
        self.assertEqual(circle.getpixel((80, 80))[3], 0)
        square = icons.render(store.IconStyle(shape="square", background="#000000", scale=0.5), None)
        self.assertEqual(square.getpixel((50, 50))[3], 255)

    def test_oversize_is_clipped_to_shape(self):
        out = icons.render(store.IconStyle(shape="circle", background="#ffffff", scale=1.6), self.logo(opaque=True))
        self.assertEqual(out.getpixel((0, 0))[3], 0)
        self.assertEqual(out.getpixel((80, 80))[3], 0)

    def test_tiny_favicon_scales_up_sharp(self):
        tiny = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
        tiny.paste(Image.new("RGBA", (8, 16), (0, 0, 0, 255)), (0, 0))
        tiny.paste(Image.new("RGBA", (8, 16), (255, 255, 255, 255)), (8, 0))
        out = icons.render(store.IconStyle(shape="none", scale=1.0), tiny)
        self.assertEqual(out.getpixel((150, 256))[:3], (0, 0, 0))
        self.assertEqual(out.getpixel((360, 256))[:3], (255, 255, 255))

    def test_letters_contrast_with_background(self):
        light = icons.render(store.IconStyle(source="letter", letter="W", background="#ffffff"), None)
        dark = icons.render(store.IconStyle(source="letter", letter="W", background="#000000"), None)
        self.assertLess(min(icons.pixels(light.convert("L"))), 60)
        self.assertGreater(max(icons.pixels(dark.convert("L").crop((50, 50, 460, 460)))), 200)

    def test_letter_style_and_contrast(self):
        style = icons.letter_style("my cool app")
        self.assertEqual(style.letter, "M")
        self.assertIn(style.background, icons.LETTER_COLORS)
        self.assertEqual(icons.contrast_text("#ffffff"), "#1e1e1e")

    def test_swatches_offer_every_letter_color(self):
        colors = [color for color, _ in icons.SWATCHES]
        self.assertEqual(colors[:2], ["#ffffff", "#241f31"])
        self.assertEqual(colors[2:], list(icons.LETTER_COLORS))
        self.assertEqual(len(set(name for _, name in icons.SWATCHES)), len(icons.SWATCHES))
        self.assertEqual(icons.contrast_text("#3584e4"), "#ffffff")

    def test_suggestions(self):
        self.assertEqual(icons.suggest_style(self.logo(opaque=True)).scale, 1.0)
        self.assertEqual(icons.suggest_style(self.logo()).background, "#ffffff")
        white = Image.new("RGBA", (50, 50), (0, 0, 0, 0))
        white.paste(Image.new("RGBA", (30, 30), (250, 250, 250, 255)), (10, 10))
        self.assertEqual(icons.suggest_style(white).background, "#241f31")


class LoadImage(unittest.TestCase):
    def test_svg_is_drawn_large(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"><rect width="16" height="16" fill="#f00"/></svg>'
        image = icons.load_image(svg)
        self.assertGreaterEqual(image.width, 512)
        self.assertEqual(image.getpixel((5, 5)), (255, 0, 0, 255))

    def test_ico_picks_largest(self):
        out = io.BytesIO()
        Image.new("RGBA", (64, 64), (0, 255, 0, 255)).save(out, "ICO", sizes=[(16, 16), (64, 64)])
        self.assertEqual(icons.load_image(out.getvalue()).size, (64, 64))

    def test_garbage(self):
        with self.assertRaises(ValueError):
            icons.load_image(b"definitely not an image")


class NameFromTitle(unittest.TestCase):
    def test_cases(self):
        self.assertEqual(fetch.name_from_title("GitHub: Let's build from here · GitHub"), "GitHub")
        self.assertEqual(fetch.name_from_title("(3) YouTube"), "YouTube")
        self.assertEqual(fetch.name_from_title("Example Domain"), "Example Domain")
        self.assertEqual(fetch.name_from_title(""), "")


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class FetchSite(unittest.TestCase):
    """Serve a small website from a temporary folder and point fetch_site at it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "index.html").write_text(
            """<!doctype html><html><head><title>Home - Example Co</title>
            <link rel="icon" href="/small.png" sizes="16x16">
            <link rel="apple-touch-icon" href="touch.png">
            <link rel="icon" href="/broken.png">
            <link rel="manifest" href="/site.webmanifest">
            </head><body>hi</body></html>"""
        )
        (root / "site.webmanifest").write_text(json.dumps({
            "short_name": "Example",
            "icons": [{"src": "/big.png", "sizes": "512x512"}, {"src": "/mono.png", "purpose": "monochrome"}],
        }))
        (root / "small.png").write_bytes(png(Image.new("RGBA", (16, 16), (255, 0, 0, 255))))
        (root / "touch.png").write_bytes(png(Image.new("RGBA", (180, 180), (0, 255, 0, 255))))
        (root / "big.png").write_bytes(png(Image.new("RGBA", (512, 512), (0, 0, 255, 255))))
        (root / "mono.png").write_bytes(png(Image.new("RGBA", (96, 96), (9, 9, 9, 255))))
        (root / "broken.png").write_bytes(b"nope")

        handler = functools.partial(QuietHandler, directory=str(root))
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_port}/"

    def tearDown(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
        self.tmp.cleanup()

    def test_collects_name_and_icons_biggest_first(self):
        info = fetch.fetch_site(self.base, timeout=5)
        self.assertEqual(info.name, "Example")
        sizes = [c.image.size for c in info.candidates]
        self.assertEqual(sizes, [(512, 512), (180, 180), (16, 16)])
        self.assertEqual(info.candidates[0].label, "512 px")

    def test_unreachable_site_raises(self):
        self.server.shutdown()
        self.server.server_close()
        self.server = None
        with self.assertRaises(OSError):
            fetch.fetch_site(self.base, timeout=2)


class NameFromHost(unittest.TestCase):
    def test_cases(self):
        self.assertEqual(fetch.name_from_host("drive.google.com"), "Google Drive")
        self.assertEqual(fetch.name_from_host("www.example.com"), "Example")
        self.assertEqual(fetch.name_from_host("example.co.uk"), "Example")
        self.assertEqual(fetch.name_from_host("localhost"), "Localhost")
        self.assertEqual(fetch.name_from_host("127.0.0.1"), "127.0.0.1")


class FetchSignInRedirect(unittest.TestCase):
    """An app on one host sends visitors who aren't signed in to a sign-in page
    on another host, the way drive.google.com sends them to accounts.google.com."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app_root = Path(self.tmp.name) / "app"
        signin_root = Path(self.tmp.name) / "signin"
        self.app_root.mkdir()
        signin_root.mkdir()

        (signin_root / "signin").write_text(
            """<!doctype html><html><head><title>Drive: Sign-in</title>
            <link rel="icon" href="/accounts.png" sizes="64x64">
            </head><body>sign in</body></html>"""
        )
        (signin_root / "accounts.png").write_bytes(png(Image.new("RGBA", (64, 64), (255, 0, 0, 255))))
        (signin_root / "favicon.ico").write_bytes(png(Image.new("RGBA", (32, 32), (255, 0, 0, 255))))
        (self.app_root / "favicon.ico").write_bytes(png(Image.new("RGBA", (32, 32), (0, 0, 255, 255))))

        signin = self._serve(QuietHandler, signin_root)
        signin_url = f"http://127.0.0.1:{signin.server_port}/signin"

        class RedirectToSignIn(QuietHandler):
            def do_GET(self):
                if self.path == "/drive/home":
                    self.send_response(302)
                    self.send_header("Location", f"{signin_url}?continue=/drive/home")
                    self.end_headers()
                else:
                    super().do_GET()

        app = self._serve(RedirectToSignIn, self.app_root)
        self.url = f"http://localhost:{app.server_port}/drive/home"

    def _serve(self, handler, root):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(handler, directory=str(root)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def test_uses_the_apps_own_icon_and_host_not_the_sign_in_page(self):
        info = fetch.fetch_site(self.url, timeout=5)
        self.assertEqual(info.name, "Localhost")
        self.assertEqual([c.image.getpixel((5, 5)) for c in info.candidates], [(0, 0, 255, 255)])

    def test_falls_back_to_the_sign_in_page_icons_when_the_app_has_none(self):
        (self.app_root / "favicon.ico").unlink()
        info = fetch.fetch_site(self.url, timeout=5)
        self.assertEqual(info.name, "Localhost")
        self.assertEqual([c.image.size for c in info.candidates], [(64, 64)])


class Browser(TempHome):
    def test_find_chrome_returns_first_executable_candidate(self):
        which = {"google-chrome": "/usr/bin/google-chrome"}
        with mock.patch.object(browser.shutil, "which", side_effect=which.get), \
                mock.patch.object(browser.os.path, "isfile", return_value=True), \
                mock.patch.object(browser.os, "access", return_value=True):
            self.assertEqual(browser.find_chrome(), "/usr/bin/google-chrome")

    def test_find_chrome_uses_paths_as_given(self):
        chrome = Path(self.tmp.name) / "opt chrome" / "google-chrome"
        chrome.parent.mkdir()
        chrome.write_text("#!/bin/sh\n")
        not_executable = chrome.with_name("not-executable")
        not_executable.write_text("")
        candidates = ("no-such-chrome", str(not_executable), str(chrome))
        with mock.patch.object(browser, "CHROME_CANDIDATES", candidates), \
                mock.patch.object(browser.shutil, "which", return_value=None):
            self.assertIsNone(browser.find_chrome())
            chrome.chmod(0o755)
            self.assertEqual(browser.find_chrome(), str(chrome))

    def test_find_chrome_none_when_missing(self):
        candidates = ("no-such-chrome", str(Path(self.tmp.name) / "missing"))
        with mock.patch.object(browser, "CHROME_CANDIDATES", candidates), \
                mock.patch.object(browser.shutil, "which", return_value=None):
            self.assertIsNone(browser.find_chrome())

    def test_chrome_args(self):
        root = Path(self.tmp.name) / "my home"
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(root / "data"), "XDG_CACHE_HOME": str(root / "cache")}):
            app = store.WebApp(slug="docs", name="Docs", url="https://docs.example.com/a%20b/?q=x y&r=1")
            self.assertEqual(browser.chrome_args("/usr/bin/google-chrome-stable", app), [
                "/usr/bin/google-chrome-stable",
                "--app=https://docs.example.com/a%20b/?q=x y&r=1",
                f"--user-data-dir={root}/data/web-to-app/apps/docs/chrome",
                f"--disk-cache-dir={root}/cache/web-to-app/docs",
                "--class=io.github.orhunakkan.WebToApp.docs",
                "--start-maximized",
                "--no-first-run",
                "--no-default-browser-check",
                *browser.KEEP_ALIVE_FLAGS,
            ])


    def test_chrome_args_with_chrome_profile(self):
        app = store.WebApp(slug="gmail", name="Gmail", url="https://mail.google.com/", use_chrome_profile=True)
        self.assertEqual(browser.chrome_args("/usr/bin/google-chrome-stable", app), [
            "/usr/bin/google-chrome-stable",
            "--app=https://mail.google.com/",
            "--profile-directory=Default",
            "--class=io.github.orhunakkan.WebToApp.gmail",
            "--start-maximized",
            "--no-first-run",
            "--no-default-browser-check",
            *browser.KEEP_ALIVE_FLAGS,
        ])

    def test_prewarm_args(self):
        self.assertEqual(
            browser.prewarm_args("/usr/bin/google-chrome-stable"),
            [
                "/usr/bin/google-chrome-stable",
                "--no-startup-window",
                "--keep-alive-for-test",
                *browser.KEEP_ALIVE_FLAGS,
            ],
        )

    def test_gnome_extension_metadata(self):
        ext = store.PROGRAM_DIR / "gnome-extension" / "web-to-app@orhunakkan.github.io"
        meta = json.loads((ext / "metadata.json").read_text())
        self.assertEqual(meta["uuid"], "web-to-app@orhunakkan.github.io")
        self.assertIn("50", meta["shell-version"])
        self.assertTrue((ext / "extension.js").is_file())


class ChromePrewarm(TempHome):
    def test_enable_disable_and_cli(self):
        self.assertFalse(store.is_chrome_prewarm_enabled())
        with mock.patch.object(browser, "find_chrome", return_value="/usr/bin/google-chrome-stable"):
            self.assertEqual(cli.main(["prewarm", "on"]), 0)
        self.assertTrue(store.is_chrome_prewarm_enabled())
        content = store.autostart_path().read_text()
        self.assertIn(
            "Exec=/usr/bin/google-chrome-stable --no-startup-window --keep-alive-for-test "
            "--disable-background-timer-throttling --disable-backgrounding-occluded-windows "
            "--disable-renderer-backgrounding",
            content,
        )
        self.assertIn("NoDisplay=true", content)
        self.assertIn("X-GNOME-Autostart-enabled=true", content)

        with mock.patch("sys.stdout", io.StringIO()) as stdout:
            self.assertEqual(cli.main(["prewarm"]), 0)
        self.assertEqual(stdout.getvalue().strip(), "on")

        # refresh updates the autostart entry when enabled
        with mock.patch.object(browser, "find_chrome", return_value="/opt/google/chrome/google-chrome"):
            self.assertEqual(cli.main(["refresh"]), 0)
        self.assertIn(
            "Exec=/opt/google/chrome/google-chrome --no-startup-window --keep-alive-for-test "
            "--disable-background-timer-throttling --disable-backgrounding-occluded-windows "
            "--disable-renderer-backgrounding",
            store.autostart_path().read_text(),
        )

        # unregister removes the autostart entry
        self.assertEqual(cli.main(["unregister"]), 0)
        self.assertFalse(store.is_chrome_prewarm_enabled())

    def test_prewarm_on_fails_without_chrome(self):
        with mock.patch.object(browser, "find_chrome", return_value=None), mock.patch("sys.stderr", io.StringIO()) as stderr:
            self.assertEqual(cli.main(["prewarm", "on"]), 1)
        self.assertFalse(store.is_chrome_prewarm_enabled())
        self.assertIn("Google Chrome isn't installed", stderr.getvalue())


class ChromePolicy(TempHome):
    def test_policy_builds_unique_origins_and_global_flags(self):
        store.save_app(store.WebApp(slug="gmail", name="Gmail", url="https://mail.google.com/mail/u/0/"), b"x")
        store.save_app(store.WebApp(slug="local", name="Local", url="http://localhost:8080/app"), b"x")
        store.save_app(store.WebApp(slug="gmail_other", name="Gmail 2", url="https://mail.google.com/chat/"), b"x")
        policy = store.chrome_policy()
        self.assertFalse(policy["BackgroundTabFreezingEnabled"])
        self.assertFalse(policy["IntensiveWakeUpThrottlingEnabled"])
        self.assertTrue(policy["BackgroundModeEnabled"])
        self.assertEqual(policy["TabDiscardingExceptions"], ["http://localhost:8080/*", "https://mail.google.com/*"])
        self.assertEqual(policy["NotificationsAllowedForUrls"], ["http://localhost:8080", "https://mail.google.com"])

    def test_write_print_and_remove_policy_cli(self):
        store.save_app(store.WebApp(slug="chat", name="Chat", url="https://chat.google.com/"), b"x")
        policy_file = Path(self.tmp.name) / "etc" / "web-to-app.json"
        with mock.patch.object(store, "CHROME_POLICY_PATH", policy_file):
            with mock.patch("sys.stdout", io.StringIO()) as stdout:
                self.assertEqual(cli.main(["sync-policy", "--print"]), 0)
            printed = json.loads(stdout.getvalue())
            self.assertEqual(printed["NotificationsAllowedForUrls"], ["https://chat.google.com"])

            self.assertEqual(cli.main(["sync-policy"]), 0)
            self.assertTrue(policy_file.is_file())
            self.assertEqual(json.loads(policy_file.read_text()), printed)

            self.assertEqual(cli.main(["sync-policy", "--remove"]), 0)
            self.assertFalse(policy_file.exists())

    def test_sync_policy_handles_permission_error(self):
        with mock.patch.object(store, "write_chrome_policy", return_value=False), \
                mock.patch("sys.stderr", io.StringIO()) as stderr:
            self.assertEqual(cli.main(["sync-policy"]), 1)
        self.assertIn("sudo web-to-app sync-policy", stderr.getvalue())


class Launch(TempHome):
    def setUp(self):
        super().setUp()
        self.app = store.save_app(store.WebApp(slug="chat", name="Chat", url="https://chat.example.com/"), b"icon")
        (self.app.dir / "web").mkdir()
        (self.app.dir / "state.json").write_text("{}")
        self.app.cache_dir.mkdir(parents=True)
        (self.app.cache_dir / "old-webkit-cache").write_text("x")

    def test_execs_chrome_after_migrating(self):
        def fake_execv(path, args):
            # By the time Chrome starts, the WebKit data is gone and its folders exist.
            self.assertFalse((self.app.dir / "web").exists())
            self.assertFalse((self.app.dir / "state.json").exists())
            self.assertEqual(list(self.app.cache_dir.iterdir()), [])
            self.assertTrue(self.app.profile_dir.is_dir())
            raise SystemExit("exec")

        with mock.patch.object(browser, "find_chrome", return_value="/usr/bin/google-chrome-stable"), \
                mock.patch.object(browser.os, "execv", side_effect=fake_execv) as execv, \
                self.assertRaises(SystemExit):
            browser.launch("chat")
        execv.assert_called_once_with("/usr/bin/google-chrome-stable", browser.chrome_args("/usr/bin/google-chrome-stable", self.app))

    def test_launch_with_chrome_profile_skips_isolated_dirs(self):
        app = store.save_app(
            store.WebApp(slug="gmail", name="Gmail", url="https://mail.google.com/", use_chrome_profile=True),
            b"icon",
        )
        def fake_execv(path, args):
            self.assertFalse(app.profile_dir.exists())
            self.assertFalse(app.cache_dir.exists())
            raise SystemExit("exec")

        with mock.patch.object(browser, "find_chrome", return_value="/usr/bin/google-chrome-stable"), \
                mock.patch.object(browser.os, "execv", side_effect=fake_execv) as execv, \
                self.assertRaises(SystemExit):
            browser.launch("gmail")
        execv.assert_called_once_with("/usr/bin/google-chrome-stable", browser.chrome_args("/usr/bin/google-chrome-stable", app))

    def test_failed_exec_returns_1(self):
        with mock.patch.object(browser, "find_chrome", return_value="/usr/bin/google-chrome-stable"), \
                mock.patch.object(browser.os, "execv", side_effect=PermissionError("denied")), \
                mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(browser.launch("chat"), 1)

    def test_without_chrome_opens_the_manager(self):
        from web_to_app import manager

        with mock.patch.object(browser, "find_chrome", return_value=None), \
                mock.patch.object(manager, "run", return_value=0) as run, \
                mock.patch.object(browser.os, "execv") as execv, \
                mock.patch("sys.stderr", io.StringIO()) as stderr:
            self.assertEqual(browser.launch("chat"), 0)
        run.assert_called_once_with()
        execv.assert_not_called()
        self.assertIn("Google Chrome isn't installed", stderr.getvalue())

    def test_unknown_app(self):
        with mock.patch.object(browser.os, "execv") as execv, mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(cli.main(["run", "nope"]), 1)
        execv.assert_not_called()

    def test_refresh_migrates_and_rewrites_launchers(self):
        self.app.desktop_path.unlink()
        self.assertEqual(cli.main(["refresh"]), 0)
        self.assertFalse((self.app.dir / "web").exists())
        self.assertFalse((self.app.dir / "state.json").exists())
        self.assertFalse(self.app.cache_dir.exists())
        self.assertIn("StartupWMClass=chrome-chat.example.com__-Default", self.app.desktop_path.read_text())


class SiteOf(unittest.TestCase):
    def test_site_of(self):
        self.assertEqual(store.site_of("mail.google.com"), "google.com")
        self.assertEqual(store.site_of("www.bbc.co.uk"), "bbc.co.uk")


if __name__ == "__main__":
    unittest.main()
