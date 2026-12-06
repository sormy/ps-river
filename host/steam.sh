#!/usr/bin/env bash
# Steam's Big Picture as a Sunshine app: the system unit ps-river-gamescope runs gamescope on the
# HDR display with Steam inside it.
#   steam.sh start   starts it (stopping a PS4 emulator started outside Steam: one game at a
#                    time) and returns once the display is on, for Sunshine to capture
#   steam.sh         waits while it runs (the app's command)
#   steam.sh stop    ends it with every game Steam started (the app's undo)

readonly UNIT=ps-river-gamescope.service
readonly ROOT=$(cd "$(dirname "$0")/.." && pwd)
readonly EMULATOR_PATTERN="^$ROOT/.build/out/shadps4( |$)"
readonly EMULATOR_EXIT_SECONDS=10
readonly GAMESCOPE_UP_SECONDS=30

stop_emulator() {
    pkill -TERM -f "$EMULATOR_PATTERN" || return 0
    for ((second = 0; second < EMULATOR_EXIT_SECONDS; second++)); do
        pgrep -f "$EMULATOR_PATTERN" >/dev/null || return 0
        sleep 1
    done
    pkill -KILL -f "$EMULATOR_PATTERN"
}

# gamescope answers its control socket once it is up and drives the display.
wait_for_gamescope() {
    for ((second = 0; second < GAMESCOPE_UP_SECONDS; second++)); do
        XDG_RUNTIME_DIR=/run/user/$(id -u) /usr/games/gamescopectl >/dev/null 2>&1 && return 0
        sleep 1
    done
    echo "gamescope did not come up in ${GAMESCOPE_UP_SECONDS}s" >&2
    return 1
}

case ${1:-} in
start)
    stop_emulator
    sudo systemctl start "$UNIT"
    wait_for_gamescope
    ;;
stop)
    sudo systemctl stop "$UNIT"
    ;;
*)
    exec tail --pid="$(systemctl show -p MainPID --value "$UNIT")" -f /dev/null
    ;;
esac
