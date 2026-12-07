"""Adds every PS4 game in a folder to Steam as a non-Steam game, played with play.sh, and every
3DO game in its 3do folder (any depth, links followed), played with RetroArch's Opera core, so Big
Picture lists them next to Steam's own games, in a collection each (PS4, 3DO). Library images come
from the PlayStation Store's art for a PS4 title where it has some (asked by title id only), else
from the game's own images; for a 3DO game, from libretro's thumbnails matched by its file's name
(whose title also names it when it is the same), else title cards with its name; a disc of a
multi-disc game has its number on them. A game's images are made once. Shortcuts it made before
(any that point into the ps-river root) are replaced, others kept, with the images of those gone.
Run with Steam closed: Steam rewrites shortcuts.vdf and its collections when it exits.

    python3 host/steam_shortcuts.py <games folder> <ps-river root> <Steam userdata/<id>/config>
"""

import difflib
import json
import os
import re
import string
import struct
import subprocess
import sys
import time
import zipfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

from games import folders, packages

type VdfValue = str | int | VdfMap
type VdfMap = dict[str, VdfValue]

VDF_MAP = 0
VDF_STRING = 1
VDF_INT32 = 2
VDF_END = 8
SHORTCUT_ID_FLAG = 0x80000000
INT32_RANGE = 1 << 32
ICON = "sce_sys/icon0.png"
KEY_ART = "sce_sys/pic1.png"
SCENE = "sce_sys/pic0.png"
COVER = "cover"
ART = "art"
STORE_URL = "https://store.playstation.com/store/api/chihiro/00_09_000/titlecontainer/{region}/999/{title_id}_00"
STORE_REGIONS = ("GB/en", "US/en")
STORE_IMAGE_TYPES = {10: COVER, 12: ART}
DOWNLOAD_TIMEOUT_SECONDS = 15
RETROARCH = Path("/usr/bin/retroarch")
THREEDO_FOLDER = "3do"
THREEDO_IMAGES = (".cue", ".chd", ".iso")
# RetroArch unpacks only the file it opens from a zip, so a cue there would miss its bin.
THREEDO_ZIPPED_IMAGES = (".iso", ".chd", ".bin")  # the first there is, by kind
THUMBNAILS = "https://raw.githubusercontent.com/libretro-thumbnails/The_3DO_Company_-_3DO/master"
THUMBNAIL_INDEX = "https://api.github.com/repos/libretro-thumbnails/The_3DO_Company_-_3DO/contents/{kind}"
THUMBNAIL_KINDS = {"Named_Boxarts": COVER, "Named_Titles": ART}
THUMBNAIL_UNSAFE = re.compile(r'[&*/:`<>?\\|"]')
DISC = re.compile(r"\bdisc (\d+)", re.IGNORECASE)
VERSION = re.compile(r"\s+v\d.*$", re.IGNORECASE)
ARTICLE = re.compile(r"\bthe\b")
NOT_ALPHANUMERIC = re.compile(r"[^a-z0-9]")
PREFERRED_REGIONS = ("(USA", "(World", "(Europe")  # among libretro's names for the same title
LIKENESS = 0.88  # a spelling closer than this to one of libretro's (difflib's ratio) names that title
DIGITS = re.compile(r"\d+")
CACHE = Path.home() / ".cache" / "ps-river"
THUMBNAIL_INDEX_CACHE = CACHE / "3do-thumbnails.json"
DISC_IMAGE_CACHE = CACHE / "3do-images.json"
PS4_COLLECTION, THREEDO_COLLECTION = "ps-river-ps4", "ps-river-3do"
COLLECTIONS = {PS4_COLLECTION: "PS4", THREEDO_COLLECTION: "3DO"}  # id: name
COLLECTION_KEY = "user-collections."
CLOUD_STORE = "cloudstorage/cloud-storage-namespace-{}.json"
CLOUD_NAMESPACES = "cloudstorage/cloud-storage-namespaces.json"
POSTER_BLUR = "0x30"
BADGE_HEIGHT_FRACTION = 10  # a badge's text: a tenth of the image's height
BADGE_BACKDROP = "#000000C0"
BADGE_FONT = "DejaVu-Sans-Bold"  # fonts-dejavu-core
CARD_GRADIENT = "gradient:#1d2340-#4a1d33"
CARD_TEXT_FRACTION = 0.8  # of a title card's width and height the title may fill


class Fit(Enum):
    COVER = "cropped to fill the image"
    POSTER = "whole, over a blurred copy filling the image"


@dataclass(frozen=True)
class GridImage:
    """One of Steam's library images: the first source the game has, fitted to Steam's size.
    The pkg's key art carries legal text at its foot, so its wide crop keeps the top."""

    suffix: str
    sources: tuple[tuple[str, Fit], ...]
    width: int
    height: int
    gravity: str


GRID_IMAGES = (
    GridImage(
        "p", ((COVER, Fit.POSTER), (SCENE, Fit.COVER), (KEY_ART, Fit.COVER), (ART, Fit.POSTER)), 600, 900, "Center"
    ),
    GridImage(
        "",
        ((KEY_ART, Fit.COVER), (ART, Fit.COVER), (SCENE, Fit.COVER), (COVER, Fit.POSTER)),
        920,
        430,
        "North",
    ),
    GridImage(
        "_hero",
        ((ART, Fit.COVER), (SCENE, Fit.COVER), (KEY_ART, Fit.COVER), (COVER, Fit.POSTER)),
        3840,
        1240,
        "Center",
    ),
)
ICON_SOURCES = (COVER, ICON)


def _cstring(data: bytes, at: int) -> tuple[str, int]:
    end = data.index(b"\0", at)
    return data[at:end].decode(), end + 1


def _decode_map(data: bytes, at: int) -> tuple[VdfMap, int]:
    result: VdfMap = {}
    while data[at] != VDF_END:
        kind = data[at]
        name, at = _cstring(data, at + 1)
        if kind == VDF_MAP:
            result[name], at = _decode_map(data, at)
        elif kind == VDF_STRING:
            result[name], at = _cstring(data, at)
        elif kind == VDF_INT32:
            result[name] = struct.unpack_from("<i", data, at)[0]
            at += 4
        else:
            raise ValueError(f"unknown binary VDF type {kind} at byte {at}")
    return result, at + 1


def decode(data: bytes) -> VdfMap:
    return _decode_map(data, 0)[0]


def encode(values: VdfMap) -> bytes:
    out = bytearray()
    for name, value in values.items():
        key = name.encode() + b"\0"
        if isinstance(value, dict):
            out += bytes([VDF_MAP]) + key + encode(value)
        elif isinstance(value, str):
            out += bytes([VDF_STRING]) + key + value.encode() + b"\0"
        else:
            out += bytes([VDF_INT32]) + key + struct.pack("<i", value)
    return bytes(out + bytes([VDF_END]))


def quoted(path: Path) -> str:
    return f'"{path}"'


def shortcut_id(exe: str, name: str) -> int:
    """Steam's id for a non-Steam game, as the signed int32 shortcuts.vdf stores."""
    unsigned = zlib.crc32((exe + name).encode()) | SHORTCUT_ID_FLAG
    return unsigned - INT32_RANGE


def shortcut(name: str, exe: Path, options: str, icon: Path | None) -> VdfMap:
    return {
        "appid": shortcut_id(quoted(exe), name),
        "AppName": name,
        "Exe": quoted(exe),
        "StartDir": quoted(exe.parent),
        "icon": str(icon) if icon else "",
        "ShortcutPath": "",
        "LaunchOptions": options,
        "IsHidden": 0,
        "AllowDesktopConfig": 1,
        "AllowOverlay": 1,
        "OpenVR": 0,
        "Devkit": 0,
        "DevkitGameID": "",
        "DevkitOverrideAppID": 0,
        "LastPlayTime": 0,
        "FlatpakAppID": "",
        "tags": {},
    }


def game_file(tool: Path, game: Path, inner: str) -> bytes | None:
    """A file of a game, unpacked or in its pkg; None if it has none."""
    if game.is_dir():
        path = game / inner
        return path.read_bytes() if path.is_file() else None
    result = subprocess.run([str(tool), "cat", str(game), inner], capture_output=True)
    return result.stdout if result.returncode == 0 and result.stdout else None


def store_images(title_id: str) -> dict[str, bytes]:
    """The Store's cover and art for a title, from the first region that lists it; none offline."""
    for region in STORE_REGIONS:
        try:
            with urlopen(STORE_URL.format(region=region, title_id=title_id), timeout=DOWNLOAD_TIMEOUT_SECONDS) as reply:
                entries = json.load(reply).get("images", [])
            images: dict[str, bytes] = {}
            for entry in entries if isinstance(entries, list) else []:
                kind, url = (entry.get("type"), entry.get("url")) if isinstance(entry, dict) else (None, None)
                if kind in STORE_IMAGE_TYPES and isinstance(url, str):
                    with urlopen(url, timeout=DOWNLOAD_TIMEOUT_SECONDS) as image:
                        images[STORE_IMAGE_TYPES[kind]] = image.read()
        except (OSError, ValueError, AttributeError):
            continue
        if images:
            return images
    return {}


def download(url: str) -> bytes | None:
    try:
        with urlopen(url, timeout=DOWNLOAD_TIMEOUT_SECONDS) as reply:
            return reply.read()
    except OSError:
        return None


def thumbnail_names(cache: Path = THUMBNAIL_INDEX_CACHE) -> list[str]:
    """The names libretro has 3DO images (box art or title screen) for: online, else as last seen;
    none if never."""
    names: list[str] = []
    for kind in THUMBNAIL_KINDS:
        index = download(THUMBNAIL_INDEX.format(kind=kind))
        try:
            entries = json.loads(index) if index else []
        except ValueError:
            entries = []
        files = [entry.get("name") for entry in entries if isinstance(entry, dict)] if isinstance(entries, list) else []
        names += [name.removesuffix(".png") for name in files if isinstance(name, str)]
    names = sorted(set(names))
    if names:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(names))
        return names
    try:
        cached = json.loads(cache.read_text())
    except (OSError, ValueError):
        return []
    return [name for name in cached if isinstance(name, str)] if isinstance(cached, list) else []


def title(name: str) -> str:
    """A game's name without its tags (region, version: the parts in brackets)."""
    return name.split(" (")[0].split(" [")[0].strip()


def title_key(name: str) -> str:
    """What two spellings of a title have in common: its letters and digits, no "the", no version."""
    return NOT_ALPHANUMERIC.sub("", ARTICLE.sub("", VERSION.sub("", title(name)).lower()))


def thumbnail_name(game: str, known: list[str]) -> str | None:
    """libretro's name for a game's images: its own, else the same title from any region, spelt
    alike (case, punctuation, "the" and version aside)."""
    name = THUMBNAIL_UNSAFE.sub("_", game).lower()
    exact = next((other for other in known if other.lower() == name), None)
    key = title_key(name)
    disc = DISC.search(name)
    alike = [other for other in known if title_key(other) == key]

    def rank(other: str) -> tuple[bool, int]:
        same_disc = not disc or f"(Disc {disc[1]})" in other
        region = next((at for at, tag in enumerate(PREFERRED_REGIONS) if tag in other), len(PREFERRED_REGIONS))
        return not same_disc, region

    return exact or min(alike or likely(key, known), key=rank, default=None)


def likely(key: str, known: list[str]) -> list[str]:
    """libretro's names spelt much like the title key, with the same numbers in it (a sequel's)."""
    ratio = {other: difflib.SequenceMatcher(None, key, title_key(other)).ratio() for other in known}
    best = max(ratio.values(), default=0.0)
    alike = [other for other, value in ratio.items() if value == best and value >= LIKENESS]
    return [other for other in alike if DIGITS.findall(title_key(other)) == DIGITS.findall(key)]


def display_name(game: str, match: str | None) -> str:
    """A game's name in Steam: libretro's title for it when that is the same title (not just alike),
    else its file's, readable; with its disc."""
    if match and title_key(match) == title_key(game):
        name = title(match).replace(" _ ", " & ").replace("_ ", ": ")
    else:
        name = VERSION.sub("", title(game))
        name = string.capwords(name) if name.islower() else name
    disc = DISC.search(game)
    return f"{name} (Disc {disc[1]})" if disc else name


def thumbnail_images(name: str) -> dict[str, bytes]:
    return {
        source: data
        for kind, source in THUMBNAIL_KINDS.items()
        if (data := download(f"{THUMBNAILS}/{kind}/{quote(name)}.png"))
    }


def game_images(tool: Path, game: Path, title_id: str) -> dict[str, bytes]:
    """Every image the game and the Store have for it, by source name."""
    own = {inner: data for inner in (ICON, KEY_ART, SCENE) if (data := game_file(tool, game, inner))}
    return own | store_images(title_id)


def as_png(image: bytes) -> bytes | None:
    """The image as a PNG, whatever its format (some named .png are JPEGs); None if unreadable."""
    result = subprocess.run(["convert", "-", "png:-"], input=image, capture_output=True)
    return result.stdout if result.returncode == 0 and result.stdout else None


def fitted(image: bytes, spec: GridImage, fit: Fit, badge: str | None = None) -> bytes:
    """The image at the spec's size (ImageMagick; PNG input only), with the badge's text in its
    bottom right corner, if any."""
    size = f"{spec.width}x{spec.height}"
    cover = ["-resize", f"{size}^", "-gravity", spec.gravity, "-extent", size]
    if fit is Fit.COVER:
        command = ["convert", "png:-", *cover, "png:-"]
    else:
        backdrop = ["(", "+clone", *cover, "-blur", POSTER_BLUR, ")"]
        whole = ["(", "-clone", "0", "-resize", size, ")"]
        command = ["convert", "png:-", *backdrop, *whole, "-delete", "0", "-gravity", "center", "-composite", "png:-"]
    command[-1:-1] = badged(spec, badge)
    return subprocess.run(command, input=image, capture_output=True, check=True).stdout


def badged(spec: GridImage, badge: str | None) -> list[str]:
    """ImageMagick's options that write the badge's text in an image's bottom right corner."""
    if not badge:
        return []
    points = spec.height // BADGE_HEIGHT_FRACTION
    text = ["-gravity", "SouthEast", "-font", BADGE_FONT, "-fill", "white", "-undercolor", BADGE_BACKDROP]
    return [*text, "-pointsize", str(points), "-annotate", f"+{points // 2}+{points // 2}", f" {badge} "]


def literal(text: str) -> str:
    """Text ImageMagick shows as it is (no file read for @, no % escapes)."""
    escaped = text.replace("\\", "\\\\").replace("%", "%%")
    return f" {escaped}" if escaped.startswith("@") else escaped


def title_card(name: str, spec: GridImage, badge: str | None) -> bytes:
    """A library image at the spec's size with the game's name on it, for a game without images."""
    width, height = int(spec.width * CARD_TEXT_FRACTION), int(spec.height * CARD_TEXT_FRACTION)
    caption = ["-size", f"{width}x{height}", "-background", "none", "-font", BADGE_FONT, "-fill", "white"]
    caption += ["-gravity", "center", f"caption:{literal(name)}"]
    command = ["convert", "-size", f"{spec.width}x{spec.height}", CARD_GRADIENT, "(", *caption, ")"]
    command += ["-gravity", "center", "-composite", *badged(spec, badge), "png:-"]
    return subprocess.run(command, capture_output=True, check=True).stdout


def artwork(
    images: Callable[[], dict[str, bytes]], grid: Path, app_id: int, badge: str | None = None, name: str = ""
) -> Path | None:
    """A shortcut's icon: the one made before, else its images made from the given ones, or title
    cards with its name when there are none."""
    icon = grid / f"{app_id}_icon.png"
    if icon.is_file():
        return icon
    found = images()
    if found or not name:
        return add_artwork(found, grid, app_id, badge)
    grid.mkdir(exist_ok=True)
    for spec in GRID_IMAGES:
        (grid / f"{app_id}{spec.suffix}.png").write_bytes(title_card(name, spec, badge))
    icon.write_bytes((grid / f"{app_id}p.png").read_bytes())
    return icon


def add_artwork(images: dict[str, bytes], grid: Path, app_id: int, badge: str | None = None) -> Path | None:
    """Steam's library images for a shortcut from the given ones, each with the badge if any (a
    disc's number, as the discs of a game share its images). Unreadable ones are left out. Returns
    its icon's path."""
    images = {name: png for name, image in images.items() if (png := as_png(image))}
    grid.mkdir(exist_ok=True)
    for spec in GRID_IMAGES:
        source = next(((images[name], fit) for name, fit in spec.sources if name in images), None)
        if source:
            image, fit = source
            (grid / f"{app_id}{spec.suffix}.png").write_bytes(fitted(image, spec, fit, badge))
    poster = grid / f"{app_id}p.png"
    icon = next((images[name] for name in ICON_SOURCES if name in images), None)
    icon = icon or (poster.read_bytes() if poster.is_file() else None)
    if not icon:
        return None
    path = grid / f"{app_id}_icon.png"
    path.write_bytes(icon)
    return path


def shortcuts(existing: VdfMap) -> list[VdfMap]:
    current = existing.get("shortcuts", {})
    return [entry for entry in current.values() if isinstance(entry, dict)] if isinstance(current, dict) else []


def made_here(entry: VdfMap, root: Path) -> bool:
    """Whether a shortcut is one of ours: it points into the root."""
    return str(root) in f"{entry.get('Exe')} {entry.get('LaunchOptions')}"


def merged(existing: VdfMap, ours: list[VdfMap], root: Path) -> VdfMap:
    """The shortcuts file's contents: the ones that do not point into the root, then ours."""
    entries = [entry for entry in shortcuts(existing) if not made_here(entry, root)] + ours
    return {"shortcuts": {str(index): entry for index, entry in enumerate(entries)}}


def remove_stale_artwork(existing: VdfMap, ours: list[VdfMap], root: Path, grid: Path) -> None:
    """Deletes the library images of our shortcuts that are gone (a game removed or renamed)."""
    app_ids = {app_id for entry in ours if isinstance(app_id := entry.get("appid"), int)}
    ours_before = [entry for entry in shortcuts(existing) if made_here(entry, root)]
    stale = {app_id for entry in ours_before if isinstance(app_id := entry.get("appid"), int)} - app_ids
    for app_id in stale:
        for suffix in [spec.suffix for spec in GRID_IMAGES] + ["_icon"]:
            (grid / f"{app_id % INT32_RANGE}{suffix}.png").unlink(missing_ok=True)


def disc_image(game: Path) -> str | None:
    """What RetroArch opens for a 3DO game: a disc image, or the one in a zip (zip#image), which it
    unpacks only while the game runs."""
    if game.suffix.lower() in THREEDO_IMAGES:
        return str(game)
    if game.suffix.lower() != ".zip":
        return None
    try:
        with zipfile.ZipFile(game) as archive:
            names = archive.namelist()
    except (OSError, zipfile.BadZipFile):
        return None
    images = [name for name in names if Path(name).suffix.lower() in THREEDO_ZIPPED_IMAGES]
    image = min(images, key=lambda name: THREEDO_ZIPPED_IMAGES.index(Path(name).suffix.lower()), default=None)
    return f"{game}#{image}" if image else None


def threedo_games(folder: Path, cache: Path = DISC_IMAGE_CACHE) -> dict[str, str]:
    """The 3DO games anywhere in the folder's 3do folder, links followed, by name (their file's),
    with what RetroArch opens. Remembers each file's answer, by its size and time, in the cache."""
    files = sorted(
        Path(top) / name for top, _, names in os.walk(folder / THREEDO_FOLDER, followlinks=True) for name in names
    )
    try:
        known = json.loads(cache.read_text())
    except (OSError, ValueError):
        known = {}
    seen: dict[str, list[object]] = {}
    for game in files:
        try:
            stat = game.stat()
        except OSError:  # gone since the walk, or a dangling link
            continue
        remembered = known.get(str(game)) if isinstance(known, dict) else None
        stamp: list[object] = [stat.st_size, stat.st_mtime_ns]
        if isinstance(remembered, list) and remembered[:2] == stamp:
            seen[str(game)] = remembered
        else:
            seen[str(game)] = stamp + [disc_image(game)]
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(seen))
    return {Path(path).stem: image for path, (_, _, image) in seen.items() if isinstance(image, str)}


def collections_store(config: Path) -> Path | None:
    """Steam's file for the user's collections (one of its cloud storage namespaces, 1 in practice)."""
    try:
        namespaces = json.loads((config / CLOUD_NAMESPACES).read_text())
    except (OSError, ValueError):
        namespaces = []
    ids = (
        [entry[0] for entry in namespaces if isinstance(entry, list) and entry] if isinstance(namespaces, list) else []
    )
    stores = [config / CLOUD_STORE.format(namespace) for namespace in ids] + [config / CLOUD_STORE.format(1)]
    existing = [store for store in stores if store.is_file()]
    return next((store for store in existing if COLLECTION_KEY in store.read_text()), next(iter(existing), None))


def with_collections(store: list[object], members: dict[str, list[int]], timestamp: int) -> list[object]:
    """Steam's collections store with ours (by id) holding exactly the given app ids. As Steam ROM
    Manager writes them: versioned by time, merged by Steam Cloud. Unchanged ones stay as they were."""
    ours: dict[str, object] = {}
    for collection_id, app_ids in members.items():
        key = COLLECTION_KEY + collection_id
        value = json.dumps({"id": collection_id, "name": COLLECTIONS[collection_id], "added": app_ids, "removed": []})
        ours[key] = [
            key,
            {
                "key": key,
                "timestamp": timestamp,
                "value": value,
                "version": str(timestamp),
                "conflictResolutionMethod": "custom",
                "strMethodId": "union-collections",
            },
        ]
        for entry in store:
            if (
                isinstance(entry, list)
                and entry[:1] == [key]
                and isinstance(entry[1], dict)
                and entry[1].get("value") == value
            ):
                ours[key] = entry
    kept = [entry for entry in store if not (isinstance(entry, list) and entry[:1] and entry[0] in ours)]
    return kept + list(ours.values())


def main() -> None:
    folder, root, config = (Path(arg).resolve() for arg in sys.argv[1:4])
    tool = root / ".build" / "out" / "pspkg"
    games = folders(folder) | packages(folder, tool)
    play = root / "play.sh"
    grid = config / "grid"
    ours: list[VdfMap] = []
    members: dict[str, list[int]] = {collection_id: [] for collection_id in COLLECTIONS}
    for title_id, (name, game) in sorted(games.items(), key=lambda item: item[1]):
        app_id = shortcut_id(quoted(play), name) % INT32_RANGE
        icon = artwork(lambda: game_images(tool, game, title_id), grid, app_id)
        ours.append(shortcut(name, play, quoted(game), icon))
        members[PS4_COLLECTION].append(app_id)
    core, settings = root / ".build" / "opera" / "opera_libretro.so", root / "host" / "retroarch.cfg"
    known = thumbnail_names()
    named = {
        (match := thumbnail_name(game, known), display_name(game, match), image)
        for game, image in threedo_games(folder).items()
    }
    shown: set[str] = set()
    for match, name, image in sorted(named, key=lambda game: (game[1], game[2])):
        if name in shown:
            continue
        shown.add(name)
        app_id = shortcut_id(quoted(RETROARCH), name) % INT32_RANGE
        disc = DISC.search(name)
        badge = f"Disc {disc[1]}" if disc else None
        icon = artwork(lambda: thumbnail_images(match) if match else {}, grid, app_id, badge, name)
        options = f'-L {quoted(core)} --appendconfig {quoted(settings)} "{image}"'
        ours.append(shortcut(name, RETROARCH, options, icon))
        members[THREEDO_COLLECTION].append(app_id)
    print(f"{len(members[PS4_COLLECTION])} PS4 and {len(members[THREEDO_COLLECTION])} 3DO games")
    path = config / "shortcuts.vdf"
    existing = decode(path.read_bytes()) if path.is_file() else {}
    path.write_bytes(encode(merged(existing, ours, root)))
    remove_stale_artwork(existing, ours, root, grid)
    store = collections_store(config)
    current = json.loads(store.read_text()) if store else None
    if store and isinstance(current, list):
        store.write_text(json.dumps(with_collections(current, members, int(time.time()))))


if __name__ == "__main__":
    main()
