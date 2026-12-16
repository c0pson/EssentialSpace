# Desktop Essential Space

Press a shortcut anywhere, and EssentialSpace takes a screenshot, asks for a quick note, and
turns both into a tidy, tagged note with local AI models (Ollama + Hugging Face). Nothing
leaves your computer.

## Install

You need [Ollama](https://ollama.com/download). The app checks for it on first launch and
shows how to install it if it's missing.

### Linux

Install with [pipx](https://pipx.pypa.io), which gives the app its own environment and puts
its commands on your `PATH`:

```sh
sudo dnf install pipx python3-pyside6      # Fedora; elsewhere: pipx + your distribution's PySide6 package
pipx install --system-site-packages /path/to/EssentialSpace
essential-space
```

`--system-site-packages` lets the app use your distribution's PySide6, which is built
against the desktop's own Qt, so the app follows your global theme (style, colours, fonts,
icons) like any other app. The PySide6 from PyPI can't load the desktop's style.

The first launch:

1. adds **EssentialSpace** to your application menu (with a *Capture a Note* action),
2. checks Ollama and, after you agree, downloads the models (a few GB, once),
3. offers to set a global **capture shortcut** (skippable; later: *Settings → Configure
   Capture Shortcut…*).

From then on, start it from the application menu like any other app.

> **GPU:** pipx installs PyTorch from PyPI. For an AMD GPU, swap in a ROCm build with
> `pipx runpip essential-space install torch torchvision --index-url <ROCm index URL>`, taking
> the URL from the selector on [pytorch.org](https://pytorch.org/get-started/locally/).

### Windows and macOS

```sh
pipx install /path/to/EssentialSpace
essential-space
```

On Windows the first launch adds Start Menu entries; the capture shortcut there must be
`Ctrl+Alt+<key>`. macOS can't let apps set global shortcuts, so the app shows the command to
bind in the Shortcuts app.

## Commands

| Command | What it does |
|---|---|
| `essential-space` | The app |
| `essential-space-capture` | Screenshot + note; what the shortcut runs |
| `essential-space-setup` | Download the models from a terminal |
| `essential-space --uninstall` | Remove the menu entries and the shortcut |

## Global shortcut

| Desktop | How it's set |
|---|---|
| KDE Plasma | Registered with KDE's global shortcuts; also in *System Settings → Shortcuts* |
| GNOME | A custom keyboard shortcut (*Settings → Keyboard*) |
| Windows | Shortcut key on the Start Menu entry |
| Others (macOS, Sway, Hyprland…) | The app shows the command to bind yourself |

The shortcut runs `essential-space-capture` directly, so it works even while the app is closed.

## Where your data lives

| | Linux | Windows | macOS |
|---|---|---|---|
| Notes database | `~/.local/share/EssentialSpace/` | `%LOCALAPPDATA%\EssentialSpace\` | `~/Library/Application Support/EssentialSpace/` |
| `config.toml` (models) | `~/.config/EssentialSpace/` | `%APPDATA%\EssentialSpace\` | `~/Library/Application Support/EssentialSpace/` |

## Uninstall

```sh
essential-space --uninstall     # menu entries + shortcut
pipx uninstall essential-space
```

Your notes and settings stay in the folders above; delete them to remove everything.

## Development

```sh
python -m venv --system-site-packages .venv
.venv/bin/pip install -e .
.venv/bin/essential-space
```
