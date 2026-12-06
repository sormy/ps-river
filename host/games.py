"""The PS4 games in a folder by title id, with their titles (param.sfo). A game is a pkg (played
straight from it) or an unpacked folder; a title that is both is played from its pkg."""

import struct
import subprocess
from pathlib import Path

SFO_MAGIC = b"\0PSF"
SFO_ENTRY = 16
SFO_ENTRIES_AT = 20


def sfo_value(path: Path, wanted: str) -> str | None:
    data = path.read_bytes()
    if data[:4] != SFO_MAGIC:
        return None
    keys, values, count = struct.unpack_from("<III", data, 8)
    for i in range(count):
        key_at, _, length, _, value_at = struct.unpack_from("<HHIII", data, SFO_ENTRIES_AT + i * SFO_ENTRY)
        key = data[keys + key_at : data.index(b"\0", keys + key_at)].decode()
        if key == wanted:
            return data[values + value_at : values + value_at + length].rstrip(b"\0").decode()
    return None


def pkg_value(tool: Path, package: Path, key: str) -> str | None:
    result = subprocess.run([str(tool), "sfo", str(package), key], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None


def folders(folder: Path) -> dict[str, tuple[str, Path]]:
    """Unpacked games by title id: (title, folder)."""
    found = {}
    for game in sorted(folder.iterdir()):
        sfo = game / "sce_sys" / "param.sfo"
        if game.name.endswith(("-UPDATE", "-mods")) or not (game / "eboot.bin").is_file() or not sfo.is_file():
            continue
        title, title_id = sfo_value(sfo, "TITLE"), sfo_value(sfo, "TITLE_ID")
        if title is not None and title_id is not None:
            found[title_id] = (title, game)
    return found


def packages(folder: Path, tool: Path) -> dict[str, tuple[str, Path]]:
    """Games (not updates: CATEGORY gd) in pkgs by title id: (title, pkg)."""
    found = {}
    if not tool.is_file():
        return found
    for package in sorted(folder.glob("*.pkg")):
        if pkg_value(tool, package, "CATEGORY") != "gd":
            continue
        title, title_id = pkg_value(tool, package, "TITLE"), pkg_value(tool, package, "TITLE_ID")
        if title is not None and title_id is not None:
            found[title_id] = (title, package)
    return found
