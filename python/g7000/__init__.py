"""Philips Videopac G7000 / Magnavox Odyssey2 emulator (Python/Tkinter port)."""

from pathlib import Path

__version__ = "1.0"

# the folders next to the package: python/bios and python/roms
BASE_DIR = Path(__file__).resolve().parent.parent
BIOS_DIR = BASE_DIR / "bios"
ROM_DIR = BASE_DIR / "roms"
SAVE_DIR = BASE_DIR / "saves"      # high scores
