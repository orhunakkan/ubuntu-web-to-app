# Web to App

![Making a web app: the website's icons, a live preview on a dark and a light dock](docs/editor.png)

Web to App turns any website into an app on Ubuntu: its own window, its own
entry in the app grid, and a dock icon **you** choose. Type an address, pick
one of the website's icons (or your own picture, or a couple of letters), set
its shape, background and size while a preview shows how it will look in the
dock, and press Create.

Web apps made by browsers often get the dock icon wrong: a blurry 16 px
favicon, a dark logo that disappears on the dark dock, or the browser's icon
instead of the site's. Web to App gives every web app an app ID that matches
its launcher, so GNOME always shows the right icon, and draws that icon at
512 px on a plate that reads well on a dark or a light dock.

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
  suggests the app's name.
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
- Each web app keeps **its own sign-ins and site data**, separate from your
  browser and from the other web apps.

![The list of web apps](docs/apps.png)

## Requirements

Ubuntu 25.04 or later with GNOME (tested on Ubuntu 26.04). Everything it uses
ships with a standard Ubuntu desktop:

| Package | For |
| --- | --- |
| `python3` (3.11 or later), `python3-gi` | the program |
| `gir1.2-gtk-4.0`, `gir1.2-adw-1` (libadwaita 1.6 or later) | the Web to App window |
| `gir1.2-webkit2-4.1` | the web app windows (WebKitGTK) |
| `python3-pil` | drawing icons |

If any is missing, the installer says so and prints the `apt` command.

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

Click an app in the list to change its address, name or icon; the trash
button removes it, together with its sign-ins.

## What a web app can do

- Back, forward and reload in the title bar; the menu has Go to Start Page,
  Open in Browser, Copy Link, zoom and full screen.
- Shortcuts: <kbd>Alt</kbd>+<kbd>←</kbd>/<kbd>→</kbd>, <kbd>Ctrl</kbd>+<kbd>R</kbd>
  or <kbd>F5</kbd>, <kbd>Ctrl</kbd>+<kbd>+</kbd>/<kbd>-</kbd>/<kbd>0</kbd>,
  <kbd>F11</kbd>, <kbd>Alt</kbd>+<kbd>Home</kbd>, and the mouse's back and
  forward buttons.
- Links that open a new tab stay in the app when they're on the same site and
  open in your browser when they aren't. Sign-in pop-ups open in a small
  window of their own. `mailto:` and other non-web links go to the app that
  handles them.
- Downloads go to your Downloads folder, with a notification when done.
- Site notifications are allowed. Camera, microphone, screen sharing, location
  and clipboard access are asked for each time the app starts.
- Window size and zoom are remembered; light or dark follows your system.

## Where things are kept

| Path | What |
| --- | --- |
| `~/.local/share/web-to-app/program/` | the installed program |
| `~/.local/share/web-to-app/apps/<app>/app.json` | name, address and icon settings |
| `~/.local/share/web-to-app/apps/<app>/source.png` | the picture the icon is made from |
| `~/.local/share/web-to-app/apps/<app>/icon-<hash>.png` | the finished 512 px icon |
| `~/.local/share/web-to-app/apps/<app>/web/` | cookies and site storage |
| `~/.cache/web-to-app/<app>/` | the site's cache |
| `~/.local/share/applications/io.github.orhunakkan.WebToApp.<app>.desktop` | the app's launcher |

## Command line

```text
web-to-app                 open the Web to App window
web-to-app run <app>       start a web app (what its launcher runs)
web-to-app list            list your web apps
web-to-app refresh         rewrite every web app's launcher
web-to-app unregister      remove every launcher, keeping the apps' data
```

`<app>` is the short name in the first column of `web-to-app list`.

## How it works

GNOME decides which icon a window gets by matching the window's app ID to a
`.desktop` file of the same name. Browser-made web apps often share the
browser's app ID, or get one that doesn't match their launcher, so the dock
shows the wrong icon or a generic one.

Here each web app is its own process, started as
`web-to-app run <app>`, whose app ID is `io.github.orhunakkan.WebToApp.<app>`.
Its launcher is `io.github.orhunakkan.WebToApp.<app>.desktop` and points at
the app's icon file by full path. When you change the icon it is written under
a new file name and the launcher is rewritten, so GNOME never shows a cached
old picture.

The web app window is a WebKitGTK view (GTK 3, WebKit2 4.1) with its own data
folder; the Web to App window uses GTK 4 and libadwaita.

## Troubleshooting

**A website says the browser isn't supported.** The web app window is
WebKit, the engine behind Safari. Most sites work, but a few only accept
Chrome or Firefox.

**No icons were found.** Some sites turn away anything that isn't a full
browser; Web to App still tries their standard icon files, but sometimes
there's nothing to find. Use **Choose File…** with a logo you've saved, or
letters.

**The dock shows the old icon.** It should update within a second of saving.
If it doesn't, close the app and open it again; as a last resort, log out and
in.

**I moved the program or reinstalled.** Run `web-to-app refresh` to point every
launcher at the current copy. The installer does this for you.

## Uninstall

```sh
./install.sh --uninstall
```

This removes the program, the Web to App launcher and every web app's
launcher (and unpins them). Your web apps' settings, icons and sign-ins stay in
`~/.local/share/web-to-app/apps`, so installing again brings them back; delete
that folder to remove them too.

## License

[MIT](LICENSE)
