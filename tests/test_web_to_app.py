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

from web_to_app import browser, fetch, icons, store


def png(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


class TempHome(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        patcher = mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(root / "data"), "XDG_CACHE_HOME": str(root / "cache")})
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
    def test_entry_matches_app_id_and_parses(self):
        app = store.WebApp(slug="mail", name="Mail\nInjected=1", url="https://mail.example.com/", icon_file="icon-abc.png")
        text = store.desktop_entry(app, launcher=Path("/opt/my apps/web-to-app"))
        parser = configparser.ConfigParser(interpolation=None)
        parser.optionxform = str
        parser.read_string(text)
        entry = parser["Desktop Entry"]
        self.assertEqual(entry["Name"], "Mail Injected=1")
        self.assertNotIn("Injected", entry.keys())
        self.assertEqual(entry["StartupWMClass"], "io.github.orhunakkan.WebToApp.mail")
        self.assertEqual(entry["Exec"], '"/opt/my apps/web-to-app" run mail')
        self.assertTrue(entry["Icon"].endswith("/web-to-app/apps/mail/icon-abc.png"))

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

        store.delete_app(loaded)
        self.assertFalse(loaded.dir.exists())
        self.assertFalse(loaded.desktop_path.exists())
        self.assertEqual(store.list_apps(), [])

    def test_slugify_sees_existing_apps(self):
        store.save_app(store.WebApp(slug="mail", name="Mail", url="https://m.example.com/"), b"x")
        self.assertEqual(store.slugify("Mail"), "mail_2")

    def test_list_skips_broken_apps(self):
        (store.apps_dir() / "broken").mkdir(parents=True)
        (store.apps_dir() / "broken" / "app.json").write_text("{not json")
        self.assertEqual(store.list_apps(), [])

    def test_state(self):
        app = store.WebApp(slug="s", name="S", url="https://s.example.com/")
        self.assertEqual(store.read_state(app), {})
        app.dir.mkdir(parents=True)
        store.write_state(app, {"zoom": 1.25})
        self.assertEqual(store.read_state(app), {"zoom": 1.25})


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
                "--no-first-run",
                "--no-default-browser-check",
            ])


class RunnerHelpers(unittest.TestCase):
    def test_same_site(self):
        from web_to_app.store import same_site, site_of

        self.assertEqual(site_of("mail.google.com"), "google.com")
        self.assertEqual(site_of("www.bbc.co.uk"), "bbc.co.uk")
        self.assertTrue(same_site("https://docs.google.com/x", "https://mail.google.com/"))
        self.assertFalse(same_site("https://evil.com/google.com", "https://mail.google.com/"))


if __name__ == "__main__":
    unittest.main()
