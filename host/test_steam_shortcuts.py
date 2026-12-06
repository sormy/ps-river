import shutil
import subprocess
from pathlib import Path

import pytest

from steam_shortcuts import (
    GRID_IMAGES,
    ICON,
    KEY_ART,
    SCENE,
    STORE_ART,
    STORE_COVER,
    VdfMap,
    add_artwork,
    decode,
    encode,
    game_file,
    merged,
    shortcut,
    shortcut_id,
)

PLAY = Path("/opt/ps-river/play.sh")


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
    other = shortcut("Other launcher", Path("/usr/bin/other"), Path("/x"), None)
    stale = shortcut("Old title", PLAY, Path("/games/old.pkg"), None)
    new = shortcut("New title", PLAY, Path("/games/new.pkg"), Path("/games/icon0.png"))
    existing: VdfMap = {"shortcuts": {"0": other, "1": stale}}
    assert merged(existing, [new], PLAY) == {"shortcuts": {"0": other, "1": new}}


@pytest.mark.parametrize("existing", [{}, {"shortcuts": {}}, {"shortcuts": "broken"}])
def test_merged_starts_fresh_without_usable_shortcuts(existing: VdfMap) -> None:
    new = shortcut("Game", PLAY, Path("/games/game.pkg"), None)
    assert merged(existing, [new], PLAY) == {"shortcuts": {"0": new}}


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
        {ICON: (512, 512), STORE_COVER: (1024, 1024), STORE_ART: (1920, 1080)},
        {STORE_COVER: (1024, 1024)},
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
    assert (
        add_artwork({ICON: png(512, 512), STORE_COVER: cover}, tmp_path / "grid", 42)
        == tmp_path / "grid" / "42_icon.png"
    )
    assert (tmp_path / "grid" / "42_icon.png").read_bytes() == cover


def test_add_artwork_without_images(tmp_path: Path) -> None:
    assert add_artwork({}, tmp_path / "grid", 42) is None
    assert not list((tmp_path / "grid").iterdir())
