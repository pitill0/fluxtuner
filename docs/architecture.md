# Architecture

## Web unified library (introduced in v1.4.1)

The unified library contract below remains valid in 1.5.1. Later changes defer
optional browser controllers and off-screen station-card rendering (#314,
#320). Persistent, content-addressed static builds may be enabled through
`FLUXTUNER_WEB_VERSIONED_STATIC=1` (#307, #312); see
[Web deployment and caching](web.md#cache-invalidation-and-deployments).

The Web player retains its audio session independently of navigation. iOS
Media Session pause/resume handling was hardened in #329 and #330 without
changing station ownership or navigation semantics.


FluxTuner Web uses a shared results surface for authenticated library
destinations, including My stations and Remote catalogs. The
`unified-library.js` controller loads profile-scoped manual stations,
subscription cards and committed catalog station snapshots.

Relevant API routes include:

- `GET /api/stations/custom`
- `GET /api/stations/subscriptions`
- `GET /api/stations/subscriptions/{source_id}/stations`

The API enforces authenticated user/profile ownership. Remote catalog
membership and manually saved favorites or playlists remain distinct.
An imported M3U/PLS collection follows the separate preview and
confirmation workflow and persists into Favorites and a destination
playlist. A remote subscription exposes committed catalog membership
without automatically saving all entries as favorites.

Browser navigation, rendering and playback remain separate concerns.
View transitions must guard against stale asynchronous results, while
normal navigation does not interrupt the active browser audio session.

See [Web navigation architecture](web-navigation-architecture.md),
[station provenance](station-discovery-provenance.md) and
[remote subscriptions](remote-subscriptions.md).


## Local MP3 playback (v1.10.0)

GTK and TUI use the existing mpv adapter, bounded filesystem discovery in
`core/local_audio.py`, immutable queue semantics in `core/local_queue.py` and
the shared `core/local_playback.py` coordinator. The interfaces own playback
commands, timers and presentation; local playback does not create radio
history entries. A selected directory is trusted, not a filesystem sandbox.

Web has a separate browser-only file selection and playback lifetime:
`local-library.js` creates bounded snapshots, `local-music-view.js` manages
session-scoped selection, `local-queue.js` mirrors the native queue semantics,
and `local-source.js` owns Blob URL lifetime. `player.js` remains the single
audio element owner and `local-transport.js` presents local controls. Session
identity guards stale operations; recoverable play-policy rejection preserves
the queue in pause, while media errors, source mismatch and timeouts stop it.

No local MP3 bytes or paths are sent to the server. No database or backend
service is added. Browser selections are not shared across tabs or persisted;
logout invalidates playback and selection. See [usage](usage.md#local-music-in-web)
and the [release validation record](release-validation-1.10.0.md).

## Podcast playback (RFC #431)

RSS parsing, protected HTTPS fetching and profile-scoped SQLite storage are
shared. `core/podcast_playback.py` owns episode session policy: confirmed media
samples, automatic resume, manual-seek confirmation, the protected bookmark,
completion and guarded persistence. It has no GTK, Textual, mpv or browser
runtime dependency. `core/podcast_status.py` shares safe error presentation and
feed freshness helpers.

`players/podcast_playback.py` coordinates native mpv playback for GTK and TUI.
It owns native polling, IPC error handling and delegates session policy to the
core. The interface owns its existing player, source
transitions, event loop, worker cancellation, volume/mute and rendering.
The local MP3 coordinator remains independent. No extra player or timer is
introduced.

The Web integration must keep the existing browser audio element and reuse
`core/podcast_playback.py`, `core/podcast_status.py`, and the existing RSS and
podcast store services. It must not import `NativePodcastPlayback` or use mpv
for browser playback. Its server-side adapter must enforce the same
session/progress policy and existing profile/ownership checks; browser
messages are untrusted. Do not expose a raw
``listened`` override or rely on acceptance of a seek as evidence of playback.
Schema 17 adds durable Web playback state, separate from native session policy.
Schema 18 adds the Web community statistics opt-out and bounded catalog
observation tables. Public aggregate queries exclude opted-out accounts and
keep explicit publication separate from prospectively activated catalog rankings.
The weekly overview is independent of catalog activation; see the operator
transparency requirements in [Web documentation](web.md).
The Web adapter revalidates the live login and profile within short SQLite
transactions and serializes accepted events by session sequence. An exact last
event retry returns a bounded receipt; stale or conflicting events fail closed.
The authenticated `/api/podcasts` HTTP adapter uses the existing session and
CSRF guards. RSS preview is an exact, one-use server-owned snapshot (one per
profile, 15-minute expiry, at most 8 MiB serialized). Follow consumes the
receipt in the same transaction as the subscription write. Conditional refresh
rechecks the original revision after I/O. Lists are paginated; audio URLs are
returned only by a successful owned episode start after a protected media probe.

Network I/O runs outside database transactions. A shared SQLite fixed-window
budget admits at most six network operations per user and 30 per instance per
60-second window; a physical semaphore admits two network workers per process,
held until I/O actually returns even if a request is cancelled. This is not a
strict instance-wide simultaneous-worker cap for arbitrary process counts.
Existing auth maintenance expires receipts, counters and stale playback state
without new polling timers. The system DNS resolver can still block a worker;
its permit is not prematurely recycled. No media proxy is provided. Browser
lifecycle and direct-audio compatibility remain separate integration work.

All Web podcast storage is included in the same additive schema-16 to schema-17
migration. Intermediate development schema-17 databases are not deployment
inputs; qualification uses a fresh database and a genuine schema-16 fixture.

## SQLite library database

The primary local library store is SQLite:

    ~/.local/share/fluxtuner/fluxtuner.db

The database stores normalized stations, profiles, favorites, playback history,
manual playlists and profile-scoped recording metadata.

FluxTuner local interfaces use profile-scoped library data. Profiles are
context-level separation inside the same FluxTuner installation. They are useful for contexts
such as work, home, terrace, pool, focus or testing.

Current model:

    FluxTuner installation
    ├── config.json
    │   └── active_profile: optional profile name
    └── SQLite library database
        └── profiles
            ├── default
            │   ├── favorites
            │   ├── playback history
            │   ├── manual playlists
            │   └── recordings metadata
            ├── work
            │   ├── favorites
            │   ├── playback history
            │   ├── manual playlists
            │   └── recordings metadata
            └── terrace
                ├── favorites
                ├── playback history
                ├── manual playlists
                └── recordings metadata

Profile resolution order:

    1. Explicit profile, for example CLI --profile NAME or Web ?profile=NAME inside the current user
    2. Persisted active profile from config
    3. Internal default profile

Profiles are not user accounts in local CLI/TUI/GTK mode. Web/server mode adds
authenticated users above profiles, so each Web user owns their own profile set.

The Web user/account model adds ownership above profiles:

    user
    └── profile
        ├── favorites
        ├── playback history
        └── manual playlists

Recording metadata uses the same profile-scoped SQLite model for local TUI/GTK
recordings. Web/server recording is intentionally not wired into the Web user
model in this release.

FluxTuner is organized as a multi-interface platform with frontends that share core services, user data and playback backends.

For completed refactor milestones and larger internal cleanup plans, see [`docs/refactor-roadmap.md`](refactor-roadmap.md).

## Overview

```mermaid
flowchart LR
    User["User"] --> Entry["Command entrypoints"]

    Entry --> TUI["Textual TUI<br/>fluxtuner/tui.py"]
    Entry --> GTK["GTK4 GUI<br/>fluxtuner/gui/app.py"]
    Entry --> CLI["Legacy CLI"]
    Entry --> Web["Web/server mode<br/>fluxtuner/web/app.py"]

    TUI --> TUIOrchestration["TUI orchestration helpers<br/>tui_playback.py<br/>tui_metadata.py<br/>tui_table.py<br/>tui_details.py<br/>tui_themes.py"]
    GTK --> GTKWindow["MainWindow owns GTK widgets<br/>fluxtuner/gui/window.py"]
    GTKWindow --> GTKOrchestration["GTK orchestration helpers<br/>gtk_playback.py<br/>gtk_metadata.py<br/>gtk_search.py<br/>gtk_view_state.py"]
    Web --> WebRoutes["FastAPI routes and Web actions"]

    TUI --> Core["Shared core services"]
    TUIOrchestration --> Core
    GTKWindow --> Core
    GTKOrchestration --> Core
    CLI --> Core
    WebRoutes --> Core

    Core --> Search["SearchService and Radio Browser API"]
    Core --> Library["Profile-scoped SQLite library"]
    Core --> Metadata["Stream metadata parsing"]
    Core --> Usage["Data usage tracking"]
    Core --> Config["Config and XDG storage"]
    Core --> Compatibility["Station compatibility"]
    Core --> Recording["RecordingManager"]
    Recording --> RecorderStore["SqliteRecordingStore"]
    Recording --> FfmpegRecorder["FfmpegRecorder"]
    FfmpegRecorder --> FFMPEG["ffmpeg"]
    FFMPEG --> RecordingStreams["Online radio streams"]
    FFMPEG --> RecordingFiles["XDG data recordings/*.mka"]
    RecorderStore --> Library

    Compatibility --> Capabilities["PlayerCapabilities"]
    Capabilities --> Registry["Player registry"]
    Registry --> MPV["mpv"]
    Registry --> FFPLAY["ffplay"]
    Registry --> MPG123["mpg123"]
    Registry --> OGG123["ogg123"]

    Search --> RadioBrowser["Radio Browser API"]
    MPV --> Streams["Online radio streams"]
    FFPLAY --> Streams
    MPG123 --> Streams
    OGG123 --> Streams

    Library --> Profiles["users / profiles / favorites / history / playlists"]
    Usage --> DataStorage["XDG data files"]
    Config --> ConfigStorage["XDG config file"]
    Search --> CacheStorage["XDG cache file"]
```


## Web/server architecture

FluxTuner Web keeps the server and browser client deliberately simple: FastAPI
serves the HTML shell, static assets and JSON API routes, while the browser loads
a small ES module entrypoint that composes focused controllers.

```mermaid
flowchart LR
    Browser["Browser"] --> HTML["fluxtuner/web/templates/index.html"]
    HTML --> AppJS["fluxtuner/web/static/app.js<br/>ES module entrypoint"]
    HTML --> CSS["fluxtuner/web/static/*.css"]
    HTML --> Manifest["fluxtuner/web/static/site.webmanifest"]

    AppJS --> Bootstrap["static/js/app-bootstrap.js"]
    AppJS --> SessionUI["session-ui.js / auth.js / account-requests.js"]
    AppJS --> AdminUI["admin.js / dashboard.js"]
    AppJS --> LibraryUI["search.js / favorites.js / playlists.js"]
    AppJS --> PlayerUI["player.js / player-runtime.js / metadata.js"]

    SessionUI --> ApiFetch["static/js/api.js<br/>CSRF-aware fetch"]
    AdminUI --> ApiFetch
    LibraryUI --> ApiFetch
    PlayerUI --> ApiFetch

    ApiFetch --> FastAPI["fluxtuner/web/app.py"]
    FastAPI --> PublicRoutes["fluxtuner/web/routes/public.py"]
    FastAPI --> AuthRoutes["fluxtuner/web/routes/auth.py"]
    FastAPI --> LibraryRoutes["fluxtuner/web/routes/library.py"]
    FastAPI --> MetadataRoutes["fluxtuner/web/routes/metadata.py"]
    FastAPI --> AdminRoutes["fluxtuner/web/routes/admin.py"]

    AuthRoutes --> Guards["context.py / guards.py / security.py"]
    LibraryRoutes --> Guards
    MetadataRoutes --> MetadataPipeline["web/metadata coordinator,<br/>network policy and transport"]
    AdminRoutes --> Guards

    Guards --> Actions["Web action and payload modules"]
    Actions --> Core["Shared core services and SQLite library"]
    MetadataPipeline --> StreamMetadata["core/stream_metadata.py"]
```

This no-build JavaScript structure keeps the deployed Web UI inspectable while
avoiding one large browser script. New Web client behavior should be added to a
focused module under `fluxtuner/web/static/js/` and wired from `static/app.js`.



## Interface orchestration boundaries

The refactor keeps toolkit ownership inside each frontend while extracting
small, testable orchestration components.

### Textual TUI

`fluxtuner/tui.py` owns the Textual application, widgets, event handlers and
screen-level state. It delegates focused behavior to:

- `fluxtuner/tui_playback.py` for playback start/stop coordination;
- `fluxtuner/tui_metadata.py` for metadata lifecycle and projection state;
- `fluxtuner/tui_table.py` for table construction and row-key handling;
- `fluxtuner/tui_details.py` for detail-panel projection text;
- `fluxtuner/tui_themes.py` for theme-related status messages.

These helpers do not own Textual widgets or the application lifecycle.

### GTK GUI

`fluxtuner/gui/window.py` owns `MainWindow`, GTK widgets, signal handlers,
selection and rendered view state. It delegates focused behavior to:

- `fluxtuner/gui/gtk_playback.py` for playback coordination contracts;
- `fluxtuner/gui/gtk_metadata.py` for metadata lifecycle and projection;
- `fluxtuner/gui/gtk_search.py` for stale-search suppression;
- `fluxtuner/gui/gtk_view_state.py` for logical view transitions;
- `fluxtuner/gui/gtk_ripping.py` for ripping coordination contracts;
- `fluxtuner/gui/gtk_recording.py` for recording actions;
- `fluxtuner/gui/gtk_ripping_controller.py` for ripping actions and monitoring;
- `fluxtuner/gui/gtk_shutdown.py` for coordinated shutdown;
- `fluxtuner/gui/gtk_library.py` and `gtk_library_panel.py` for library
  ownership and GTK presentation;
- `fluxtuner/gui/gtk_station_list.py` for station-list ownership;
- `fluxtuner/gui/gtk_station_context_menu.py` for contextual actions.

The second GTK orchestration workstream (#316, PRs #322–#326) completed these
ownership extractions. `MainWindow` retains GTK widget composition, signals
and GLib projection; focused controllers handle decisions and lifecycle
operations. The smaller window module alone is not evidence of a performance
gain. The dedicated GTK4/Xvfb CI smoke checks actual appearance resources
and window creation (#336). See [GTK orchestration audit](gtk-orchestration-audit.md)
for the historical baselines and completed boundaries.

### Web/server mode

The Web interface separates browser controllers, FastAPI route adapters,
guards/security, action modules and shared core services. Stream metadata uses
an additional protected pipeline under `fluxtuner/web/metadata/` for URL
normalization, address policy, redirect handling, transport and bounded
coordination.

## Frontends

FluxTuner currently has four user-facing modes:

- Textual TUI, the default interface.
- GTK4 desktop GUI.
- Legacy numbered CLI.
- Browser-based Web/server mode.

All frontends should use shared core modules instead of duplicating station, favorite, playlist, storage or playback logic.

## Entrypoint

`fluxtuner.__main__` parses command-line options and dispatches to the selected interface:

- `fluxtuner` starts the Textual TUI.
- `fluxtuner --gui` starts the GTK4 desktop GUI.
- `fluxtuner --cli` starts the legacy numbered CLI.
- `fluxtuner-web` starts the browser-based Web/server mode.

It also handles utility commands such as:

- `--list-players`
- `--doctor`
- `--list-themes`
- `--clear-cache`
- `--export-favs`
- `--import-favs`
- `--export-playlists`
- `--import-playlists`

## Core services

The `fluxtuner/core/` package contains reusable behavior shared across interfaces.

Important areas:

```text
fluxtuner/core/
  api.py                   Radio Browser API integration and diagnostics
  cache.py                 Search cache
  compatibility.py         Station/backend compatibility helpers
  data_usage.py            Playback data usage tracking
  db.py                    SQLite connection, schema and compatibility facade
  favorites.py             Favorites persistence, migration and updates
  history.py               Playback history persistence and migration
  importers.py             Import validation for favorites/playlists
  manual_playlists.py      User-managed playlist service
  recovery_codes.py        Web password recovery-code lifecycle and rate limiting
  playlists.py             Tag playlists and playlist persistence helpers
  profiles.py              Profile persistence and effective-profile resolution
  public_stats.py          Public activity statistics
  recording.py             Recording lifecycle contracts and manager
  recordings.py            Recording paths and SQLite persistence
  search_service.py        Shared station search service
  stations.py              Station normalization and persistence helpers
  storage.py               Atomic JSON writes for remaining JSON files
  stream_metadata.py       ICY stream metadata parsing
  users.py                 Web user persistence
```

## Search flow

Both the TUI and GTK GUI use the shared `SearchService`.

The search flow is:

1. Frontend builds a search request from user input.
2. `SearchService` handles query parameters and cache behavior.
3. Radio Browser API integration retrieves station data.
4. Station helpers normalize returned station dictionaries.
5. If the active backend is specialized, compatibility helpers filter unsupported stations where possible.
6. Frontend renders results and delegates playback to the selected backend.

## Playback layer

Playback is implemented through a backend registry.

```mermaid
flowchart TB
    Request["Playback request"] --> Compatibility{"Station compatible?"}
    Compatibility -->|yes| Registry["Player registry"]
    Compatibility -->|no| Unsupported["Clear unsupported-backend message"]

    Registry --> Auto["auto selection"]
    Auto --> MPVAvailable{"mpv available?"}
    MPVAvailable -->|yes| MPV["MpvController"]
    MPVAvailable -->|no| FFplayAvailable{"ffplay available?"}
    FFplayAvailable -->|yes| FFPLAY["FfplayController"]
    FFplayAvailable -->|no| MPGAvailable{"mpg123 available?"}
    MPGAvailable -->|yes| MPG123["Mpg123Controller"]
    MPGAvailable -->|no| OGGAvailable{"ogg123 available?"}
    OGGAvailable -->|yes| OGG123["Ogg123Controller"]
    OGGAvailable -->|no| Error["PlayerError"]

    MPV --> MPVProcess["mpv process"]
    FFPLAY --> FFPLAYProcess["ffplay process"]
    MPG123 --> MPGProcess["mpg123 process"]
    OGG123 --> OGGProcess["ogg123 process"]
    MPVProcess --> Stream["Radio stream"]
    FFPLAYProcess --> Stream
    MPGProcess --> Stream
    OGGProcess --> Stream
```

Current backends:

- `mpv` — recommended general-purpose backend with richer live controls.
- `ffplay` — general-purpose fallback focused on simple playback.
- `mpg123` — lightweight specialized backend for MP3/MPEG streams.
- `ogg123` — lightweight specialized backend for Ogg/Vorbis/Opus/FLAC-style streams, depending on the local `ogg123` build.

`mpv` and `ffplay` are treated as broadly compatible backends. `mpg123` and `ogg123` are specialized backends, so FluxTuner uses declared `PlayerCapabilities` plus station metadata to filter unsupported stations where possible.

## Recording layer

Local recording is a separate lifecycle from playback and is currently exposed by
the Textual TUI and GTK4 GUI only.

```mermaid
flowchart LR
    TUI["Textual TUI"] --> Manager["RecordingManager"]
    GTK["GTK4 GUI"] --> Manager

    Manager --> Backend["FfmpegRecorder"]
    Manager --> Store["SqliteRecordingStore"]

    Backend --> FFmpeg["ffmpeg -readrate 1 -c copy"]
    FFmpeg --> Stream["Online radio stream"]
    FFmpeg --> Media["XDG data recordings/*.mka"]

    Store --> DB["SQLite recordings table"]
    DB --> Profiles["Profile-scoped recording metadata"]
```

The recording manager owns the single active recording session for an interface.
Playback and recording are intentionally independent: changing or stopping playback
does not stop an active recording.

FFmpeg records with stream copy into Matroska audio and uses real-time input pacing
so live/HLS sources are not consumed faster than wall-clock time. Logical duration
is derived from the manager's start/stop timestamps rather than container timestamps,
which can inherit timing from the source stream.

Completed recording metadata is persisted in SQLite. Media files are stored under
the FluxTuner XDG data directory in `recordings/`. Closing GTK to a compatible
system tray keeps an active recording running; actual application shutdown finalizes
the FFmpeg process and persists the completed session.

Web/server recording is outside the current local recording boundary and requires
separate storage, quota and long-running-worker design before being exposed.

## Brynse track ripping

Track ripping uses a separate headless service and the optional
`brynse.integrations.radio` API. `core/ripping.py` defines requests, results
and the backend protocol; `core/ripping_service.py` owns run/stop workers.
Request and path helpers capture the explicit station and profile destination.
`recorders/brynse.py` loads the optional API and translates its payloads.

Brynse owns stream ingestion, segmentation, finalization, filenames and stream
closure. FluxTuner owns job scheduling and UI observations. GTK polls snapshots
on its main context and waits for both workers asynchronously during actual
shutdown. Closing to a compatible tray keeps the application running.

Finalized files live under `rips/profile-<id>/<uuid.hex>/` in the configured
data directory. Results remain in memory; this adds no SQLite migration or
ripping history store. Session recording retains its existing manager and
persistence model.

See [the Brynse integration contract](brynse-integration.md) for availability,
deferred cancellation, error handling and validation limits.

## Player capabilities and station compatibility

Each backend declares static capabilities through `PlayerCapabilities`.

The compatibility layer lives in `fluxtuner/core/compatibility.py` and is used by `SearchService` and the frontends to avoid starting streams that are unlikely to work with the active backend.

The intended behavior is:

- Search results are filtered when the active backend is specialized.
- Favorites, history and playlists are kept intact.
- Incompatible saved stations can be marked in the UI instead of being deleted.
- Random playback and smart playlist playback should only choose compatible stations.
- Attempting to play an incompatible station shows a clear message suggesting `mpv` or `ffplay` for broader compatibility.

## Storage

FluxTuner uses XDG-style paths through `fluxtuner.paths`.

The primary local library store is SQLite:

```text
~/.local/share/fluxtuner/fluxtuner.db
```

The SQLite database stores the profile-scoped library:

- normalized stations
- favorites
- playback history
- manual playlists
- recording metadata

Favorites are the canonical saved-station library. Manual playlists store station
references and resolve them through the saved station/favorites model rather than
owning an independent station copy. As a consequence, adding a station to a
manual playlist may also save it to favorites/library when needed. This is an
intentional compatibility choice for `1.0.0`, not an accidental Web-only side
effect.

FluxTuner stores favorites, playback history and manual playlists under an
internal profile. The default profile is named `default`.

SQLite schema evolution is explicitly versioned with `PRAGMA user_version`.
Schema preparation and migrations run during controlled initialization rather
than normal Web request handling, and upgrades are serialized so concurrent
initializers cannot apply the same migration twice.

Web authentication data has bounded retention. Expired sessions and stale
login/recovery attempts are removed by throttled maintenance performed at Web
startup and authentication entry points rather than by unbounded per-request
cleanup.

Core library APIs can resolve an optional `profile_id` or `profile_name`. When no
explicit profile is provided, app interfaces use the persisted active profile if
one is configured, otherwise they fall back to the internal `default` profile.

Profiles are context-level separation in local CLI/TUI/GTK mode. In Web mode,
profiles are owned by authenticated Web users and must be resolved through the
current server-side session.

Other local files remain JSON-based:

```text
~/.config/fluxtuner/config.json
~/.local/share/fluxtuner/usage.json
~/.local/share/fluxtuner/recordings/*.mka
~/.cache/fluxtuner/search_cache.json
```

These paths respect:

- `XDG_CONFIG_HOME`
- `XDG_DATA_HOME`
- `XDG_CACHE_HOME`

`FLUXTUNER_DATA_DIR` overrides the data directory used for `fluxtuner.db`,
`usage.json` and migration source files. It does not override config or cache
locations.

Legacy library files are migrated conservatively:

```text
~/.local/share/fluxtuner/favorites.json
~/.local/share/fluxtuner/playlists.json
~/.local/share/fluxtuner/history.json
```

Older dotfiles such as `~/.fluxtuner_favorites.json`,
`~/.fluxtuner_playlists.json` and `~/.fluxtuner_history.json` are copied into
the current XDG data directory when needed. The JSON files are then imported into
SQLite once and kept in place instead of being deleted.

Import and export commands still use JSON as the external interchange format.

Local JSON writes should use atomic persistence helpers where possible.

## Themes

TUI themes are stored as bundled TCSS files under `fluxtuner/themes/`.

The TUI loads the selected theme on startup and supports runtime preview/application for a practical subset of theme declarations.

## Security-sensitive areas

Security-sensitive areas include:

- Player executable resolution.
- Stream URL validation.
- Station/backend compatibility checks.
- External player subprocess execution.
- Imported JSON validation.
- Local user data writes.
- Network/API error handling.
- ICY stream metadata parsing.

See `SECURITY.md` and `docs/development.md` for validation and contribution guidance.

## Web multi-user model

FluxTuner implements real multi-user behavior for Web/server mode only.
CLI, TUI and GTK GUI remain local interfaces that use the local filesystem
trust model.

The web model adds authenticated users above profiles:

    authenticated web user
    └── owned profile
        ├── favorites
        ├── playback history
        └── manual playlists

Web API requests resolve the current user from the authenticated session.
Profile overrides such as `?profile=work` must only select profiles owned by
that authenticated user.

Public account requests are created as pending/inactive users and must be
approved by an administrator before login succeeds. The Web dashboard shows
per-user library metrics to normal users and additional aggregate user/server
metrics to administrators.

See `docs/multiuser.md` for the detailed Web account, profile ownership and pending-account model.
