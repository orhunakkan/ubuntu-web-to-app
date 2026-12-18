"""Command line: web-to-app [run <app> | list | refresh | prewarm [on|off] | sync-policy [--print|--remove] | unregister]."""

from __future__ import annotations

import json
import sys

from . import __version__, store

USAGE = """\
usage: web-to-app                      open the Web to App window
       web-to-app run <app>            start a web app in Google Chrome
       web-to-app list                 list your web apps
       web-to-app refresh              rewrite every web app's launcher
       web-to-app prewarm [on|off]     keep Google Chrome warm at login (or show status)
       web-to-app sync-policy [--print|--remove]
                                       write/print/remove Chrome background & notification policy
       web-to-app unregister           remove every launcher, keeping the apps' data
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
        # After installing or moving the program, rewrite every launcher,
        # and clear out what the WebKit window of version 1 kept.
        for app in store.list_apps():
            store.migrate_from_webkit(app)
            store.write_desktop_file(app)
        if store.is_chrome_prewarm_enabled():
            store.set_chrome_prewarm(True)
        return 0
    if command == "prewarm" and len(argv) in (1, 2):
        if len(argv) == 1:
            print("on" if store.is_chrome_prewarm_enabled() else "off")
            return 0
        if argv[1] == "on":
            if not store.set_chrome_prewarm(True):
                print("Google Chrome isn't installed; couldn't enable prewarm.", file=sys.stderr)
                return 1
            return 0
        if argv[1] == "off":
            store.set_chrome_prewarm(False)
            return 0
    if command == "sync-policy" and len(argv) in (1, 2):
        if len(argv) == 2 and argv[1] == "--print":
            print(json.dumps(store.chrome_policy(), indent=2))
            return 0
        if len(argv) == 2 and argv[1] == "--remove":
            if not store.remove_chrome_policy():
                print(
                    f"Permission denied removing {store.CHROME_POLICY_PATH}. Run with sudo.",
                    file=sys.stderr,
                )
                return 1
            return 0
        if len(argv) == 1:
            if not store.write_chrome_policy():
                print(
                    f"Permission denied writing {store.CHROME_POLICY_PATH}. Run: sudo web-to-app sync-policy",
                    file=sys.stderr,
                )
                return 1
            return 0
    if command == "unregister" and len(argv) == 1:
        for app in store.list_apps():
            store.set_pinned(app, False)
            app.desktop_path.unlink(missing_ok=True)
        store.set_chrome_prewarm(False)
        return 0
    print(USAGE, end="", file=sys.stderr)
    return 2
