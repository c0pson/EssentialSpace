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
icons) like any other app. The PySide6 from PyPI can't load the desktop's style, so on Linux
the app doesn't depend on it. If your distribution has no PySide6 package, install the PyPI
one with the app: `pipx install "/path/to/EssentialSpace[pyside6]"`.

The first launch:

1. adds **EssentialSpace** to your application menu (with a *Capture a Note* action),
2. checks Ollama and, after you agree, downloads the models (a few GB, once),
3. offers to set a global **capture shortcut** (skippable; later: *Settings → Configure
   Capture Shortcut…*).

From then on, start it from the application menu like any other app.

> **GPU:** pipx installs PyTorch from PyPI, which runs on NVIDIA or the CPU. For an AMD GPU,
> install with a ROCm build instead. pipx saves these options, so `pipx reinstall` keeps it:
>
> ```sh
> pipx install --force --system-site-packages \
>   --pip-args="--index-url <ROCm index URL> --extra-index-url https://pypi.org/simple/ --index-strategy unsafe-best-match" \
>   --preinstall "torch[device-gfx…]" --preinstall "torchvision[device-gfx…]" /path/to/EssentialSpace
> ```
>
> For RX 9000 cards, use AMD's index `https://nightly.repo.amd.com/rocm/whl-next/` with
> your card's target (`gfx1200` for the RX 9060). Otherwise take the ROCm index URL from the
> selector on [pytorch.org](https://pytorch.org/get-started/locally/) and preinstall plain
> `torch` and `torchvision`.
>
> `--index-strategy unsafe-best-match` makes pipx's uv backend (its default when `uv` is
> installed) take the newest build from either index, as pip does; without it uv takes
> PyTorch from PyPI. If `pipx environment` shows `PIPX_RESOLVED_BACKEND=pip`, leave that
> option out. The wheels are several GB; if `/tmp` is too small, prefix the command with
> `TMPDIR=~/pip-tmp`.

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
