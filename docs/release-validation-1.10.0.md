# FluxTuner 1.10.0 — local MP3 validation record

RFC [#426](https://github.com/pitill0/fluxtuner/issues/426). Functional candidate:
`3122bf7b3f273ecc24fe40fc7a586fd5b03ef4d2`, tree
`cdf76be91dfa27c9afe4c223daeb8435fa398ea0` (PR #429). This record concerns
that functional tree; the release metadata and package gates are separate.

| Interface | Independent integration assessment |
|---|---|
| GTK | M1: 9.5/10, GO |
| TUI | M2: 9.4/10, GO |
| Web | M3.006e: 9.4/10, GO; no open Low-or-higher findings in M3 scope |

Evidence includes 2,861 passing tests and 20 optional skips at M3.004c,
31 focused final Web tests, a 19-case real Chromium gate (team and independent
repetitions), independent red/green W-2b reproduction, and 60,110 independent
Python/JS queue transitions without discrepancies. The functional merge CI,
GTK native contracts and Flatpak workflows passed. Browser evidence:
Linux Chrome and Firefox, macOS Safari, iOS Safari (logged), iOS Chrome and
Android Chrome (operator confirmation). Final Firefox and macOS Safari
operator smoke and simulated EOF rejection challenges passed (M4.001).
Browser test rejects were injected, not naturally observed autoplay denials;
mobile emulation is not a physical-device test. Exact mobile versions were
not recorded. No claim of cold offline reload or universal browser support.

## Scope and known limitations

- MP3 only; mpv 0.37+ for GTK/TUI; trusted directory, no security sandbox,
  no gapless guarantee. Use finalized files (including Brynse output).
- Web local file permissions and selections are document/session scoped;
  folder picker availability and system media controls depend on browser/OS.
- Web findings W-1, W-2 and W-2b closed independently. The following M3
  observations are non-blocking follow-ups, not fixes in this release:
  radio-oriented loading wording, disabled retry/resume label in error/idle,
  fixed Media Session artist label and no OS-level next/previous actions,
  CSP blocking fetch of Blob URLs (instrument revocation rather than using
  fetch as a revocation probe). Extracting local event branches into a
  dedicated adapter is a future maintainability recommendation.
- Native accepted residuals remain documented in the usage guide and original
  audit records; they are not new validation claims.

No new runtime dependencies or migration; SQLite schema remains 15. The
functional GO is for integration, not publication. Release preparation must
verify the metadata delta, package artifacts, installed-wheel smoke and CI
before approving a tag. Production upgrade/rollback is separate; keep a
consistent backup as described in the deployment guide.
