# Changelog

All notable changes to FluxTuner will be documented in this file.

The format is inspired by Keep a Changelog, and this project uses semantic versioning where possible.

 ---

## [Unreleased]

### Added

- Nothing yet.

### Changed

- Nothing yet.

### Fixed

- Nothing yet.

## [1.12.0] - 2027-01-01

### Added

- Responsive Web public activity cards, weekly community activity and discovery fallbacks for sparse rankings.
- Account-level community statistics participation controls; opting out removes retained listening contributions and prevents new ones without deleting personal history or libraries.
- Prospective aggregate rankings using verified public catalog metadata, disabled by default until the operator configures a UTC activation date after user notice.

### Changed

- Public favorite and playlist totals exclude inactive and unapproved accounts.
- Preserve existing ranking thresholds and explicit station publication; clarify the distinction between shared recommendations and popularity rankings.
- Improve mobile layout and update all 14 Web locales.

### Upgrade and privacy notice

- SQLite migrates from schema 17 to 18. Back up persistent data and test restoration before upgrading. Version 1.11.0 cannot open schema 18; restore the matching pre-upgrade backup and image together for rollback.
- Weekly aggregates are enabled on upgrade independently of automatic catalog rankings and may include the preceding seven completed UTC days. Inform users and document the applicable lawful basis, including retained contributions, before deploying. Participation is enabled by default; users can opt out in Account. Aggregation does not guarantee anonymity in small communities.
- Leave `FLUXTUNER_WEB_CATALOG_STATS_FROM` unset until the separate activation requirements in [Web documentation](docs/web.md) are met. Never set an initial date on or before the UTC day of notice; a retrospective date may publish retained contributions. No historical import or remote backfill is performed.

## [1.11.0] - 2026-12-31

### Added

- Nothing yet.

### Changed

- Nothing yet.

### Fixed

- Nothing yet.

### RFC #431 completion and qualification

- Podcast libraries, feed subscriptions and playback across Web, GTK and TUI.
- Shared navigation between radio, local audio and podcasts, with a single player.
- Experimental opt-in Apple podcast discovery, disabled by default.


- Shared protected networking is MIT-licensed; Web/server components remain Web-NC.
- Browser test waits preserve strict CSP without changing production behavior.
- Documented podcast DNS and client playback boundaries, and access-log minimization.


- Dependency license declarations are an inventory, not legal clearance or an SBOM.
- Podcast start latency and synchronous DNS limitations remain documented residuals.

## [1.10.0] - 2026-12-26

### Added

- Local MP3 music libraries in GTK and TUI using mpv, and in Web using the existing browser audio player (RFC #426).
- Continuous queues, Previous/Next, shuffle, repeat, pause/resume and seek; shared radio/local playback controls.
- GTK and TUI directory selection and refresh, with remembered profile directories; Web file/folder selection, filtering, pagination and active-track indication.
- Web local music remains on the device, with no uploads, server music storage or radio history entries. Recoverable browser playback rejections retain the next track or paused position.

### Changed

- Shared native local playback coordination and persistent TUI bottom player dock; Web local transport follows the active session across views.
- Updated user and architecture documentation for all three interfaces.

### Compatibility notes

- Native local audio requires mpv (0.37.0 or newer); MP3 only. Use trusted directories and finalized recordings. Browser folder selection depends on browser support; selections are not persisted across reload or logout. An already-loaded Web app can play selected local files without internet, but cold offline startup is not supported.
- No new runtime dependencies or SQLite migration: schema remains 15 from v1.9.0. Back up persistent data before upgrading.
- See [usage](docs/usage.md#local-audio-library-gtk-and-tui) and [release validation](docs/release-validation-1.10.0.md).

## [1.9.0]

### Added

- Private administrator user activity dashboard with rolling registration and activity counts, last login and last activity, manual refresh and 14-language support.
- Optional local activity tracking with a 600-second adaptive heartbeat for visible tabs or background audio, without extending authentication sessions or adding external analytics.

### Changed

- Coalesce user activity writes across sessions, limit SQLite contention and round administrative timestamps older than 24 hours down to the hour. Presence is approximate, not a measure of listening duration.

### Upgrade and rollback notice

- The existing SQLite database migrates from schema 14 to schema 15. Back up and verify persistent data before upgrading; version 1.8.3 cannot open schema 15. Restore the matching pre-upgrade backup and old version together for rollback.
- Tracking is enabled by default; inform users before enabling it. Set `FLUXTUNER_WEB_ACTIVITY_ENABLED=false` to opt out. See [Web user activity and backup guidance](docs/web.md).

## [1.8.3] - 2026-12-06

### Fixed

- Display unverified names from the active profile's playback history in favorites and playlists when canonical names are missing, without changing station metadata or publication consent.
- Stage historical suggestions on the current recovery page in one action; review and save explicitly without overwriting existing drafts.
- Keep private history labels available regardless of the number of newer playback entries, using exact profile and station identity.
- Respect explicit recovery exclusions when staging suggestions again; reject obvious placeholders and HTTP(S) URL-shaped names.
- Show all publication blockers together in a visible and accessible explanation, including missing descriptions and unsafe stream URLs.

### Compatibility notes

- SQLite schema remains at 14. Historical display hints do not restore owner descriptions until explicitly reviewed and saved. No automatic publication or URL normalization is introduced.
- Some legacy descriptions may still require manual identification. Streams that do not meet public URL safety rules remain private.

## [1.8.2] - 2026-12-06

### Fixed

- Review and restore missing legacy station names in batches across favorites and playlists, without copying shared metadata or publishing on a user's behalf.
- Preserve recovery drafts across pages and navigation, isolate row errors, require individual review of historical suggestions, and report atomic save results.
- Listen to stations for identification without changing playback history, daily counts or public play contributions.
- Dismiss recovery summaries without losing drafts and distinguish unrecoverable entries from unavailable rows.
- Invalidate expired Web sessions consistently across tabs, discarding private state without stale responses affecting newer sessions.

### Compatibility notes

- SQLite schema remains at 14. Legacy description recovery is explicit, profile-scoped and does not change valid names or create publication consent.
- Back up the database before upgrading; see [Web backup and upgrade guidance](docs/web.md).

## [1.8.1] - 2026-12-05

### Fixed

- Keep daily station discovery useful on new instances with an independent catalog fallback, respecting provider opt-out and private favorite ownership.
- Identify suggestion provenance, link to enabled catalog exploration and report catalog loading failures without repeated warnings.
- Keep public discovery actions synchronized across logout and recheck provider availability after sign-in.
- Exclude FastAPI releases incompatible with OpenTelemetry 1.46 to prevent HTTP 500 errors.

### Compatibility notes

- SQLite schema remains at 14; no database migration is introduced by this release.

## [1.8.0] - 2026-12-03

### Added

- Bundled independent radio catalog and extensible discovery providers.
- Web favorite description review count, with explicitly selectable unverified history names.

### Changed

- Owner-scoped station metadata and schema 14; see the backup and upgrade guide before updating.

### Fixed

- Harden external provider results, station identity and public publication eligibility.
- Clarify catalog-owned names, report filtered results by provider, and deduplicate lookup failure diagnostics.
- Preserve unverified history names on placeholder playback, distinguish filtering from provider outages,
  clarify personal description review, and cover assisted restoration in browser CI.

### Compatibility notes

- Back up the database before upgrading. Schema 14 is not compatible with
  FluxTuner 1.7.3; see [Web backup and upgrade guidance](docs/web.md).
- Review personal descriptions flagged after a Web upgrade. Historical names
  are unverified suggestions and are never applied or published automatically.

## [1.7.3] - 2026-11-28

### Changed

- Synchronize Web sessions across tabs with credential-free notifications and
  revalidation on focus. Replacing a session reloads the document to discard
  private state, including when the same user receives a new token.
- Strengthen Web Content Security Policy and expand browser acceptance coverage
  for navigation, sessions and all fourteen supported locales.

### Fixed

- Preserve deep links, browser history and voluntary navigation during pending
  requests, including first-administrator setup and missing library entities.
- Ignore stale authentication and library responses from earlier sessions.
- Prevent unhandled playback promise rejections while preserving retry behavior.
- Translate dynamic feedback and recover unavailable language catalogs with
  bounded timer and connectivity retries without overriding user selections.
- Provide a persistent live region for unavailable library entities.
- Reject new Web playlist names containing slashes or consisting only of dots,
  including imports and recommendations. Reject sending recommendations with
  such source names. Preserve updates to existing routable dot-only playlists
  (three or more dots). Existing pending recommendations with invalid names
  require an explicit valid destination via the API or can be rejected.
- Provide authenticated, CSRF-protected deletion by name for legacy playlists
  that cannot be addressed by historical path-based routes.

### Compatibility notes

- GTK and TUI retain their naming rules. Legacy playlists with slashes or one
  or two dots cannot be opened or exported through Web routes; they can be
  deleted through Web or managed using GTK/TUI. Preserve their contents before
  deletion if needed.

## [1.7.2] - 2026-11-26

### Added

- Galician, Basque, Italian, Polish and Russian translations for
  FluxTuner Web, expanding language support from nine to fourteen locales.
- Language-specific plural forms for Italian, Polish and Russian,
  using the existing internationalization engine.

### Changed

- Expanded catalog validation, regional locale resolution and browser
  acceptance coverage to all fourteen supported languages.
- Updated translation contribution documentation and plural conventions.

### Translation review

- Galician, Basque, Italian, Polish and Russian translations are initial
  community-review editions. Native speakers are encouraged to suggest
  improvements.
- Feedback remains welcome for the Chinese, Korean and Japanese
  translations introduced in 1.7.1.

## [1.7.1] - 2026-11-26

### Added

- German, Simplified Chinese, Traditional Chinese, Korean and Japanese
  translations for FluxTuner Web, expanding language support from four
  to nine locales.
- Script-aware Chinese locale resolution, including regional browser
  language preferences.

### Changed

- Expanded internationalization coverage across catalog validation,
  browser behavior, responsive layouts and packaged distributions.
- Updated translation contribution documentation.

### Translation review

- German has received linguistic feedback from a German speaker.
- Chinese, Korean and Japanese translations are initial community-review
  editions. Native speakers are encouraged to suggest improvements.

## [1.7.0] - 2026-11-24

### Added

- FluxTuner Web internationalization with English, Spanish,
  Valencian and French translations.
- Automatic browser language detection and persistent manual
  language selection.
- Locale-aware pluralization, number formatting and dates.
- Translation contribution guide for community contributors.
- Browser-based localization regression tests in CI.

### Changed

- Localized navigation, account management, administration,
  playback controls, station discovery, libraries, playlists,
  imports, remote subscriptions and recommendations.
- Early and parallel language catalog loading with graceful
  fallback and recovery after transient failures.
- Language changes preserve playback and user data without
  reloading the application.
- Language catalogs included in versioned static assets
  and distribution packages.
- Responsive language selector integrated into mobile navigation.

### Fixed

- Mobile header stability and navigation drawer positioning.
- Localized user-facing API errors and Media Session fallbacks.
- Player live-region scope for improved accessibility.
- SQLite query-plan regression test compatibility.

## [1.6.2] - 2026-11-24

### Fixed

- Show the most recently added favorites first in FluxTuner Web, making
  newly accepted station recommendations easier to find (#401).
  The ordering of shared storage, GTK/TUI favorites, playlists and
  portable exports remains unchanged.

## [1.6.1] - 2026-11-23

### Upgrade and rollback notice

- FluxTuner Web 1.6.1 advances SQLite from schema v9 to v11.
  The migrations add a favorites lookup index and persistent public-play
  contribution tracking. Back up all persistent application data and create
  a verified, consistent SQLite backup before upgrading.
- Returning to Web 1.6.0 requires restoring its matching pre-upgrade
  database and persistent data alongside the previous application image.
  Switching only the image is not a safe rollback procedure.
  See `docs/secure-web-deployment.md`.

### Changed

- Indexed favorites by station to improve public-query performance (#394).
- Cached public aggregates and shortened discovery write locks to reduce
  database contention and repeated query work (#397).

### Fixed

- Added contextual acceptance feedback and direct navigation to Favorites
  or the imported playlist for shared recommendations (#399).

### Security

- Prevented shared-catalog tampering and forged station-publication
  operations (#395).
- Bounded public-play contributions to protect rankings against inflated
  activity and introduced persistent contribution accounting (#396).
- Hardened browser security policy and publication consent validation (#398).

## [1.6.0] - 2026-11-21

### Upgrade and rollback notice

- FluxTuner Web 1.6.0 migrates SQLite from schema v5 (used by
  Web 1.5.2) to schema v9. Returning to 1.5.x requires restoring
  the corresponding pre-upgrade database backup; switching only the
  application image is insufficient. Back up persistent data before
  upgrading and consult `docs/secure-web-deployment.md`.

### Added

- Extended Web station and playlist portability with authenticated M3U/PLS
  exports and user-to-user recommendations within an instance.
- Added owner-scoped publication controls for favorite stations and eligible
  custom station discovery, with conservative stream URL checks (#377–#380).
- Expanded the public landing page with cached artwork for top stations,
  seven-day trends, daily station discovery and popular genres.
- Added a short-lived anonymous discovery selection that can be redeemed
  after sign-in, with CSRF verification and persistent rate limits.

### Changed

- Added bounded retention of recommendation history metadata: 30 days after
  resolution or expiry, with batch cleanup through Web maintenance.

### Security

- Restricted public genre output to recognized categories with activity
  thresholds; public discovery responses do not expose stream URLs.
- Prevented private custom station names and artwork from appearing in public
  top-station and trending rankings without active owner publication consent.


## [1.5.2] - 2026-11-17

### Added

- Preserved station artwork metadata from Radio Browser for use across
  FluxTuner frontends (#355).
- Added secure station artwork download and caching with bounded,
  validated retrieval (#356).
- Displayed cached station logos in the Web station interface and player
  without altering playback behavior (#357, #358).
- Displayed cached station logos in the GTK desktop station list (#359).

### Changed

- Improved multiword station searches with bounded per-term fallback and
  relevance ranking that prioritizes all-word matches regardless of word
  order (#360).
- Avoided unnecessary fallback requests when literal search results are
  sufficient (#360).

### Fixed

- Prevented short search terms from matching inside unrelated words, such
  as `ser` within `Service` (#360).

## [1.5.1] - 2026-11-13

### Added

- Added centralized GTK preferences, including persistent appearance settings
  and dedicated General, Appearance and Storage sections (#343).
- Added independent configurable destinations for continuous recordings
  and optional Brynse track ripping (#344).
- Added direct folder-opening actions and improved GTK Storage layout (#351).

### Changed

- Reorganized GTK application menus and actions (#345).
- Updated the Brynse integration documentation and validation contract (#350).

### Fixed

- Improved GTK remote M3U import callback cleanup (#340).
- Improved Brynse MP3/AAC identification when stream MIME headers are missing
  or unusable (#342).

### Documentation

- Reconciled historical TUI metadata and GTK refactoring audit completion
  status to distinguish resolved work from outstanding tasks (#353).

## [1.5.0] - 2026-11-03

### Added

- Added an isolated GTK4/Xvfb CI smoke test exercising FluxTuner's real
  appearance resources, light/dark themes and window lifecycle (#336).

- Added persistent, content-addressed Web static snapshots with
  immutable caching and verified publication (#307).
- Added explicit versioned-static activation to the example Compose
  deployment and documented persistent storage requirements (#312).

### Changed

- Deferred off-screen station-card rendering for improved Web responsiveness (#320).
- Simplified Web composition, CLI command dispatch and PLS parsing without
  changing their public behavior (#321).
- Extracted GTK recording, ripping, shutdown, library, station-list and
  context-menu responsibilities into focused controllers and services
  (#322, #323, #324, #325, #326).

- Deferred Web administration, station imports, remote subscriptions,
  and custom station controls until first use, reducing the initial
  JavaScript module graph while preserving session safety (#314).
- Improved visible recovery feedback for failed track metadata requests
  while retaining bounded polling and existing track titles (#314).

- Improved remote catalog identification and mobile navigation (#310).
- Added safe stale-temporary cleanup and clearer diagnostics for
  damaged static snapshots (#312).

### Fixed

- Rejected malformed bracketed Web station and collection URLs instead of
  returning HTTP 500, including favorites, import and subscriptions.
- Released unsuccessful authentication-state HTTP response bodies to avoid
  leaving anonymous initialization requests unread.
- Prevented native login form submission before Web JavaScript initialization
  completes (#328).
- Preserved iOS lock-screen media controls across pause transitions and
  reconciled external audio resume intent (#329, #330).
- Rejected embedded credentials in remote import and subscription URLs before
  network access (#332).
- Explicitly released unsuccessful Web metadata HTTP response bodies while
  preserving playback and polling behavior (#334).

- Reject unsupported remote collection URL schemes with HTTP 400 before
  network access and prevent storage of private API responses (#313).

- Preserved HTML representation length on HEAD requests (#308).
- Aligned versioned static HEAD/GET representation headers (#312).
- Made legacy CSS explicitly revalidatable and removed an obsolete
  favicon declaration (#312).

## [1.4.1] - 2026-10-28

### Added

- Added a unified Web library with My stations and Remote catalogs
  navigation, including browsing and playback of subscribed catalog
  snapshots (#303).
- Added browser history and deep links for catalog navigation (#303).

### Changed

- Moved remote subscription management into contextual library actions
  and synchronized catalog views after subscription changes (#303).
- Improved Web navigation state, accessibility and regression coverage
  across desktop and mobile workflows (#303).

### Fixed

- Replaced the unrelated Web SVG favicon with the official FluxTuner
  application icon used by Flatpak (#304).

## [1.4.0] - 2026-10-27

### Added

- Added bounded PLS station-collection import through the existing GTK, TUI
  and Web preview/confirmation workflow (#253).

- Added local M3U/M3U8 station imports in GTK, TUI and Web with preview, destination playlist
  selection, duplicate reporting and atomic persistence that preserves existing
  station metadata and personal favorite names and tags.
  TUI imports use Ctrl+O, with background file reading and saving, profile
  validation, cancellation before saving and a destination playlist summary.

- Added manual station creation to the TUI with Ctrl+N and to Web through
  the navigation menu and Favorites library actions, reusing shared
  validation and duplicate handling.

- Added manual station creation from the GTK application menu, using a shared core service with profile-specific names, duplicate protection and atomic library writes.

- Added a GTK application menu with appearance settings, an About dialog using the packaged application icon, and coordinated Quit with Ctrl+Q / Command+Q.

- Added profile-aware persistent playlist management in GTK, including
  creation, deletion, contents and a reusable station-to-playlist picker.
- Added station context-menu actions to add to a saved playlist and remove
  from the currently displayed playlist.

- Added profile-scoped local station search, combined Radio Browser discovery
  and source-aware discovery across GTK, TUI and Web (#273, #274, #281).
- Added persistent profile-scoped multi-source station provenance (#276).
- Added remote M3U/PLS station collection imports by URL with controlled
  network access and preview/confirmation workflows (#254).
- Added profile-owned remote catalog subscriptions and refresh workflows (#255).
- Added responsive Web navigation with a desktop sidebar, accessible mobile
  drawer, browser history, deep links and authenticated destination restoration
  (#300).

### Changed

- Updated the optional Brynse integration for automatic filename ordering (#246), then repinned to Brynse v0.1.1 at revision `e8418776e54ba7df4f3c5abeca5dc1033c7322c6` after the recovery compatibility fix (#290). FluxTuner preserves original track metadata and finalized paths.
- Added a dedicated CI job that installs pinned Brynse and FFmpeg,
  executes real radio integration contracts, and rejects skipped or
  missing contract coverage (#266), including verification of the
  installed pinned revision.

- GTK places saved playlists prominently in the sidebar and folds favorite
  tag filters into a secondary "Filter favorites" section.

- Improved Web static delivery with selective gzip compression, conditional
  revalidation and documented production caching checks (#285, #286).
- Reduced redundant Web metadata UI updates (#263).
- Added a dedicated Web Account section and reorganized navigation (#293).
- Reduced initial Web HTML transfer with precomputed gzip, representation-
  specific ETags and conditional responses (#301).
- Optimized Web branding using a smaller WebP header icon and SVG favicon
  while preserving the original icon for Media Session (#301).

### Fixed

- Fixed direct Web radio playback for streams without CORS headers by
  removing stale `crossorigin` attributes before assigning the audio
  source, while preserving Media Session metadata and playback lifecycle
  handling.

- Web library operations use the authenticated user's default profile when
  no profile is requested, independently of the desktop's active profile.

- Improved recovery-code regeneration reauthentication and corrected recovery
  dialogs appearing behind mobile navigation (#264, #284).
- Hardened remote import errors, bidirectional metadata handling and literal
  display of untrusted TUI station metadata (#288, #289).
- Fixed Web remote subscription dialog state restoration (#297).
- Limited remote subscription refresh receipts to one current receipt per
  user/profile/source, removed consumed receipts and added expired receipt
  maintenance (#301).
- Improved GTK recording shutdown supervision with confirmation and bounded
  worker deadlines (#268).

### Security

- Strengthened type-checking and pinned Brynse integration contract coverage
  in CI (#266, #279).

## [1.3.0] - 2026-10-18

### Added

- Added a native GTK station context menu for playback, favorites,
  clipboard, safe homepage opening and capability-aware session recording.
- Added optional Brynse integration through its public radio API, with a
  headless ripping service, profile-scoped output directories and GTK station
  context-menu actions to start and stop track ripping.
- Added automated coverage for availability, requests, outputs, errors,
  worker lifecycle, GTK coordination and application shutdown.

### Changed

- GTK actual shutdown now requests ripping stop and waits asynchronously for
  both workers before completing window close or tray Quit.

### Fixed

- Fixed GTK context-menu popover surfaces in dark and light appearances.
- Fixed GTK4 clipboard copying on Wayland.
- Fixed source archives omitting the pinned optional Brynse requirements.

### Documentation

- Documented optional Brynse installation, GTK usage, output paths, lifecycle,
  validation evidence and remaining Linux/Flatpak integration limits.


## [1.2.3] - 2026-10-16

### Added

- Added self-service Web password recovery using server-generated recovery
  codes that are shown only when issued and stored only as hashes.
- Added authenticated recovery-code regeneration and automatic first-set
  issuance for approved active users that do not yet have recovery codes.

### Changed

- Replaced the anonymous administrator-approved password-change request flow
  with recovery-code possession as the proof required for self-service password
  recovery.
- Retired the legacy password-change request API, administrator review UI and
  runtime helpers while preserving the legacy database table for compatibility.
- Administrative, setup and CLI password resets now invalidate previously
  issued recovery codes.
- Added explicit SQLite schema versioning and moved schema preparation and
  migrations out of normal Web request paths into controlled startup and
  initialization paths.
- Added bounded maintenance for ephemeral Web authentication data: expired
  sessions are purged and login/recovery attempts are retained for 24 hours,
  with maintenance throttled to at most once per hour.
- Reduced persistent Web player rendering work by removing backdrop blur from
  persistent UI surfaces and limiting overflowing track-title animation.

### Fixed

- Hardened the previous password-change flow against anonymous session
  revocation, request overwrite and approval/submission races before replacing
  that flow with recovery codes.
- Recovery attempts are rate-limited independently from normal login and are
  rejected before expensive password hashing once the recovery limit is reached.
- Successful verified recovery revokes existing sessions and rotates the full
  recovery-code set.
- Serialized SQLite schema upgrades so concurrent initializers cannot apply the
  same migration twice, and reject databases newer than the supported schema.
- Released browser audio stream resources when playback is paused instead of
  retaining the live stream connection while preserving normal resume behavior.
- Restarted bounded overflowing track-title animation when metadata changes
  between long tracks.
- Kept intentional browser pauses stable when late media teardown events arrive
  after the stream source has been released.

### Documentation

- Updated Web recovery, architecture and smoke-test documentation for the
  1.2.3 behavior.


## [1.2.2] - 2026-09-04

### Fixed

- Improved `com.canonical.dbusmenu` compatibility for Linux
  StatusNotifierItem tray menus.
- Fixed right-click tray menus on XFCE falling back to the XFCE panel context
  menu.
- Added broader DBusMenu method and signal support.

### Internal

- Improved tray protocol test coverage.
- Fixed JavaScript metadata tests under Node.js by explicitly injecting
  `navigatorRef`.
- Updated the JavaScript syntax gate to validate the browser entrypoint as an
  ES module.
- Added Bandit to the development dependency set.
- Simplified development installation through `.[dev]`.


## [1.2.1] - 2026-09-03

### Fixed

- Fixed packaged GTK installations failing at startup with
  `ModuleNotFoundError: No module named 'fluxtuner.gui.tray'` by including the
  Linux tray subpackage in Python distribution artifacts.

### Internal

- Extended installed-wheel smoke tests in CI and the release workflow to import
  the GTK tray package from the built artifact.


## [1.2.0] - 2026-09-02

### Added

- Added optional radio stream recording to the Textual TUI and GTK4 desktop GUI.
- Added FFmpeg-based stream-copy recording with Matroska audio output and no transcoding.
- Added profile-scoped recording metadata persistence in SQLite, including station,
  timestamps, logical duration, file size, status and output path.
- Added safe, unique recording filenames under the FluxTuner data directory.
- Added automatic Linux system tray integration for the GTK frontend using
  StatusNotifierItem and DBusMenu over Gio/D-Bus, without a new runtime dependency.
- Added tray actions for restoring the main window, showing the current station,
  stopping playback and quitting FluxTuner.
- Added the FluxTuner application icon as a packaged GTK asset for tray use.

### Changed

- Recording and playback are independent: a selected station can be recorded without
  being played, and playback changes do not interrupt an active recording.
- FFmpeg recording input is paced in real time so live/HLS sources are not consumed
  faster than wall-clock time.
- Active recordings are finalized cleanly when the TUI or GTK application exits.
- GTK closing behavior now hides the main window and keeps playback and recording
  running when a compatible Linux StatusNotifierWatcher is available.
- GTK falls back to the traditional close-and-exit behavior when tray registration is unavailable.

### Fixed

- Fixed live streams that could produce substantially more recorded audio than the
  user-requested wall-clock recording time.

### Documentation

- Documented local recording requirements, storage location and current TUI/GTK scope.

### Internal

- Added recording lifecycle, FFmpeg backend, persistence, path-generation, TUI and GTK
  recording coverage.
- Validated stream-copy recording with MP3, AAC, Opus and HLS sources.
- Added isolated Linux tray backend coverage, packaged-icon checks and GTK close-to-tray lifecycle coverage.
- Tray lifetime uses `GApplication.hold()` / `release()` and a dedicated D-Bus connection so notifier removal is clean and does not affect GTK's shared bus.


## [1.1.0] - 2026-09-01

### Added

- Added GTK appearance selection with System, Dark and Light modes.
- Added persistent GTK appearance preferences.
- Added runtime appearance switching without restarting FluxTuner.
- Added dedicated light and dark GTK palettes.

### Changed

- GTK System appearance now follows `gtk-interface-color-scheme` when GTK exposes
  the desktop color-scheme preference.
- GTK styling is now split into shared layout rules and appearance-specific palettes.
- Added the GTK appearance selector to the application header.

### Documentation

- Documented GTK appearance behavior and platform fallback semantics.

### Internal

- Added GTK appearance resolution, persistence and runtime-switching test coverage.
- Added coverage for dynamic system color-scheme changes.

### Notes

- On Linux environments where GTK exposes the system color scheme, System mode
  follows the desktop appearance dynamically.
- On macOS setups where GTK reports the system color scheme as unsupported,
  System mode falls back to GTK's native/default appearance. Explicit Dark and
  Light modes remain available.

## [1.0.8] - 2026-08-25

### Changed

- Changed Web sessions from a fixed lifetime to renewable inactivity-based
  expiration, with throttled renewal and a configurable absolute lifetime.
- Suspended Web metadata polling while the page is hidden and added an immediate
  refresh when an actively playing page becomes visible again.

### Fixed

- Fixed active Web users being forced to sign in again exactly 24 hours after
  authentication.
- Fixed mobile Web playback remaining stopped after a temporary network loss by
  adding bounded automatic reconnection that preserves explicit pause, stop,
  station changes and listening-history semantics.

## [1.0.7] - 2026-07-19

### Changed

- Consolidated the post-1.0 architecture, documentation and maintenance workflow
  after completing the Web refactor.
- Aligned README, usage, development, contribution, deployment, security,
  licensing, Flatpak and release documentation with the current platform.
- Clarified the split between the MIT-licensed local interfaces and the
  non-commercial Web/server edition.
- Standardized release preparation around `make gate`, clean package builds,
  installed-wheel smoke tests and annotated tags created only after CI and merge.
- Updated GitHub Actions checkout and Python setup actions to their current major
  versions across CI, release and Flatpak workflows.

### Fixed

- Removed an obsolete Flatpak workflow trigger for the deleted
  `feature/flatpak` branch.
- Fixed stale and duplicated release instructions that could validate the source
  checkout without validating the generated wheel.
- Fixed Flatpak documentation that no longer matched the checked-in dependency
  manifest and AppStream validation flow.

### Documentation

- Added and expanded architecture, usage, development, Web, container,
  deployment, security, licensing, release and smoke-test guidance.
- Documented the canonical package version source, release gate, artifact
  workflow and separation between upstream releases and Flathub updates.
- Preserved refactor roadmaps and validation records as historical engineering
  context while removing active documentation drift.

### Internal

- Added package artifact smoke tests to CI and release workflows.
- Added release tag-to-package-version validation.
- Aligned CI, release and Flatpak workflow maintenance after the repository-wide
  cleanup and consolidation pass.

## [1.0.6] - 2026-07-12

### Changed

- Completed the post-1.0 Web architecture refactor while keeping `fluxtuner/web/app.py`
  and `fluxtuner/web/static/app.js` as focused composition roots.
- Split shared SQLite persistence into focused domain modules for users, profiles,
  stations, favorites, history, playlists, password changes and public statistics,
  while retaining compatibility wrappers and schema/bootstrap ownership in `db.py`.
- Split the Web stylesheet into focused shell, public, auth, forms, dialogs,
  dashboard, stations, player and admin stylesheets.
- Made the Web player state model explicit with validated `idle`, `loading`,
  `playing`, `paused` and `error` transitions.
- Made playback attempt replacement, pause, stop and lifecycle recovery deterministic,
  including conservative offline/online behavior that requires explicit resume.
- Clarified FluxTuner's terminal, desktop and self-hosted Web positioning, private
  non-commercial Web use, commercial licensing path and external catalog/stream
  dependencies.

### Fixed

- Prevented stale asynchronous Web playback attempts and late `playing`, `pause` or
  `waiting` events from overwriting the current player state.
- Fixed Web lifecycle reconciliation across connectivity, visibility, `pagehide` and
  `pageshow` events.
- Fixed responsive Web layout ownership and regressions while extracting feature-local
  CSS boundaries.

### Documentation

- Added an architecture refactor roadmap and marked the Web JavaScript boundary and
  player state-model phases complete.
- Added a transparent engineering-process document describing AI-assisted development
  under human direction, review, validation and release responsibility.
- Expanded README guidance for Docker Compose, self-hosting, licensing and platform
  privacy boundaries.

### Internal

- Added executable Node-based contracts for browser modules, bootstrap ordering,
  player runtime delegation, state transitions, playback replacement and lifecycle
  reconciliation.
- Added focused storage tests and compatibility-boundary coverage for the extracted
  domain persistence modules.
- Added source-boundary and CSS ownership tests to protect the completed refactor.

## [1.0.5] - 2026-07-08

### Added

- Added a new FluxTuner TUI theme inspired by the project landing page.
- Added richer Web player diagnostics for audio state, Media Session metadata and recent playback events.

### Changed

- Refactored FluxTuner Web JavaScript from one large entrypoint into focused ES modules.
- Improved Web player state handling for slow, failed, retried and interrupted streams.
- Improved Android and iOS Media Session handoff with stronger metadata, artwork and mobile lifecycle handling.
- Improved first-run setup, request access, password recovery and Admin account form layouts.
- Improved the Player debug panel so the current snapshot, recent events and exported log are clearly separated.
- Kept the Admin view stable after user and password request actions while refreshing dashboard data silently.

### Fixed

- Fixed invalid Web manifest JSON.
- Fixed static JS module packaging in source and wheel distributions.
- Fixed stale JS/module caching behavior for Web assets.
- Fixed login and account recovery feedback visibility.
- Fixed Admin action layout issues on mobile.
- Removed noisy production console output from best-effort playback history recording.

### Internal

- Added and updated tests for Web modules, dashboard behavior, setup, admin flows, player debug and Media Session handling.

## [1.0.4] - 2026-07-02

### Added

- Added an admin-only user deletion API that removes the user and related Web sessions, favorites, playlists, history and password change requests.
- Added a compact Admin user danger zone with strong confirmation for deleting a user and all related data.
- Added the total number of approved Web users to anonymous public stats.
- Added an admin-only opt-in Web player debug panel with event snapshots, copy/export controls and downloadable logs for mobile playback diagnostics.

### Changed

- Deduplicated Web player and Media Session logic so browser, mobile and external media controls use a single playback flow.
- Improved the Admin player debug panel layout on mobile so it no longer widens the page.
- Kept external Media Session stop actions conservative by pausing and preserving the current station instead of clearing playback state.

### Fixed

- Fixed admin user management lacking a real destructive-delete path for removing stale or test accounts.
- Fixed Web player Media Session handlers being registered through overlapping paths, which could cause inconsistent playback behavior after search, pause, resume or external controls.
- Fixed public stats copy and rendering so anonymous platform usage can include user count without exposing usernames, sessions, IP addresses or timestamps.

### Security

- User deletion remains admin-only, CSRF-protected and blocks self-delete.
- Public user stats expose only an anonymous aggregate count of approved active users with passwords configured.
- Player debug logging is local, opt-in and admin-facing; it is intended for diagnostics and can be disabled per browser.

## [1.0.3] - 2026-07-01

### Added

- Added anonymous public Web activity stats under the login screen.
- Added a public Web stats endpoint with aggregate play, favorite and playlist counts.
- Added visible Web password requirements to setup, access request and password change forms.

### Changed

- Polished the public Web entry experience with a clearer intro, compact login card and improved stats layout.
- Improved Web button styling across dark and light themes.
- Improved mobile live-stream handling by treating external media controls as soft pauses and restarting live streams when playback resumes.

### Fixed

- Fixed public Web dialog Escape handling and hover contrast regressions.
- Fixed Web login form spacing so username, password and submit controls do not overlap.

### Security

- Public stats expose only anonymous aggregate counts and top station names, without users, profiles, stream URLs, IPs or timestamps.

## [1.0.2] - 2026-07-01

### Added

- Added Web password change requests for private server deployments.
- Added a public password change request form where users choose a new password that only becomes active after administrator approval.
- Added admin UI actions to approve or reject pending password change requests.

### Changed

- Non-admin users with a pending password change request are prevented from logging in with the old password until the request is resolved.
- Active sessions for non-admin users are revoked when a password change request is created.
- Standardized visible Web timestamps as `YYYY-MM-DD HH:mm` in the user's local browser time.

### Security

- Password change requests store only password hashes, never plaintext passwords.
- Public password change requests use a generic response to avoid revealing whether an account exists.
- Administrator accounts are not blocked through the public password change request flow; admin recovery remains a CLI/manual operation.

## [1.0.1] - 2026-06-30

### Changed

- Improved the Web player bar contrast, spacing and active playback visibility.
- Styled the external stream action consistently with the rest of the Web controls.
- The authenticated header now shows the user's display name when available instead of the internal username.
- Register and playlist dialogs are now scrollable on small mobile screens.

### Fixed

- Fixed hidden Web dialogs and authenticated header controls being displayed incorrectly on mobile.

### Notes

- This is a Web UX polish release based on early real-world private-server usage.
- No storage migration or authentication model change is required.

## [1.0.0] - 2026-06-30

### Added

- Added a Web dashboard with user library metrics, recent playback, favorite highlights and quick navigation.
- Added admin-only dashboard metrics for total users, new users, pending approvals and compact server health.
- Added public Web account requests that create inactive users pending administrator approval.
- Added Admin approve/reject actions for pending Web users.

### Changed

- Web user state now tracks explicit approval status (`approved`, `pending`, `rejected`, `disabled`) while keeping existing active/inactive behavior compatible.
- Login now reports `Account pending approval.` only when a pending user provides the correct password.
- Full-package mypy validation is now part of the release quality gate and CI workflow.
- Station action links in the Web UI now use button-style presentation for visual consistency.

### Security

- Hardened Web authentication flows by requiring CSRF protection for logout.
- Hardened public account registration, setup and admin user creation with input size limits and safer rate-limit boundaries.
- Restricted Web search to authenticated sessions in private server mode.
- Restricted station stream URLs accepted by Web library mutations to absolute `http` or `https` URLs.
- Hardened Web client handling of external station and homepage URLs.
- Added explicit playlist name length limits across Web API routes and client-side validation.

### Documentation

- Reviewed and updated 1.0 Web, multi-user, security, release and smoke-test documentation.
- Clarified that favorites act as the saved-station library used by manual playlists in the 1.0 data model.

## [0.9.0] - 2026-06-28

### Added

- Added real Web/server multi-user authentication with local username/password accounts.
- Added Argon2id password hashing for Web/server users.
- Added server-side web sessions with opaque HttpOnly cookies and hashed session tokens.
- Added CSRF protection for authenticated Web API mutations.
- Added first-run web setup flow for creating the initial administrator.
- Added setup-token protection for remote first-run setup with `FLUXTUNER_WEB_SETUP_TOKEN`.
- Added authenticated Web API access for favorites, playback history and manual playlists.
- Added user-owned profile resolution for Web/server mode.
- Added Web admin API endpoints for listing users, creating users, resetting passwords, activating/deactivating users and granting/removing admin access.
- Added Web admin UI for browser-based user management.
- Added a responsive Web app shell with compact hamburger navigation, a centered player, isolated Admin view and light/dark theme toggle.
- Added a playlist picker in the Web UI so stations can be added to existing or new playlists without browser prompts.
- Added emergency CLI commands for Web user administration through `fluxtuner web users ...`.
- Added session revocation when passwords change or users are deactivated.
- Added protection against deactivating or demoting the last active configured administrator.
- Added `FLUXTUNER_WEB_SECURE_COOKIES` and `FLUXTUNER_WEB_SESSION_MAX_AGE_SECONDS` configuration.
- Added secure Web deployment documentation with HTTPS, reverse proxy, setup-token, backup and post-deploy checklists.
- Added split licensing documentation for MIT core/local components and non-commercial Web/server components.
- Added FluxTuner trademark and branding policy documentation.

### Changed

- Web/server library data routes now require authentication.
- Web/server mode now treats profiles as owned by authenticated users instead of global profile names.
- The Web UI now shows login, first-run setup and administrator sections according to session state.
- The Web admin CLI implementation was moved into `fluxtuner/web/admin_cli.py` to keep the Web/server licensing boundary clear.
- Documentation now distinguishes local/core FluxTuner components from Web/server multi-user components.
- Project metadata and README license information now describe the split licensing model.

### Fixed

- Prevented stale admin user data from remaining visible in the Web UI after logout or session loss.
- Fixed deleting Web favorites by raw stream URL.
- Ensured self password reset and self deactivation revoke the current admin session.
- Ensured inactive Web users cannot log in.
- Ensured password hashes and session tokens are not exposed by Web API responses.

## [0.8.0] - 2026-06-27

### Added

- Added multi-profile support for favorites, playback history and manual playlists.
- Added persistent active profile support.
- Added `--profile NAME` for profile-aware CLI commands.
- Added `--set-active-profile`, `--show-active-profile` and `--clear-active-profile`.
- Added profile-aware import/export for favorites and manual playlists.
- Added profile-aware behavior to the legacy numbered CLI favorites flow.
- Added profile-aware behavior to the Textual TUI, GTK GUI and Web mode.
- Added Web API `?profile=NAME` override support for profile-aware endpoints.
- Added dynamic favorite tag playlist support scoped by profile.

### Changed

- Favorites, playback history and manual playlists are now resolved using profile-aware storage.
- Profile resolution now follows this order: explicit profile, persisted active profile, internal default profile.
- The Web API now uses the persisted active profile by default when no `?profile=NAME` override is provided.
- Documentation now describes the feature as multi-profile support rather than multi-user support.

### Notes

- Profiles separate favorites, manual playlists and playback history by context.
- Profiles are not user accounts and do not provide authentication, permissions or per-user isolation.
- This release prepares the storage and interface foundation for future true multi-user support.

## 0.7.1 - 2026-06-27

### Added

- Added internal profile-aware core helpers for favorites, playback history and manual playlists.
- Added `--list-profiles` to inspect known FluxTuner profiles from the CLI.

### Changed

- Centralized profile resolution for core library storage while keeping the existing default-profile behavior unchanged.

### Fixed

- Nothing yet.

---

## 0.7.0 - 2026-06-26

### Added

- Added a SQLite storage foundation with schema migrations and an internal `default` profile.
- Added SQLite persistence helpers for normalized stations, favorites, playback history and manual playlists.

### Changed

- Moved favorites, playback history and manual playlists from active JSON storage to `fluxtuner.db`.
- Kept existing public APIs and JSON import/export commands compatible while migrating legacy JSON files conservatively.
- Updated storage documentation to describe SQLite as the primary library store.

### Fixed

- Preserved history snapshot compatibility during JSON-to-SQLite migration.

---

## 0.6.0 - 2026-06-26

### Added

- Added FluxTuner Web, a browser-based web/server mode for searching, playing, favoriting and organizing internet radio stations.
- Added browser audio playback using the web client's native audio engine.
- Added web access to playback history, favorites and manual playlists.
- Added `fluxtuner-web` as a dedicated web/server entry point.
- Added optional web dependencies through the `web` extra.
- Added `FLUXTUNER_DATA_DIR` to support isolated data directories for web, containers, demos and tests.
- Added container support with `Containerfile`, `.dockerignore`, `compose.yaml` and persistent `/data` storage.
- Added web and container documentation.

### Changed

- Updated the project description and documentation to include the new web/server mode alongside the TUI and GTK interfaces.
- Improved the mobile web layout so search, playback and library actions are easier to use from phones.
- Polished the web player bar, station cards and server tools layout.
- Kept server health/debug tools available without making them the primary hero action.

### Fixed

- Relaxed web station payload handling so Radio Browser responses and saved station records are accepted more reliably.
- Cleaned up web styles after iterative layout changes.

---

## 0.5.0 - 2026-06-24

### Added

- Added a Textual TUI keyboard shortcuts help modal, available with `?`.

### Changed

- Reduced the visible TUI footer shortcuts to the most important actions.

### Fixed

- Nothing yet.

---

## [0.4.0] - 2026-06-13

### Added

- Added player capability declarations for playback backends.
- Added lightweight `mpg123` and `ogg123` playback backends.
- Added station/backend compatibility checks for specialized backends.
- Added player backend diagnostics to `--list-players`.
- Added install hints for missing playback backends.
- Added `--doctor` runtime diagnostics for support and troubleshooting.
- Added tests covering player capability summaries, backend install hints, legacy CLI compatibility and doctor path diagnostics.

### Changed

- Updated automatic backend selection to include `mpg123` and `ogg123` after `mpv` and `ffplay`.
- Improved Textual TUI and GTK GUI behavior so incompatible stations are filtered or blocked when specialized backends are selected.
- Improved legacy numbered CLI behavior so searches, favorites and random favorite playback respect backend compatibility.
- Updated Flatpak and AppStream metadata to describe backend detection and compatibility generically.
- Expanded player backend documentation, usage notes and troubleshooting guidance.
- Clarified GUI wording and removed stale experimental/MVP language.

### Fixed

- Prevented specialized backends from attempting playback for clearly incompatible stations.
- Improved unsupported-backend messages for saved stations and specialized backend flows.
- Kept saved favorites, history and playlists intact while applying compatibility checks at playback/search time.
- Improved documentation consistency after adding new backends and runtime diagnostics.

---

## [0.3.0] - 2026-06-01

### Added

- Added a shared `SearchService` used by both the Textual TUI and GTK GUI.
- Added structured debug logging for playback, search, metadata, persistence and import/export flows.
- Added `SECURITY.md` with responsible disclosure guidance and project security scope.
- Added development documentation with local setup, validation commands, testing guidance and troubleshooting.
- Added release workflow documentation and tag-triggered release artifact automation.
- Added UI smoke tests for the Textual TUI and GTK GUI entry points.
- Added regression tests for search caching, repeated filtered searches and live search cancellation.
- Added gradual `mypy` typing checks for selected stable modules.

### Changed

- Split TUI table, detail and theme helper logic into dedicated modules.
- Routed TUI and GTK GUI station searches through the shared search service.
- Improved Flatpak sandbox permissions and documented the purpose of remaining permissions.
- Added upper bounds to runtime dependencies to avoid untested future major versions.
- Expanded CI to cover Python version matrix checks, package builds, dependency auditing, Bandit security checks and mypy.
- Improved architecture, development, security and release documentation.

### Fixed

- Hardened imported favorites and playlists validation before persistence.
- Added atomic JSON writes for local user data.
- Improved persistence error reporting without exposing unnecessary local details.
- Hardened network/API failure handling for search and metadata flows.
- Limited ICY stream metadata reads to avoid excessive remote data processing.
- Improved player executable and stream URL validation before external player execution.
- Improved player backend registry typing and availability contracts.
- Improved test isolation around player backends, persistence, cache and UI startup paths.

### Security

- Added Bandit static security analysis to CI.
- Added dependency auditing with `pip-audit`.
- Reviewed Flatpak permissions and removed broader or unnecessary manifest-level overrides.
- Strengthened validation around imports, stream metadata, external player execution and network failures.

---

## [0.2.9] - 2026-05-25

- Fixed TUI station details rendering and side-panel layout after line breaks.

---

## [0.2.8] - 2026-05-20

### Changed

- Improved GTK GUI side-panel navigation by grouping Favorites and History under a Library section.
- Improved GTK GUI status messages for search, favorites, history and tag playlist views.

---

## [0.2.7] - 2026-05-19

### Added

- Added a History view to the GTK GUI, matching the existing TUI history flow.

### Fixed

- Fixed GTK GUI playback history persistence so played stations are available from the shared history.

---

## [0.2.6] - 2026-05-18

### Added

- Added pytest coverage for player backends, backend selection, cache, paths, history, data usage, stream metadata, API filtering and station helper edge cases.
- Added explicit legacy migration tests for favorites, playlists, history and data usage.
- Expanded automated test coverage across persistence, playback backends and API helpers.
- Added tests for legacy CLI flows, CLI import/export, theme handling, XDG path helpers and base player adapter defaults.

### Changed

- Updated TUI playback semantics so `Space` is Play/Stop instead of Pause/Resume.
- Clarified player backend capabilities: `mpv` supports live volume and mute controls, while `ffplay` is treated as a lightweight Play/Stop fallback.
- Improved `ffplay` backend behavior so unsupported pause/mute controls do not silently pretend to work.
- Improved GUI handling for backends without live volume or mute controls.
- Moved legacy data migrations out of import-time paths and into load/save flows.
- Updated README backend capability notes, keybindings and XDG data storage documentation.
- Improved player backend selection tests and error handling for unavailable or unknown backends.
- Centralized station display helpers for safe name, country, codec, bitrate and tag rendering across CLI, TUI and GUI.
- Hardened the legacy numbered CLI to use resolved station URLs and tolerate older or minimal station records.
- Documented XDG environment variable support for config, data and cache directories.

### Fixed

- Fixed TUI table marker updates to avoid rebuilding the station table and causing visual header glitches.
- Fixed TUI station markers after Play/Stop transitions.
- Fixed restored playback volume handling in TUI and GUI.
- Fixed mute restoration so it only applies to backends with live mute support.
- Fixed `mpv` IPC cleanup when the mpv process exits unexpectedly.
- Fixed favorites, playlists, history and usage tests so they cannot read real user legacy files.
- Fixed player adapter docstrings that were previously placed after `raise`/`return` statements.
- Fixed TUI station table column reflow/glitches by using stable column keys and fixed column widths.
- Fixed `ffplay` stop/replacement handling so stale process state is cleared reliably and stream replacement can recover from stop failures.
- Removed unused GUI low-level player command handling and clarified live volume behavior.

---

## [0.2.5] - 2026-05-14

### Changed

- Centralized station helper logic shared by TUI and GTK GUI.
- Improved player backend interface consistency.
- Made GTK imports lazy so TUI usage does not require GUI imports.
- Made legacy user data migration safer by preserving old files.
- Improved configuration defaults handling.

### Fixed

- Preserved resolved station URLs during station normalization.
- Fixed project version metadata consistency.
- Fixed remaining Ruff findings across the package.
- Fixed CI quality checks for push and pull request workflows.

### Added

- GitHub Actions CI for Ruff and Python compile checks.

---

## [0.2.2] - 2026-05-12

### Changed

- Add Flatpak support

## [0.2.1] - 2026-05-08

### Changed

- Improved TUI/GUI parity for playback, favorites and stream information.
- Unified TUI playback behavior with a contextual Play/Stop side-panel control.
- Improved TUI station markers with combined playback/favorite indicators (`▶`, `★`, `▶★`).
- Improved TUI favorite details with visible favorite status, custom tags and action hints.
- Improved GUI favorite editing layout by separating add and edit workflows.
- Replaced emoji mute labels in the GTK GUI with portable text labels for better Linux compatibility.
- Removed hardcoded default search text so search fields start empty with placeholder text.

### Fixed

- Fixed GUI favorite tag editing persistence.
- Fixed GUI favorite name/tag editing false-positive save behavior.
- Fixed TUI station markers not refreshing immediately after playing from favorites or playlists.
- Fixed TUI favorite markers not appearing immediately after adding a favorite from search results.
- Fixed TUI data usage tracking crash when starting playback.
- Fixed TUI data usage display for streams without bitrate metadata by showing an unavailable state.
- Fixed GUI search bar indentation regression after removing default search text.
- Fixed GTK/GDK Vulkan swapchain warning on window close by preferring the Cairo renderer.
- Fixed TUI hard dependency on `mpv` during startup so backend autodetection and `ffplay` fallback work correctly.

---

## [0.2.0] - 2026-05-07

### Added

- GTK4 desktop GUI.
- Responsive GTK dark theme.
- GUI station search with country and minimum bitrate filters.
- GUI favorites controls.
- GUI favorite tag playlist controls.
- GUI random playback by favorite tag.
- GUI side panel with station details.
- GUI session data usage display.
- Estimated data usage tracking core.
- Persistent daily/monthly data usage storage.
- Player lifecycle cleanup when closing the GUI window.
- Modular player backend foundation.
- Live ICY stream metadata polling in the GTK GUI.
- `--list-players` to inspect supported and available playback backends.
- README screenshots for TUI and GUI workflows.

### Changed

- Improved README structure and project presentation.
- Improved TUI/GUI documentation split.
- Improved GUI playback controls with a simplified Play/Stop workflow.
- Improved GUI playback bar layout stability.
- Improved GTK contrast for results lists and controls.
- Improved favorite controls UX in GUI.
- Improved playlist controls UX in GUI.

### Fixed

- Fixed TUI searches using country/minimum bitrate filters without query text.
- Fixed GUI player process continuing after closing the window.
- Fixed GUI data usage live refresh.
- Fixed GTK import/loading issues for stylesheet support.
- Fixed unreadable GTK results table rows in dark theme.
- Fixed GUI layout overflow caused by large side panel content.

---

## [0.1.0] - Initial public release

### Added

- Terminal UI built with Textual.
- Internet radio station search.
- MPV playback integration.
- Favorites support.
- Playlists support.
- Dynamic tag playlists.
- Theme selector with live preview.
- Keybindings for playback, favorites, playlists and themes.
- Import/export commands for favorites and playlists.
- Search cache management.
- Basic project documentation.
- MIT license.

---

## Version notes

### Planned for next development release

- Package/distribution polish.
- GUI settings persistence.
- Improved station history.
- More complete playlist management in GUI.
- Release assets and updated screenshots.
