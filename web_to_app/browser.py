"""Opening web apps in Google Chrome's app mode.

Every web app runs as `chrome --app=<url>`: a Chrome window with no tabs or
address bar. The flags, in the order chrome_args gives them:

  --app=<url>                  open the site as an app window, not a browser tab
  --user-data-dir=<app>/chrome the app's own profile, so its sign-ins, site data,
                               permissions and window size are its alone
  --disk-cache-dir=<cache>     keep the cache under ~/.cache, where it belongs
  --class=<app id>             the window class on X11; harmless on Wayland
  --no-first-run               skip Chrome's welcome pages in a new profile
  --no-default-browser-check   don't ask each app's profile to become the default browser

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

from . import store

CHROME_CANDIDATES = ("google-chrome-stable", "google-chrome", "/opt/google/chrome/google-chrome")


def find_chrome() -> str | None:
    """The path of Google Chrome, or None if it isn't installed."""
    for candidate in CHROME_CANDIDATES:
        path = candidate if os.sep in candidate else shutil.which(candidate)
        if path and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def chrome_args(chrome: str, app: store.WebApp) -> list[str]:
    """The argv that opens app in its own Chrome app window."""
    return [
        chrome,
        f"--app={app.url}",
        f"--user-data-dir={app.profile_dir}",
        f"--disk-cache-dir={app.cache_dir}",
        f"--class={app.app_id}",
        "--no-first-run",
        "--no-default-browser-check",
    ]
