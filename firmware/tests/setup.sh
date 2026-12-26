#!/bin/sh
# Installs what the tests need on Debian or Ubuntu: the Python packages in .venv, the system packages, and the pinned
# library sources for the host program in firmware/.deps/. Can be run again at any time: what is there already stays.
set -eu
cd "$(dirname "$0")/../.."

PACKAGES="libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3 mtools dosfstools cmake g++ git python3-venv"
# shellcheck disable=SC2086
if ! dpkg -s $PACKAGES >/dev/null 2>&1; then
    root=""
    [ "$(id -u)" -eq 0 ] || root="sudo"
    $root apt-get update
    $root env DEBIAN_FRONTEND=noninteractive apt-get install -y $PACKAGES
fi

[ -x .venv/bin/pip ] || python3 -m venv .venv
.venv/bin/pip install --quiet --disable-pip-version-check -r requirements-dev.txt \
    -r firmware/bringup/requirements.txt

# fetch NAME URL COMMIT [FOLDER]: the whole repository, or only one folder of a large one
fetch() {
    folder="firmware/.deps/$1"
    [ -d "$folder/.git" ] || git init --quiet "$folder"
    if [ $# -ge 4 ]; then
        git -C "$folder" config remote.origin.url "$2"
        git -C "$folder" config remote.origin.promisor true  # a file is fetched when it is checked out
        git -C "$folder" config remote.origin.partialclonefilter blob:none
        git -C "$folder" sparse-checkout set "$4"
    fi
    if [ "$(git -C "$folder" rev-parse --quiet --verify HEAD)" != "$3" ]; then
        git -C "$folder" fetch --quiet --depth 1 ${4:+--filter=blob:none} "$2" "$3"
    fi
    git -C "$folder" -c advice.detachedHead=false checkout --quiet --force "$3"
}

# FatFs R0.15 with the changes of Espressif (licence of ChaN, BSD-like with one clause; the files around it Apache-2.0),
# from the commit of ESP-IDF the Arduino core 3.3.13 was built from
fetch esp-idf https://github.com/espressif/esp-idf a45de8ccca14543ede6e6342f1e16931a9c601ac components/fatfs

# Adafruit GFX 1.13.0 (BSD), which draws the screens of the receiver
fetch adafruit-gfx https://github.com/adafruit/Adafruit-GFX-Library 85ce269b270eb1241e36a22cceec2c5e0905f48c

# Adafruit ST7735 and ST7789 Library 1.12.0 (MIT), the driver of the display
fetch adafruit-st7789 https://github.com/adafruit/Adafruit-ST7735-Library d568339f957380ceb05dda57f6712c2704a6394f

# RadioLib 7.8.1 (MIT), the driver of the radio chip
fetch radiolib https://github.com/jgromes/RadioLib 2325a38a89dd0f0e402c19f67fe910111da1e246 src

echo "Everything for the tests is installed."
