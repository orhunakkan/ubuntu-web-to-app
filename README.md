# Web to App

![Making a web app: the website's icons, a live preview on a dark and a light dock](docs/editor.png)

Web to App turns any website into an app on Ubuntu: its own Google Chrome app
window, its own entry in the app grid, and its own dock icon that **you**
choose. Type an address, pick
one of the website's icons (or your own picture, or a couple of letters), set
its shape, background and size while a preview shows how it will look in the
dock, and press Create.

Web apps made by browsers often get the dock icon wrong: a blurry 16 px
favicon, a dark logo that disappears on the dark dock, or the browser's icon
instead of the site's. Web to App writes each web app's launcher so it matches
the window Chrome opens, so GNOME always shows the right icon, and draws that
icon at 512 px on a plate that reads well on a dark or a light dock.

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Install](#install)
- [Using it](#using-it)
- [What a web app can do](#what-a-web-app-can-do)
- [Where things are kept](#where-things-are-kept)
- [Command line](#command-line)
- [How it works](#how-it-works)
- [Troubleshooting](#troubleshooting)
- [Uninstall](#uninstall)
- [License](#license)

## Features

- **Finds the website's icons**: page icons, Apple touch icons, the web app
  manifest and `/favicon.ico`, biggest first, duplicates removed. It also
  suggests the app's name. If the site sends visitors who aren't signed in to
  a sign-in page on another host, it uses the site's own icon files and host
  name instead of the sign-in page's.
- **Your own icon**: any PNG, SVG, JPEG, WebP, ICO or GIF from your computer,
  or letters on a coloured background.
- **Icon look**: rounded square, circle, square or no background; a
  background in one click from eleven colours (white, dark and GNOME's blue,
  teal, green, yellow, orange, red, pink, purple and slate), or any colour from
  the colour picker, or none at all with the crossed-out swatch first in the
  row; the picture's size inside the shape (20–160%). Empty
  borders are trimmed so every icon sits the same way, and tiny favicons are
  enlarged without turning into a blur.
- **Live dock preview** on a dark and a light background.
- **Change it later**: open the app in Web to App, adjust the icon, save. The
  dock picks up the new icon straight away.
- **Pin to Dock** when the app is created.
- **Isolated or shared Chrome profile**: by default each web app has its own
  Chrome profile—separate sign-ins and site data from your everyday Chrome and
  from other web apps. Turn on **Use Your Google Chrome Profile** for any app
  that should reuse your regular Chrome sign-ins instead (handy for suites like
  Google apps where you want to sign in once).

![The list of web apps](docs/apps.png)

## Requirements

Ubuntu 25.04 or later with GNOME on Wayland (tested on Ubuntu 26.04 with
Google Chrome 159).

| Package | For |
| --- | --- |
| `python3` (3.11 or later), `python3-gi` | the program |
| `gir1.2-gtk-4.0`, `gir1.2-adw-1` (libadwaita 1.6 or later) | the Web to App window |
| Google Chrome (`google-chrome-stable`) | the web app windows |
| `python3-pil` | drawing icons |

If any is missing, the installer says so and prints the `apt` command. Google
Chrome isn't in Ubuntu's archive; install Google's package with:

```sh
wget -O ~/Downloads/google-chrome.deb https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb
sudo apt install ~/Downloads/google-chrome.deb
```

It also adds Google's repository, so Chrome updates with the rest of the
system. The Snap and Flatpak versions of Chrome, and other browsers, aren't
supported.

## Install

```sh
git clone https://github.com/orhunakkan/ubuntu-web-to-app.git
cd ubuntu-web-to-app
./install.sh
```

Nothing needs root. The program is copied to `~/.local/share/web-to-app`, the
`web-to-app` command goes in `~/.local/bin`, and **Web to App** appears in the
app grid. Run `./install.sh` again after pulling changes to update.

## Using it

1. Open **Web to App** and press **New Web App**.
2. Type the address (`github.com` is enough) and press Enter. The website's
   icons appear under **Icon**, and the name is filled in.
3. Pick an icon, or press **Choose File…** for your own picture, or **Aa** for
   letters.
4. Adjust **Shape**, **Background** and **Size** until the dock preview looks
   right.
5. Press **Create**. The app is in the app grid and, with **Pin to Dock** on,
   in the dock.

Click an app in the list to change its address, name, icon or profile option;
the trash button removes it (and its isolated sign-ins, unless it uses your
Google Chrome profile, which is left untouched).

## What a web app can do

Each web app is a Google Chrome app window. This is what was checked with
Chrome 159 on Ubuntu 26.04:

- The title bar shows the site's icon, the page title and the minimize,
  maximize and close buttons. There are no tabs, address bar, back or reload
  buttons, and no menu.
- Shortcuts: <kbd>Ctrl</kbd>+<kbd>R</kbd> or <kbd>F5</kbd> to reload,
  <kbd>Alt</kbd>+<kbd>←</kbd>/<kbd>→</kbd> for back and forward,
  <kbd>Ctrl</kbd>+<kbd>+</kbd>/<kbd>-</kbd>/<kbd>0</kbd> to zoom, and
  <kbd>F11</kbd> for full screen.
- A plain click on a link to another site opens it in the app window itself.
  A <kbd>Ctrl</kbd>+click or middle click opens it in a normal Chrome window
  that uses the app's profile (its own isolated profile, or your regular Chrome
  profile when **Use Your Google Chrome Profile** is enabled); the app window
  stays as it was.
- Downloads go straight to your Downloads folder without asking.
- When a site asks for a permission, such as notifications, Chrome shows its
  usual Allow/Block bubble. The answer is remembered for that app's profile.
- Every web app starts **maximized** (normal maximized window with the Ubuntu
  top bar and dock visible, not F11 full screen), without affecting regular
  Chrome or other desktop apps.

## Where things are kept

| Path | What |
| --- | --- |
| `~/.local/share/web-to-app/program/` | the installed program |
| `~/.local/share/web-to-app/apps/<app>/app.json` | name, address, icon and profile settings |
| `~/.local/share/web-to-app/apps/<app>/source.png` | the picture the icon is made from |
| `~/.local/share/web-to-app/apps/<app>/icon-<hash>.png` | the finished 512 px icon |
| `~/.local/share/web-to-app/apps/<app>/chrome/` | the app's own Chrome profile: sign-ins, site data, permissions, window size (not created when using your Google Chrome profile) |
| `~/.cache/web-to-app/<app>/` | Chrome's disk cache for the app (not created when using your Google Chrome profile) |
| `~/.local/share/applications/io.github.orhunakkan.WebToApp.<app>.desktop` | the app's launcher |
| `~/.config/autostart/io.github.orhunakkan.WebToApp.chrome-prewarm.desktop` | optional login autostart that keeps Chrome ready in the background |
| `/etc/opt/chrome/policies/managed/web-to-app.json` | optional Chrome policy disabling background freezing/throttling and allowing web app notifications |
| `~/.local/share/gnome-shell/extensions/web-to-app@orhunakkan.github.io/` | GNOME Shell helper that maximizes Web to App windows |

## Command line

```text
web-to-app                      open the Web to App window
web-to-app run <app>            start a web app in Google Chrome
web-to-app list                 list your web apps
web-to-app refresh              rewrite every web app's launcher
web-to-app prewarm [on|off]     keep Google Chrome warm at login (or show status)
web-to-app sync-policy [--print|--remove]
                                write/print/remove Chrome background & notification policy
web-to-app unregister           remove every launcher, keeping the apps' data
```

`<app>` is the short name in the first column of `web-to-app list`.

## How it works

GNOME decides which icon a window gets by matching the ID the window reports
to the `StartupWMClass` of a launcher (or to a launcher's file name).
Browser-made web apps often share the browser's ID, or get one that doesn't
match their launcher, so the dock shows the wrong icon or a generic one.

Each web app's launcher, `io.github.orhunakkan.WebToApp.<app>.desktop`, starts
Google Chrome directly in app mode (`--app=<address>`, `--start-maximized`)—no
Python wrapper runs when you click a web app—using either the app's own profile
folder (`--user-data-dir`) or your main Google Chrome profile
(`--profile-directory=Default`) when **Use Your Google Chrome Profile** is
enabled, so the window has no tabs or address bar. If Chrome isn't installed
when a launcher is written, it falls back to `web-to-app run <app>`.

To keep backgrounded or covered web apps receiving live updates and desktop
notifications without needing manual reloads (`F5`), Web to App passes
`--disable-background-timer-throttling`,
`--disable-backgrounding-occluded-windows`, and
`--disable-renderer-backgrounding` to Chrome and can also install a Chrome
managed policy (`/etc/opt/chrome/policies/managed/web-to-app.json`) that
disables background tab freezing and intensive wake-up throttling while adding
all your web apps to `TabDiscardingExceptions` and
`NotificationsAllowedForUrls` (`sudo web-to-app sync-policy`).

To avoid a cold browser start on the first web app you open after logging in,
`./install.sh` also installs a lightweight autostart entry
(`io.github.orhunakkan.WebToApp.chrome-prewarm.desktop`) that starts Chrome
silently in the background with no window (`--no-startup-window --keep-alive-for-test`).
You can toggle this anytime from Web to App's menu (**Keep Chrome Ready at Login**),
with `web-to-app prewarm off` / `on`, or skip it with `./install.sh --no-prewarm`.

Because Chrome ignores `--start-maximized` when handing a new app window off to
an already-running Chrome session, `./install.sh` also installs a small GNOME
Shell extension (`web-to-app@orhunakkan.github.io`) that maximizes newly opened
windows whose launcher starts with `io.github.orhunakkan.WebToApp.` as soon as
they are created (with a `first-frame` fallback, leaving regular Chrome and all
other native apps untouched). On Wayland, log out and back in once after
installing so GNOME loads the extension.

On Wayland, Chrome names an app window after its address: the host, then the
path with `/` turned into `_`, then the profile, as in
`chrome-web.whatsapp.com__-Default` for `https://web.whatsapp.com/` or
`chrome-teams.live.com__v2_-Default` for `https://teams.live.com/v2/`. The
port, query and fragment aren't part of it. Web to App works out that same
name from the app's address and writes it as the launcher's `StartupWMClass`,
which is how GNOME matches the window to its icon. Because of this, two web
apps can't have the same host and path: they would share one dock icon, so
Web to App refuses to save the second one.

The launcher points at the app's icon file by full path. When you change the
icon it is written under a new file name and the launcher is rewritten, so
GNOME never shows a cached old picture. The Web to App window itself uses
GTK 4 and libadwaita.

## Troubleshooting

**Web to App says Chrome isn't installed.** Web apps open in Google Chrome.
Install Google's package, then open the app again:

```sh
wget -O ~/Downloads/google-chrome.deb https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb
sudo apt install ~/Downloads/google-chrome.deb
```

**The dock shows Chrome's icon (or another launcher's icon) instead of the app's.**
Run `web-to-app refresh` to rewrite every launcher, then open the app again. If
you previously installed the same site from Chrome's own "Install app" menu,
remove Chrome's `chrome-*.desktop` file in `~/.local/share/applications/`—it
shares the same `StartupWMClass` and can compete for the dock icon. If it keeps
happening after a Chrome update, Chrome may have changed how it names app
windows; compare the ID in the "Phase 0 results" of
[PLAN-switch-to-chrome.md](PLAN-switch-to-chrome.md) with what Chrome reports
now:

```sh
WAYLAND_DEBUG=1 google-chrome-stable --app=https://web.whatsapp.com/ --user-data-dir="$(mktemp -d)" 2>&1 | grep -m1 -o 'set_app_id([^)]*)'
```

**Updating from 1.x signs you out.** Version 1 ran web apps in WebKit, and its
sign-ins can't be moved into Chrome. Installing 2.0 deletes the WebKit data,
so sign in once in each app.

**No icons were found.** Some sites turn away anything that isn't a full
browser; Web to App still tries their standard icon files, but sometimes
there's nothing to find. Use **Choose File…** with a logo you've saved, or
letters.

**The icon is small or blurry for a site you have to sign in to.** Web to App
looks up icons without your sign-in, so sites like Google Drive send it to a
sign-in page on another host. It ignores that page and takes the icon files
from the address you typed (Drive's `/favicon.ico`, for example), which can be
as small as 32 px. Signing in, in Chrome or in the app window, doesn't change
this. For a sharper icon, save a large logo (an SVG is best) and pick it with
**Choose File…**.

**The dock shows the old icon.** It should update within a second of saving.
If it doesn't, close the app and open it again; as a last resort, log out and
in.

**I moved the program or reinstalled.** Run `web-to-app refresh` to point every
launcher at the current copy. The installer does this for you.

## Uninstall

```sh
./install.sh --uninstall
```

This removes the program, the GNOME Shell window helper, the Web to App launcher
and every web app's launcher (and unpins them). Your web apps' settings, icons
and sign-ins stay in `~/.local/share/web-to-app/apps`, so installing again
brings them back; delete that folder to remove them too. Google Chrome itself
isn't removed.

## License

[MIT](LICENSE)
