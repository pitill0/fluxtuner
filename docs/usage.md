# Usage Guide

This guide covers running and configuring FluxTuner.

## Requirements

See [Installation: Requirements](installation.md#requirements).

## Install player backends

See [Installation: Install player backends](installation.md#install-player-backends).

<a name="crux-linux"></a>
<a name="debian--ubuntu"></a>
<a name="arch-linux"></a>
<a name="fedora"></a>
<a name="macos"></a>

## Run from source

See [Installation: Run from source](installation.md#run-from-source).

## Install with pipx

See [Installation: Install with pipx](installation.md#install-with-pipx).

## Launch modes

FluxTuner provides four user-facing modes that share core services and
library behavior: the Textual TUI, GTK4 GUI, legacy numbered CLI and
browser-based Web/server mode.

```bash
fluxtuner                                      # Textual TUI, default
fluxtuner --gui                                # GTK4 desktop GUI
fluxtuner --cli                                # legacy numbered CLI
fluxtuner-web --host 127.0.0.1 --port 8080    # Web/server mode
```

The Web/server command requires the optional Web dependencies, installed with
`python -m pip install -e ".[web]"` from a source checkout.

Web users can recover access with server-generated recovery codes. Recovery
codes are shown only when issued, can be regenerated from an authenticated
session, and successful recovery rotates the code set and revokes existing
sessions. See [the multi-user guide](multiuser.md) for the complete Web account and recovery
model.

The examples in this guide use the installed `fluxtuner` command. When
working directly from a source checkout, use the equivalent module form:

```bash
python -m fluxtuner
```

Options are identical, so `fluxtuner --doctor` becomes
`python -m fluxtuner --doctor`, for example.

## Player backends

FluxTuner currently supports:

- `mpv`
- `ffplay`
- `mpg123`
- `ogg123`

By default, FluxTuner uses automatic backend detection.

```bash
fluxtuner --player auto
fluxtuner --player mpv
fluxtuner --player ffplay
fluxtuner --player mpg123
fluxtuner --player ogg123
```

List supported and available backends:

```bash
fluxtuner --list-players
fluxtuner --doctor
```

Backend notes:

- `mpv` supports play/stop, live pause, live volume and live mute controls.
- `ffplay` is a broad fallback focused on simple play/stop.
- `mpg123` is a specialized lightweight backend for MP3/MPEG streams.
- `ogg123` is a specialized lightweight backend for Ogg/Vorbis/Opus-style streams, depending on the local `ogg123` build.

## Recording

Local stream recording is available in the Textual TUI and GTK4 desktop GUI when
`ffmpeg` is installed and available in `PATH`.

Recording is independent from playback: FluxTuner records the currently selected
station, which does not need to be playing. Only one recording can be active at a time.

Recordings are saved as Matroska audio (`.mka`) files using FFmpeg stream copy, so the
original audio codec is preserved without transcoding. Files are stored under the
FluxTuner data directory:

```text
~/.local/share/fluxtuner/recordings/
```

The TUI uses `R` to start or stop recording. GTK provides a Record / Stop recording
button.

In GTK, **Preferences → Storage** can override the base directory for
new continuous recordings. Without an override, the existing default is
preserved. Changing this preference does not relocate existing files.

Recording metadata is stored in the FluxTuner SQLite database and scoped
to the active profile. Web/server recording is not included in this release.

## Local audio library (GTK and TUI)

The local audio library plays **MP3 only** using the existing mpv backend in
GTK and the Textual TUI. Use mpv 0.37.0 or newer (0.37.0 and 0.42.0 have been exercised with the
original local playback candidate; other versions are not certified). The
library option is not offered by backends without local playback capability.
The legacy CLI does not offer a local library. Web uses the separate browser-selected library described below.

In GTK, open **Library → Local audio library**, choose a local directory, and
activate a track with a double click or **Play from selected**. The last
successfully scanned directory is remembered per profile. Refresh discovers
new files; there is no background indexing. Discovery is bounded to 10,000
entries and 16 levels; an incomplete scan is reported. The local queue advances
at confirmed EOF. Shuffle includes tracks not yet visited in the current
cycle, including those before the initial selection when enabled mid-session.
Disabling shuffle sorts pending tracks by library order. Repeat all reuses the
current order; repeat one repeats the current track on automatic advance.

In GTK, the main player exposes local transport controls only while the library window
is open. Closing it hides the controls without stopping the queue; reopening
resynchronizes them. Stop or selecting a radio station cancels the local queue.
The existing volume and mute controls remain shared. There may be a short gap
between tracks; gapless playback is not supported. Previous restarts the track
when three seconds or more have elapsed; otherwise it navigates backwards.
An isolated local playback polling timeout is tolerated until the next polling
tick. Two consecutive timed-out polls, a disconnected socket or an exited
backend stop the queue without advancing; playback commands are not retried.

In the TUI, press **Ctrl+L**, enter an absolute directory (or a path starting
with `~`), and select Refresh. Focus a track and press Enter to play from that
track in the current scan order. The library stays in the main results region;
use the radio search, favorites, history or playlists to change views without
stopping audio. Escape focuses the current list. Refresh does not replace the
active queue; the playing track is marked separately from the cursor. `x` or
Space stops the active queue;
selecting a radio station switches back to radio. Volume and mute use the
existing controls. The TUI polls every 1.5 seconds and uses the same queue and
IPC recovery rules as GTK. New radio recordings are disabled during local
playback; an already active independent radio recording can still be stopped.
The bottom player dock, between results and the status line, is shared by radio
and local music. Now Playing, backend/state, volume, mute and Play/Stop stay in
the dock; station information, metadata, data usage and recording stay in the
side panel. Local transport stays visible while a local session is active,
regardless of the current view. Use Prev, Pause/Resume, Next, -10s, Restart,
+10s, Shuffle and Repeat (off/all/one). Tab or Shift+Tab focuses buttons;
Enter activates them. Prev restarts after three seconds, otherwise it navigates
backward. Seek requires a valid reported position and duration. Shuffle and
repeat apply to the active queue and subsequent selections in the same TUI run;
refresh does not change the active queue. Stop or switching to radio hides
local transport. An active radio recording retains its stop button.
The dock uses two navigation rows below 50 columns. For the full TUI layout,
use at least 50 columns × 24 rows or 80 columns × 16 rows (80 × 24 recommended).
Shorter or narrower terminals may clip controls; resize the terminal if needed.
The compact dock also has a 40 × 24 regression case; this does not imply that
all search/filter controls fit in that size.

A finite position between -1 and 0 seconds (mpv decoder preroll after a paused
seek to the start) is displayed as zero in GTK and TUI. Negative durations,
positions at or below -1 second, and non-finite values remain invalid. A local
pause or seek IPC timeout means the command was not confirmed and may still
apply; the next poll reconciles the state. Commands are never retried. Two
very rapid activations of the same Textual button may count as one (the
framework's 200 ms active effect).

Select a directory you trust and only finalized files. Discovery and playback
reject hidden entries and symlinks inside the selected root, and playback is
restricted to regular, nonempty MP3 files. This is **not a security sandbox**
against concurrent hostile filesystem changes; hardlinks and races with writers
are not prevented. In-progress Brynse captures can appear as candidates and
may stop at their current length. Wait for recording to finish or use a
separate directory of completed tracks. No media files are modified or uploaded.

## Local music in Web

Sign in, open **My Library → Local music**, then choose MP3 files or a folder
(if supported by the browser). The files stay on the device: selection is
in-memory, not uploaded, and does not persist across reload or logout. The
first 10,000 selected entries are inspected; hidden or empty entries and
non-MP3 names are excluded. The list is filtered and paged independently of
the queue. Selecting a track plays from that track in the full selected order.

The existing player handles both radio and local audio. Local Pause/Resume
keeps the file and position; EOF advances through the queue and Stop or
selecting a radio station releases the local source and queue. Navigation,
filtering and replacement/clearing of the library do not change the active
queue. If the browser temporarily refuses or interrupts a play request, the
local queue and position are retained in pause; press Play to continue. If
this happens at EOF, the next track stays selected and paused. A media error,
source mismatch or playback timeout stops the queue; select a track to retry.
Local playback does not write radio history or request radio metadata.
The bottom player shows the local timeline, Previous/Next, Shuffle and Repeat
(off/all/one) only while a local source is active. Seek works while paused;
Previous restarts the current track at or after three seconds (or at the first
track), otherwise it selects the previous queue entry. Manual Next follows the
queue even in Repeat One; EOF repeats the current track in that mode. Modes
persist across local selections within the current authenticated session, and
reset on session change. The active library entry is marked by identity, not
by filename, and disappears when its selection is replaced or cleared.
System media Play/Pause/Stop are used where supported. The release candidate
was exercised in Chrome and Firefox on Linux, Safari on macOS and iOS, and
Chrome on Android and iOS (see [release validation](release-validation-1.10.0.md)).
Folder picker and background playback support depend on the browser and OS.
Already-selected files can play while the loaded page loses connectivity;
cold offline reload and persistent file permissions are not supported.

## Track ripping with Brynse in GTK

GTK can use the optional Brynse integration to save individual tracks from
compatible ICY radio streams. This is separate from session recording.

From the source checkout and its selected virtual environment:

```bash
python -m pip install -r requirements-brynse.txt
python -m pip check
python -m fluxtuner --gui
```

FFmpeg must be available in `PATH`. The requirements file pins the tested
Brynse revision; installing the base FluxTuner package alone does not enable
this capability.

Right-click a station row and choose `Rip tracks`. The action uses the clicked
station without changing the current selection. Playback does not need to be
running. Once the background availability check completes, reopen the menu if
the action was initially absent.

Only one ripping job can run at a time. Right-click the same station in the
same profile to request `Stop ripping`. Start remains unavailable until both
the run and stop workers finish. Status messages report progress, failures,
finalized track counts and the output directory.

By default, tracks are saved under
`<data_directory>/rips/profile-<id>/<uuid.hex>/`.
`FLUXTUNER_DATA_DIR` overrides the data directory. GTK **Preferences → Storage**
can configure a custom ripping base while preserving the profile and
operation subdirectories. Active jobs retain their captured destination.
Brynse controls filenames;
FluxTuner does not reorder artist/title text. Ripping results are not stored
in the SQLite recording history.

Local availability does not guarantee that a station is compatible. The
tested Brynse runner requires ICY metadata and MP3 or AAC audio. Native macOS
has been validated; Linux/Flatpak integration and packaging remain pending.

See [the integration contract](brynse-integration.md) for lifecycle,
shutdown behavior, outputs and validation details.

## TUI Themes

List available themes:

```bash
fluxtuner --list-themes
```

Run with a theme:

```bash
fluxtuner --theme nord
```

Save a theme as default:

```bash
fluxtuner --theme nord --save-theme
```

or:

```bash
fluxtuner --save-theme nord
```

Built-in themes:

- `default`
- `nord`
- `dracula`
- `amber`
- `ptmtrx`

## Saved playlists in GTK

The sidebar provides direct access to saved playlists in the current profile.
Each playlist shows its name and visible station count.

- Use **New playlist…** to create an empty list.
- Click a playlist to display its stations.
- Right-click a station and choose **Add to playlist…** to select a destination.
  The action targets the clicked station and preserves the current selection.
- In a playlist, use **Remove from playlist** to remove the clicked station.
- With a playlist open, use **Delete…** and confirm to delete the list.

Adding a station also saves it to the same profile's favorites, matching the
Web behavior. Removing playlist membership or deleting a playlist preserves
favorites. Playlist contents resolve through favorites; removing a favorite
also removes it from the visible playlist contents.

Names cannot be blank, and duplicate names are rejected without closing the
creation dialog. Canceling a dialog does not modify playlist membership.
The picker captures its station and profile when opened. A deleted destination
is rejected instead of recreated.

Custom favorite tags remain available under **Filter favorites**, collapsed
initially. These filters are separate from persistent playlists.

## GTK application menu

The hamburger button in the upper-right corner opens a native GTK4
application menu organized into a **Stations** submenu and direct
application actions.

Under **Stations**:

- **Add station…** saves a personal stream URL to the current profile.
- **Import stations…** imports a local station playlist.
- **Import stations from URL…** imports a remote station playlist.

Directly in the application menu:

- **Preferences…** opens the GTK preferences dialog. The Appearance
  section selects System, Dark or Light; changes apply immediately and
  persist across restarts.
- **About FluxTuner** displays the application icon, installed version and
  a link to the project on GitHub.
- **Quit** exits through the existing application shutdown flow.

The Quit shortcut is Ctrl+Q on Linux and Command+Q on macOS.

## Custom stations in GTK

Open **Stations → Add station…** from the application menu. Enter a station name
and an HTTP or HTTPS stream URL, then choose **Add**.

The station is saved to the current profile's favorites and displayed in the
library. Use its normal playback and context-menu actions to play it or add
it to a saved playlist. No Radio Browser entry is required.

Saving does not contact the stream or start playback. Desktop users can also
save HTTP/HTTPS streams on their local network. URLs containing embedded
credentials are not supported.

An existing favorite with the same playable URL is kept unchanged, including
its custom name, user tags and playlist membership. Adding that URL to another
profile stores the chosen display name for that profile while preserving the
shared station metadata.

Names are limited to 200 characters and URLs to 2048. Invalid input leaves the
dialog open for correction. Cancel does not save anything.

### TUI

Press **Ctrl+N** to open Add station. Enter a name and stream URL, then choose
**Add**. Escape cancels. Saving refreshes favorites; existing URLs are preserved.

### Web

Sign in and choose **Add station…** from the main navigation menu, or use
**Favorites → Library actions → Add station…**. Escape cancels the dialog.

Stations are saved to the signed-in user's default profile. Web does not inherit
the desktop's active profile. The API also accepts an explicit existing profile
belonging to that user. Saving requires authentication and CSRF protection and
does not contact the stream. Browser playback and server metadata requests
retain their existing network restrictions.

### Station collection destinations in Web

The Web interface distinguishes imported playlists from remote
subscriptions. **Import stations…** accepts M3U/M3U8/PLS collections
from local files or remote HTTP/HTTPS URLs, then saves valid stations
to Favorites and a chosen playlist after confirmation.

**Manage subscriptions…** registers a remote catalog without adding
all of its entries to Favorites. Navigate through **My library →
Remote catalogs → Browse stations** to explore and play the subscribed
snapshot. Refresh is manual and uses preview/confirmation.

**My stations** shows manually added stations. The same library
destinations are available through desktop and mobile navigation.

See [Web usage](web.md) for the complete workflows.


### Import station collections in GTK

Open **Stations → Import stations…** from the application menu. Select a local
M3U/M3U8 file and review the valid stations, repeated URLs and reported issues.
Choose an existing playlist or create a new one, then select **Import**.

Valid stations are saved to favorites and the destination playlist in file
order. Existing station metadata, personal names and tags are preserved.
Cancel saves nothing. Reimporting does not duplicate favorites or membership.

Files must use UTF-8, optionally with a BOM, and contain HTTP/HTTPS stream URLs.
The limits are 1 MiB, 5000 station entries and 25000 lines. HLS manifests are
rejected as station collections; an individual station URL may still use HLS.

### Import station collections in Web

Sign in and choose **Import stations…** from the navigation menu. Choose an
M3U/M3U8 file, then select **Preview file**. Review the stations and skipped
entries, choose a new or existing destination playlist, and select
**Import stations**.

The same format limits and metadata-preservation rules apply as in GTK.
Uploads are limited to 1 MiB. Preview and cancel make no library changes;
confirmation saves into the signed-in user's default profile. Existing
favorite names and tags are retained.

### Import station collections in TUI

Press **Ctrl+O**, enter or paste the local M3U/M3U8 file path and press
**Enter** or choose **Preview file**. Paths starting with `~` are supported.
Review the preview, choose a new or existing destination playlist, then
choose **Import**. The destination opens after saving.

**Escape** cancels without saving before confirmation, including during file
reading. Changing the path requires a new preview. Reading and saving run in
the background; repeated submissions and cancellation are disabled while saving.

The same format limits, duplicate handling and metadata-preservation rules
apply across GTK, TUI and Web. TUI imports use the profile captured when the
dialog opened and reject a changed profile or a deleted existing destination.
Use **Tab** to move between controls and **?** for keyboard help.

See [Playlist imports](playlist-imports.md) for format and conflict rules.

## GTK preferences and appearance

Choose **Preferences…** from the application menu to open the
preferences dialog. The dialog provides General, Appearance and Storage
sections. General remains reserved for future settings.

**Appearance** selects the GTK theme. **Storage** configures independent
base directories for continuous recordings and Brynse track ripping.
Each destination provides actions to choose a directory, restore its
default and open the effective folder in the desktop file manager.

Changes affect new operations without relocating existing files or
redirecting active ripping jobs. Flatpak custom directories use the
desktop document portal where supported.

The dialog can be closed and reopened without discarding preferences.


The GTK desktop GUI provides an appearance selector with three modes:

- `System` — follows the system color-scheme preference when GTK exposes it.
- `Dark` — always uses the FluxTuner dark palette.
- `Light` — always uses the FluxTuner light palette.

The selected appearance is persisted and changes are applied immediately.

On platforms where GTK does not expose the system color scheme, `System`
falls back to the native GTK appearance. Explicit `Dark` and `Light` modes
remain available.

On current GTK builds for macOS, the system color scheme may be reported as
unsupported, so `System` can fall back to GTK's default light appearance.

## GTK system tray on Linux

On Linux, the GTK frontend automatically attempts to register a
StatusNotifierItem with the desktop session. There is no separate tray setting
and no additional Python dependency.

When the desktop provides a compatible StatusNotifierWatcher:

- the FluxTuner tray icon is shown automatically;
- closing the main window hides it instead of terminating the application;
- playback continues while the window is hidden;
- activating the tray icon restores and focuses the main window;
- the tray menu shows the current station and provides `Show FluxTuner`,
  `Stop` and `Quit` actions.

`Quit` is the explicit way to terminate FluxTuner while tray mode is active.

If the desktop session does not provide a compatible watcher, tray
registration fails gracefully and closing the GTK window keeps the normal
application-exit behavior.

The current tray backend is Linux-only. macOS keeps its existing GTK window
lifecycle; native menu-bar integration can be considered separately in the
future.

## Useful commands

```bash
fluxtuner --help
fluxtuner --version
fluxtuner --list-players
fluxtuner --doctor
fluxtuner --list-themes
fluxtuner --clear-cache
fluxtuner --export-favs favorites.json
fluxtuner --import-favs favorites.json
fluxtuner --export-playlists playlists.json
fluxtuner --import-playlists playlists.json
```

For portable exports of a named playlist or all favorites (separate CLI commands):

```bash
fluxtuner --export-playlist-m3u Morning morning.m3u
fluxtuner --export-playlist-pls Morning morning.pls
fluxtuner --export-favs-m3u favorites.m3u
fluxtuner --export-favs-pls favorites.pls
```

These are distinct from profile-aware JSON import/export. See the [profiles section](#profiles) below.

## TUI keybindings

| Key | Action |
| --- | --- |
| `/` | Focus search |
| `Enter` | Play/apply selected row |
| `Escape` | Focus station list |
| `Space` | Play selected station / stop active playback |
| `Ctrl+L` | Open local MP3 library (mpv); Enter on a track starts playback |
| `x` | Stop playback |
| `+` / `-` | Volume up/down when supported by the active backend |
| `m` | Mute/unmute when supported by the active backend |
| `a` | Add selected station to favorites |
| `f` | Show favorites |
| `d` | Remove selected favorite |
| `e` | Rename favorite |
| `g` | Edit favorite tags |
| `u` | Filter favorites by tag |
| `p` | Show playlists |
| `n` | Create playlist |
| `b` | Add station to playlist |
| `r` | Play random favorite |
| `h` | Show history |
| `l` | Play last station |
| `t` | Show themes |
| `y` | Save selected theme |
| `q` | Quit |

## Data storage

FluxTuner stores local data in XDG-style locations.

The base directories respect `XDG_CONFIG_HOME`, `XDG_DATA_HOME` and `XDG_CACHE_HOME` when they are set.

Default locations:

- Library database: `~/.local/share/fluxtuner/fluxtuner.db`
- Config: `~/.config/fluxtuner/config.json`
- Data usage: `~/.local/share/fluxtuner/usage.json`
- Search cache: `~/.cache/fluxtuner/search_cache.json`

The library database stores favorites, playback history, manual playlists and
normalized station records for profile-scoped library data.

Favorites are the saved-station library used by all FluxTuner frontends. Manual
playlists reference saved stations; adding a station to a playlist can therefore
also save it to favorites/library if it is not already present. This keeps
playlist resolution, exports and compatibility checks consistent across the TUI,
GTK, CLI and Web modes.

Legacy library JSON files are still supported as migration sources:

- `~/.local/share/fluxtuner/favorites.json`
- `~/.local/share/fluxtuner/playlists.json`
- `~/.local/share/fluxtuner/history.json`

Older dotfiles such as `~/.fluxtuner_favorites.json`,
`~/.fluxtuner_playlists.json`, `~/.fluxtuner_history.json` and
`~/.fluxtuner_usage.json` are copied into the current XDG locations when needed
and kept in place as a conservative migration.

Import and export commands still use JSON files:

```bash
fluxtuner --export-favs favorites.json
fluxtuner --import-favs favorites.json
fluxtuner --export-playlists playlists.json
fluxtuner --import-playlists playlists.json
```

## macOS GTK note

See [macOS GTK installation](installation.md#macos-gtk-note).

## Specialized player backend compatibility

FluxTuner supports both general-purpose and specialized playback backends.

General-purpose backends:

- `mpv` — recommended backend with broad stream compatibility and live controls.
- `ffplay` — broad compatibility fallback provided by FFmpeg.

Specialized lightweight backends:

- `mpg123` — lightweight backend for MP3/MPEG streams.
- `ogg123` — lightweight backend for Ogg/Vorbis/Opus/FLAC-style streams, depending on the local `ogg123` build.

When a specialized backend is selected explicitly, FluxTuner filters search results where possible so the station list only contains streams that match the active backend capabilities. Saved favorites, history and playlists are kept intact, but incompatible stations are marked and blocked from playback with a clear message.

```bash
fluxtuner --player mpg123
fluxtuner --player ogg123
```

The legacy numbered CLI uses the same compatibility checks for searches, favorites and random favorite playback when a specialized backend is active.

## Runtime diagnostics

Use `--doctor` to print a compact runtime diagnostic report:

```bash
fluxtuner --doctor
```

The report includes the FluxTuner version, Python/runtime platform, XDG storage paths and player backend availability. This is useful when reporting issues or checking what FluxTuner can see inside a sandboxed environment.

## Troubleshooting player backends

Use `--list-players` to inspect which playback backends FluxTuner can find in the current environment:

```bash
fluxtuner --list-players
```

The command shows whether each backend is available or missing, whether it is general-purpose or specialized, and which codecs or live controls it declares.

If no backend is available, install at least one supported player:

- `mpv` for the recommended general-purpose backend.
- `ffmpeg` / `ffplay` for the broad fallback backend.
- `mpg123` for lightweight MP3/MPEG playback.
- `vorbis-tools` / `ogg123` for lightweight Ogg/Vorbis/Opus-style playback.

Inside Flatpak or other sandboxed environments, run the same command inside the sandbox to confirm which player binaries are actually visible to FluxTuner.

### Profiles

FluxTuner profiles separate favorites, manual playlists and playback history by
context. They are useful for setups such as work, home, terrace, pool, focus or
testing.

Profiles are not separate user accounts. Anyone using the same FluxTuner
installation can still see and select the available profiles.

List known profiles:

    python -m fluxtuner --list-profiles

Use `--profile NAME` to target a profile explicitly:

    python -m fluxtuner --profile work

### Persistent active profile

FluxTuner can persist an active profile for profile-aware commands and
interfaces:

    python -m fluxtuner --profile work --set-active-profile
    python -m fluxtuner --show-active-profile
    python -m fluxtuner --clear-active-profile

Profile resolution order is:

    1. Explicit `--profile NAME` or Web `?profile=NAME`
    2. Persisted active profile
    3. Internal default profile

### Legacy CLI profile scope

The legacy numbered CLI honors `--profile NAME` for favorites operations:

    python -m fluxtuner --cli --profile work

This scopes saving favorites from search, listing/removing favorites and random
favorite playback to the selected profile.

When `--profile NAME` is omitted, the legacy numbered CLI uses the persisted
active profile if one is configured, otherwise it falls back to the internal
default profile.

### Profile-aware import and export

Import and export commands accept `--profile NAME` to target a named profile:

    python -m fluxtuner --profile work --export-favs work-favorites.json
    python -m fluxtuner --profile work --import-favs work-favorites.json
    python -m fluxtuner --profile work --export-playlists work-playlists.json
    python -m fluxtuner --profile work --import-playlists work-playlists.json

When `--profile NAME` is omitted, FluxTuner uses the persisted active profile
if one is configured, otherwise it falls back to the internal default profile.

### Profile-aware interfaces

The persisted active profile is used by CLI import/export commands, the legacy
numbered CLI favorites flow, the Textual TUI, GTK GUI and Web mode.

Web API endpoints also accept `?profile=NAME` as a per-request override:

    /api/favorites?profile=work
    /api/history?profile=work
    /api/playlists?profile=work

Web profile overrides have the highest priority for that request, followed by
the persisted active profile and then the internal default profile.

## Independent radio discovery

The Independent radio search source uses the human-curated
[Recommended Radio Streams](https://github.com/deroverda/recommended-radio-streams)
collection (catalog data licensed under CC0 1.0). Global Radio Browser and
local library searches remain separate; All sources also searches the
independent catalog and deduplicates results by normalized playable URL.
An original URL that points to a different resolved stream is not a matching
alias. Equal playable URLs may share missing codec and bitrate hints; the
first result keeps its original playback URL and descriptive fields.
External results are screened for public HTTP(S) destinations, bounded names
and permitted metadata; invalid records are discarded. User-owned local
library entries can intentionally use private-network streams. Screening does
not resolve DNS or probe redirects.

The reviewed catalog snapshot is bundled with FluxTuner and verified by SHA-256.
Updates require a reviewed project change; no runtime catalog download or cache
is required. If integrity verification or initial loading fails, the catalog stays
unavailable for the lifetime of the process. Repair or reinstall the package,
then restart FluxTuner (including all Web workers).
Search results are not automatically saved to your library. The current
collection does not supply reliable country, bitrate or genre metadata;
unknown values do not satisfy country or minimum bitrate filters. A match
in a station name does not establish its musical genre.

The catalog license does not grant rights to third-party broadcasts or
artwork. SomaFM entries are removed from the distributed snapshot and screened again at runtime. Listing a stream
is not a guarantee of availability or player compatibility.

Independent discovery works without a proxy or DNS lookup for the catalog itself.
Playback still requires network access to the selected broadcaster. Hostname checks
do not establish the safety of future DNS answers or redirects.

To disable an optional discovery catalog for a deployment, set the environment
variable `FLUXTUNER_DISCOVERY_DISABLED` before launching FluxTuner. It accepts a
comma-separated list of catalog IDs (for example, `independent`). Disabled
catalogs are omitted from source selectors and All sources; the local library
and Radio Browser remain available. Restart the application after changing this
setting. Independent radio does not require additional catalog network egress.

Search results show **Found in** (sources observed in the current search).
Favorites and playlists show **Catalog membership** when the playable URL
matches an enabled catalog at read time. Catalog metadata replaces shared
station metadata for these matches; personal names and tags remain profile-specific.
Membership is not evidence of where a user originally discovered a station.
TUI displays these labels in station details; GTK displays them in visible row labels as well as tooltips.

### Player compatibility

The bundled catalog often does not identify the audio codec. FluxTuner keeps
its existing compatibility checks: specialized desktop players such as
`mpg123` and `ogg123` hide stations whose codec cannot be established from
metadata or a recognized URL suffix. This does not mean those stations are
broken. Select a general-purpose player such as `mpv` or `ffplay` to discover
more stations; actual playback still depends on the stream and player build.
The search does not probe streams to determine their codec.

### Favorite station metadata

New favorites retain the station metadata supplied when saving them, separately
for each profile. The playable station identity remains shared. Catalog-owned
metadata takes precedence when a current verified catalog membership exists.
Manual entries no longer inherit codec, directory identifiers or other metadata
from another profile. Unknown playback hints remain unknown until supplied by an
appropriate source. During the schema 11 to 14 upgrade, existing favorites and
playlist links are recovered from attributable favorite snapshots only. Web playback
history can echo another owner's card or unrelated playback context and is never
automatically promoted to owner metadata. The Web dashboard and Favorites show a persistent
count of favorites needing description review. The restoration dialog can offer a name from that
profile's own playback history, limited to the exact saved stream identity. This is an
unverified observation, potentially misleading, not a trusted description. The name is
never prefilled; explicitly choose it, review it and save, or enter your own name. Historical
homepages and other metadata are not suggested. Playing an unrestored favorite with a
placeholder name preserves a previous name observed for that same profile and stream,
without retaining the previous homepage or other playback fields. It is still unverified
history, never owner metadata. Catalog members also count toward description review because
the personal description is missing even when their canonical display name is already known.
Saving does not publish a station; public consent must be given separately.
A desktop database containing only the unauthenticated default user
and no recorded Web login attempts also uses its history and existing station rows.
A desktop database previously used for Web login is treated conservatively as Web. This
local-only check cannot prove the history of previously deleted accounts.
Multi-user records without attributable descriptions retain their identity and
personalization; the original shared rows are not copied into another profile.
The review counter and assisted restoration dialog are Web-only. For GTK or TUI on
such a database, re-save the station from a trusted source or enter its exact stream
URL and a reviewed name through Add custom station. Alternatively, use the Web
interface with the same account and profile. No history suggestion is automatically
applied by the desktop clients.

New playlist links retain the metadata provided when adding the station. Local
search, portable exports, and playlist presentation include playlist-only
members. Verified catalog names take precedence; owner tags and missing playback
or homepage fields are retained in private views. Re-save a known station from
search, or use Add custom station with its own URL and name, to recover a missing
favorite description. Saving it again to the same playlist repairs a missing link
snapshot. No existing membership, custom name, or personal tags are replaced.
Portable exports use a neutral hostname when a description cannot be recovered.
Damaged snapshots are normalized on read and never fall back to another profile's
metadata. Existing shared metadata is not deleted by the migration.

Discovery adapters register providers through the shared registry using keyword-only
arguments. Positional constructors from unpublished candidates must be updated.
Invalid and duplicate registrations are logged; lookups exceeding 20 ms are logged
(the synchronous callback is not forcibly interrupted). The search
service accepts provider instances through its generic `providers` mapping;
provider health is reported through `provider_status`. The Radio Browser
`remote_status` field remains available for existing core consumers. Catalog
membership lookups use the same external-record validation as discovery. Lookup failure
messages are limited to one per provider and exception type per process; a failure loading
the immutable bundled catalog instead gives one repair/reinstall diagnostic. A bad callback
is still called as needed; suppression affects diagnostics only, not membership freshness.

Provider membership `lookup` is an optional synchronous, bounded in-memory operation,
never a network request or disk scan. Providers must prepare their index before
serving membership lookups. The static destination denylist is not exhaustive and
does not validate DNS responses or redirects. Radio Browser results with unsafe
URLs (and invalid records from other external providers) are filtered without treating a
successful remote response as an outage; an explicitly reported provider failure is still shown;
Web responses include `filtered_by_provider` with nonzero rejected counts when applicable;
`filtered_count` retains its existing Radio Browser semantics for compatibility. HTTP(S)
remains mandatory.

### Podcasts in the terminal (mpv)

Open **Podcasts** from the toolbar (Ctrl+K). Paste a public HTTPS RSS URL,
choose Preview and then Follow. Select a subscription and an episode; Enter
or Play starts playback after the protected media probe. Refresh updates the
feed and its freshness label; Listened toggles the selected episode's state.
Unfollow requires confirmation and removes saved progress.

Podcast playback uses the existing player dock. Pause, resume, -10s, +10s,
Restart and Stop are available as appropriate; seek buttons depend on observed
seekability and timing. Position is persisted per profile; switching views
does not stop playback, but playing another source does. No new radio
recording can start during a podcast. Discovery is not included in this stage.
