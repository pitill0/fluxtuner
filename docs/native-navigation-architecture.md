# Native navigation and audio ownership (RFC #431)

Status: M3-005b-u2b candidate GTK integration; real UX and Textual integration pending.
Checkpoint: `6f4f4ead6be35a87e5600c221773619fa013efe9`.

## Motivation and boundaries

GTK and TUI now have three usable audio sources. R3 confirmed 10 GTK and
16 TUI operator observations, including shared progress, but overall acceptance
remains open (`CATALOG_COVERAGE`). The GTK library dialogs and TUI radio-first
layout still expose unrelated controls. The goal is three libraries and one
persistent transport, not a fourth playback coordinator or a rewrite of audio.
Web, schema 17, RSS discovery, network security and playback ownership are unchanged.

## Separate the three concerns

- **Visible library**: Radio, Local music, Podcasts. Navigation changes presentation
  and focus, never starts/stops audio, recording or a timer. Retain search results,
  selected podcast, music selection, scroll and pending user edits per library.
- **Audio owner**: idle, radio, music, podcast. A paused or loading committed finite
  session remains its own owner. Derive ownership from existing coordinators and
  confirmed radio lifecycle, not view mode, station selection, `is_playing()` alone
  or an uncommitted playback request. A failed switch must not manufacture ownership.
- **Recording**: existing independent radio recording manager. New recording is
  offered only in Radio and not during finite playback; availability and selected
  station gate enablement. Stop of an already active recording remains available
  across views, separately from any audio stop. Do not silently stop recording on
  navigation. Gate keyboard, context menu and command actions as well as buttons.

`fluxtuner.core.native_navigation.project_native` is a pure projection used by
future GTK/TUI adapters. It owns no session, widget, DB, IPC, worker or timer.
Backend pause/seek capabilities and observed seekability come from existing
state; visibility does not imply a command is safe when state changes. Adapters
must recheck the owner/session immediately before dispatching actions.

## GTK integration (u2b)

Use a GTK4 Stack and StackSwitcher (or equivalent accessible tab control) in the
main window. Build each library once; the header/application menu and shared
transport remain outside the stack. `_build_search_bar`, `_build_content` and
`_build_side_panel` currently live directly in `MainWindow`; move radio-specific
content into Radio. `GtkPodcasts.open/close` and `LocalLibraryDialog` currently
own windows and UI lifecycle; separate content attachment from window lifecycle,
retain the existing generation/profile checks, and keep the old dialog route
only if required for a bounded migration. Do not create a second mpv instance.
Respect unsupported backend capabilities (Music/Podcasts unavailable).

Podcasts: subscription selector, episodes occupying remaining space, secondary
Add podcast area for explicit catalog search or RSS preview/follow. Existing
Refresh/Unfollow/Listen actions accessible, not duplicated. Music: current root,
filter, tracks and library-specific actions. Radio: search/filter, results,
favorites, history, playlists and recording. Transport shows active source title,
finite timing/seek/pause when supported, volume/mute as supported, stop and
local queue controls only for music. Radio metadata belongs to the active radio
transport or Radio-specific station details, never a placeholder in Podcasts.

## Textual integration (u2c)

`FluxTunerTUI.compose` currently places radio search and `#filters` outside
`#content`; `watch_view_mode` changes only some of the widgets. Map existing
search/favorites/history/playlist views to Radio; keep Themes and settings
accessible globally. Retain existing local/podcast panel controllers; place
Radio/Music/Podcasts navigation apart from radio-specific toolbar, filters,
side panel and metadata. Hide whole irrelevant containers, not just child
buttons. Ensure `#record` cannot start recording via `R` outside allowed context;
provide a distinct active-recording stop affordance visible in all libraries.
Use existing `PlayerDock` as the sole transport; preserve key bindings where
possible, route global transport actions to the active owner and library actions
to the focused library. Add podcast form on demand, with keyboard focus restored
on cancel/submit. Validate terminal sizes and scroll/focus, not just widget flags.

## Acceptance gates for integration

- Cross-product of three libraries, four audio owners and recording inactive/active.
- Navigate Radio -> Music -> Podcasts -> Radio during each active/paused source:
  no extra start/stop, no loss of session identity, position, queue or recording.
- No radio filters, station details or new Record action in Music/Podcasts;
  active recording can still be stopped from every view. Unsupported capability
  paths and keyboard/context actions must be tested.
- Global Play/Stop semantics must not silently start a station from a foreign
  library. Explicit Play on a library item may switch ownership via existing
  lifecycle. Stale callbacks and profile changes cannot target a previous view.
- GTK: real Wayland, keyboard navigation, narrow window, dark/light themes;
  Textual: keyboard, 80x24 and wide terminal, stable focus and readable controls.
- Preserve U1 observed duration/position and D1 resume evidence. Re-run only
  affected tests and real integration scenarios. Recheck full regression at M3-006.
- TUI catalog hit/empty/unavailable requires actual instrumented calls, not only
  operator answers. Preserve counts even when a gate fails. No live Apple requests.

## Open items

Radio AF_UNIX long-path robustness is a separate product delta; the short private
runtime fixes the laboratory only. Web startup latency remains a documented
performance debt (paired R5 samples 6 s and 13 s). Real-device HTTPS/mobile and
independent audit remain open. No release or deployment is authorised by u2a.

## GTK U2b implementation notes

- The stack hosts existing radio widgets, a lazily attached local library and a
  lazily attached podcast library. Only supported sources receive tabs. Leaving
  a page retains its widget/model and any in-flight explicit operation. No
  playback ownership changes on navigation. The main window remains the transient
  parent of folder chooser and unfollow confirmation.
- Add podcast is an expander (initially open for an empty library), with the
  existing explicit catalog/RSS workflow. Refresh remains explicit in the page.
- The bottom area owns the current title, state and transport, including local
  transport only while music is active. Idle Play is routed to the visible
  library. Radio details remain in Radio. Start recording uses the shared policy
  and stop recording remains accessible across views. Radio import/add commands
  in the global application menu explicitly navigate to Radio first.
- The legacy dialog attachment path remains supported internally; production
  MainWindow uses only embedded pages. Local library filtering and more extensive
  spacing/focus refinements are deferred until visual acceptance.


## TUI U2c implementation notes

- The permanent navigation row exposes Radio, Music, Podcasts and a separate
  global Themes shortcut. Ctrl+R/L/K selects libraries; existing Radio shortcuts
  remain. Radio toolbar, filters, table and sidebar are hidden as a unit in the
  finite libraries; the existing PlayerDock stays mounted.
- Returning through Radio restores the previous Radio list, selection and mode.
  An explicit Radio command can still replace the list. Existing cancellation,
  profile and generation guards are preserved; leaving a podcast view continues
  to invalidate pending catalog/preview operations. Radio metadata is a compact
  active-source line; recording has a separate stop affordance independent of
  navigation. Both mouse and keyboard paths check the recording context.
- Add podcast opens a dedicated scrollable form instead of taking rows from the
  episode table. Back to episodes/Escape restores table focus; successful Follow
  returns to the list. The original form actions and provider policy remain.
  There is no implicit playback from the hidden episode table.
- Native transport panels, timing coordinator, storage, and Web/GTK code are
  unchanged. Real visual/keyboard acceptance (including narrow terminal sizes)
  and instrumented hit/empty/unavailable catalog coverage remain required.

### U3b — Complete runtime TUI theme cascade

All six bundled TCSS themes retain their original colors. Each now styles the
native navigation, local and podcast libraries, catalog forms, select overlays,
table components, focus and disabled states, and the shared player dock.
Widget CSS still owns geometry. Theme changes replace the single file source
in a copied Textual stylesheet and parse it before replacing the live sheet;
widget CSS, mounted widgets, selection and playback ownership are preserved.
The same native cascade handles preview, restore, apply and future mounts.
Invalid theme syntax must leave the previous stylesheet and path untouched.

Themes is a settings view, not a radio library: hide radio search, filters,
data usage, favorite operations and start recording. Retain the theme table
and details, shared playback dock and stop-recording action when applicable.
The recording shortcut cannot start a new recording from Themes.
No new provider requests, database changes or playback operations are introduced.
