# Steam on the streaming host

PC games from Steam stream from the same host as the PS4 games: the host's only Moonlight app,
*Steam*, opens Big Picture, whose library has the PS4 games too. One controller drives
everything; Windows games run through Proton.

## Setup, end to end

1. **Host.** Run `host/setup.sh` as in the README and reboot. It installs Steam (Debian's
   `steam-installer`, from contrib, with 32-bit Mesa for Steam's own parts) and gamescope (from
   backports), and makes *Steam* Sunshine's app. Pair a Moonlight client.

   NVIDIA's own repository has no 32-bit driver libraries, hence Mesa: 64-bit games, Proton's
   included, use the NVIDIA driver. Check with a dry run (`apt-get install -s`) that no NVIDIA
   package changes.

2. **First start.** Open *Steam* in Moonlight. Debian's wrapper first asks in a dialog to
   download Steam itself: choose *Install* (the mouse works). Steam updates, then shows Big
   Picture's sign-in: type the account or scan the QR code with the Steam mobile app.

3. **PS4 games in Steam.** Quit *Steam* in Moonlight and run `host/setup.sh` again: it adds every
   PS4 game to Steam as a non-Steam game (`host/steam_shortcuts.py`, with Steam closed). Its
   library images come from the PlayStation Store's cover and art for the title (asked by title
   id only), else from the game's own images. In Big Picture, set each one's *Properties →
   Controller* to *Disable Steam Input* once: the emulator needs the DualSense itself (touchpad,
   motion), not Steam's Xbox controller. Its tests: `cd host && python3 -m pytest
   test_steam_shortcuts.py`.

4. **Client.** Pair the controller with the client (Mac or Apple TV) before streaming; it
   reaches the host as a DualSense. Turn on HDR in Moonlight (and on the TV) for HDR games.

5. **Play.** Install and start games from Big Picture. Proton runs Windows games: Steam picks it
   for Deck-verified games; for others, *Properties → Compatibility*. Turn HDR on in each game's
   own settings.

6. **Stop.** Moonlight's *Quit* ends Steam and every game it started. Disconnecting keeps them
   running, to resume later from any client.

## How it works

### Display

There is no monitor and no X server. An output of the NVIDIA card is forced on at boot with the
EDID of a 4K HDR TV (`drm.edid_firmware` and `video=<connector>:e` on the kernel's command line,
the EDID in the initramfs), so the kernel sees an HDR10 display there. gamescope drives it
directly (DRM), 3840 x 2160 at 60 Hz with `--hdr-enabled`, and runs Steam inside, under its own
Xwayland. Sunshine captures that output through KMS, HDR included, and encodes it with NVENC
(HEVC or AV1 Main10 for an HDR client).

gamescope runs as the system unit `ps-river-gamescope`, in a login session of its own on VT 7:
logind then gives it the display and input devices. Its settings come from the host:
`setup.sh` finds the NVIDIA card, its render node and its first HDMI output (or DisplayPort) in
sysfs. Two details of that session:

- logind gives the session an ambient `CAP_WAKE_ALARM`, and Steam's bubblewrap refuses to start
  with any capability, so gamescope starts through `setpriv` without them;
- Steam's Chromium takes its cursor size from X resources, not `XCURSOR_SIZE`:
  `host/gamescope-steam.sh` sets one sized for 4K before starting Big Picture.

gamescope 3.16 crashes on its way out; the unit counts that as a clean stop.

An X server on a virtual monitor came first and was dropped: X has no HDR; without a compositor
Big Picture's web views draw black; matchbox gave Proton windows no focus; under KWin Steam's
web helper leaked shared-memory frames into Xorg after a client disconnected mid-game (59 GB,
then the OOM killer); xfwm4 worked, but still without HDR.

### The Steam app

`host/steam.sh` is Sunshine's *Steam* app:

- `steam.sh start` (before the stream) stops a PS4 emulator started outside Steam, starts the
  unit and waits for gamescope to answer on its control socket, so the capture finds the display
  on;
- `steam.sh` (the app itself) waits while the unit runs: leaving Steam ends the app;
- `steam.sh stop` (*Quit*) stops the unit: Steam shuts down with its games, and anything left in
  the unit's cgroup is stopped with it.

The streaming user may start and stop that unit only (`/etc/sudoers.d/ps-river`).

### Controller

Sunshine creates a virtual DualSense (`gamepad = ds5`); its udev rule opens the device's hidraw
node to the `input` group, so Steam drives it fully (touchpad, motion, lights) with no desktop
login. A Mac or Apple TV keeps the PS button to itself; Shift + Tab opens Steam's menu instead.

### Moonlight

- Mac: *Optimize mouse for remote desktop instead of games* (`--absolute-mouse`) moves the
  pointer in and out of the window freely; mouse-look in games needs the default mode
  (Ctrl+Option+Shift+M switches, Ctrl+Option+Shift+Z releases the mouse).
- Every client sees the same running app.

## Game quirks

### Any game

- **Resolution:** pick 3840 x 2160, the display's own; gamescope scales anything else to it.
- **Frame generation:** the stream runs at 60 fps, so generated frames are not shown; they only
  add latency and artefacts. Keep it off.
- **Keyboard prompts:** the client sent no controller, or the client's mouse moved; most games
  switch prompts to the last device used.
- **A/B prompts with a DualSense:** with Steam Input on, a game sees an Xbox controller. Turn
  Steam Input off for that game (*Properties → Controller*) to let it see the DualSense, or use
  the game's own prompt setting.
- **Black screen with *F1 Menu* / *Esc Abort Game*:** Big Picture's page for a running game, in
  front of it. *Esc* quits the game; *F1* opens the menu, to resume.

### Resident Evil Requiem

Settings live in `config.ini` in the game's folder; edit it with the game closed, as the game
writes it on exit.

- **Flickering shadows:** `ShadowCacheEnable=False`, the RE Engine's known cause.
- **Frame generation:** the game had `FrameGeneration=DLSS 4x`; removing the line falls back to
  the game's default (check *Graphics → Frame Generation* shows Off).
- **PlayStation symbols:** `ButtonIconType=PS` (*Button Icon Type* in the options).
- **Path tracing** (`RayTracingSetting=PathTracing_Standard`) runs at 4K with DLAA on a
  high-end RTX card; if shadows still crawl, its denoiser is next to try (a lower ray tracing mode).
- DualSense-only features (adaptive triggers, haptics) were announced for PC, not confirmed.

### DuckTales Remastered

Runs as is. It shows keyboard prompts ("Press ↵") until it gets controller input.

## Open

- Steam Input off for the PS4 shortcuts is set by hand: `localconfig.vdf`'s value for it
  (`UseSteamControllerConfig`) is undocumented.
