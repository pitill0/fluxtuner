> Licensing note: FluxTuner Web/server and multi-user components are licensed under the FluxTuner Web Non-Commercial License. Commercial hosted or SaaS use requires a separate written commercial license. See [`docs/licensing.md`](licensing.md).

<!-- SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC -->

# FluxTuner Web

FluxTuner Web is a browser-based server mode for FluxTuner.

It brings the same internet radio workflow to any device with a browser: search
stations, play streams, review playback history, manage favorites, and organize
stations with playlists.

FluxTuner Web reuses the same core data as the terminal and desktop interfaces,
including favorites, playlists, and playback history.

The Web interface ships with 14 language catalogs and supports light/dark appearance.

## Local music

Authenticated users can open **My Library → Local music** and select MP3 files
or a folder when their browser supports it. Playback uses the existing audio
player, with pause/resume, seek, Previous/Next, shuffle and repeat. Files stay
on the device; there is no upload, server music storage, radio history entry
or radio metadata request for local playback. The selection is not persisted
across reload or logout. See [local music usage](usage.md#local-music-in-web)
for queue behavior, browser restrictions and offline limitations.

## Run locally

Install the web extras:

```bash
python -m pip install -e ".[web]"
```

Start the web server:

```bash
FLUXTUNER_WEB_SECURE_COOKIES=false fluxtuner-web --host 127.0.0.1 --port 8080 --reload
```

Open:

```text
http://127.0.0.1:8080
```

On first run, FluxTuner Web shows a setup wizard to create the first
administrator. After setup, the public landing page shows anonymous aggregate
activity and eligible discovery suggestions; login is still required for
search, playback, private favorites, history, playlists and the authenticated
dashboard.

The app shell includes an authenticated dashboard, quick navigation, isolated
Admin user management, browser playback, a compact server-health summary inside
Admin, an admin-only opt-in player debug panel, and a local light/dark theme
preference stored as `fluxtuner.theme`. The browser client is loaded as a
no-build ES module entrypoint (`/static/app.js`) that composes focused modules
under `/static/js/`.

The dashboard shows each user their own favorite, playlist and history counts,
recent playback and favorite highlights. Administrators also see compact global
metrics such as total users, new users and pending approvals.

Users can request an account from the login screen. Public registration never
grants immediate access: the account is created as pending and inactive until an
administrator approves it. FluxTuner does not send email notifications, so users
should try signing in later; pending users with the correct password see
`Account pending approval.`

### Public activity and discovery

The anonymous landing page shows aggregate play, saved-station, playlist and
active-user totals; top stations with cached artwork; weekly station trends;
one daily station suggestion; and popular genres. Saved-station and playlist
totals include only active, approved owners, without deleting their data.
Rankings retain their distinct-listener and activity thresholds. Verified catalog
metadata may qualify automatically after the operator-configured activation date.

When a ranking is empty, the page can show non-ranked community picks from
explicitly published stations, or search guidance when no picks are available.
The optional `/api/public/overview` endpoint also provides instance-wide totals
for the last seven completed UTC days (counted plays, distinct stations and
number of active days) only when at least three distinct approved active
accounts contributed. It does not expose listener identities, per-day data,
per-station activity, or URLs. A rolling aggregate is not an anonymity guarantee;
this is a coarse threshold, not a relaxation of named ranking protections.
Popular genres fall back to clearly labelled search suggestions, not inferred
popularity or a guarantee of matching catalog entries. An unavailable endpoint
is not treated as an empty ranking. The daily suggestion remains unchanged.

The daily suggestion prioritizes eligible favorites explicitly published by approved
users, falling back to the bundled Independent radio catalog when none qualify.
The card identifies its source and offers a link to explore Independent radio
when enabled. `FLUXTUNER_DISCOVERY_DISABLED=independent` disables the fallback
and its exploration link, and rejects outstanding independent selections while
disabled. Unexpired selections may work again after re-enabling the provider.
A user can revoke their own favorite's publication choice. Stream URLs and private library data are never included
in the public suggestion payload. Credential-bearing or parameterized station
URLs are excluded from public discovery.

An anonymous visitor may select **Save for listening**. The choice is temporary
and expires after 15 minutes. After signing in, the selection can be redeemed
into the user's own default favorites; the server verifies current eligibility,
requires CSRF protection and limits redemption attempts.

### Portable exports and recommendations

Authenticated users can export their own favorites or playlists in M3U and
PLS format. Recommendations allow approved users of the same instance to send
one owned station or a playlist to another approved account. The recipient
must accept or reject the recommendation; acceptance imports into an owned
profile. Each recommendation is a bounded snapshot, with private ownership,
CSRF protection for mutations and limits on pending and daily sends.

After accepting a station recommendation, FluxTuner Web confirms whether the station was added to Favorites or was already saved, and offers **View Favorites** to open the library destination. After accepting a playlist recommendation, **View Playlist** opens the imported playlist directly. The destination uses the playlist name confirmed by the server.


For network-accessible deployments, see [`docs/secure-web-deployment.md`](secure-web-deployment.md).

## Static asset compression and caching

FluxTuner Web uses a no-build JavaScript ES-module entrypoint,
`/static/app.js`, with supporting modules under `/static/js/`.

### Compression

The application selectively compresses public JS, CSS, SVG and
Webmanifest assets when worthwhile. Large public text assets support
gzip without applying the same middleware to authenticated API routes
or private responses. PNG files are not additionally compressed.

Gzip responses carry `Vary: Accept-Encoding` and representation-specific
weak ETags. Matching conditional GET requests return `304 Not Modified`
without retransmitting the resource body.

The application preserves native `StaticFiles` behavior for HEAD,
byte-range requests and small uncompressed resources.

### Cache invalidation and deployments

By default, FluxTuner serves stable `/static/` URLs. JavaScript,
CSS and Webmanifest responses use `Cache-Control: no-cache`, allowing
storage while requiring revalidation before reuse.

Set `FLUXTUNER_WEB_VERSIONED_STATIC=1` to enable persistent,
content-addressed snapshots of the complete Web static tree.
The HTML references `/static/build/<build-id>/` assets, which use
`Cache-Control: public, max-age=31536000, immutable`.

The build identifier is derived from the snapshot manifest, including
the hashes of all files. Every version has its own URLs, so a new
deployment does not reuse stale module paths.

The snapshot directory is
`FLUXTUNER_DATA_DIR/web/static-builds/`. Its storage must be writable
by the service user, persistent across container replacements and free
of symbolic links in the storage path. Published snapshots are verified
before reuse; failed publication falls back to legacy URLs and logs
an error. Preserve historical builds while older browser pages may
still reference them.

The publisher removes temporary `.tmp-*` directories older than one
hour under its publication lock. Valid published builds are not
automatically pruned; plan disk capacity and retention separately.

If a published snapshot fails verification, inspect the service logs,
stop all publishers sharing the data directory, preserve the damaged
directory for diagnosis, and recover through a controlled operator
procedure. Do not manually delete or rename live builds.

Never apply long-lived `immutable` caching to unversioned `/static/`
URLs.

A successful HTTP revalidation protects new resource loads from stale
content. It does not make a multi-file deployment atomic or guarantee
that tabs already running an older module graph will update in place.
After upgrading, perform a new page load and verify that the browser
successfully loads the new module graph.

Deployment proxies may separately compress small resources; this does
not require applying gzip twice to assets already encoded by the
application. Check real response headers instead of assuming a
particular proxy behavior.

### Production measurement: issue #262

Measured on Lokalix on 2026-10-24 after deploying FluxTuner 1.3.0
through the production HTTPS reverse proxy:

| Asset | Identity bytes | HTTPS gzip bytes | Reduction |
| --- | ---: | ---: | ---: |
| `app.js` | 17,901 | 3,599 | 79.9% |
| `js/player.js` | 25,747 | 5,289 | 79.5% |
| `player.css` | 12,384 | 2,653 | 78.6% |
| `site.webmanifest` | 682 | 307 | 55.0% |
| `app-icon.png` | 132,383 | 132,383 | 0.0% |

These are individual HTTP response-body transfer measurements,
not a browser-wide page-load benchmark.

The earlier FluxTuner 1.2.3 deployment had no application-level
gzip compression. Its HTTPS proxy already compressed public text
resources. For example, the previous `app.js` transferred 3,282
bytes via HTTPS gzip, compared with 3,599 bytes for version 1.3.0;
the source file also changed between versions. Accordingly, the
79.9% figure compares gzip with identity **within version 1.3.0**,
not the total improvement over version 1.2.3.

Direct ASGI and HTTPS delivery both returned the expected gzip
representation for large text assets. Conditional gzip GETs returned
`304` with zero response-body bytes; byte-range requests returned
`206`. The proxy compressed the small Webmanifest independently.

All 31 JavaScript files delivered through the production HTTPS proxy
matched the deployed image byte-for-byte and successfully returned
`304` on conditional identity GET requests. A browser reload and
navigation check after the 1.2.3 to 1.3.0 deployment also succeeded.

### Icon delivery

The 512-pixel application icon is 132,383 bytes. A prior lossless
optimization experiment across the icon set offered approximately
3% combined savings. The original artwork and PWA icon variants
are retained to preserve the existing branding and packaged assets.
Icons continue to support HTTP validator-based revalidation.

For deployment validation steps, see
[`secure-web-deployment.md`](secure-web-deployment.md).

## Unified library and station collection workflows

After signing in, open **My library** to access Favorites, Playlists,
My stations, Remote catalogs and History. The desktop sidebar and mobile
navigation drawer provide the same authenticated destinations.

### Import a station collection

1. Open **Import stations…** from the library actions.
2. Select a local M3U/M3U8/PLS file or supply an HTTP/HTTPS collection URL.
3. Preview the collection and review duplicate and invalid entries.
4. Choose an existing destination playlist or create a new one.
5. Confirm **Import stations**.

Imported entries are saved to Favorites and the selected playlist.
A preview alone does not save any stations.

### Subscribe to a remote catalog

1. Open **Manage subscriptions…** from the library actions.
2. Subscribe to a supported remote collection.
3. Navigate to **My library → Remote catalogs**.
4. Select **Browse stations** on the subscribed catalog.
5. Select a station to play it in the browser.

A subscription stores a committed remote catalog snapshot; it does
not bulk-import entries into Favorites or personal playlists.

Use **Manage subscriptions** to check for updates, review the
candidate changes before confirmation, or unsubscribe. Refresh
failures preserve the committed snapshot. Unsubscribing preserves
independently saved favorites and playlist memberships.

**My stations** shows manually added stations, not the entire content
of imported playlists or subscribed catalogs.

### Navigation and privacy

Browser Back/Forward and supported deep links restore authorized views.
Normal library navigation preserves playback state. Protected views
remain scoped to the authenticated user and selected owned profile.
Reload the page after deploying a new version to obtain its current
JavaScript module graph.

See [navigation architecture](web-navigation-architecture.md) and
[remote subscription contracts](remote-subscriptions.md).


## Web playback

FluxTuner Web plays streams directly in the browser using the browser audio
engine.

This makes the web/server mode useful from Linux, macOS, Windows, Android, iOS,
tablets, or any other device on your network with a modern browser.

Some streams may still fail because of browser codec support, CORS, mixed-content
rules, or the way a radio station exposes its stream. When that happens, the
interface keeps a direct stream URL as a fallback.

FluxTuner Web keeps the current station available after pause so `Resume` can
restart a live stream cleanly. Mobile lock-screen and status-bar controls are
mediated by the browser and operating system, so their persistence can vary by
platform and may appear a few seconds after playback starts on some browsers.
FluxTuner sets Media Session metadata and artwork where supported, and
administrator sessions can enable the local player debug panel from Admin to
inspect playback, Media Session and page-lifecycle events when diagnosing
browser-specific issues.

## Shared FluxTuner data

By default, FluxTuner stores user data in the XDG data directory:

```text
~/.local/share/fluxtuner
```

FluxTuner Web uses the same SQLite library database as the TUI, GTK and CLI
interfaces:

```text
fluxtuner.db
```

The shared database contains profile-scoped favorites, playback history, manual playlists and
normalized station records for profile-scoped library data.

Favorites are FluxTuner's saved station library. Manual playlists reference saved
stations instead of owning a separate station copy. In Web mode, adding a station
to a playlist also saves it to the user's favorites/library if it is not already
there. This is intentional and matches the shared core model used by the local
interfaces.

Legacy JSON library files are still supported as migration sources, but the
active library store is `fluxtuner.db`.

## Use a separate data directory

For web development, testing, containers, demos, or isolated instances, set
`FLUXTUNER_DATA_DIR`:

```bash
FLUXTUNER_DATA_DIR=/tmp/fluxtuner-web-dev \
FLUXTUNER_WEB_SECURE_COOKIES=false \
fluxtuner-web --host 127.0.0.1 --port 8080 --reload
```

This keeps the entire Web instance database and migrated library data outside
your normal FluxTuner data directory.

`FLUXTUNER_DATA_DIR` only changes the data directory. Config and cache still use
their XDG locations unless `XDG_CONFIG_HOME` or `XDG_CACHE_HOME` are also set.

## Containers

FluxTuner Web can also run in Docker or Podman. The repository includes a
`compose.yaml` configured for localhost HTTP development. It requires
`FLUXTUNER_WEB_SETUP_TOKEN`, binds to `127.0.0.1` and explicitly disables
Secure cookies for that local HTTP origin.

See [`docs/container.md`](container.md) for direct container runs, Compose,
persistent volumes and production deployment differences.

## Users and profiles

FluxTuner Web uses local username/password accounts. Each authenticated user owns
their Web profiles and private library data. Account requests created from the
login screen are pending by default and require administrator approval before
login succeeds.

Profile names are scoped to the authenticated user. API endpoints can still use a
`?profile=NAME` override, but the selected profile must belong to the current
session user:

    /api/favorites?profile=work
    /api/history?profile=work
    /api/playlists?profile=work

Profiles separate favorites, manual playlists and playback history by context.
They are not login accounts by themselves; Web users provide authentication,
ownership and administrator permissions.

### Recommendation history retention

Recommendations are visible only to their sender and recipient. Pending shares
expire after seven days and their station/playlist snapshots are cleared by
periodic maintenance. Accepted and rejected shares also have their snapshots
cleared on resolution. The remaining history metadata is retained for 30 days
after resolution (or the actual expiry date), then removed by maintenance in
bounded batches. The cleanup does not delete pending shares before expiry.


## Station publication and privacy

Favorites are private by default. The **Make public** action is an explicit
opt-in for an eligible station owned by your account. Before publication,
FluxTuner asks for confirmation.

Publishing allows the station to participate in public discovery and
activity-based rankings, subject to the platform's eligibility and privacy
thresholds. Its name, public metadata and shareable stream URL may become
accessible to others. Do not publish a station if its URL contains private
credentials, access tokens or information you are not authorized to share.

**Make private** revokes explicit publication and removes that source of
eligibility from discovery and rankings. A verified public catalog identity
may still qualify for collective statistics under the separate Account
participation preference and activation policy. It does not erase copies or
references previously saved by third parties.

Publication is distinct from recommending a station to another account
or exporting a playlist. Neither operation automatically makes a favorite
public.

## Independent radio search

Independent radio searches the Recommended Radio Streams collection
(CC0 1.0 catalog data); see [discovery in the usage guide](usage.md#independent-radio-discovery).
The server uses the same verified bundled snapshot as desktop, without a runtime
external catalog request. All sources also includes this catalog.

Operators can set `FLUXTUNER_DISCOVERY_DISABLED=independent` in the server
process environment and restart the service to remove the optional source
from both the selector and the search API. Requests for disabled or unknown
sources return HTTP 422. No new server egress is needed for the bundled catalog.

Search cards show observed discovery sources. Favorites and playlist cards may
show current verified catalog membership with catalog-owned station metadata.
Personal names and tags remain scoped to the current profile. These labels
are presentation metadata, not trusted input to station actions.

The catalog does not establish browser codec support or stream availability.
Playback remains subject to the browser's audio support, mixed-content policy
and the broadcaster's network behavior. The server does not probe streams
when searching the bundled catalog.

### Public station metadata

Public discovery, featured redemption, artwork and explicitly published
ranking entries use an active consenting favorite's own station snapshot or
current verified catalog metadata. Automatically eligible rankings use only
independently verified catalog fields. Neither path inherits descriptive
fields from the shared station row. When several owners consent, the first eligible opt-in
(by publication time and favorite ID) supplies the snapshot. Revocation is
checked against current consent. Legacy favorites without attributable metadata
are not eligible for public discovery. During the upgrade unresolved opt-ins, or opt-ins whose recovered description
differs from the old published shared description, are revoked. The owner can
explicitly publish again after checking the recovered description. Use the
**Restore description** action on an affected favorite to enter its known name
(the stream URL is fixed in the existing manual-station dialog). It never shows
unowned data from the shared station row. Private custom names and favorite tags
are not published. Public eligibility uses the playable identity and the
consenting owner's description or verified catalog metadata, never another
user's original or resolved URL. Unsafe owner URLs remain ineligible unless the
verified catalog supplies the safe playable identity.

Discovery responses for local, combined and catalog searches expose
`provider_status`, keyed by provider ID. The experimental `independent_status`
field from earlier development candidates has been removed. Provider labels
and status notices are resolved from the shared registry.


### Backup before upgrading the library schema

The discovery update migrates schema 11 (FluxTuner 1.7.3) to schema 14.
Unreleased schema-13 databases also upgrade to 14, adding the publication
withdrawal marker if absent. Existing owner snapshots are preserved; for
trustworthy migration of experimental Web databases, start from the original
schema-11 backup rather than an intermediate candidate.
Before starting the new version, stop all Web workers and desktop/terminal
clients sharing the database. Back up the entire persistent data directory
(including `fluxtuner.db` and any SQLite WAL/SHM files), configuration and
secrets to a protected location. For containers, back up the mounted data
volume, not the ephemeral container filesystem. Verify that the backup can be
read and retain the old image or installation and configuration. Do not copy a
live SQLite database with ordinary file copying.

After upgrading, verify favorites, playlists, history, local search and exports
before accepting the upgrade. In shared installations, unresolved legacy
metadata may require the owner's explicit restoration and renewed publication
consent. Do not restore descriptions from another user's data. Web history is
not evidence of ownership. Favorites retain a withdrawal notice until explicitly
republished; Edit description changes the owner name and homepage without changing
the stream identity or personal tags. Changed descriptions revoke old consent.

Use **Review missing station names** in Favorites or Playlists to review all
missing descriptions for your active profile in pages of up to 100 distinct
stations. A station in several playlists needs only one reviewed name. Names
already present in your own library, verified public catalogs, your subscribed
catalogs and your own playback history may be suggested; the last is explicitly
unverified. In Favorites and individual playlists, missing names can be displayed
using the active profile's own history with an explicit unverified-name warning.
The lookup covers the exact station identity regardless of its age in history;
it does not depend on the 100 most recent entries.
This is a display hint only: playback, sharing, exports and publication continue
using the original metadata. **Fill suggested names** fills only attributable
owner and verified/subscribed catalog names. **Fill unverified history names**
separately stages historical suggestions on the current page without overwriting
existing drafts or refilling explicitly excluded rows. Exclusions persist across
pages and navigation until the review is saved or cancelled; a manual edit or
individual selection can reinclude a row. Review or exclude any uncertain names before selecting **Save
reviewed names**. Neither filling action saves data. Blank fields are skipped. Saving changes only
missing descriptions, preserves existing valid owner descriptions and library
memberships, and does not create publication consent. It restores the name,
not unverified genres, homepages, artwork or other shared metadata. If a valid
name cannot be established, leave the field blank for later review. Malformed
or identity-mismatched non-null snapshots are left untouched for diagnosis.
Drafts remain in memory across pages and library navigation, not in persistent
browser storage. Cancel asks before discarding them. Signing out, session expiry
or a session change in another tab discards drafts without a confirmation dialog
to protect private data.
Invalid or unavailable entries are identified without saving any of the batch;
correct or explicitly exclude those rows and retry. The result reports applied
and unchanged relations, including descriptions made valid by concurrent edits.
Identification playback uses the existing player for ordinary HTTP(S) streams
without embedded credentials, query strings or fragments. It never writes playback
history or public play contributions, including on pause/resume and retries.
Ordinary station playback, including from a card showing a history hint, retains
its normal history and public-play contribution behavior. A visible explanation
lists both missing-description and unsafe-stream blockers when they coexist. The result summary can
be dismissed without changing unsaved drafts. No other profile (including another
profile of the same account) contributes suggestions automatically. If a personal
alias is adopted as a description, removing the alias later does not remove that
confirmed description. Translated placeholder-like names are not guessed or
rewritten: only a small set of explicit English placeholders and HTTP(S) URL-shaped names
are rejected in description recovery.
No database schema change or operator access to other users' descriptions is
needed. Repeating an already applied review does not change valid descriptions.

Rollback requires stopping all clients again and restoring the complete
pre-upgrade backup into a clean data directory, with its original ownership
and permissions, before starting the previous version. Version 1.7.3 cannot
open schema 14; do not lower `PRAGMA user_version` or run old code against the
migrated database. Preserve a separate backup of the upgraded data first;
changes made since the original backup will not appear in the restored library.


### Web user activity (schema 15)

The user activity backend records two UTC timestamps on existing Web user rows:
`last_login_at` (successful authentication or initial administrator setup) and
`last_seen_at` (successful authenticated API activity). Both are nullable for
existing accounts; prior activity is not reconstructed. Local-only accounts
without Web credentials are excluded from the administrator's activity totals.
No separate database, third-party analytics, IP address or listening history is
added. Deleting a user deletes these timestamps with the user row.

The browser sends a CSRF-protected `POST /api/auth/heartbeat` only after 600
seconds since the last confirmed persisted activity, with up to 30 seconds of
random jitter, and only while a tab is visible or its audio element is playing
(with an active source and media data). Hidden paused, stopped or idle tabs do
not send heartbeats. Returning to a visible tab uses the existing session
revalidation rather than an extra request. Eligible successful API responses report the age of the current
user’s persisted activity; a coalesced request or missing acknowledgement does
not falsely reset the full interval. A stalled pulse is aborted after 15 seconds
and retried on the normal schedule. Ordinary activity writes are coalesced per
user to one every 600 seconds across sessions and devices. A bounded in-process
lock avoids unnecessary SQLite writer reservations; session validity and the
write interval are rechecked under SQLite's writer reservation across processes.
Expected lock contention is best-effort (25 ms lock admission and SQLite busy
wait budgets) and logged at debug level without a traceback. Successful logins
record both timestamps in the session-creation transaction; a recoverable
activity-only statement failure rolls back to a savepoint, not the login.
Heartbeats do not renew authentication sessions. Failed or anonymous requests,
public endpoints, health checks and the activity snapshot itself are excluded. Recording failures are
best-effort and must not interrupt playback or account operations.

`GET /api/admin/activity` is restricted to administrators and provides unique
Web account totals, new registrations (24h/7d/30d), recent activity (15m) and
activity in the last 24h/7d/30d, plus user IDs and their two timestamps. Recent
activity is an approximation, not proof of a connected socket or playback.
A visible unattended tab can still count as active, and background audio may
be underestimated by browser timer suspension. Coalescing, network loss and
tab closure can make presence stale; repeated tabs and devices count as one
account. This is not a measurement of attention or listening duration. Historical
windows include observations from accounts subsequently disabled; the 15-minute
recent counter requires an active approved account. No per-day history is kept.

Tracking is enabled by default. Set `FLUXTUNER_WEB_ACTIVITY_ENABLED=false` and
restart to disable collection and suppress browser heartbeats; old loaded clients
stop when the heartbeat is rejected or their authentication state is reloaded.
Disabling collection does not erase previously recorded timestamps; while off,
activity values are hidden from the endpoint. Operators should disclose this
local administrative activity information to users before enabling collection.
To erase stored activity, first disable tracking, stop all application writers
(including Web, GTK and TUI), and verify a backup of the schema-15 database.
On that existing database only, run the following using the SQLite CLI (replace
`/path/to/fluxtuner.db` with the actual data-volume database):

```sh
sqlite3 /path/to/fluxtuner.db 'BEGIN IMMEDIATE; UPDATE users SET last_login_at=NULL, last_seen_at=NULL; COMMIT;'
```

Verify that `SELECT COUNT(*) FROM users WHERE last_login_at IS NOT NULL OR
last_seen_at IS NOT NULL;` returns zero before restarting with tracking disabled.
This does not erase historical backups; handle those according to your retention
policy. No other user data is intentionally changed.

Before upgrading from schema 14, follow the backup and rollback procedure above.
Version 1.8.3 cannot open schema 15. Restore the complete verified pre-upgrade
backup and matching application version for rollback; do not lower
`PRAGMA user_version` manually. This migration is introduced by 1.9.0; the upgrade itself is not a reversible
release operation.

The administration panel displays a snapshot of registered Web accounts,
new registrations and observed activity across the available rolling windows.
Use **Refresh users** to update both the user list and the activity snapshot;
no additional polling is scheduled by the panel. Activity dates are shown in
browser-local time. Invalid, future or missing timestamps are shown as not
recorded. Both timestamps older than 24 hours are rounded down to the hour in
the administrative snapshot; rolling counts still use the original timestamps.
The Web account total counts only users with a password; the account list also
includes local-only users. Disabled or unavailable tracking is distinguished
from a zero count. Sorting by last activity is local to the panel; older times
can tie after rounding. Recent activity is not proof of live playback.

### Community statistics participation

Under Account, each account can disable participation in public listening
statistics. The preference is enabled by default for the existing aggregate
statistics policy. Disabling deletes prior retained listening contributions and
prevents new ones; it does not change personal history, favorites, playlists,
or explicit station publication. Re-enabling does not reconstruct past plays.
Resource totals continue to count resources owned by active approved accounts.

This setting is not legal consent to process personal data. Public output is
aggregated for all participants. Operators must establish a lawful basis and
provide appropriate transparency. Schema 18 adds the account-scoped opt-out table and a bounded public-catalog
observation table; restore a verified pre-upgrade backup before running a
schema-17 release. Intermediate unreleased schema-18 candidates are not
supported deployment inputs.

Automatic named statistics are disabled until the operator sets
`FLUXTUNER_WEB_CATALOG_STATS_FROM` to a UTC date (YYYY-MM-DD) after notifying
users and establishing the applicable lawful basis. Only contributions on or
after that date can qualify automatically. **Never configure an initial date
on or before the UTC day of user notice.** Choose a future UTC date, no earlier
than the day after notice. A past or current date includes eligible retained
contributions (up to 35 days), potentially preceding notice. The Web service
logs a warning at startup for current or past dates; this is an operational
warning, not an automatic prohibition or a persisted activation floor. Keep the
approved date in the operator record and do not move it backwards. A restart
with an already approved date may legitimately produce this warning.

The weekly overview is a separate publication expansion: it is enabled on
upgrade independently of this setting and may include the preceding seven
completed UTC days, subject to the three-account threshold. Before upgrading,
notify users of this change, the opt-out preference, its effect on retained
listening contributions, and the risk of inference in small communities.
Document the applicable lawful basis and whether it covers the retained
contributions used in the weekly block. If those conditions are not met, do not
deploy this release until the weekly publication is separately gated.
Existing explicit station publication remains separate, including the daily
discovery mechanism.
Making a favorite private revokes explicit publication; catalog-verified
aggregate rankings are independently controlled by the account participation
setting. Existing listener and activity thresholds still apply.

Radio Browser verification uses fresh, successful server-side search results
before any local/remote merge. It never trusts a submitted UUID or uses private
library labels. The store is bounded to 5,000 exact playable identities and
seven days of validity, without account IDs, search queries or artwork URLs.
The immutable Independent radio catalog uses its existing verified lookup.
Unverified stations still require explicit publication. No public ranking
request performs a catalog network lookup. Automatic ranking entries expose
only canonical names, allowed genre labels and existing aggregate counts,
not stream URLs or artwork. Automatically eligible trends require a complete
14-day comparison after activation. An invalid opt-in never admits historical
plays; if the station is catalog-verified, contributions on or after activation
may still qualify automatically. Old saved stations without fresh verification
are not automatically eligible. No historical import or remote backfill is
performed by this change.
