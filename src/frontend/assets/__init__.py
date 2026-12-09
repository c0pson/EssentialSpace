"""Bundled images, shipped inside the package so they exist wherever it's installed."""
from importlib.resources import files
from pathlib import Path

_HERE = Path(str(files(__name__)))
LOGO_PNG = _HERE / "logo.png"
LOGO_ICO = _HERE / "logo.ico"
SMALL_LOGO_PNG = _HERE / "small-logo.png"   # made from accessories-notes.svg; not used by the code yet
SMALL_LOGO_ICO = _HERE / "small-logo.ico"
