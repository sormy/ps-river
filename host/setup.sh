#!/usr/bin/env bash
# Sets up a headless Debian 13 + NVIDIA host to stream Steam's Big Picture with Sunshine, every PS4
# game in GAMES and 3DO game in GAMES/3do (RetroArch) in its library:
# - an HDR display with no monitor: an output of the NVIDIA card (CONNECTOR, by default its first
#   HDMI one) forced on with a 4K HDR TV's EDID;
# - gamescope on it, in a login session of its own, with Steam inside (host/steam.sh);
# - PipeWire without a login, uinput access for virtual gamepads, and Sunshine capturing the
#   display (KMS) with NVENC.
# Idempotent; run as the streaming user (needs sudo). Reboot after the first run; run again after
# logging in to Steam. Steam's library follows the games folder by itself: it is refreshed each
# time Steam starts. THREEDO_SHARE (//server/share/folder) adds a network share's 3DO games, read
# as a guest.
set -euo pipefail
shopt -s nullglob

readonly SUNSHINE_VERSION=2026.914.233613
readonly SUNSHINE_DEB=sunshine_${SUNSHINE_VERSION}-1+debiantrixie_amd64.deb
readonly SUNSHINE_URL=https://github.com/LizardByte/Sunshine/releases/download/v${SUNSHINE_VERSION}/${SUNSHINE_DEB}
# The display's EDID, a 4K HDR TV's by default: EDID_URL (a linuxhw/EDID file, or a raw EDID; a
# file:// URL for a local one) with EDID_SHA256, its sha256. The mode is WIDTH x HEIGHT at REFRESH.
readonly TV_EDID_URL=https://raw.githubusercontent.com/linuxhw/EDID/9c0c1bffc9c0f1cb2044115149a5ecb1652803f8/Digital/Goldstar/GSM81CD/F946EEB3C493
readonly TV_EDID_SHA256=405f14409553c9fbb5b07e3140d654bdf1ec9fff55f1bd53f35b6df452bca829
readonly EDID_URL=${EDID_URL:-$TV_EDID_URL}
if [[ $EDID_URL == "$TV_EDID_URL" ]]; then
    EDID_SHA256=${EDID_SHA256:-$TV_EDID_SHA256}
fi
readonly EDID_SHA256=${EDID_SHA256:?set EDID_SHA256 to the sha256 of the EDID at EDID_URL}
readonly EDID=edid/ps-river-hdr.bin
readonly EDID_BYTES=256
readonly WIDTH=${WIDTH:-3840} HEIGHT=${HEIGHT:-2160} REFRESH=${REFRESH:-60}
readonly NVIDIA_VENDOR=0x10de
readonly DISPLAY_CLASS=0x03
readonly TTY=7
readonly OPERA_URL=https://github.com/libretro/opera-libretro.git
readonly OPERA_COMMIT=973f5dd1b9a85b9631c837c3de91bfac976487c7
readonly JOYPADS_URL=https://github.com/libretro/retroarch-joypad-autoconfig.git
readonly JOYPADS_COMMIT=0a675f2e98bd43d2eff088a2dd580797d3a8e89f
readonly SHADERS_URL=https://github.com/libretro/slang-shaders.git
readonly SHADERS_COMMIT=04d615b86b236e391a12306cb5feefc68d408e3c
readonly UPSCALER=edge-smoothing/nnedi3/nnedi3-nns64-2x-nns32-4x-rgb.slangp

readonly ROOT=$(cd "$(dirname "$0")/.." && pwd)
readonly GAMES=${GAMES:-$ROOT/games}
readonly SUNSHINE_CONFIG=$HOME/.config/sunshine
readonly USER_UNITS=$HOME/.config/systemd/user
readonly UNIT=ps-river-gamescope.service
readonly SHARE_MOUNT=/mnt/ps-river-3do
readonly OPERA=$ROOT/.build/opera
readonly JOYPADS=$ROOT/.build/joypad-autoconfig
readonly SHADERS=$ROOT/.build/slang-shaders

# Writes stdin to a root-owned file; succeeds only if that changed it.
put() {
    local new
    new=$(cat)
    [[ $(sudo cat "$1" 2>/dev/null) == "$new" ]] && return 1
    printf '%s\n' "$new" | sudo tee "$1" >/dev/null
}

# Adds a suite's components from Debian's mirror.
debian_sources() {
    put "/etc/apt/sources.list.d/ps-river-$1.sources" <<EOF
Types: deb
URIs: http://deb.debian.org/debian
Suites: $2
Components: $3
Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg
EOF
}

# The NVIDIA card's PCI device in sysfs.
find_gpu() {
    local device
    for device in /sys/bus/pci/devices/*; do
        if [[ $(<"$device/vendor") == "$NVIDIA_VENDOR" && $(<"$device/class") == "$DISPLAY_CLASS"* ]]; then
            echo "$device"
            return
        fi
    done
    echo "no NVIDIA GPU" >&2
    return 1
}

GPU=$(find_gpu)
VK_DEVICE=${NVIDIA_VENDOR#0x}:$(sed 's/^0x//' "$GPU/device")
RENDER_NODE=/dev/dri/$(basename "$GPU"/drm/renderD*)
OUTPUTS=("$GPU"/drm/card*/card*-HDMI-A-* "$GPU"/drm/card*/card*-DP-*)
CONNECTOR=${CONNECTOR:-$(basename "${OUTPUTS[0]}" | cut -d- -f2-)}
readonly GPU VK_DEVICE RENDER_NODE CONNECTOR

# Steam is in contrib, gamescope in backports; 32-bit games need the NVIDIA driver's 32-bit half.
install_packages() {
    apt-cache show steam-installer >/dev/null 2>&1 || debian_sources contrib trixie contrib || true
    apt-cache policy | grep -q trixie-backports || debian_sources backports trixie-backports main || true
    sudo dpkg --add-architecture i386
    sudo apt-get update -qq
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
        pipewire pipewire-pulse wireplumber curl imagemagick fonts-dejavu-core cifs-utils \
        x11-xserver-utils initramfs-tools steam-installer nvidia-driver-libs:i386 libvulkan1:i386 \
        retroarch git build-essential
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq -t trixie-backports gamescope
    if [[ $(dpkg-query -W -f '${Version}' sunshine 2>/dev/null) != "${SUNSHINE_VERSION}-1" ]]; then
        curl -fsSL -o "/tmp/$SUNSHINE_DEB" "$SUNSHINE_URL"
        sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "/tmp/$SUNSHINE_DEB"
    fi
}

# Sunshine's udev rules open uinput (virtual keyboard) and uhid (virtual DualSense) to the
# input group, once the modules are loaded.
allow_virtual_input() {
    printf 'uinput\nuhid\n' | put /etc/modules-load.d/ps-river.conf || true
    sudo modprobe -a uinput uhid
    sudo usermod -aG input "$USER"
}

# The kernel takes the EDID for the connector from the initramfs at boot (drm.edid_firmware) and
# keeps the output on with nothing plugged in (video=...:e).
add_hdr_display() {
    local hex changed=false
    curl -fsSL -o /tmp/ps-river-edid "$EDID_URL"
    # A linuxhw/EDID file is a text dump: its first hex lines are the EDID.
    hex=$(grep -aE '^([0-9a-f]{2} ){15}[0-9a-f]{2}$' /tmp/ps-river-edid | head -$((EDID_BYTES / 16)) || true)
    if [[ -n $hex ]]; then
        python3 -I -c 'import sys; sys.stdout.buffer.write(bytes.fromhex(sys.stdin.read()))' <<<"$hex" >/tmp/ps-river-edid
    fi
    echo "$EDID_SHA256  /tmp/ps-river-edid" | sha256sum -c --quiet
    sudo install -D -m 644 /tmp/ps-river-edid "/usr/lib/firmware/$EDID"
    put /etc/initramfs-tools/hooks/ps-river-edid <<EOF && changed=true
#!/bin/sh
[ "\$1" = prereqs ] && exit 0
. /usr/share/initramfs-tools/hook-functions
copy_file firmware /usr/lib/firmware/$EDID
EOF
    sudo chmod 755 /etc/initramfs-tools/hooks/ps-river-edid
    sudo mkdir -p /etc/default/grub.d
    put /etc/default/grub.d/ps-river.cfg <<EOF && changed=true
GRUB_CMDLINE_LINUX="\$GRUB_CMDLINE_LINUX drm.edid_firmware=$CONNECTOR:$EDID video=$CONNECTOR:e"
EOF
    echo 'options nvidia-drm modeset=1' | put /etc/modprobe.d/ps-river.conf && changed=true
    # Loaded at boot, not at the GPU's first use: Sunshine looks for the display when it starts.
    echo nvidia-drm | put /etc/modules-load.d/ps-river-display.conf || true
    if $changed; then
        sudo update-initramfs -u
        sudo update-grub
        echo "Reboot for the display on $CONNECTOR."
    fi
}

# gamescope drives the display through logind, which hands a login session's devices to it alone.
add_gamescope_unit() {
    put /etc/systemd/system/$UNIT <<EOF || true
[Unit]
Description=Steam in gamescope on the HDR display $CONNECTOR
After=systemd-user-sessions.service

[Service]
User=$USER
PAMName=login
TTYPath=/dev/tty$TTY
TTYReset=yes
TTYVHangup=yes
StandardInput=tty-force
StandardOutput=journal
StandardError=journal
# Sunshine adds its virtual input devices only while streaming.
Environment=WLR_LIBINPUT_NO_DEVICES=1
Environment=PATH=/usr/bin:/bin:/usr/games
# play.sh sizes PS4 games for the screen from it.
Environment=SCREEN_WIDTH=$WIDTH
ExecStartPre=+/usr/bin/chvt $TTY
# Steam's library from the games folder, while Steam is closed.
ExecStartPre=-$ROOT/host/steam-catalog.sh $GAMES
# The login gives an ambient CAP_WAKE_ALARM, which Steam's bubblewrap refuses to run with.
ExecStart=/usr/bin/setpriv --ambient-caps=-all --inh-caps=-all /usr/games/gamescope --prefer-vk-device $VK_DEVICE --backend drm -O $CONNECTOR -W $WIDTH -H $HEIGHT -r $REFRESH --hdr-enabled -- $ROOT/host/gamescope-steam.sh
# Steam shuts down with its games; gamescope then exits with its child (and crashes on its way).
ExecStop=/bin/sh -c '/usr/games/steam -shutdown; exec tail --pid=\$MAINPID -f /dev/null'
SuccessExitStatus=SIGSEGV
# The console takes the display back, keeping it on: Sunshine looks for it before a stream starts.
ExecStopPost=+/usr/bin/chvt 1
TimeoutStopSec=15
EOF
    sudo systemctl daemon-reload
    # host/steam.sh starts and stops it for Sunshine, as the streaming user.
    put /etc/sudoers.d/ps-river <<EOF || true
$USER ALL=(root) NOPASSWD: /usr/bin/systemctl start $UNIT, /usr/bin/systemctl stop $UNIT
EOF
    sudo chmod 440 /etc/sudoers.d/ps-river
    sudo visudo -cqf /etc/sudoers.d/ps-river
}

configure_sunshine() {
    mkdir -p "$SUNSHINE_CONFIG" "$USER_UNITS"
    cat >"$SUNSHINE_CONFIG/sunshine.conf" <<EOF
capture = kms
adapter_name = $RENDER_NODE
encoder = nvenc
gamepad = ds5
system_tray = disabled
EOF
    local steam=$ROOT/host/steam.sh
    cat >"$SUNSHINE_CONFIG/apps.json" <<EOF
{
  "env": {},
  "apps": [
    {
      "name": "Steam",
      "cmd": "$steam",
      "prep-cmd": [{"do": "$steam start", "undo": "$steam stop"}],
      "auto-detach": "false"
    }
  ]
}
EOF
    # The packaged unit waits for a desktop session, which this host never has.
    cat >"$USER_UNITS/ps-river-sunshine.service" <<EOF
[Unit]
Description=Sunshine streaming the HDR display $CONNECTOR
After=pipewire-pulse.service

[Service]
ExecStart=/usr/bin/sunshine
Restart=on-failure
RestartSec=5s

[Install]
WantedBy=default.target
EOF
}

# The emulator quits on Create + Options too, not only Ctrl + Shift + End: a gamepad drives it.
add_gamepad_quit() {
    local config=$HOME/.local/share/shadPS4/input_config/global.ini
    local binding="hotkey_quit = share, options"
    [[ -f $config ]] || return 0
    grep -qx "$binding" "$config" || echo "$binding" >>"$config"
}

# A gamepad drives every game here: the emulator's mouse pointer stays hidden (cursor_state 2),
# not shown over the stream whenever the client moves its mouse.
hide_cursor() {
    local config=$HOME/.local/share/shadPS4/config.json
    [[ -f $config ]] || return 0
    python3 -I - "$config" <<'EOF'
import json, sys
path = sys.argv[1]
with open(path) as f:
    config = json.load(f)
for section in config.values():
    if isinstance(section, dict) and "cursor_state" in section:
        section["cursor_state"] = 2
with open(path, "w") as f:
    json.dump(config, f, indent=4)
EOF
}

# Fetches url's commit (only it) into dir, unless dir already has it.
checkout() {
    local url=$1 commit=$2 dir=$3
    if [[ $(git -C "$dir" rev-parse HEAD 2>/dev/null) != "$commit" ]]; then
        rm -rf "$dir"
        git init -q "$dir"
        git -C "$dir" fetch -q --depth 1 "$url" "$commit"
        git -C "$dir" -c advice.detachedHead=false checkout -q FETCH_HEAD
    fi
}

# The 3DO core for RetroArch: libretro's Opera, with its own open boot ROM (no console BIOS needed).
# RetroArch saves states only for a core in its cores folder.
build_3do_core() {
    checkout "$OPERA_URL" "$OPERA_COMMIT" "$OPERA"
    [[ -f $OPERA/opera_libretro.so ]] || make -s -C "$OPERA" -j"$(nproc)"
    mkdir -p "$HOME/.config/retroarch/cores"
    ln -sf "$OPERA/opera_libretro.so" "$HOME/.config/retroarch/cores/"
}

# libretro's gamepad profiles: Debian ships none, and without one RetroArch maps no button of a pad.
add_joypad_profiles() {
    checkout "$JOYPADS_URL" "$JOYPADS_COMMIT" "$JOYPADS"
    local profiles=$HOME/.config/retroarch/autoconfig/udev
    mkdir -p "$profiles"
    cp "$JOYPADS"/udev/*.cfg "$profiles/"
}

# Opera draws 3D at twice the 3DO's resolution (its HiRes CEL rendering; 2D games stay as they are),
# and RetroArch upscales its picture 4x with NNEDI3, a small neural network, as Opera's own preset.
set_3do_options() {
    local opera=$HOME/.config/retroarch/config/Opera
    mkdir -p "$opera"
    touch "$opera/Opera.opt"
    sed -i '/^opera_high_resolution = /d' "$opera/Opera.opt"
    echo 'opera_high_resolution = "enabled"' >>"$opera/Opera.opt"
    checkout "$SHADERS_URL" "$SHADERS_COMMIT" "$SHADERS"
    echo "#reference \"$SHADERS/$UPSCALER\"" >"$opera/Opera.slangp"
}

# Every PS4 and 3DO game also as a non-Steam game in Steam's library (Steam closed: it rewrites the file).
add_steam_shortcuts() {
    "$ROOT/host/steam.sh" stop
    "$ROOT/host/steam-catalog.sh" "$GAMES"
}

# THREEDO_SHARE's games, read-only as a guest, mounted on first use, as GAMES/3do/share.
add_3do_share() {
    if [[ -z ${THREEDO_SHARE:-} ]]; then
        return
    fi
    local unit
    unit=$(systemd-escape --path "$SHARE_MOUNT")
    put "/etc/systemd/system/$unit.mount" <<EOF || true
[Unit]
Description=3DO games on $THREEDO_SHARE
Wants=network-online.target
After=network-online.target

[Mount]
What=$THREEDO_SHARE
Where=$SHARE_MOUNT
Type=cifs
Options=ro,guest,uid=$(id -u),gid=$(id -g),iocharset=utf8
TimeoutSec=15
EOF
    put "/etc/systemd/system/$unit.automount" <<EOF || true
[Unit]
Description=3DO games on $THREEDO_SHARE, mounted on first use

[Automount]
Where=$SHARE_MOUNT

[Install]
WantedBy=remote-fs.target
EOF
    sudo systemctl daemon-reload
    sudo systemctl enable --now "$unit.automount"
    mkdir -p "$GAMES/3do"
    ln -sfn "$SHARE_MOUNT" "$GAMES/3do/share"
}

start_user_services() {
    sudo loginctl enable-linger "$USER"
    systemctl --user daemon-reload
    systemctl --user enable --now pipewire pipewire-pulse wireplumber
    systemctl --user disable --now app-dev.lizardbyte.app.Sunshine.service
    systemctl --user enable ps-river-sunshine.service
    # (A restarted user manager picks up the input group.)
    sudo systemctl restart "user@$(id -u).service"
}

install_packages
allow_virtual_input
add_hdr_display
add_gamescope_unit
configure_sunshine
add_gamepad_quit
hide_cursor
build_3do_core
add_joypad_profiles
set_3do_options
add_3do_share
add_steam_shortcuts
start_user_services
echo "Sunshine: https://$(hostname):47990 (set its login on first visit)"
