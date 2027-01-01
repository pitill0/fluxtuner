> Licensing note: FluxTuner Web/server and multi-user components are licensed
> under the FluxTuner Web Non-Commercial License. Commercial hosted or SaaS use
> requires a separate written commercial license. See
> [`docs/licensing.md`](licensing.md).

<!-- SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC -->

# Secure FluxTuner Web deployment

This document describes the recommended security baseline for running FluxTuner
Web beyond local development.

FluxTuner Web exposes an HTTP interface with local users, sessions, profile-owned
library data and administrator actions. Treat it as a server application.

## Recommended deployment shape

Use this shape for any network-accessible deployment:

```text
internet / LAN
  -> HTTPS reverse proxy
  -> fluxtuner-web bound to localhost or a private container network
  -> persistent FLUXTUNER_DATA_DIR volume
```

Recommended defaults:

- Terminate HTTPS at a reverse proxy.
- Keep `FLUXTUNER_WEB_SECURE_COOKIES=true`.
- Bind `fluxtuner-web` to `127.0.0.1` on bare-metal deployments.
- In containers, expose the service only through the reverse proxy network when possible.
- Use a persistent data directory or volume.
- Set a first-run setup token before exposing the service remotely.
- Back up the SQLite data directory before upgrades.

## HTTP security headers

FluxTuner sends a Content-Security-Policy (CSP) on document, static and API
responses, including errors and conditional responses. Scripts, styles, images,
fonts and connections are restricted to the same origin. Artwork is served via
`/api/artwork`; CSSOM property updates are supported without allowing inline
styles. Direct station playback requires HTTP(S) and blob media sources, so
`media-src` intentionally retains these sources. Inline scripts and styles,
external images, data-URL fonts, plugins and framing are not permitted.

The application also sends `X-Content-Type-Options: nosniff`,
`X-Frame-Options: DENY` and `Referrer-Policy: no-referrer`.
Preserve these headers at the reverse proxy. Additional CSP headers are enforced
in combination with the application's policy, not as overrides: a stricter
proxy policy can break playback or the UI. Do not relax the application policy
for proxy-injected scripts, styles or images. Configure HTTPS and any HSTS
policy at the TLS-terminating proxy, and check the public response headers after
changes.

## Sessions shared by browser tabs

Tabs on the same origin share the browser session cookie. A successful login,
logout or first-run setup sends a storage notification containing only a
non-secret nonce. Other tabs invalidate local authentication and reload from the
server, stopping playback and discarding old private view state. Credentials,
user identities and CSRF tokens are not sent through storage. When a tab becomes
visible or focused, it also checks its session against `/api/auth/me`; network
errors alone do not invalidate a session. If browser storage is unavailable,
this check still works when the tab regains focus or visibility. Use separate
browser profiles or containers for simultaneous independent logins.

## Environment variables

### `FLUXTUNER_DATA_DIR`

Sets the directory where FluxTuner stores its SQLite database and migrated
library data.

For containers, `/data` is the recommended mounted volume.

### `FLUXTUNER_WEB_VERSIONED_STATIC`

Set to `1` to activate persistent, content-addressed Web static assets.
The default remains the legacy revalidatable `/static/` delivery mode.

The application publishes verified snapshots under
`FLUXTUNER_DATA_DIR/web/static-builds/`. Use a writable persistent
volume owned by the service user, with no symbolic links in the
storage path. Published builds are retained; no automatic historical
build retention limit is currently implemented.

The repository's local `compose.yaml` explicitly enables this option
and mounts the persistent `/data` volume. For independent deployments,
configure the variable explicitly after verifying those requirements.

If publication or verification fails, inspect logs for the build ID
and path. The application falls back to legacy assets rather than
serving unverified data. For a corrupt published build, stop all
publishers using the volume and preserve the directory for diagnosis
before any operator-led repair. Never remove live builds blindly.

### `FLUXTUNER_WEB_SETUP_TOKEN`

Requires a setup verification token when creating the first administrator through
the web UI.

Set this before exposing a fresh deployment over the network:

```bash
FLUXTUNER_WEB_SETUP_TOKEN="$(openssl rand -hex 32)"
```

Then paste that value into the setup form when creating the first administrator.

Without this variable, first-run setup is limited to local requests only.

### `FLUXTUNER_WEB_SECURE_COOKIES`

Controls the `Secure` attribute on the session cookie.

Production default:

```bash
FLUXTUNER_WEB_SECURE_COOKIES=true
```

Use `false` only for explicit local HTTP development:

```bash
FLUXTUNER_WEB_SECURE_COOKIES=false fluxtuner-web --host 127.0.0.1 --port 8080 --reload
```

Do not use `false` for network-accessible deployments.

For local container smoke tests over plain HTTP, set
`FLUXTUNER_WEB_SECURE_COOKIES=false` and bind the port to `127.0.0.1`. Do not use
that setting for shared LAN or internet deployments.

### `FLUXTUNER_WEB_SESSION_MAX_AGE_SECONDS`

Controls the session inactivity timeout in seconds. Active sessions are renewed
before this timeout is reached. The default is 30 days.

Example:

```bash
FLUXTUNER_WEB_SESSION_MAX_AGE_SECONDS=2592000
```

Existing deployments that explicitly use `86400` remain compatible: sessions
expire after one day of inactivity but no longer expire after one day of
continuous use.

### `FLUXTUNER_WEB_SESSION_ABSOLUTE_MAX_AGE_SECONDS`

Controls the maximum lifetime from the original login regardless of activity.
The default is 90 days:

```bash
FLUXTUNER_WEB_SESSION_ABSOLUTE_MAX_AGE_SECONDS=7776000
```

### `FLUXTUNER_WEB_SESSION_RENEWAL_INTERVAL_SECONDS`

Controls how often an active session may be renewed. The default is 24 hours:

```bash
FLUXTUNER_WEB_SESSION_RENEWAL_INTERVAL_SECONDS=86400
```

The effective renewal interval is capped at half the inactivity timeout so
shorter configured sessions can renew before they expire. Renewal is throttled
to avoid a SQLite write on every authenticated request. Logout, administrative
revocation and user deactivation remain immediate.

## First-run setup checklist

For a fresh deployment:

1. Create a persistent data directory.
2. Restrict filesystem permissions to the service user.
3. Set `FLUXTUNER_DATA_DIR`.
4. Set `FLUXTUNER_WEB_SETUP_TOKEN`.
5. Keep `FLUXTUNER_WEB_SECURE_COOKIES=true`.
6. Start `fluxtuner-web` behind HTTPS.
7. Open the web UI.
8. Create the first administrator.
9. Review pending account requests from Admin before granting access.
10. Remove `FLUXTUNER_WEB_SETUP_TOKEN` from the long-running service
    environment after the first administrator exists.
11. Remove the token from shell history or temporary secret notes if it was
    copied there.
12. Confirm that `/api/setup/status` no longer reports setup as available.

Once a configured active administrator exists, the setup endpoint is no longer
available for creating another first admin.

## Bare-metal example

Run the app bound to localhost:

```bash
export FLUXTUNER_DATA_DIR=/var/lib/fluxtuner
export FLUXTUNER_WEB_SETUP_TOKEN="$(openssl rand -hex 32)"
export FLUXTUNER_WEB_SECURE_COOKIES=true
export FLUXTUNER_WEB_SESSION_MAX_AGE_SECONDS=2592000
export FLUXTUNER_WEB_SESSION_ABSOLUTE_MAX_AGE_SECONDS=7776000
export FLUXTUNER_WEB_SESSION_RENEWAL_INTERVAL_SECONDS=86400

fluxtuner-web --host 127.0.0.1 --port 8080
```

Put a reverse proxy in front of `127.0.0.1:8080` and serve it over HTTPS.

## Container example

Use a persistent volume and pass the same security variables:

```bash
podman volume create fluxtuner-data

export FLUXTUNER_WEB_SETUP_TOKEN="$(openssl rand -hex 32)"

podman run --rm \
  --name fluxtuner-web \
  -p 127.0.0.1:8080:8080 \
  -e FLUXTUNER_DATA_DIR=/data \
  -e FLUXTUNER_WEB_SETUP_TOKEN="$FLUXTUNER_WEB_SETUP_TOKEN" \
  -e FLUXTUNER_WEB_SECURE_COOKIES=true \
  -e FLUXTUNER_WEB_SESSION_MAX_AGE_SECONDS=2592000 \
  -e FLUXTUNER_WEB_SESSION_ABSOLUTE_MAX_AGE_SECONDS=7776000 \
  -e FLUXTUNER_WEB_SESSION_RENEWAL_INTERVAL_SECONDS=86400 \
  -v fluxtuner-data:/data \
  fluxtuner-web:dev
```

For a public or shared deployment, put HTTPS in front of that local binding.

## Reverse proxy notes

A reverse proxy should provide at least:

- HTTPS certificate management.
- HTTP-to-HTTPS redirect.
- Proxying to the local `fluxtuner-web` listener.
- Request body limits appropriate for the application.
- Conservative connect, read and idle timeouts.
- Access logs suitable for auditing without logging cookies, setup tokens,
  CSRF tokens or request bodies.

For internet-facing deployments, apply a **per-client-IP request limit**
at the reverse proxy to `/api/public/`. These anonymous endpoints include
database-backed aggregates, featured discovery, and public artwork, so the
application cache is not a substitute for admission control.

For Nginx, an illustrative starting point is:

~~~nginx
# In the http context:
limit_req_zone $binary_remote_addr zone=fluxtuner_public:10m rate=5r/s;

# Inside the existing location handling /api/public/:
limit_req zone=fluxtuner_public burst=20 nodelay;
limit_req_status 429;
~~~

Integrate these directives into the **existing** proxy configuration rather
than adding a competing `location` or replacing existing proxy headers.
Tune the rate and burst for legitimate page loads (one visit can request
several public endpoints and artwork URLs), and verify that excess traffic
returns HTTP 429 without disrupting normal use. If another proxy or CDN
sits in front of Nginx, configure trusted client-IP forwarding correctly:
never trust a client-supplied `X-Forwarded-For` value indiscriminately.
The application's authenticated, per-user discovery redemption limit remains
necessary; IP limiting does not replace it.

Example shape:

```text
https://radio.example.test
  -> reverse proxy
  -> http://127.0.0.1:8080
```

The application should still keep secure cookies enabled because the browser sees
the HTTPS origin.

## Backup checklist

Back up the full `FLUXTUNER_DATA_DIR`, not just exported playlists.

At minimum, preserve:

- `fluxtuner.db`
- any migrated or legacy JSON library files still present during migration
- any future application data created in the same directory

For SQLite, prefer stopping the service or using a SQLite-aware backup method
before copying the database.

## Database migrations and rollback safety

**Back up before every Web upgrade**, even when the container image can
be rebuilt or downloaded later. Database migrations may advance the
SQLite schema and are not guaranteed to be reversible.

Before switching production to a new release:

1. Identify the currently running image, application version, SQLite
   `PRAGMA user_version`, data volume and Compose configuration.
2. Create a consistent SQLite backup using the SQLite backup API, or
   stop the application before copying the database. Do not copy a
   live SQLite database file without accounting for its WAL state.
3. Preserve the remaining persistent application data, relevant
   configuration, image reference and exact rollback image. Protect
   backups because they may contain private user information.
4. Verify the saved database independently with `PRAGMA integrity_check`
   and record its schema version.
5. Test the candidate upgrade against an isolated copy before changing
   production. Keep the pre-upgrade backup and rollback image until
   acceptance is complete.

**Do not roll back by changing only the container image.** An older
FluxTuner version may reject an already-migrated database. In particular,
1.9.0 advances schema 14 to 15; 1.8.3 cannot open schema 15. Before enabling
Web activity tracking, disclose its purpose, stored timestamps and opt-out
configuration to users (see [Web user activity](web.md)).

FluxTuner 1.12.0 advances schema 17 to 18; 1.11.0 rejects schema 18.
Use a verified matching pre-upgrade snapshot for rollback, never edit
`PRAGMA user_version` manually. Before deploying 1.12.0, notify users about
weekly aggregate publication, default participation, opt-out and inference
risk, and document the lawful basis for new and retained contributions.
Keep automatic catalog rankings disabled until the separate activation
requirements in [Web documentation](web.md) are met.

If rollback becomes necessary:

1. Stop the affected application and prevent additional writes.
2. Preserve a separate copy of the failed upgrade's data for diagnosis
   and possible recovery of changes made since deployment.
3. Restore the consistent **pre-upgrade database and persistent data**
   that belong to the target version. Do not overwrite the only backup
   or mix files from incompatible snapshots.
4. Restore the matching image and deployment configuration.
5. Start the previous release against the restored data and verify
   database integrity, expected schema, health, login, favorites,
   playlists and playback before reopening public traffic.

Restoring a pre-upgrade snapshot can discard changes made after that
snapshot was captured. Account for this data-loss window explicitly;
do not claim zero-data-loss rollback without an independently verified
reconciliation procedure.

For a forward-only database migration, prefer a new corrective patch
release if restoring a previous snapshot is not operationally acceptable.

## Static asset deployment verification

After upgrading FluxTuner Web, verify both the application listener
and the externally exposed HTTPS origin:

1. Request `/static/app.js` and `/static/js/player.js` with
   `Accept-Encoding: identity`, then with `Accept-Encoding: gzip`.
   Confirm that public text assets compress and advertise
   `Vary: Accept-Encoding` when gzip is used.
2. Repeat a gzip GET using the returned `ETag` as `If-None-Match`.
   Expect `304` with no response body.
3. Check a HEAD and a `Range: bytes=0-99` request. Verify the
   application's native response behavior and account for any
   additional proxy encoding.
4. Check Webmanifest and PNG behavior independently; a proxy
   may compress a small manifest even when the application does not.
5. Check that public asset requests do not require authentication,
   and do not infer anything about secret-bearing API compression
   from these public routes.
6. After a new deployment, reload the Web UI in a previously used
   browser and confirm that the complete JavaScript module graph
   loads without import errors.

Record transferred bytes, response status, ETag, Content-Encoding,
Vary and Cache-Control for cold and conditional requests. A `304`
documents zero response-body bytes, not necessarily zero network
transfer once HTTP headers and protocol overhead are included.

With `FLUXTUNER_WEB_VERSIONED_STATIC=1`, inspect the generated HTML
for `/static/build/<build-id>/` URLs and verify that versioned JS/CSS
responses advertise `Cache-Control: public, max-age=31536000, immutable`.
Confirm that HEAD and GET describe the same representation under
identical `Accept-Encoding` headers.

Verify that legacy `/static/` JS, CSS and Webmanifest responses remain
revalidatable with `Cache-Control: no-cache`. Never enable immutable
caching globally for the unversioned path.

After an approved deployment, verify repeat-visit network behavior
and browser console errors. Ensure the persistent storage contains
verified snapshots before treating versioned delivery as active.

## Post-deploy verification

After deployment, verify:

- The site is reachable only through HTTPS.
- Login sets an HttpOnly session cookie.
- The session cookie has `Secure` when served through HTTPS.
- Logout invalidates the current session.
- Unsafe API requests require the CSRF header.
- Web metadata requests reject unsupported schemes, private/reserved
  destinations and unsafe redirects.
- Non-admin users cannot access `/api/admin/users`.
- Public account requests create pending inactive users and do not grant immediate access.
- Pending users are not notified by email; they must try signing in later to check approval state.
- Deactivated users cannot log in.
- The first-run setup UI is no longer available after the first admin exists.
- Backups can be restored into a test data directory.

## Commercial hosting note

FluxTuner Web/server and multi-user components are licensed under `LICENSE-WEB`.

Offering FluxTuner Web as paid hosting, SaaS, managed service, subscription
service, reseller offering, or part of a commercial hosted product requires a
separate written commercial license from the FluxTuner copyright holder.

## Podcast discovery, network boundaries and access logs

Apple podcast discovery is experimental and disabled by default. Only an
operator who has reviewed the currently applicable Apple Search API terms may
opt in with `FLUXTUNER_PODCAST_DISCOVERY_APPLE=1`. FluxTuner has no agreement
with Apple and makes no claim of authorization. Review the terms before use:
https://performance-partners.apple.com/search-api . Do not enable the provider
in default deployments or treat API results as permission to redistribute media.

The protected backend probe validates public destinations and TLS, but system
DNS resolution is synchronous: the nominal request budget is checked after
resolution, not enforced as a hard DNS deadline. Resolver configuration controls
its effective duration. Web podcast admission limits simultaneous physical
operations to two per process and rejects excess admission with HTTP 429; this
bounds concurrency, not time. Native network work is performed off the UI thread.

The browser and mpv resolve and connect independently after a successful probe.
Their requests and redirects are not pinned to the backend probe's validated IP.
Use trusted feeds and client network controls where required. FluxTuner does not
proxy podcast audio; backend SSRF protection is not client network isolation.

Uvicorn access logging is enabled by default. Playback event URLs include a
short-lived session-bound token in `/api/podcasts/playback/{token}/events` and
may include a profile query parameter. These are not bearer credentials but are
private operational data. Configure Uvicorn and every reverse proxy, gateway or
log collector to omit these request lines or redact the token and query before
storage or forwarding. If selective redaction is unavailable, disable Uvicorn
access logging through the deployment's supported server configuration and
apply the equivalent policy at the proxy. This release does not implement
automatic redaction. Verify both logging layers using synthetic playback data
before deployment; do not share raw request logs. Retain only necessary data.
