#!/bin/sh
# Steam's Big Picture inside gamescope. Steam's Chromium takes its cursor theme and size from X
# resources (not XCURSOR_SIZE, which gamescope sets for its own use).
printf 'Xcursor.theme: Adwaita\nXcursor.size: 72\n' | xrdb -merge
exec steam -gamepadui
