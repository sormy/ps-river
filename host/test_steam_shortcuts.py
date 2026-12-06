import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from steam_shortcuts import (
    ART,
    COVER,
    GRID_IMAGES,
    RETROARCH,
    ICON,
    KEY_ART,
    SCENE,
    VdfMap,
    add_artwork,
    decode,
    encode,
    game_file,
    merged,
    shortcut,
    shortcut_id,
    threedo_games,
    thumbnail_name,
)

ROOT = Path("/opt/ps-river")
PLAY = ROOT / "play.sh"


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"name": "Game", "count": 3, "negative": -5},
        {"shortcuts": {"0": {"AppName": "A", "tags": {}}, "1": {"AppName": "B", "IsHidden": 1}}},
        {"unicode": "Résumé ✓"},
    ],
)
def test_encode_decode_round_trip(values: VdfMap) -> None:
    assert decode(encode(values)) == values


def test_decode_rejects_unknown_type() -> None:
    with pytest.raises(ValueError, match="unknown binary VDF type 7"):
        decode(b"\x07x\x00\x08")


def test_shortcut_id_is_a_negative_int32_with_the_shortcut_flag() -> None:
    value = shortcut_id('"/opt/ps-river/play.sh"', "Game")
    assert -(1 << 31) <= value < 0
    assert value == shortcut_id('"/opt/ps-river/play.sh"', "Game")
    assert value != shortcut_id('"/opt/ps-river/play.sh"', "Other game")


def test_merged_replaces_its_own_shortcuts_and_keeps_others() -> None:
    other = shortcut("Other launcher", Path("/usr/bin/other"), '"/x"', None)
    own_retroarch = shortcut("Elsewhere", RETROARCH, '-L "/home/me/core.so" "/roms/game.iso"', None)
    stale = shortcut("Old title", PLAY, '"/games/old.pkg"', None)
    stale_3do = shortcut("Old 3DO", RETROARCH, f'-L "{ROOT}/.build/opera/opera_libretro.so" "/g.iso"', None)
    new = shortcut("New title", PLAY, '"/games/new.pkg"', Path("/games/icon0.png"))
    existing: VdfMap = {"shortcuts": {"0": other, "1": stale, "2": own_retroarch, "3": stale_3do}}
    assert merged(existing, [new], ROOT) == {"shortcuts": {"0": other, "1": own_retroarch, "2": new}}


@pytest.mark.parametrize("existing", [{}, {"shortcuts": {}}, {"shortcuts": "broken"}])
def test_merged_starts_fresh_without_usable_shortcuts(existing: VdfMap) -> None:
    new = shortcut("Game", PLAY, '"/games/game.pkg"', None)
    assert merged(existing, [new], ROOT) == {"shortcuts": {"0": new}}


KNOWN = ["Gex (USA, Europe)", "Gex (Europe)", "Road _ Track Presents - The Need for Speed (USA)"]


@pytest.mark.parametrize(
    "game, name",
    [
        ("Gex (Europe)", "Gex (Europe)"),
        ("Gex (USA)", "Gex (USA, Europe)"),
        ("Gex", "Gex (USA, Europe)"),
        ("Road & Track Presents - The Need for Speed (USA)", "Road _ Track Presents - The Need for Speed (USA)"),
        ("Doom (USA)", None),
    ],
)
def test_thumbnail_name_matches_exactly_else_by_title(game: str, name: str | None) -> None:
    assert thumbnail_name(game, KNOWN) == name


def test_threedo_games_are_disc_images_or_zips_of_them(tmp_path: Path) -> None:
    folder = tmp_path / "3do"
    folder.mkdir()
    for name in ("b.CHD", "a.bin", "c.iso", "notes.txt", "broken.zip"):
        (folder / name).touch()
    with zipfile.ZipFile(folder / "Gex (USA).zip", "w") as archive:
        archive.writestr("gex (u).bin", b"")
        archive.writestr("gex (u).cue", b"")
    with zipfile.ZipFile(folder / "Quazar.zip", "w") as archive:
        archive.writestr("quazar.cue", b"")
        archive.writestr("quazar.iso", b"")
    with zipfile.ZipFile(folder / "manual.zip", "w") as archive:
        archive.writestr("manual.pdf", b"")
    assert threedo_games(tmp_path) == {
        "Gex (USA)": f"{folder / 'Gex (USA).zip'}#gex (u).bin",
        "Quazar": f"{folder / 'Quazar.zip'}#quazar.iso",
        "b": str(folder / "b.CHD"),
        "c": str(folder / "c.iso"),
    }
    assert threedo_games(tmp_path / "none") == {}


def test_game_file_reads_an_unpacked_game(tmp_path: Path) -> None:
    (tmp_path / "sce_sys").mkdir()
    (tmp_path / ICON).write_bytes(b"png")
    assert game_file(Path("/unused"), tmp_path, ICON) == b"png"
    assert game_file(Path("/unused"), tmp_path, "sce_sys/missing.png") is None


def png(width: int, height: int) -> bytes:
    command = ["convert", "-size", f"{width}x{height}", "xc:blue", "png:-"]
    return subprocess.run(command, capture_output=True, check=True).stdout


def size(path: Path) -> tuple[int, int]:
    width, height = subprocess.run(
        ["identify", "-format", "%w %h", str(path)], capture_output=True, check=True, text=True
    ).stdout.split()
    return int(width), int(height)


needs_imagemagick = pytest.mark.skipif(not shutil.which("convert"), reason="needs ImageMagick")


@needs_imagemagick
@pytest.mark.parametrize(
    "available",
    [
        {ICON: (512, 512), KEY_ART: (1920, 1080), SCENE: (1920, 1080)},
        {ICON: (512, 512), COVER: (1024, 1024), ART: (1920, 1080)},
        {COVER: (1024, 1024)},
    ],
)
def test_add_artwork_fills_every_library_image(tmp_path: Path, available: dict[str, tuple[int, int]]) -> None:
    images = {name: png(*dimensions) for name, dimensions in available.items()}
    grid = tmp_path / "grid"
    assert add_artwork(images, grid, 42) == grid / "42_icon.png"
    assert {spec.suffix: size(grid / f"42{spec.suffix}.png") for spec in GRID_IMAGES} == {
        spec.suffix: (spec.width, spec.height) for spec in GRID_IMAGES
    }


@needs_imagemagick
def test_add_artwork_prefers_the_store_cover_as_icon(tmp_path: Path) -> None:
    cover = png(1024, 1024)
    assert add_artwork({ICON: png(512, 512), COVER: cover}, tmp_path / "grid", 42) == tmp_path / "grid" / "42_icon.png"
    assert (tmp_path / "grid" / "42_icon.png").read_bytes() == cover


def test_add_artwork_without_images(tmp_path: Path) -> None:
    assert add_artwork({}, tmp_path / "grid", 42) is None
    assert not list((tmp_path / "grid").iterdir())
