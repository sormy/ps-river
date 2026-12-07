#!/usr/bin/env bash
# Steam's library from the games folder (the argument, else the root's games): every PS4 and 3DO game
# as a non-Steam game, in its collection (host/steam_shortcuts.py), for each Steam user. Steam must be
# closed; the gamescope unit runs it before Steam starts.
set -euo pipefail
shopt -s nullglob
readonly ROOT=$(cd "$(dirname "$0")/.." && pwd)
readonly GAMES=${1:-$ROOT/games}
for config in "$HOME"/.steam/steam/userdata/*/config; do
    python3 -E -s "$ROOT/host/steam_shortcuts.py" "$GAMES" "$ROOT" "$config"
done
