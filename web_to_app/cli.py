"""Command line: web-to-app [run <app> | list | refresh | unregister]."""

from __future__ import annotations

import sys

from . import __version__, store

USAGE = """\
usage: web-to-app                 open the Web to App window
       web-to-app run <app>       start a web app in Google Chrome (what its launcher runs)
       web-to-app list            list your web apps
       web-to-app refresh         rewrite every web app's launcher
       web-to-app unregister      remove every launcher, keeping the apps' data
"""


def main(argv: list[str]) -> int:
    command = argv[0] if argv else ""
    if command in ("-h", "--help", "help"):
        print(USAGE, end="")
        return 0
    if command == "--version":
        print(f"web-to-app {__version__}")
        return 0
    if command == "":
        from .manager import run

        return run()
    if command == "run" and len(argv) == 2:
        from .browser import launch

        return launch(argv[1])
    if command == "list" and len(argv) == 1:
        for app in store.list_apps():
            print(f"{app.slug}\t{app.name}\t{app.url}")
        return 0
    if command == "refresh" and len(argv) == 1:
        # After installing or moving the program, point every launcher at it,
        # and clear out what the WebKit window of version 1 kept.
        for app in store.list_apps():
            store.migrate_from_webkit(app)
            store.write_desktop_file(app)
        return 0
    if command == "unregister" and len(argv) == 1:
        for app in store.list_apps():
            store.set_pinned(app, False)
            app.desktop_path.unlink(missing_ok=True)
        return 0
    print(USAGE, end="", file=sys.stderr)
    return 2
