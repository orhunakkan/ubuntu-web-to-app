"""Opening web apps in Google Chrome's app mode.

Every web app runs as `chrome --app=<url>`: a Chrome window with no tabs or
address bar. By default, each app uses its own isolated profile; when
use_chrome_profile is set, it shares the user's main Google Chrome profile
(`Default`) instead. The flags, in the order chrome_args gives them:

  --app=<url>                  open the site as an app window, not a browser tab
  --user-data-dir=<app>/chrome isolated profile (when use_chrome_profile is False)
  --disk-cache-dir=<cache>     isolated disk cache under ~/.cache (when False)
  --profile-directory=Default  regular Chrome's main profile (when True)
  --class=<app id>             the window class on X11; harmless on Wayland
  --start-maximized            open the window maximized (for fresh Chrome processes)
  --no-first-run               skip Chrome's welcome pages in a new profile
  --no-default-browser-check   don't ask each app's profile to become the default browser
  --disable-background-timer-throttling    keep timers/live updates running in background windows
  --disable-backgrounding-occluded-windows don't treat covered/maximized app windows as hidden
  --disable-renderer-backgrounding         keep background app renderers active for notifications

On Wayland Chrome ignores --class and names an app window after its address,
for example chrome-web.whatsapp.com__-Default (measured with Chrome 159; see the
"Phase 0 results" in PLAN-switch-to-chrome.md). That is why each launcher's
StartupWMClass comes from store.window_class() and not from the app ID.

Only Google Chrome's official .deb package is supported for now. Finding it is
kept to find_chrome() so other browsers can be added later.
"""

from __future__ import annotations

import os
import shutil
import sys

from . import store

CHROME_CANDIDATES = ("google-chrome-stable", "google-chrome", "/opt/google/chrome/google-chrome")

# Keep backgrounded/occluded web app windows updating live and firing notifications.
KEEP_ALIVE_FLAGS = (
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
)


def find_chrome() -> str | None:
    """The path of Google Chrome, or None if it isn't installed."""
    for candidate in CHROME_CANDIDATES:
        path = candidate if os.sep in candidate else shutil.which(candidate)
        if path and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def prewarm_args(chrome: str) -> list[str]:
    """The argv that keeps Chrome warm in the background with no open window."""
    return [
        chrome,
        "--no-startup-window",
        "--keep-alive-for-test",
        *KEEP_ALIVE_FLAGS,
    ]


def chrome_args(chrome: str, app: store.WebApp) -> list[str]:
    """The argv that opens app in its own Chrome app window."""
    if app.use_chrome_profile:
        return [
            chrome,
            f"--app={app.url}",
            "--profile-directory=Default",
            f"--class={app.app_id}",
            "--start-maximized",
            "--no-first-run",
            "--no-default-browser-check",
            *KEEP_ALIVE_FLAGS,
        ]
    return [
        chrome,
        f"--app={app.url}",
        f"--user-data-dir={app.profile_dir}",
        f"--disk-cache-dir={app.cache_dir}",
        f"--class={app.app_id}",
        "--start-maximized",
        "--no-first-run",
        "--no-default-browser-check",
        *KEEP_ALIVE_FLAGS,
    ]


def launch(slug: str) -> int:
    """Turn this process into the app's Chrome window. Returns only if that fails.

    Without Chrome, opens the Web to App window instead, which explains what's
    missing. gi is imported only then, so a normal launch stays quick.
    """
    try:
        app = store.load_app(slug)
    except (OSError, ValueError, TypeError) as error:
        print(f"No web app called {slug!r}: {error}", file=sys.stderr)
        return 1
    store.migrate_from_webkit(app)
    chrome = find_chrome()
    if chrome is None:
        print("Google Chrome isn't installed; web apps need it.", file=sys.stderr)
        from . import manager

        return manager.run()
    if not app.use_chrome_profile:
        app.profile_dir.mkdir(parents=True, exist_ok=True)
        app.cache_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.execv(chrome, chrome_args(chrome, app))
    except OSError as error:
        print(f"Couldn't start Google Chrome: {error}", file=sys.stderr)
    return 1
