# FluxTuner Smoke Test

This document provides a lightweight validation checklist before merging, tagging or preparing a release.

The goal is not to replace automated tests, but to quickly verify that the main user workflows still work across Linux and macOS.

---

# 1. Environment

## From source checkout

```bash
git status
python --version
python -m compileall fluxtuner tests
```

Expected:

- repository is on the expected branch
- no unexpected local changes
- Python version is supported
- `compileall` completes without errors
- Web JavaScript modules pass syntax checks when Web changes are included

---

# 2. Install / editable mode

```bash
python -m venv .venv
source .venv/bin/activate

python -m pip install --upgrade pip
python -m pip install -e .
```

Expected:

- install completes successfully
- dependencies are installed
- `python -m fluxtuner` can be launched from the repository

---

# 3. Player backend detection

```bash
python -m fluxtuner --list-players
```

Expected behavior:

- all four supported backends are listed: `mpv`, `ffplay`, `mpg123` and
  `ogg123`;
- each backend is reported as available or missing;
- the automatically selected available backend is marked;
- capability and installation hints remain readable.

Any subset may be available locally, but at least one backend is required for
manual playback tests.

If no backend is available, install one of:

- `mpv`
- `ffmpeg` / `ffplay`
- `mpg123`
- `vorbis-tools` / `ogg123`

---

# 4. Backend factory validation

```bash
python - <<'PY'
from fluxtuner.players import available_players, selected_player_name, create_player

print("Available:", available_players())
print("Selected:", selected_player_name())
print("Class:", type(create_player()).__name__)
PY
```

Expected:

- available backend list is shown
- selected backend matches priority order
- player instance is created without errors

---

# 5. TUI launch

```bash
python -m fluxtuner
```

Expected:

- TUI opens
- station search works
- country filter works
- minimum bitrate filter works
- playback starts with selected station
- playback stops cleanly
- if `ffmpeg` is available, `R` starts/stops recording of the selected station
- recording continues when playback starts, stops or changes station
- the completed `.mka` is playable and has approximately the requested wall-clock duration
- data usage updates while streaming

Optional explicit backend tests:

```bash
python -m fluxtuner --player mpv
python -m fluxtuner --player ffplay
```

---

# 6. GUI launch

```bash
python -m fluxtuner --gui
```

Expected:

- GTK window opens
- search results are readable
- responsive layout keeps playback controls visible
- backend is displayed in the side panel
- playback starts with selected station
- playback stops cleanly
- if `ffmpeg` is available, Record / Stop recording records the selected station
- recording continues independently while playback starts, stops or changes station
- with a compatible StatusNotifierWatcher, closing the window hides GTK and keeps playback and recording running
- restoring the window from the tray returns to the same application state
- actual Quit finalizes an active recording and stops playback cleanly
- without a compatible tray watcher, closing the window performs the traditional application shutdown
- data usage updates while streaming
- favorites controls work
- saved playlists appear prominently in the sidebar with station counts
- playlists can be created; blank and duplicate names remain editable
- Add to playlist targets the clicked station without changing selection
- removing membership and confirming playlist deletion preserve favorites
- canceling creation, addition or deletion does not apply the operation
- favorite tag filters remain available under the collapsed Filter favorites section

## GTK Storage preferences (1.5.1)

- Open **Preferences → Storage** and verify independent recording and
  ripping destinations.
- Select custom directories and confirm both persist after reopening.
- Use **Open folder** and verify the effective directory opens correctly.
- Use **Restore default** independently for both destinations.
- Confirm a new recording uses the configured recording directory.
- With Brynse installed, verify that a new ripping job captures its
  configured destination without redirecting active jobs.
- Test document-portal paths with an isolated Flatpak installation.
  Successful portal tests alone do not establish Brynse availability.
- Verify missing directories or desktop-launch failures do not crash GTK.

Optional explicit backend tests:

```bash
python -m fluxtuner --gui --player mpv
python -m fluxtuner --gui --player ffplay
```

---

## Optional Brynse track ripping

Install the pinned optional dependency with
`python -m pip install -r requirements-brynse.txt` in the intended environment
and ensure FFmpeg is available. Use isolated application data/config/cache
locations for the smoke run.

- After the availability probe completes, right-click station B while station A
  is selected; `Rip tracks` must target B and preserve the selection.
- Confirm `Stop ripping` belongs only to the active station/profile.
- Allow metadata transitions and verify finalized tracks under
  `<data_directory>/rips/profile-<id>/<uuid.hex>/`; listen to saved files.
- Request stop and verify the final status, saved files and eventual return of
  the start action. An incomplete title must not count as a finalized track.
- Exercise a station failure and verify a visible error and subsequent retry.
- Exercise actual window close during a job and confirm responsive shutdown
  that waits for both workers. On Linux with a compatible tray, distinguish
  hide-on-close from explicit tray `Quit`, which must wait for worker cleanup.
- Without the optional capability, GTK must remain usable and omit `Rip tracks`.

These are validation steps, not a statement that every platform has passed.
See [the integration validation record](docs/brynse-integration.md) for evidence
and remaining Linux/Flatpak checks.

---

## Local MP3 library (v1.10.0)

Use a trusted directory of finalized synthetic MP3s. In GTK open Library →
Local audio library; in TUI use Ctrl+L. With mpv 0.37 or newer, verify
selection, refresh, queue progression, pause/resume, seek, shuffle, repeat,
Previous/Next and transition back to radio. Verify stop and shared volume;
TUI controls remain available across views, GTK local transport is shown
while its library window is open. Do not select active recording files.

For authenticated Web, use a temporary instance and My Library → Local music.
Select synthetic MP3s, exercise the same transport, navigation and radio
transitions, and confirm the external-stream action is hidden for local
playback. Logout and reload clear local selection and playback; no filenames,
file bytes, radio history or ICY requests should be sent for local playback.
Verify transient rejection at EOF retains the next track in pause; test
with a controlled synthetic rejection, not on production. See
[release validation](docs/release-validation-1.10.0.md) for prior evidence.

---

# 7. Recording persistence

After a short TUI or GTK recording, inspect the latest recording row:

```bash
sqlite3 ~/.local/share/fluxtuner/fluxtuner.db \
  'SELECT id, profile_id, station_name, duration_seconds, file_size, status, file_path
   FROM recordings
   ORDER BY id DESC
   LIMIT 1;'
```

Expected:

- `status` is `completed`
- `duration_seconds` is close to the measured wall-clock recording time
- `file_size` is greater than zero
- `file_path` points inside the FluxTuner data directory

Inspect the media file with:

```bash
ffprobe -v error \
  -show_entries format=start_time,duration,size \
  -show_entries stream=codec_name,start_time,duration \
  -of default=noprint_wrappers=1 \
  /path/to/recording.mka
```

Expected:

- the file is a valid Matroska audio recording
- stream copy preserves the source codec
- media duration is reasonably close to the requested recording duration
- a live/HLS source is not recorded substantially faster than wall clock

---

# 8. Live metadata

Run a known stream that exposes ICY metadata.

Example validation helper:

```bash
python - <<'PY'
from fluxtuner.core.stream_metadata import fetch_stream_metadata

url = "https://playerservices.streamtheworld.com/api/livestream-redirect/977_HITS.mp3"
print(fetch_stream_metadata(url))
PY
```

Expected example:

```python
{
    "raw": "Artist - Track",
    "artist": "Artist",
    "title": "Track",
    "source": "icy",
}
```

Notes:

- many stations do not expose ICY metadata
- returning `None` is valid for streams without metadata
- GUI should keep Artist / Track as `—` when metadata is unavailable

---

# 9. Web/server mode

Use an isolated data directory so the smoke test does not touch your regular
FluxTuner library:

```bash
FLUXTUNER_DATA_DIR=/tmp/fluxtuner-web-smoke \
FLUXTUNER_WEB_SECURE_COOKIES=false \
fluxtuner-web --host 127.0.0.1 --port 8080 --reload
```

Open:

```text
http://127.0.0.1:8080
```

Expected first-run flow:

- setup screen is shown when no administrator exists
- first administrator can be created
- login succeeds with the new administrator
- dashboard loads after login
- search works from the dashboard quick action and from the top navigation
- playback starts in the browser
- browser player `Pause`, `Resume`, `Stop` and failed-stream `Retry` states are coherent
- pausing browser playback releases the live stream and resuming starts playback normally
- long overflowing track titles stop scrolling after the bounded animation and
  do not animate while playback is paused or in an error state
- changing from one overflowing track title to another restarts the bounded
  animation for the new metadata
- after pausing releases the browser audio source, late `pause`, `waiting` or
  `error` lifecycle events do not move the player away from the paused state
- Android lock-screen/status-bar media controls show station metadata and artwork after playback starts
- iOS media controls show station metadata after the browser hands playback to the system
- on a real iPhone/WebKit session, sustained playback and pause/resume do not
  reproduce the previous excessive persistent rendering/resource usage
- favorites, history and playlists are accessible only after login

Account request and admin user flow:

- log out
- open Request access
- submit a new username/password
- the request is created as pending and does not log in automatically
- logging in with the pending account shows `Account pending approval.`
- log back in as admin
- pending user appears in Admin
- approving the user allows login
- rejected or deactivated users cannot log in
- an approved user receives recovery codes when required
- authenticated recovery-code regeneration invalidates the previous code set
- password recovery with a valid recovery code changes the password, revokes
  existing sessions and returns a rotated recovery-code set
- an invalid recovery code does not reveal whether an account exists
- user deletion is available only from the Admin danger zone
- cancelling or mistyping the delete confirmation keeps the user intact
- deleting a non-current test user removes the user from Admin and does not
  affect the current administrator session

Dashboard/privacy checks:

- normal users see only their own favorites, playlists and history metrics
- normal users do not see Admin navigation or global user metrics
- administrators see Admin, server/user metrics and pending request counts

UI checks:

- desktop and mobile layouts are readable
- light and dark themes have sufficient contrast
- Search navigation resets stale Favorites/History/Playlist results
- Request access uses the modal flow and does not crowd the login form
- public stats expose aggregate platform counts and eligible station metadata,
  not individual account identities or personal history; sparse rankings use
  clearly labelled discovery alternatives
- weekly activity is suppressed below three distinct participating accounts
- disabling community participation removes retained public listening contributions,
  preserves private history and prevents new contributions; re-enabling does not
  restore past contributions
- automatic catalog rankings remain disabled unless separately activated
- Admin Player debug can be enabled on the current browser, clearly separates
  current snapshot from recent events, remains responsive on mobile, exports logs,
  and can be disabled again without affecting playback

---

# 10. macOS GTK notes

Install dependencies:

```bash
brew install gtk4 pygobject3 mpv ffmpeg
```

If using a virtual environment, confirm `python` points to the venv:

```bash
which python
```

Expected:

```text
/path/to/project/.venv/bin/python
```

If your shell aliases `python`, disable it for the current shell:

```bash
unalias python
```

If PyGObject is not visible from the venv:

```bash
PYGOBJECT_SITE_PACKAGES="$(dirname "$(find "$(brew --prefix)" -path "*/site-packages/gi/__init__.py" 2>/dev/null | head -n 1)")"
PYTHONPATH="$PYGOBJECT_SITE_PACKAGES" python -m fluxtuner --gui
```

On Apple Silicon this often resolves to:

```bash
PYTHONPATH=/opt/homebrew/lib/python3.14/site-packages \
python -m fluxtuner --gui
```

---

# 11. Linux notes

## CRUX

```bash
sudo prt-get depinst mpv
sudo prt-get depinst ffmpeg
```

## Debian / Ubuntu

```bash
sudo apt install mpv ffmpeg python3-gi gir1.2-gtk-4.0
```

## Arch Linux

```bash
sudo pacman -S mpv ffmpeg python-gobject gtk4
```

## Fedora

```bash
sudo dnf install mpv ffmpeg python3-gobject gtk4
```

---

## Real GTK4/Xvfb appearance smoke (Linux CI parity)

When GTK appearance resources or orchestration change, run this separate
smoke in an environment with GTK4, Xvfb and system PyGObject:

```bash
xvfb-run -a /usr/bin/python3 tests/gtk_xvfb_smoke.py
```

This loads the shared CSS and both palettes, creates and closes a GTK4
window, and does not start audio playback or network services. Verify the
independent `gtk-smoke` CI job is green on the release PR.

# 12. Documentation checks

```bash
python -m fluxtuner --help
python -m fluxtuner --version
python -m fluxtuner --list-players
python -m fluxtuner --list-themes
```

Expected:

- help output is readable
- version matches `pyproject.toml`
- player and theme diagnostics are correct

Review visually:

- `README.md`
- `CHANGELOG.md`
- `docs/architecture.md`, including Mermaid diagrams
- `docs/refactor-roadmap.md`
- screenshots render correctly on GitHub

---

# 13. Pre-commit checklist

Before committing:

```bash
git diff
python -m compileall fluxtuner tests
node --check fluxtuner/web/static/app.js
node --check fluxtuner/web/static/js/*.js
python -m fluxtuner --list-players
```

Recommended manual checks:

- TUI launches
- GUI launches
- playback starts
- playback stops
- closing GUI stops playback
- no obvious tracebacks
- no unreadable UI text
- README renders correctly on GitHub

---

## FluxTuner Web v1.4.1 — library acceptance

Run the following checks in a real desktop browser and at a narrow
mobile viewport after installing or deploying the release:

- Verify that My library contains Favorites, Playlists, My stations,
  Remote catalogs and History.
- Verify Import stations accepts a valid local M3U/PLS file and an
  HTTP/HTTPS collection URL with preview before saving.
- Confirm imported stations appear in Favorites and their selected
  destination playlist.
- Add a manual station and verify it appears in My stations.
- Subscribe to a remote catalog, open Remote catalogs and select
  Browse stations.
- Verify subscribed stations are visible and can be played without
  requiring a bulk import into Favorites.
- Check updates, review changes and confirm or cancel; verify the
  committed snapshot is retained on failure or cancellation.
- Unsubscribe and verify independently saved favorites and
  playlists remain intact.
- Exercise Back, Forward, reload and authorized deep-link restoration
  without interrupting normal browser playback.
- Confirm that logout prevents access to protected library views.
- Verify mobile drawer, keyboard focus, light/dark themes and
  recovery-code dialogs.
- Check that the favicon uses the official application artwork.
- After a container replacement, check health, persistence,
  HTTPS session behavior and freshly loaded JavaScript assets.


# 14. Suggested release smoke test

Before a release candidate, run the canonical gate and smoke-test the
generated wheel rather than only the source checkout:

```bash
make gate
rm -rf build dist *.egg-info
python -m build
python -m pip install --force-reinstall dist/*.whl
python - <<'PY'
import fluxtuner.gui.tray
from fluxtuner.gui.tray.linux_sni import LinuxStatusNotifierItem

assert LinuxStatusNotifierItem is not None
print("GTK tray package import OK")
PY
fluxtuner --version
fluxtuner --help
fluxtuner --list-players
fluxtuner --list-themes
```

Then perform the manual interface checks against the installed package:

```bash
fluxtuner
fluxtuner --gui
FLUXTUNER_DATA_DIR=/tmp/fluxtuner-web-smoke FLUXTUNER_WEB_SECURE_COOKIES=false fluxtuner-web --host 127.0.0.1 --port 8080
```

If possible, also test:

```bash
python -m fluxtuner --player mpv
python -m fluxtuner --player ffplay
python -m fluxtuner --gui --player mpv
python -m fluxtuner --gui --player ffplay
```

Expected:

- no crashes
- correct backend selection
- playback works
- GUI tray/close behavior matches watcher availability
- a short TUI/GTK recording finalizes cleanly when `ffmpeg` is available
- metadata appears when available
