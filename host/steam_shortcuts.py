"""Adds every PS4 game in a folder to Steam as a non-Steam game, played with play.sh, and every
3DO game in its 3do folder, played with RetroArch's Opera core, so Big Picture lists them next to
Steam's own games. Library images come from the PlayStation Store's art for a PS4 title where it
has some (asked by title id only), else from the game's own images; for a 3DO game, from
libretro's thumbnails (by the image's name). Shortcuts it made before (any that point into the
ps-river root) are replaced, others kept. Run with Steam closed: Steam rewrites shortcuts.vdf when
it exits.

    python3 host/steam_shortcuts.py <games folder> <ps-river root> <Steam userdata/<id>/config>
"""

import json
import re
import struct
import subprocess
import sys
import zipfile
import zlib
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
THUMBNAIL_INDEX = "https://api.github.com/repos/libretro-thumbnails/The_3DO_Company_-_3DO/contents/Named_Boxarts"
THUMBNAIL_KINDS = {"Named_Boxarts": COVER, "Named_Titles": ART}
THUMBNAIL_UNSAFE = re.compile(r'[&*/:`<>?\\|"]')
POSTER_BLUR = "0x30"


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
    GridImage("p", ((COVER, Fit.POSTER), (SCENE, Fit.COVER), (KEY_ART, Fit.COVER)), 600, 900, "Center"),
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


def thumbnail_names() -> list[str]:
    """The names libretro has 3DO box art for; none offline."""
    index = download(THUMBNAIL_INDEX)
    try:
        entries = json.loads(index) if index else []
    except ValueError:
        return []
    files = [entry.get("name") for entry in entries if isinstance(entry, dict)] if isinstance(entries, list) else []
    return [name.removesuffix(".png") for name in files if isinstance(name, str)]


def thumbnail_name(game: str, known: list[str]) -> str | None:
    """libretro's name for a game's images: its own, else the same title from any region."""
    name = THUMBNAIL_UNSAFE.sub("_", game)
    title = name.split(" (")[0]
    return name if name in known else next((other for other in known if other.split(" (")[0] == title), None)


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


def fitted(image: bytes, spec: GridImage, fit: Fit) -> bytes:
    """The image at the spec's size (ImageMagick; PNG input only)."""
    size = f"{spec.width}x{spec.height}"
    cover = ["-resize", f"{size}^", "-gravity", spec.gravity, "-extent", size]
    if fit is Fit.COVER:
        command = ["convert", "png:-", *cover, "png:-"]
    else:
        backdrop = ["(", "+clone", *cover, "-blur", POSTER_BLUR, ")"]
        whole = ["(", "-clone", "0", "-resize", size, ")"]
        command = ["convert", "png:-", *backdrop, *whole, "-delete", "0", "-gravity", "center", "-composite", "png:-"]
    return subprocess.run(command, input=image, capture_output=True, check=True).stdout


def add_artwork(images: dict[str, bytes], grid: Path, app_id: int) -> Path | None:
    """Steam's library images for a shortcut from the given ones. Returns its icon's path."""
    grid.mkdir(exist_ok=True)
    for spec in GRID_IMAGES:
        source = next(((images[name], fit) for name, fit in spec.sources if name in images), None)
        if source:
            image, fit = source
            (grid / f"{app_id}{spec.suffix}.png").write_bytes(fitted(image, spec, fit))
    icon = next((images[name] for name in ICON_SOURCES if name in images), None)
    if not icon:
        return None
    path = grid / f"{app_id}_icon.png"
    path.write_bytes(icon)
    return path


def merged(existing: VdfMap, ours: list[VdfMap], root: Path) -> VdfMap:
    """The shortcuts file's contents: the ones that do not point into the root, then ours."""
    current = existing.get("shortcuts", {})
    kept = [entry for entry in current.values() if isinstance(entry, dict)] if isinstance(current, dict) else []
    entries = [entry for entry in kept if str(root) not in f"{entry.get('Exe')} {entry.get('LaunchOptions')}"] + ours
    return {"shortcuts": {str(index): entry for index, entry in enumerate(entries)}}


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


def threedo_games(folder: Path) -> dict[str, str]:
    """The 3DO games in the folder's 3do folder, by name (their file's), with what RetroArch opens."""
    files = sorted((folder / THREEDO_FOLDER).glob("*"))
    return {game.stem: image for game in files if (image := disc_image(game))}


def main() -> None:
    folder, root, config = (Path(arg).resolve() for arg in sys.argv[1:4])
    tool = root / ".build" / "out" / "pspkg"
    games = folders(folder) | packages(folder, tool)
    play = root / "play.sh"
    grid = config / "grid"
    ours: list[VdfMap] = []
    for title_id, (title, game) in sorted(games.items(), key=lambda item: item[1]):
        app_id = shortcut_id(quoted(play), title) % INT32_RANGE
        icon = add_artwork(game_images(tool, game, title_id), grid, app_id)
        ours.append(shortcut(title, play, quoted(game), icon))
        print(f"{title}: app id {app_id}")
    core, settings = root / ".build" / "opera" / "opera_libretro.so", root / "host" / "retroarch.cfg"
    known = thumbnail_names()
    for title, image in threedo_games(folder).items():
        name = thumbnail_name(title, known)
        app_id = shortcut_id(quoted(RETROARCH), title) % INT32_RANGE
        icon = add_artwork(thumbnail_images(name) if name else {}, grid, app_id)
        options = f'-L {quoted(core)} --appendconfig {quoted(settings)} "{image}"'
        ours.append(shortcut(title, RETROARCH, options, icon))
        print(f"{title}: app id {app_id}")
    path = config / "shortcuts.vdf"
    existing = decode(path.read_bytes()) if path.is_file() else {}
    path.write_bytes(encode(merged(existing, ours, root)))


if __name__ == "__main__":
    main()
