# Plan: run web apps in Google Chrome instead of WebKitGTK

## Goal

Web apps made by Web to App currently open in a WebKitGTK window that the
program builds itself ([web_to_app/runner.py](web_to_app/runner.py)). Many
sites don't work properly in it. After this change every web app opens in
**Google Chrome's app mode**: a Chrome window with no tabs or address bar, with
a separate Chrome profile for each app.

Everything else stays as it is: the icon designer (shape, background, size,
letters, your own picture), finding the site's icons, the launcher in the app
grid, Pin to Dock, and a dock icon that matches the app.

## Decisions already made

Don't reopen these. They were settled with the owner before this plan was
written.

| # | Decision |
| --- | --- |
| D1 | **Browser: Google Chrome only**, the official `.deb` package (`google-chrome-stable`). No Brave, Edge, Chromium, Snap or Flatpak support. The browser lookup lives in one small module so other browsers can be added later. |
| D2 | **One Chrome profile per app**, kept inside the app's own folder. Apps don't share sign-ins with each other or with the owner's everyday Chrome. Deleting an app deletes its profile. |
| D3 | **WebKit is removed completely**: `runner.py`, the `gir1.2-webkit2-4.1` requirement, and the saved window size and zoom (`state.json`). There is no per-app choice of engine. |
| D4 | **Old WebKit data is deleted** when an app is switched over: its `web/` folder, its `state.json` and its cache folder. The owner signs in again once in Chrome. |
| D5 | **Launchers still run `web-to-app run <slug>`**, which then replaces itself with Chrome (`os.execv`). The Chrome flags live in one place, and launchers don't break if Chrome's path changes. |
| D6 | **The dock icon has to keep working.** Each launcher's `StartupWMClass` must equal the window ID Chrome actually reports. Phase 0 measures that ID before any code is written, and its result decides how the ID is computed. |
| D7 | **Wayland only.** Ubuntu 26.04's GNOME has no X11 session, so there is no separate X11 support. (Phase 0 may still decide to run Chrome through XWayland: see rule R3.) |
| D8 | Version goes from `1.0.0` to `2.0.0`, because the engine changes and existing sign-ins are lost. |

## Before you start: install Chrome (the agent does this)

The agent can use `sudo` without a password on this machine (`sudo -n true`
succeeds). Always call it as `sudo -n`, so a missing permission fails at once
instead of waiting for a password prompt that nobody will answer.

1. Run `command -v google-chrome-stable`. If it prints a path, Chrome is
   installed; go to step 4.
2. Download the package into the scratchpad, then install it:

   ```sh
   wget -O "$SCRATCH/google-chrome.deb" https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb
   dpkg-deb -f "$SCRATCH/google-chrome.deb" Package   # must print: google-chrome-stable
   sudo -n apt-get install -y "$SCRATCH/google-chrome.deb"
   rm "$SCRATCH/google-chrome.deb"
   ```

   The package also adds Google's apt repository, so Chrome updates along with
   the rest of the system.
3. If the download fails, the package name isn't `google-chrome-stable`, or
   `sudo -n` is refused, stop and report to the owner. Don't install any other
   browser.
4. Record the output of `google-chrome-stable --version` for the Phase 0
   results.

Use `sudo` only for this install. Nothing else in the plan needs root: the
program, the launchers and every app's data live in the owner's home folder.

## How the program works today

For orientation. Read the files themselves for detail.

- [web_to_app/store.py](web_to_app/store.py): where apps live on disk; the
  `WebApp` dataclass; `desktop_entry()` writes the `.desktop` file with
  `Exec=<launcher> run <slug>` and `StartupWMClass=io.github.orhunakkan.WebToApp.<slug>`;
  `save_app`, `delete_app`, pinning to the dock; `read_state`/`write_state`
  (used only by the runner); `site_of` (used by fetch.py); `same_site` (used
  only by the runner).
- [web_to_app/runner.py](web_to_app/runner.py): the GTK 3 + WebKit2 window.
  It sets the app ID to `io.github.orhunakkan.WebToApp.<slug>` so GNOME matches
  the window to its launcher.
- [web_to_app/cli.py](web_to_app/cli.py): `run`, `list`, `refresh`,
  `unregister`. `refresh` rewrites every launcher, and the installer calls it.
- [web_to_app/manager.py](web_to_app/manager.py): the GTK 4 / libadwaita
  window (list of apps, editor dialog). Opens apps with
  `Gio.DesktopAppInfo.launch`.
- [install.sh](install.sh): checks dependencies, copies the program to
  `~/.local/share/web-to-app/program`, then runs `web-to-app refresh`.
- [tests/test_web_to_app.py](tests/test_web_to_app.py): run with
  `python3 -m unittest` from the repo root.

The owner has five apps today, all of which will be switched over:

| slug | url |
| --- | --- |
| folio | `https://agenticlibrary.app/` |
| github | `https://github.com/` |
| linkedin | `https://www.linkedin.com/` |
| teams | `https://teams.live.com/v2/` |
| whatsapp | `https://web.whatsapp.com/` |

## Target design

### Launching

`web-to-app run <slug>`:

1. Loads the app. If it isn't found, it prints an error and exits 1, as it
   does today.
2. Runs `store.migrate_from_webkit(app)` (see Migration).
3. Finds Chrome with `browser.find_chrome()`. If Chrome isn't there, it prints
   `Google Chrome isn't installed; web apps need it.` to stderr and opens the
   Web to App window instead (`manager.run()`), where a banner explains the
   problem.
4. Creates the profile folder and the cache folder, then calls
   `os.execv(chrome, browser.chrome_args(chrome, app))`.

`browser.chrome_args(chrome, app)` returns exactly this, in this order:

```text
<chrome>
--app=<app.url>
--user-data-dir=<app.profile_dir>
--disk-cache-dir=<app.cache_dir>
--class=<app.app_id>
--no-first-run
--no-default-browser-check
```

Add `--ozone-platform=x11` at the end **only if** Phase 0 ends at rule R3.

### Data on disk

| Path | What | Change |
| --- | --- | --- |
| `~/.local/share/web-to-app/apps/<slug>/app.json` | name, address, icon settings | unchanged |
| `~/.local/share/web-to-app/apps/<slug>/source.png` | picture the icon is made from | unchanged |
| `~/.local/share/web-to-app/apps/<slug>/icon-<hash>.png` | finished icon | unchanged |
| `~/.local/share/web-to-app/apps/<slug>/chrome/` | the app's Chrome profile (sign-ins, site data, permissions, window size) | **new**, `WebApp.profile_dir` |
| `~/.cache/web-to-app/<slug>/` | Chrome's disk cache | same path, now used by Chrome |
| `~/.local/share/web-to-app/apps/<slug>/web/` | WebKit data | **removed** |
| `~/.local/share/web-to-app/apps/<slug>/state.json` | WebKit window size and zoom | **removed** |

### Window ID and the dock

GNOME puts the right icon in the dock only when the window's reported ID
equals the launcher's `StartupWMClass` (or the launcher's file name). A new
function, `store.window_class(app) -> str`, returns the value to write as
`StartupWMClass`. How it computes that value depends on Phase 0:

- R1: it returns `app.app_id`.
- R2: it returns Chrome's ID, derived from the URL.

Everything else calls `window_class()` and doesn't need to know which.

Two apps must never have the same `window_class`, or GNOME merges them under
one icon. Under R1 that can't happen. Under R2 two apps with the same host
and path would clash. The editor refuses to save in that case (see Manager).

### Migration of existing apps

`store.migrate_from_webkit(app) -> bool` does the following when
`app.dir / "web"` exists:

- deletes `app.dir / "web"`;
- deletes `app.dir / "state.json"`;
- deletes `app.cache_dir`;
- returns `True`.

Otherwise it does nothing and returns `False`. Running it more than once is
safe.

It is called:

- in `cli` `refresh`, for every app, before rewriting its launcher. The
  installer calls `refresh`, so installing switches every app over.
- in `cli` `run`, before Chrome starts. This catches a `web/` folder recreated
  by a WebKit window that was still open during the install.

### Manager window

- **Chrome-missing banner:** an `Adw.Banner` at the top of the main window
  with the title "Web apps open in Google Chrome, which isn't installed." and
  the button "Get Chrome". The button opens `https://www.google.com/chrome/`
  with `Gtk.UriLauncher`. The banner is shown when
  `browser.find_chrome() is None`. Check this in `MainWindow.refresh()` and
  every time the window becomes active (`notify::is-active`), so it disappears
  once Chrome is installed.
- **Clash check when saving:** in `EditorDialog._on_save`, after the URL is
  normalized and before anything is written, build the candidate app with the
  slug it would get. If any other app (any slug except `self.app.slug` when
  editing) has the same `window_class`:
  - add the `error` CSS class to the address row;
  - show the toast `“<other app name>” already opens this address. Use a different address.`;
  - don't save.
- The delete dialog text ("Its launcher, icon and saved sign-ins are
  deleted…") stays as it is; it's still true.
- Nothing else in the manager changes. The Open button and the "Open" toast
  still use `Gio.DesktopAppInfo.launch`.

### Installer

- Remove the WebKit check and `gir1.2-webkit2-4.1` from the printed `apt`
  line.
- Add a Chrome check that uses the same code the program uses:
  `python3 -c "import sys; sys.path.insert(0, '$ROOT'); from web_to_app import browser; sys.exit(browser.find_chrome() is None)"`.
  If Chrome is missing, exit 1. Print the message below in addition to any
  apt line, because Chrome isn't in Ubuntu's archive:

  ```text
  Google Chrome is missing. Web apps open in it. Install it with:
    wget -O ~/Downloads/google-chrome.deb https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb
    sudo apt install ~/Downloads/google-chrome.deb
  ```

- Before copying files, refuse to install while an old WebKit web app is
  running. Check with `pgrep -f "bin/web-to-app run "`; after this change,
  `run` turns into Chrome, so only old WebKit windows match. If any match,
  print `Close your open web apps first, then run ./install.sh again.` and
  exit 1.
- `--uninstall` stays as it is.

## Work plan

Work on a new branch `switch-to-chrome` made from `main`. Make one commit per
phase, using the repo's commit style: a plain imperative subject line, a body
saying what changed and why, and the `Co-Authored-By` trailer. Don't push or
merge. After each phase, run `python3 -m unittest`; it must pass before you
commit.

### Phase 0: Measure Chrome's window ID (no code changes)

This settles D6. Use the scratchpad directory for every temporary file.

**Step 0.1: Wayland, ID from a plain launch.** For each of these URLs:
`https://web.whatsapp.com/`, `https://teams.live.com/v2/`,
`https://github.com/`, `https://github.com/orhunakkan` and
`http://localhost:8765/a/b?x=1` (nothing needs to be listening; the window
opens anyway):

```sh
P=$SCRATCH/spike/$N   # a new, empty folder for each run
timeout 15 env WAYLAND_DEBUG=1 google-chrome-stable --app="$URL" \
  --user-data-dir="$P" --class=io.github.orhunakkan.WebToApp.spike \
  --no-first-run --no-default-browser-check 2>"$P.log"
grep -o 'set_app_id([^)]*)' "$P.log" | sort -u
```

Record every `set_app_id` value for each URL. The browser process may set
several (for example a hidden window first). The one that matters is on the
`xdg_toplevel` of the visible app window.

**Step 0.2: decide.**

- **R1:** the app window's `set_app_id` is `io.github.orhunakkan.WebToApp.spike`,
  meaning `--class` is honoured. Then `window_class(app) = app.app_id` and
  launchers don't change from today.
- **R2:** it is a per-URL value such as `chrome-web.whatsapp.com__-Default`.
  Then write `window_class(app)` to reproduce the measured value from
  `app.url`. Working hypothesis, from Chromium's source and from launchers
  seen in the wild:

  ```text
  "chrome-" + hostname + "_" + path.replace("/", "_") + "-Default"
  ```

  Here `hostname` is lowercase without the port, `path` is the URL path
  without the query or fragment, and `Default` is the profile folder name.
  This predicts `chrome-web.whatsapp.com__-Default` and
  `chrome-github.com__orhunakkan-Default`. The measured values win over the
  hypothesis. Every URL measured in step 0.1 becomes a row in the test for
  `window_class`.
- **R3:** the app window's ID is the same for every URL (for example
  `google-chrome`), so the dock can't tell apps apart on Wayland. Repeat step
  0.1 with `--ozone-platform=x11` added. Find the window with
  `xwininfo -root -tree | grep -i <part of the page title>`, then read
  `xprop -id <id> WM_CLASS`.
  - If the class (the second string) is `io.github.orhunakkan.WebToApp.spike`,
    use R1's `window_class` and add `--ozone-platform=x11` to `chrome_args`.
  - If it is per-URL, use R2's approach with the X11 values and add
    `--ozone-platform=x11`.
- **R4:** none of the above gives a different ID per app. **Stop.** Report
  the measurements to the owner and change nothing.

**Step 0.3: confirm in the real dock (the owner looks).**

1. Write `~/.local/share/applications/io.github.orhunakkan.WebToApp.spike.desktop`
   with:
   - `Exec` set to the step 0.1 command for WhatsApp (without `WAYLAND_DEBUG`
     or `timeout`);
   - `Icon=` the full path of the whatsapp app's current `icon-*.png`;
   - `StartupWMClass=` the value chosen in step 0.2;
   - `StartupNotify=true`.
2. Launch it with `gtk-launch io.github.orhunakkan.WebToApp.spike`.
3. Ask the owner two questions:
   1. Does the dock show the WhatsApp icon for this window, not Chrome's icon?
   2. Does the loading spinner on the icon stop within about 10 seconds?

Then act on the answers:

- If question 1 is no, stop and report.
- If question 2 is no, the launchers will use `StartupNotify=false`. Record
  that.

Afterwards, close the window and delete the spike `.desktop` file and the
spike folders.

**Step 0.4: record the results.** Add a section "Phase 0 results" at the end
of this file containing:

- the Chrome version tested;
- the raw `set_app_id` values for each URL;
- the rule chosen (R1, R2 or R3);
- the final `window_class` formula;
- the `StartupNotify` value;
- whether `--ozone-platform=x11` is used.

Commit this file alone.

### Phase 1: `web_to_app/browser.py` (new)

- `CHROME_CANDIDATES = ("google-chrome-stable", "google-chrome", "/opt/google/chrome/google-chrome")`
- `find_chrome() -> str | None`: for each candidate, look up bare names with
  `shutil.which` and use paths as given. Return the first one that is an
  executable file. Otherwise return `None`.
- `chrome_args(chrome: str, app: store.WebApp) -> list[str]`: exactly the list
  under "Launching", including `--ozone-platform=x11` only if Phase 0 chose
  it.
- A module docstring explaining why each flag is there. It should also give
  the Phase 0 finding in one or two sentences, so a future reader knows why
  `StartupWMClass` has the value it has.

Tests (new `Browser` test class):

- `find_chrome` returns the first executable candidate. Patch `shutil.which`,
  and for the `/opt` path use a temporary executable file by patching
  `CHROME_CANDIDATES`.
- `find_chrome` returns `None` when no candidate exists.
- `chrome_args` returns exactly the expected list for a sample app, with
  paths under the test's `XDG_*` folders. This includes a URL with `%`,
  spaces in the folder path, and a query string, all passed through
  unchanged; it's an argv list, so no quoting is involved.

### Phase 2: `store.py`

- Add `WebApp.profile_dir` (`self.dir / "chrome"`).
- Remove `WebApp.web_data_dir` and `WebApp.state_path`, `read_state`,
  `write_state` and `same_site`. Keep `site_of`, which `fetch.py` uses.
- Add `window_class(app)` as decided in Phase 0.
- In `desktop_entry`, set `StartupWMClass=` to `window_class(app)`, and
  `StartupNotify=` as decided in Phase 0. `Exec` stays
  `<launcher> run <slug>`.
- Add `migrate_from_webkit(app)` as specified.
- `delete_app` already removes `app.dir`, which now contains the profile, and
  `app.cache_dir`. Make no change beyond confirming it with a test.
- Update the module docstring: describe the new layout, and explain that the
  window's ID comes from Chrome and the launcher's `StartupWMClass` is set to
  match it.

Tests:

- Update `DesktopFile.test_entry_matches_app_id_and_parses`:
  `StartupWMClass` equals `window_class(app)`, and `StartupNotify` has the
  Phase 0 value.
- A `window_class` table test with every URL measured in Phase 0. Under R1,
  assert that it equals `app.app_id` for a few slugs.
- `migrate_from_webkit`:
  - with `web/`, `state.json` and a cache folder present, it removes all
    three, keeps `app.json`, `source.png`, the icon file and the `chrome/`
    folder, and returns `True`;
  - a second call returns `False`;
  - an app without `web/` is left alone.
- `delete_app` removes `profile_dir` and `cache_dir`.
- Remove `SaveLoadDelete.test_state`. Replace `RunnerHelpers` with a
  `SiteOf` test keeping the two `site_of` assertions.

### Phase 3: launching through Chrome; delete the WebKit window

- `cli.py`:
  - `run <slug>` follows "Launching" exactly. Put the logic in
    `browser.launch(slug) -> int`, which only returns on failure; `cli` calls
    it.
  - `refresh` calls `migrate_from_webkit` for each app before
    `write_desktop_file`.
  - Update the usage text: `run <app>` becomes "start a web app in Google
    Chrome (what its launcher runs)".
- Delete `web_to_app/runner.py`. Confirm that nothing imports it:
  `grep -rn runner web_to_app tests` must find nothing.
- Make sure `run` doesn't import `gi` unless Chrome is missing, so a launch
  stays fast.

Tests:

- With `os.execv` patched, `browser.launch` execs Chrome with `chrome_args`,
  runs the migration first, and creates `profile_dir` and `cache_dir`.
- With `find_chrome` returning `None` and `manager.run` patched, `launch`
  calls `manager.run`.
- An unknown slug returns 1.
- `cli.main(["refresh"])` migrates and rewrites launchers. Use `TempHome`.

### Phase 4: manager

- Add the Chrome-missing banner and the clash check exactly as specified under
  "Manager window".
- Manual check:
  1. Start the manager with `find_chrome` patched to return `None`:
     `python3 -c "from unittest import mock; import sys; sys.path.insert(0, '.'); from web_to_app import browser, manager; mock.patch.object(browser, 'find_chrome', return_value=None).start(); manager.run()"`.
  2. The banner shows, and "Get Chrome" opens the page.
  3. Start the manager normally: there is no banner.
- Clash check by hand:
  - **Under R2:** try to create a second app for `https://github.com/`; it is
    refused with the toast. Editing the existing github app and saving
    without changes still works.
  - **Under R1:** the check never fires; confirm that a second
    `https://github.com/` app can be created, then delete it.

### Phase 5: installer

Make the `install.sh` changes exactly as specified under "Installer".

Verify with:

```sh
sh -n install.sh
```

Also read through the missing-Chrome branch, because Chrome is installed and
can't be hidden from the check.

### Phase 6: README and version

- Set `__version__ = "2.0.0"` in [web_to_app/__init__.py](web_to_app/__init__.py).
- README changes:
  - **Intro:** each web app opens in its own Google Chrome app window with its
    own dock icon.
  - **Features:** the "own sign-ins" bullet now says each app has its own
    Chrome profile.
  - **Requirements:** replace the `gir1.2-webkit2-4.1` row with "Google Chrome
    (`google-chrome-stable`) | the web app windows", and add the two install
    commands from the installer's missing-Chrome message (the `~/Downloads`
    version, written for people, not for the agent). Remove "Everything it uses ships with a
    standard Ubuntu desktop".
  - **What a web app can do:** rewrite this section from what you observe in
    Chrome's app window in Phase 7. Describe only behaviour you checked.
    Cover:
    - the window menu;
    - which keyboard shortcuts work;
    - where links that leave the site open: a Chrome window that uses that
      app's profile, not the default browser;
    - downloads;
    - how permissions are asked for and remembered;
    - that the window size is remembered.
  - **Where things are kept:** the new layout table from this plan.
  - **Command line:** the new `run` wording.
  - **How it works:** replace the WebKit paragraph:
    - the launcher runs `web-to-app run <app>`, which starts Chrome in app mode
      with the app's own profile;
    - explain how the launcher's `StartupWMClass` matches Chrome's window ID,
      in the Phase 0 terms.
  - **Troubleshooting:**
    - remove the WebKit "browser isn't supported" entry;
    - add "The dock shows Chrome's icon instead of the app's": run
      `web-to-app refresh`; if it persists after a Chrome update, Chrome may
      have changed how it names app windows (see the Phase 0 results);
    - add "Web to App says Chrome isn't installed", with the install
      commands;
    - add "Updating from 1.x signs you out": the WebKit sign-ins can't be
      moved to Chrome, so sign in once per app.
  - **Uninstall:** add that Chrome itself is not removed.
- The screenshots in `docs/` show the manager, which doesn't change. Leave
  them.

### Phase 7: switch the real apps over and verify end to end

This runs on the owner's real setup.

1. Tell the owner that installing deletes the WebKit sign-ins of all five
   apps, which they already approved (D4). Ask them to close every open web
   app.
2. Run `./install.sh` and confirm it succeeds. Then confirm the following for
   every app:
   - `apps/<slug>/web/` and `state.json` are gone, and
     `~/.cache/web-to-app/<slug>` is gone or empty;
   - `app.json` and the icon files are untouched;
   - every launcher's `StartupWMClass` equals `window_class(app)`.
3. Open each of the five apps from the dock or the app grid, then:
   - confirm with the owner that each shows its own icon in the dock, not
     Chrome's;
   - open `github` and `whatsapp` at the same time and confirm they are two
     separate dock icons;
   - confirm that `apps/<slug>/chrome/` now exists for each.
4. Site checks, with the owner:
   - WhatsApp Web shows its QR code or the chat list;
   - Teams loads to its sign-in page or app with no "browser not supported"
     message;
   - in any app, a link to another site opens and the app window stays.
5. Create a new app from the manager (for example `https://calendar.google.com/`),
   open it, and confirm its dock icon. Then delete it, and confirm its folder,
   its cache and its launcher are gone.
6. `python3 -m unittest` passes. `git status` shows only the intended
   changes.
7. Write the README's "What a web app can do" section from steps 3 to 5,
   then commit.
8. Report to the owner:
   - the Phase 0 rule chosen;
   - the checks above and their results;
   - anything that didn't behave as this plan expected.

## When to stop and ask the owner

- Chrome can't be installed (see "Before you start").
- Phase 0 ends at R4, or the owner says the dock shows the wrong icon in step
  0.3 or in Phase 7.
- Anything would delete data other than what D4 covers: the `web/` folders,
  `state.json` files and caches of WebKit apps.

## Out of scope

- Other browsers, Snap or Flatpak Chrome, and a browser setting in the UI.
- A shared profile with the owner's everyday Chrome.
- Moving WebKit sign-ins or cookies into Chrome.
- Rebuilding the old WebKit window's menu or link rules. Chrome's app window
  replaces them.
- X11 sessions (see D7).
- Pushing the branch or opening a pull request.

## Phase 0 results

Measured on 2026-12-10, Ubuntu 26.04.1 LTS, GNOME Wayland session.

**Chrome tested:** `Google Chrome 159.0.8154.58` (`google-chrome-stable` from
Google's `.deb`).

**Raw `set_app_id` values** (step 0.1, every run with
`--class=io.github.orhunakkan.WebToApp.spike`; each run set exactly one ID):

| URL | `set_app_id` |
| --- | --- |
| `https://web.whatsapp.com/` | `chrome-web.whatsapp.com__-Default` |
| `https://teams.live.com/v2/` | `chrome-teams.live.com__v2_-Default` |
| `https://github.com/` | `chrome-github.com__-Default` |
| `https://github.com/orhunakkan` | `chrome-github.com__orhunakkan-Default` |
| `http://localhost:8765/a/b?x=1` | `chrome-localhost__a_b-Default` |
| `https://agenticlibrary.app/` | `chrome-agenticlibrary.app__-Default` |
| `https://www.linkedin.com/` | `chrome-www.linkedin.com__-Default` |

Extra runs to pin down how Chrome treats unusual characters:

| URL | `set_app_id` |
| --- | --- |
| `https://Example.COM:8443/A%20b/c~d.e:f/#frag` | `chrome-example.com__A%20b_c~d.e_f_-Default` |
| `https://example.com:443/` | `chrome-example.com__-Default` |
| `https://example.com/p#x/y` | `chrome-example.com__p-Default` |
| `https://example.com/a*b?c` | `chrome-example.com__a_b-Default` |
| `https://example.com/a&b=c,d;e!f@g$h+i'j(k)l` | `chrome-example.com__a&b=c,d;e!f@g$h+i'j(k)l-Default` |
| `https://example.com/a"b<c>d\|e\f` | `chrome-example.com__a%22b%3Cc%3Ed%7Ce_f-Default` |
| ``https://example.com/a`b{c}d^e[f]g`` | `chrome-example.com__a%60b%7Bc%7Dd%5Ee[f]g-Default` |
| `https://example.com/__x__/` | `chrome-example.com____x___-Default` |
| `https://example.com/%7e%41` | `chrome-example.com__%7e%41-Default` |
| `https://example.com/caf%C3%A9?q=%C3%A9` | `chrome-example.com__caf%C3%A9-Default` |
| `https://xn--bcher-kva.example/` | `chrome-xn--bcher-kva.example__-Default` |
| `https://example.com/é` (raw non-ASCII) | `io.github.orhunakkan.WebToApp.spike`: **not app mode**, a normal "New Tab" window |
| `https://bücher.example/` (raw non-ASCII) | `io.github.orhunakkan.WebToApp.spike`: **not app mode** |

So Chrome canonicalizes the URL first (lowercase host, port dropped, `\`
becomes `/`, the characters ``space " < > ` { } ^ |`` and non-ASCII are
percent-encoded, existing `%xx` escapes are kept as written), then builds the
name from the host and path only, turning `/`, `:` and `*` into `_`. Chrome
refuses app mode for a raw non-ASCII host or path, so `normalize_url` now
stores URLs in ASCII (IDNA host, percent-encoded path, query and fragment).

**Rule chosen:** R2. `--class` is ignored on Wayland; the ID is per URL.

**`window_class` formula:**

```text
path = urlsplit(url).path with "\" replaced by "/", or "/" if empty
path = percent-encode path, keeping  A-Z a-z 0-9 - . _ ~ / % ! $ & ' ( ) * + , ; = : @ [ ]
name = lowercase hostname (no port) + "_" + path
name = name with each of  / : *  replaced by "_"
window_class = "chrome-" + name + "-Default"
```

`Default` is the profile folder Chrome creates in a fresh `--user-data-dir`.

**Dock check (step 0.3):** the owner confirmed the dock showed the WhatsApp
icon, not Chrome's, and that the launch spinner stopped within about 10
seconds.

**`StartupNotify`:** `true`.

**`--ozone-platform=x11`:** not used.
