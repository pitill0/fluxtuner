<p align="center">
  <img src="fluxtuner/web/static/app-icon.png" alt="FluxTuner" width="96">
</p>

<h1 align="center">FluxTuner</h1>

<p align="center">
  <strong>Your radio. Your library. Your server.</strong><br>
  Internet radio for the terminal, desktop and your own browser.
</p>

<p align="center">
  <a href="https://github.com/pitill0/fluxtuner/releases"><img src="https://img.shields.io/github/v/release/pitill0/fluxtuner?include_prereleases" alt="Latest release"></a>
  <a href="https://github.com/pitill0/fluxtuner/actions/workflows/ci.yml"><img src="https://github.com/pitill0/fluxtuner/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-blue" alt="Python 3.11+">
  <a href="docs/licensing.md"><img src="https://img.shields.io/badge/license-MIT%20%2B%20Web--NC-blue" alt="License"></a>
</p>

<p align="center">
  <a href="https://fluxtunerweb.vjml.es">Live Web demo</a> ·
  <a href="https://fluxtuner.vjml.es">Website</a> ·
  <a href="#try-it-in-a-minute">Get started</a> ·
  <a href="docs/README.md">Documentation</a>
</p>

<p align="center">
  <img src="screenshots/fluxtuner-hero.gif" alt="FluxTuner demo: terminal, GTK4 desktop and Web browser interfaces" width="900">
</p>

<a name="screenshots"></a>

| Terminal UI | GTK4 desktop | Web (mobile) |
|:---:|:---:|:---:|
| ![Terminal search](screenshots/tui-main.png) | ![GTK search](screenshots/gui-search-dark.png) | <img src="screenshots/web-mobile.png" alt="Web mobile interface" width="180"> |

<a name="highlights"></a>

## Why FluxTuner?

- **One library model, three interfaces.** Search by name, genre or country; organize favorites, playlists and listening history. Local interfaces share storage when configured to use the same data directory; separate installations do not automatically synchronize.
- **Self-hosted and yours.** Keep accounts and listening data under your control. FluxTuner adds no platform tracking or injected ads; external catalogs and streams have their own policies.
- **More than a player.** Import station collections, record radio with FFmpeg, rip individual tracks from compatible streams with GTK and optional Brynse, and listen to your local MP3 library in all three interfaces. Local music files are not uploaded or synchronized.
- **Share what you discover.** Export favorites and playlists in portable formats, recommend stations or playlists to approved users on your Web instance, and explore public listening trends.

<a name="quick-start"></a>

## Try it in a minute

The Git commands below install the current `main` branch. For a stable tagged release, see the [installation guide](docs/installation.md#run-from-a-tagged-source-archive).

**Terminal** — install Python 3.11+, Git, pipx and a supported player (`mpv` recommended):

```bash
pipx install git+https://github.com/pitill0/fluxtuner.git
fluxtuner
```

**GTK4 desktop** — install GTK4 and ensure PyGObject is visible to the Python environment used by FluxTuner. Follow the [GTK installation instructions](docs/installation.md#gtk-gui-dependencies), then run:

```bash
fluxtuner --gui
```

**Self-hosted Web** — with Git, OpenSSL and Docker Compose:

```bash
git clone https://github.com/pitill0/fluxtuner.git && cd fluxtuner
export FLUXTUNER_WEB_SETUP_TOKEN="$(openssl rand -hex 32)"
docker compose up --build -d
```

Open [localhost:8080](http://127.0.0.1:8080) and use the generated token for first-run setup (`printenv FLUXTUNER_WEB_SETUP_TOKEN` in the same shell).

> The bundled Compose configuration is for local HTTP only. Read [Secure Web deployment](docs/secure-web-deployment.md) before exposing it to a LAN or the internet.

See the [installation guide](docs/installation.md) for release archives, native dependencies, Podman and alternative installation methods.

## Choose your interface

| Feature | TUI | GTK4 | Web |
|---|:---:|:---:|:---:|
| Best for | Keyboard-driven listening | Desktop listening | Browser access and trusted groups |
| Search, favorites, playlists, history | Yes | Yes | Yes |
| Profiles | Local | Local | Per account |
| Appearance | TUI themes | System / light / dark | Light / dark |
| Station artwork | — | Yes | Yes |
| Local M3U/M3U8/PLS imports | Yes | Yes | Yes |
| Import collections from URLs | Yes | Yes | Yes |
| Persistent remote subscriptions | — | — | Yes |
| Continuous recording (FFmpeg) | Yes | Yes | — |
| Track ripping (Brynse) | — | Optional | — |
| [Local MP3 library](docs/usage.md#local-audio-library-gtk-and-tui) | mpv 0.37+ | mpv 0.37+ | Browser-selected files |
| System tray | — | Linux, compatible desktop | — |
| Portable M3U/PLS export in interface | — | — | Yes |
| Multi-user accounts and recommendations | — | — | Yes |
| Public listening trends | — | — | Yes |
| Web interface languages | — | — | 14 |

A dash denotes a feature not offered through that interface in this comparison. The separate CLI also supports portable playlist exports and profile-aware JSON import/export; see the [usage guide](docs/usage.md).

<details>
<summary>More screenshots</summary>

![GTK favorites](screenshots/gui-favorites.png)

![GTK playlists](screenshots/gui-playlists.png)

![TUI theme selector](screenshots/themes.png)

</details>

<a name="self-hosted-web-platform"></a>
<a name="webserver-mode"></a>

## Self-hosting

FluxTuner Web is a private, non-commercial platform for individuals, families and trusted groups. It provides administrator-approved accounts, private libraries, recovery codes, responsive browser playback and persistent SQLite storage. Public discovery exposes eligible aggregate activity; listening and private libraries require sign-in.

Start with [Web usage](docs/web.md), [Containers](docs/container.md) and [Secure Web deployment](docs/secure-web-deployment.md). The live demo lets visitors explore the public landing page; account approval is required for private features.

<a name="launch-modes"></a>
<a name="common-commands"></a>

## Documentation

| I want to… | Read |
|---|---|
| Install and start listening | [Installation](docs/installation.md) · [Usage](docs/usage.md) |
| Find launch modes and CLI commands | [Launch modes](docs/usage.md#launch-modes) · [Commands](docs/usage.md#useful-commands) |
| Run my own Web instance | [Web](docs/web.md) · [Containers](docs/container.md) · [Security](docs/secure-web-deployment.md) |
| Import or subscribe to collections | [Playlist imports](docs/playlist-imports.md) · [Remote imports](docs/remote-station-import.md) · [Subscriptions](docs/remote-subscriptions.md) |
| Record or rip tracks | [Recording](docs/usage.md#recording) · [Brynse](docs/brynse-integration.md) |
| Contribute or translate | [Contributing](CONTRIBUTING.md) · [Translations](TRANSLATING.md) |

Explore the complete [documentation index](docs/README.md) for architecture, development, release procedures and more.

## Project status

See [releases](https://github.com/pitill0/fluxtuner/releases) and the [changelog](CHANGELOG.md). Ideas and bug reports are welcome in [issues](https://github.com/pitill0/fluxtuner/issues); security reports follow the [security policy](SECURITY.md).

## Podcast network and privacy notes

Follow RSS podcast feeds, browse episodes and play them in Web, GTK and TUI.
Radio, local audio and podcasts share navigation and a single player.
Podcast feeds and media are fetched on demand. Apple discovery is experimental
and disabled by default; operators must review applicable terms before enabling
it. The browser and native player make their own media connections after the
backend probe; use trusted feeds. See [secure Web deployment](docs/secure-web-deployment.md)
for DNS limits, client network boundaries and access-log minimization.

## Licensing

Local/core and shared networking (`fluxtuner/network/**`) components: **MIT**. Web/server components: **FluxTuner Web Non-Commercial License**. Private non-commercial self-hosting is permitted; commercial use requires a separate written commercial license. The name, logo, icons, screenshots and website branding are not licensed with the software. See [licensing](docs/licensing.md), [LICENSE](LICENSE), [LICENSE-WEB](LICENSE-WEB) and [TRADEMARKS](TRADEMARKS.md). Contact the author through the repository or website for commercial licensing.

## Support the project

If FluxTuner earns a place in your day, star the repository, share your setup or tell us what you would like next.
