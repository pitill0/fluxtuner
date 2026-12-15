# Release Workflow

This document describes the recommended FluxTuner release process.

FluxTuner is currently released as a Python package and may also include packaging artifacts such as Flatpak builds or validation notes.

## Release goals

A release should ensure that:

- The version number is correct.
- The changelog is updated.
- User-facing documentation, operational commands and architecture diagrams
  match the shipped behavior. Historical audit records retain their original
  baselines and distinguish completed work from future plans.
- Flatpak/AppStream release metadata is updated when the release affects the local GTK/TUI package.
- The package builds successfully.
- CI is green on `main`.
- Security checks pass.
- Release artifacts are reproducible from a clean checkout.
- The GitHub release notes match the shipped changes.

## Versioning

FluxTuner uses semantic versioning where practical:

```text
MAJOR.MINOR.PATCH
```

Examples:

```text
0.2.9
0.3.0
1.0.0
```

General guidance:

- Patch release: bug fixes, hardening, documentation, small internal improvements.
- Minor release: new user-facing features, larger internal improvements, new supported workflows.
- Major release: breaking changes or major architectural changes.

The current package version is defined in:

```text
pyproject.toml
```

Update:

```toml
[project]
version = "x.y.z"
```

## Changelog

Update `CHANGELOG.md` before tagging a release.

Move relevant entries from:

```md
## [Unreleased]
```

into a new version section:

```md
## [x.y.z] - YYYY-MM-DD
```

Recommended categories:

```md
### Added
### Changed
### Fixed
### Security
### Documentation
```

If a category has no entries, omit it from the release section.

After moving entries, reset `Unreleased` to:

```md
## [Unreleased]

### Added

- Nothing yet.

### Changed

- Nothing yet.

### Fixed

- Nothing yet.
```

## Pre-release checklist

Start from an up-to-date, clean `main` branch:

```bash
git switch main
git pull --ff-only
git status --short
```

Create a release branch:

```bash
git switch -c release/x.y.z
```

Update the canonical release metadata and review user-facing documentation:

```text
pyproject.toml
CHANGELOG.md
README.md
docs/usage.md
docs/architecture.md
SMOKE_TEST.md
```

When the release affects the local GTK/TUI package, also update:

```text
flatpak/io.github.pitill0.Fluxtuner.metainfo.xml
```

Before tagging, reconcile the current architecture, development, Web,
security and release documentation against the merged changes since the
previous release. Verify the GTK4/Xvfb smoke and pinned Brynse/FFmpeg job in
CI as well as the ordinary Python matrix; historical acceptance records
should not be relabeled as current.

Then run the complete release-quality gate and build from a clean artifact
directory. Ensure the packaging interpreter has the declared backend
requirements; `--no-isolation` will not supply missing `setuptools` or `wheel`:

```bash
make gate
rm -rf build dist *.egg-info
python -m build
```

Check that both distribution artifacts exist, install the generated wheel and
smoke-test the installed commands:

```bash
test -n "$(ls dist/*.tar.gz)"
test -n "$(ls dist/*.whl)"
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

## Pull request

Open a release PR from:

```text
release/x.y.z
```

The PR should include:

- Version bump.
- Changelog update.
- User-facing documentation and architecture updates.
- AppStream/Flatpak release metadata when applicable.
- Validation checklist.

Suggested PR title:

```text
Prepare release x.y.z
```

Suggested PR body:

```md
## Summary

Prepares FluxTuner x.y.z.

Changes include:

- Bump package version to x.y.z.
- Update changelog for x.y.z.

## Validation

- [ ] `make gate`
- [ ] `rm -rf build dist *.egg-info`
- [ ] `python -m build`
- [ ] Wheel installed with `python -m pip install --force-reinstall dist/*.whl`
- [ ] Installed CLI smoke tests passed
```

Merge the PR only after CI is green.

## Tagging

After the release PR is merged and CI is green:

```bash
git switch main
git pull --ff-only
git tag -a vx.y.z -m "FluxTuner x.y.z"
git push origin vx.y.z
```

Example:

```bash
git tag -a v1.0.7 -m "FluxTuner 1.0.7"
git push origin v1.0.7
```

Pushing a version tag triggers the release artifact workflow.

## GitHub release

Create a GitHub release from the tag.

Recommended release title:

```text
FluxTuner x.y.z
```

Recommended release notes:

```md
## Highlights

- ...

## Added

- ...

## Changed

- ...

## Fixed

- ...

## Security

- ...

## Validation

- CI passed on `main`.
- Package artifacts were built from tag `vx.y.z`.
```

Attach generated artifacts from the release workflow if needed.

## Release artifact workflow

The release workflow runs on version tags:

```text
v*
```

It builds Python package artifacts:

```text
dist/*.tar.gz
dist/*.whl
```

The workflow verifies that the pushed tag matches the version declared in
`pyproject.toml`, installs and smoke-tests the generated wheel, uploads both
files as GitHub Actions artifacts and attaches them to the GitHub release.

This workflow does not publish to PyPI automatically. Publishing should remain
manual until credentials, trusted publishing and release ownership are
explicitly configured.

## Flatpak release notes

If the release includes Flatpak changes:

- Review Flatpak permissions.
- Build locally with Flatpak tooling.
- Update any Flatpak validation notes.
- Confirm runtime behavior manually.

Flatpak release automation should be handled separately from the Python package artifact workflow.

## Web database compatibility gate

Before publishing or deploying a Web release, check whether it
introduces SQLite schema migrations. Record both the source and target
schema versions, take a consistent pre-upgrade backup, and test the
migration using an isolated copy of representative persistent data.

A release rollback is not automatically a database rollback. In
particular, FluxTuner Web 1.5.2 supports schema v5, while 1.6.0
introduced schema v9. Starting 1.5.2 against a migrated v9 database
fails safely; it does not downgrade that database.

The post-1.6.0 remediation work introduces schema v10 and v11.
Do not assume an older Web image can use these newer schemas.

FluxTuner 1.9.0 adds two nullable activity timestamps and migrates schema 14
(v1.8.3) to schema 15. The previous version rejects schema 15; use a verified
pre-upgrade backup for rollback, never edit `PRAGMA user_version` manually.
Before tagging, ensure the final main tree matches the independently approved
candidate tree exactly and CI passes on that commit. Include version and
changelog changes in the approved tree, not in an unaudited follow-up commit.

To restore an earlier incompatible release, stop writes and restore
its matching pre-upgrade database snapshot, other persistent data,
configuration and image together. Validate the restored environment
before resuming public access. Changes made after the snapshot may
be lost; retain a separate copy of failed-upgrade data for analysis.

The deployment checklist and detailed recovery procedure are in
`docs/secure-web-deployment.md`, under *Database migrations and
rollback safety*.

## Rollback guidance

If a release has a serious problem:

1. Stop promoting the affected release.
2. Open a fix branch.
3. Patch the issue.
4. Prepare a new patch release.
5. Document the issue in the changelog if relevant.

Avoid force-moving published tags unless the release was never announced and no user could reasonably have consumed it.

## Release gate

The current `make gate` includes Ruff formatting and lint, Python compilation,
pytest, mypy type checking, JavaScript syntax, `pip-audit --local` and
Bandit static-security analysis. A successful local gate does not replace
the independent CI Brynse/FFmpeg contracts, GTK4/Xvfb appearance smoke,
package build and Flatpak/AppStream validation. Review documentation
consistency and artifacts before declaring the release ready.

Before creating a release tag, run the canonical release-quality gate from a
clean working tree:

```bash
make gate
```

Build, install and smoke-test the release artifacts using the commands in the
pre-release checklist above. Do not create the tag until local validation and
the release pull request CI have both passed.

If `ruff format --check` reports changes, run:

```bash
python -m ruff format .
```

Then commit the formatting changes and restart the release gate before tagging.

