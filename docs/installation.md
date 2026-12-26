# Installation

Start here to install FluxTuner. For everyday commands and interface workflows, see [Usage](usage.md).

## Requirements

For local terminal and desktop playback, FluxTuner requires:

- Python 3.11 or newer.
- At least one playback backend:
  - `mpv` recommended for broad stream compatibility and live controls.
  - `ffplay`, provided by FFmpeg, as a broad fallback.
  - `mpg123` as an optional lightweight MP3/MPEG backend.
  - `ogg123`, provided by vorbis-tools, as an optional lightweight Ogg/Vorbis/Opus-style backend.
- A terminal emulator with good Unicode support for the TUI.
- FFmpeg if you want to use local stream recording.

The GTK desktop GUI also requires GTK4 and PyGObject. Local MP3 playback in
GTK and TUI requires mpv; mpv 0.37.0 is the minimum validated compatibility
baseline. See [local audio library](usage.md#local-audio-library-gtk-and-tui)
for scope and trust requirements. Web radio and [local MP3 playback](usage.md#local-music-in-web)
take place in the browser and require no player or music storage on the server;
see [Web and containers](#web-and-containers).

## Install player backends

### CRUX Linux

```bash
sudo prt-get depinst mpv
sudo prt-get depinst ffmpeg
sudo prt-get depinst mpg123
sudo prt-get depinst libao vorbis-tools
```

### Debian / Ubuntu

```bash
sudo apt install mpv ffmpeg mpg123 vorbis-tools
```

### Arch Linux

```bash
sudo pacman -S mpv ffmpeg mpg123 vorbis-tools
```

### Fedora

```bash
sudo dnf install mpv ffmpeg mpg123 vorbis-tools
```

### macOS

```bash
brew install mpv ffmpeg mpg123 vorbis-tools
```

Verify `ffplay` if you plan to use the fallback backend:

```bash
ffplay -version
```

## Run from source

```bash
git clone https://github.com/pitill0/fluxtuner.git
cd fluxtuner

python -m venv .venv
source .venv/bin/activate
python -m pip install -e .

python -m fluxtuner
```

## Install with pipx

```bash
pipx install git+https://github.com/pitill0/fluxtuner.git
fluxtuner
```

Upgrade:

```bash
pipx upgrade fluxtuner
```

Uninstall:

```bash
pipx uninstall fluxtuner
```

## Run from a tagged source archive

Choose a tag from [GitHub Releases](https://github.com/pitill0/fluxtuner/releases).
Replace `X.Y.Z` with the desired version:

```bash
VERSION=X.Y.Z
wget "https://github.com/pitill0/fluxtuner/archive/refs/tags/v${VERSION}.tar.gz"
tar xvf "v${VERSION}.tar.gz"
cd "fluxtuner-${VERSION}"
python -m venv .venv
source .venv/bin/activate
python -m pip install .
fluxtuner
```

For a distribution-managed Python environment, the local interface requires
`requests`, `rich` and `textual` (see `pyproject.toml` for version constraints).
With these installed, run `python -m fluxtuner` from the extracted source.
The release workflow also publishes wheels and source distributions; install
a downloaded wheel with `python -m pip install /path/to/fluxtuner-*.whl`
inside a virtual environment (select a single wheel).

## GTK GUI dependencies

Install GTK4 and PyGObject, including GObject Introspection where needed.

- Debian / Ubuntu: `sudo apt install python3-gi gir1.2-gtk-4.0`
- Arch: `sudo pacman -S gtk4 python-gobject`
- Source-based distributions: install the equivalent GTK4, PyGObject and GObject Introspection packages.

System-installed PyGObject must be visible to the Python interpreter running
FluxTuner. For example, on a distribution with compatible system Python and
PyGObject, create a virtual environment with `python3 -m venv --system-site-packages .venv`
from a source checkout, activate it, and run `python -m pip install -e .`.
Alternatively, use `pipx install --system-site-packages git+https://github.com/pitill0/fluxtuner.git`
instead of the regular pipx installation. For an existing isolated installation,
use a separate source environment rather than assuming it can import system GTK.

Verify `import gi` and GTK4 availability in that environment before running
`fluxtuner --gui`. The optional `gui` extra installs PyGObject from Python
packages but may require native development dependencies.

## macOS GTK note

When using a Python virtual environment, PyGObject installed through Homebrew may not be visible inside the venv.

Install system dependencies:

```bash
brew install gtk4 pygobject3 mpv ffmpeg
```

If the GUI fails with `ModuleNotFoundError: No module named 'gi'`, find the Homebrew PyGObject path:

```bash
find "$(brew --prefix)" -path "*site-packages/gi/__init__.py" 2>/dev/null
```

Then run FluxTuner with that site-packages directory in `PYTHONPATH`.

## Web and containers

For a source checkout, install the Web extras with `python -m pip install -e ".[web]"`.
Follow [Web usage](web.md#run-locally) for a local HTTP launch and setup.
For Docker Compose or Podman, see [Containers](container.md).
For LAN or internet access, follow [Secure Web deployment](secure-web-deployment.md).

## Flatpak

See the [Flatpak guide](../flatpak/README.md) for local builds and installation.

## Next steps

- [Usage and launch modes](usage.md)
- [Recording](usage.md#recording) and [Brynse track ripping](brynse-integration.md)
- [Documentation index](README.md)
