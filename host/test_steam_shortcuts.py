import json
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from steam_shortcuts import (
    ART,
    BADGE_FONT,
    COVER,
    GRID_IMAGES,
    RETROARCH,
    ICON,
    KEY_ART,
    SCENE,
    VdfMap,
    add_artwork,
    artwork,
    collections_store,
    decode,
    display_name,
    encode,
    game_file,
    merged,
    remove_stale_artwork,
    shortcut,
    shortcut_id,
    threedo_games,
    thumbnail_name,
    thumbnail_names,
    title,
    title_card,
    literal,
    with_collections,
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


def test_remove_stale_artwork_keeps_current_and_others_images(tmp_path: Path) -> None:
    gone = shortcut("Gone", PLAY, f'"{ROOT}/games/gone.pkg"', None)
    kept = shortcut("Kept", PLAY, f'"{ROOT}/games/kept.pkg"', None)
    other = shortcut("Other", Path("/usr/bin/other"), '"/x"', None)
    images = {
        str(entry["AppName"]): tmp_path / f"{shortcut_id(str(entry['Exe']), str(entry['AppName'])) % (1 << 32)}p.png"
        for entry in (gone, kept, other)
    }
    for image in images.values():
        image.touch()
    remove_stale_artwork({"shortcuts": {"0": gone, "1": kept, "2": other}}, [kept], ROOT, tmp_path)
    assert {name: image.exists() for name, image in images.items()} == {"Gone": False, "Kept": True, "Other": True}


@pytest.mark.parametrize("existing", [{}, {"shortcuts": {}}, {"shortcuts": "broken"}])
def test_merged_starts_fresh_without_usable_shortcuts(existing: VdfMap) -> None:
    new = shortcut("Game", PLAY, '"/games/game.pkg"', None)
    assert merged(existing, [new], ROOT) == {"shortcuts": {"0": new}}


KNOWN = [
    "Gex (USA, Europe)",
    "Gex (Europe)",
    "Road _ Track Presents - The Need for Speed (USA)",
    "Flashback - The Quest for Identity (USA)",
    "DinoPark Tycoon (USA)",
    "Panzer General (USA)",
    "Star Wars - Rebel Assault (USA)",
    "Night Trap (Japan) (Disc 1)",
    "Night Trap (Japan) (Disc 2)",
    "Night Trap (USA) (Disc 1)",
    "Night Trap (USA) (Disc 2)",
    "Putt-Putt's Fun Pack (USA, Korea)",
    "Mad Dog McCree (USA)",
    "ESPN Golf - Lower Your Score with Tom Kite - Shot Making (USA)",
]


@pytest.mark.parametrize(
    "game, name",
    [
        ("Gex (Europe)", "Gex (Europe)"),
        ("Gex (USA)", "Gex (USA, Europe)"),
        ("Gex", "Gex (USA, Europe)"),
        ("Road & Track Presents - The Need for Speed (USA)", "Road _ Track Presents - The Need for Speed (USA)"),
        ("gex (u)", "Gex (USA, Europe)"),
        ("GEX (EUROPE)", "Gex (Europe)"),
        ("flashback the quest for identity (u)", "Flashback - The Quest for Identity (USA)"),
        ("dino park tycoon (u)", "DinoPark Tycoon (USA)"),
        ("panzer general, the (u)", "Panzer General (USA)"),
        ("Star Wars - Rebel Assault v1.0 (1993)(Electronic Arts)(Eu-US)[!]", "Star Wars - Rebel Assault (USA)"),
        ("night trap (disc 2 of 2)(u)", "Night Trap (USA) (Disc 2)"),
        ("Night Trap (Disc 1 of 2)", "Night Trap (USA) (Disc 1)"),
        ("putt putt fun pack (u)", "Putt-Putt's Fun Pack (USA, Korea)"),
        ("mad dog mccree 2 (arcade prototype) (u)", None),
        ("ESPN Golf - Lower Your Score With Tom Kite - Shot Making - Mental Messages (US)", None),
        ("Doom (USA)", None),
    ],
)
def test_thumbnail_name_matches_exactly_else_by_title(game: str, name: str | None) -> None:
    assert thumbnail_name(game, KNOWN) == name


@pytest.mark.parametrize(
    "name, expected",
    [("Gex (USA, Europe)", "Gex"), ("Road Rash [b]", "Road Rash"), ("Myst", "Myst"), ("A (J) (Rev 1)", "A")],
)
def test_title_drops_the_tags(name: str, expected: str) -> None:
    assert title(name) == expected


@pytest.mark.parametrize(
    "game, match, name",
    [
        ("gex (u)", "Gex (USA, Europe)", "Gex"),
        (
            "need for speed, the - road & track presents (u)",
            "Road _ Track Presents - The Need for Speed (USA)",
            "Need For Speed, The - Road & Track Presents",
        ),
        (
            "Road & Track Presents - The Need for Speed (USA)",
            "Road _ Track Presents - The Need for Speed (USA)",
            "Road & Track Presents - The Need for Speed",
        ),
        ("Star Wars - Rebel Assault (USA)", "Star Wars_ Rebel Assault (USA)", "Star Wars: Rebel Assault"),
        ("carrier fortress at sea (u)", None, "Carrier Fortress At Sea"),
        ("Return Fire v1.0 F306.1.2 (1994)(Silent)(Eu-US)[!]", None, "Return Fire"),
        ("Snowjob (1995)(Studio 3DO)(Eu)(Disc 2 of 2)", None, "Snowjob (Disc 2)"),
        ("brain dead 13 (disc 1 of 2)(u)", "Brain Dead 13 (USA) (Disc 1)", "Brain Dead 13 (Disc 1)"),
        ("Pretty Soldier Sailormoon Demo (J)", "Pretty Soldier SailorMoon S (Japan)", "Pretty Soldier Sailormoon Demo"),
    ],
)
def test_display_name_is_readable_and_keeps_the_disc(game: str, match: str | None, name: str) -> None:
    assert display_name(game, match) == name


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
    assert threedo_games(tmp_path, tmp_path / "cache.json") == {
        "Gex (USA)": f"{folder / 'Gex (USA).zip'}#gex (u).bin",
        "Quazar": f"{folder / 'Quazar.zip'}#quazar.iso",
        "b": str(folder / "b.CHD"),
        "c": str(folder / "c.iso"),
    }
    assert threedo_games(tmp_path / "none", tmp_path / "cache.json") == {}


def test_threedo_games_are_found_at_any_depth_through_links_dangling_ones_skipped(tmp_path: Path) -> None:
    share = tmp_path / "share" / "Part1"
    share.mkdir(parents=True)
    (share / "Myst.iso").touch()
    (tmp_path / "3do").mkdir()
    (tmp_path / "3do" / "share").symlink_to(tmp_path / "share")
    (tmp_path / "3do" / "Gone.iso").symlink_to(tmp_path / "missing.iso")
    assert threedo_games(tmp_path, tmp_path / "cache.json") == {
        "Myst": str(tmp_path / "3do" / "share" / "Part1" / "Myst.iso")
    }


def test_threedo_games_open_only_new_or_changed_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "3do").mkdir()
    game = tmp_path / "3do" / "Myst.iso"
    game.touch()
    cache = tmp_path / "cache.json"
    assert threedo_games(tmp_path, cache) == {"Myst": str(game)}
    opened: list[Path] = []
    monkeypatch.setattr("steam_shortcuts.disc_image", lambda path: opened.append(path) or str(path))
    assert threedo_games(tmp_path, cache) == {"Myst": str(game)}
    assert opened == []
    game.write_bytes(b"changed")
    threedo_games(tmp_path, cache)
    assert opened == [game]


def test_thumbnail_names_fall_back_to_the_last_ones_seen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cache = tmp_path / "cache" / "names.json"
    monkeypatch.setattr("steam_shortcuts.download", lambda url: json.dumps([{"name": "Gex (USA).png"}]).encode())
    assert thumbnail_names(cache) == ["Gex (USA)"]  # box art and title screen both, listed once
    monkeypatch.setattr("steam_shortcuts.download", lambda url: None)
    assert thumbnail_names(cache) == ["Gex (USA)"]
    assert thumbnail_names(tmp_path / "never.json") == []


STORE_KEY = "user-collections.ps-river-3do"


def entry_of(store: list[object], key: str) -> dict[str, object]:
    return next(entry[1] for entry in store if isinstance(entry, list) and entry[0] == key)


def stored(store: list[object], key: str) -> dict[str, object]:
    return json.loads(str(entry_of(store, key)["value"]))


def test_with_collections_sets_ours_and_keeps_the_rest() -> None:
    favorite = ["user-collections.favorite", {"key": "user-collections.favorite", "value": "{}"}]
    other = ["something-else", {"value": "true"}]
    old = [STORE_KEY, {"key": STORE_KEY, "value": json.dumps({"added": [1]})}]
    store = with_collections([favorite, old, other], {"ps-river-3do": [7, 8], "ps-river-ps4": []}, 100)
    assert store[:2] == [favorite, other]
    assert stored(store, STORE_KEY) == {"id": "ps-river-3do", "name": "3DO", "added": [7, 8], "removed": []}
    assert stored(store, "user-collections.ps-river-ps4")["added"] == []
    assert entry_of(store, STORE_KEY)["version"] == "100"


def test_with_collections_leaves_unchanged_ones_as_they_were() -> None:
    first = with_collections([], {"ps-river-3do": [7]}, 100)
    assert with_collections(first, {"ps-river-3do": [7]}, 200) == first


def test_collections_store_is_the_namespace_holding_collections(tmp_path: Path) -> None:
    store = tmp_path / "cloudstorage"
    store.mkdir()
    assert collections_store(tmp_path) is None
    (store / "cloud-storage-namespace-1.json").write_text("[]")
    assert collections_store(tmp_path) == store / "cloud-storage-namespace-1.json"
    (store / "cloud-storage-namespaces.json").write_text('[[3,"0"],[1,"22"]]')
    (store / "cloud-storage-namespace-3.json").write_text('[["user-collections.favorite",{}]]')
    assert collections_store(tmp_path) == store / "cloud-storage-namespace-3.json"


def test_artwork_reuses_an_icon_made_before(tmp_path: Path) -> None:
    (tmp_path / "42_icon.png").write_bytes(b"png")

    def unexpected() -> dict[str, bytes]:
        raise AssertionError("images fetched again")

    assert artwork(unexpected, tmp_path, 42) == tmp_path / "42_icon.png"
    assert artwork(dict, tmp_path, 43) is None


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


def has_badge_font() -> bool:
    if not shutil.which("convert"):
        return False
    fonts = subprocess.run(["convert", "-list", "font"], capture_output=True, text=True).stdout
    return f"Font: {BADGE_FONT}\n" in fonts


needs_badge_font = pytest.mark.skipif(not has_badge_font(), reason=f"needs ImageMagick with {BADGE_FONT}")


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


@pytest.mark.parametrize(
    "text, shown", [("Gex", "Gex"), ("100% Fun", "100%% Fun"), ("@etc", " @etc"), ("a\\b", "a\\\\b")]
)
def test_literal_keeps_imagemagick_from_reading_the_text(text: str, shown: str) -> None:
    assert literal(text) == shown


@needs_badge_font
def test_title_card_fills_every_library_image(tmp_path: Path) -> None:
    for spec in GRID_IMAGES:
        card = tmp_path / f"{spec.suffix or 'wide'}.png"
        card.write_bytes(title_card("3DO Magazine 01", spec, "Disc 2"))
        assert size(card) == (spec.width, spec.height)


@needs_badge_font
def test_artwork_makes_title_cards_without_images(tmp_path: Path) -> None:
    assert artwork(dict, tmp_path, 42, None, "Space Shuttle") == tmp_path / "42_icon.png"
    assert all((tmp_path / f"42{spec.suffix}.png").is_file() for spec in GRID_IMAGES)


@needs_imagemagick
def test_add_artwork_without_a_cover_takes_its_poster_as_icon(tmp_path: Path) -> None:
    assert add_artwork({ART: png(1920, 1080)}, tmp_path, 42) == tmp_path / "42_icon.png"
    assert (tmp_path / "42_icon.png").read_bytes() == (tmp_path / "42p.png").read_bytes()


@needs_badge_font
def test_add_artwork_badges_every_library_image(tmp_path: Path) -> None:
    images = {COVER: png(1024, 1024), ART: png(1920, 1080)}
    add_artwork(images, tmp_path / "plain", 42)
    add_artwork(images, tmp_path / "badged", 42, "Disc 2")
    for spec in GRID_IMAGES:
        name = f"42{spec.suffix}.png"
        assert size(tmp_path / "badged" / name) == (spec.width, spec.height)
        assert (tmp_path / "badged" / name).read_bytes() != (tmp_path / "plain" / name).read_bytes()


@needs_imagemagick
def test_add_artwork_prefers_the_store_cover_as_icon(tmp_path: Path) -> None:
    cover = png(1024, 1024)
    assert add_artwork({ICON: png(512, 512), COVER: cover}, tmp_path / "grid", 42) == tmp_path / "grid" / "42_icon.png"
    assert (tmp_path / "grid" / "42_icon.png").read_bytes() == cover


@needs_imagemagick
def test_add_artwork_reads_any_format_and_skips_unreadable(tmp_path: Path) -> None:
    jpeg = subprocess.run(["convert", "-size", "1024x1024", "xc:red", "jpeg:-"], capture_output=True, check=True)
    assert add_artwork({COVER: jpeg.stdout, ART: b"not an image"}, tmp_path, 42) == tmp_path / "42_icon.png"
    assert size(tmp_path / "42_icon.png") == (1024, 1024)
    assert size(tmp_path / "42p.png") == (600, 900)


def test_add_artwork_without_images(tmp_path: Path) -> None:
    assert add_artwork({}, tmp_path / "grid", 42) is None
    assert not list((tmp_path / "grid").iterdir())
