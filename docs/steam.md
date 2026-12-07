# Steam on the streaming host

PC games from Steam stream from the same host as the PS4 games: the host's only Moonlight app,
*Steam*, opens Big Picture, whose library has the PS4 games too. One controller drives
everything; Windows games run through Proton.

## Setup, end to end

1. **Host.** Run `host/setup.sh` as in the README and reboot. It installs Steam (Debian's
   `steam-installer`, from contrib, with the NVIDIA driver's 32-bit libraries, which 32-bit
   games need: without them they fall back to Mesa and draw a white screen or report no
   DirectX 9c) and gamescope (from backports), and makes *Steam* Sunshine's app. Pair a
   Moonlight client.

2. **First start.** Open *Steam* in Moonlight. Debian's wrapper first asks in a dialog to
   download Steam itself: choose *Install* (the mouse works). Steam updates, then shows Big
   Picture's sign-in: type the account or scan the QR code with the Steam mobile app.

3. **PS4 games in Steam.** Quit *Steam* in Moonlight and run `host/setup.sh` again: it adds every
   PS4 game to Steam as a non-Steam game, in a *PS4* collection (`host/steam_shortcuts.py`, run
   by `host/steam-catalog.sh`). From then on the library follows `games/` by itself: the gamescope
   unit runs the catalog each time before Steam starts, as Steam must be closed for it (about a
   second; a new game's images take longer, once). Its library images come from the PlayStation Store's cover and art for the title (asked by title
   id only), else from the game's own images. Its tests: `cd host && python3 -m pytest
   test_steam_shortcuts.py`. The emulator needs the DualSense itself (touchpad, motion), not
   Steam's Xbox controller: in Big Picture's *Settings → Controller*, turn off Steam Input for
   PlayStation controllers once, for every game (a game's own *Properties → Controller* still
   overrides it).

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

## 3DO games

`host/setup.sh` installs RetroArch (Debian's) and builds libretro's 3DO core, Opera, at a pinned
commit into `.build/opera`. Opera boots with its own open boot ROM, so no console BIOS is needed;
a console's BIOS dump in RetroArch's system folder (`~/.config/retroarch/system`) shows up as
another choice in the core's options.

Put the games anywhere in `games/3do/` (subfolders and links followed), as CHD, CUE/BIN or ISO
images, or zips of them as they come: at Steam's next start each is a non-Steam game, in a *3DO*
collection, that starts RetroArch with Opera. A zip is played as it is: RetroArch unpacks the disc
image in it to `/tmp` while the game runs (it unpacks only that file, so the shortcut opens the
image, not a cue). The catalog remembers what each file holds, by its size and time, so only new
or changed files are opened.

Its library images are libretro's (box art, title screen) when its file's name matches one of
theirs: spelt alike (case, punctuation, "the" and a version aside), preferring the same disc and
then USA, World and Europe; else the closest spelling with the same numbers in it (so not a
sequel's). It then takes libretro's name too when the title is the same (*Gex* for
`gex (u).zip`), else its file's name without the tags. A game libretro has no images for gets
title cards with its name. The same title found twice (another region, a copy on the share) is
listed once; each disc of a multi-disc game is its own entry, *Night Trap (Disc 2)*, its images
badged with the disc's number. A shortcut's images are made once (a few minutes for a whole
library, the first time), and removed with it.

`THREEDO_SHARE=//server/share/folder host/setup.sh` adds a network share's 3DO games: read-only
as a guest, mounted on first use (a systemd automount on `/mnt/ps-river-3do`) and linked as
`games/3do/share`. A share that is down only leaves its games out of the library until it's back.

`setup.sh` turns on Opera's HiRes CEL rendering, which draws 3D at twice the 3DO's resolution
(640 x 480), and RetroArch upscales the picture 4x with NNEDI3, a small neural network that
rebuilds smooth edges (libretro's slang shaders, at a pinned commit, as Opera's own preset,
`~/.config/retroarch/config/Opera/Opera.slangp`), then scales that to the screen. It costs
nothing noticeable on a recent GPU.

Every game gets the same: HiRes and NNEDI3. They work together in 3D games; HiRes draws a 2D
game's art with every pixel doubled, which an upscaler keeps as it is, so a 2D game looks much as
it would unfiltered (it would look smoother with HiRes off, which RetroArch's menu sets per game:
*Core Options*, then *Manage Core Options* → *Save Game Options*).

Compared on a 2D scene (Gex's map and text) and a 3D one (Road Rash's city), against nearest and
bilinear scaling: NNEDI3, ArtCNN and CuNNy (neural), Super-xBR and OmniScale did best, Super-xBR
and OmniScale with the crispest text; xBRZ paints textures flat; ScaleFX keeps jagged diagonals;
FSR sharpens the jaggies; AA 4.0, SMAA and Jinc2 blur. Without HiRes, 3D games lose detail no
shader restores (road lines break into dashes). RetroArch's menu (*Shaders*) switches shaders.

RetroArch renders with Vulkan there, on the card gamescope runs on. (Outside gamescope it takes
the first Vulkan device, which may be an integrated GPU; its OpenGL screenshots with a shader
come out black under gamescope's headless backend.)

Debian's RetroArch has no gamepad profiles, and without one it maps no button of a pad:
`setup.sh` installs libretro's, at a pinned commit, among them the DualSense's and Steam's
virtual pad's.

RetroArch takes its own settings first, then `host/retroarch.cfg`: full screen, running when it
loses focus, quit with Create + Options (as the PS4 games), its menu on L3 + R3, the left
stick as the d-pad too, Vulkan and shader presets, and a cores folder of its own, where `setup.sh`
links Opera (RetroArch saves states only for a core in its cores folder). RetroArch saves its
settings on exit, these included.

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

- Steam Input off for PlayStation controllers is set by hand: Steam's values for it (the global
  setting, and `localconfig.vdf`'s `UseSteamControllerConfig` per game) are undocumented.
