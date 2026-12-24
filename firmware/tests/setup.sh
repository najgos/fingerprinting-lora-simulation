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
.venv/bin/pip install --quiet --disable-pip-version-check -r requirements-dev.txt

# fetch NAME URL COMMIT
fetch() {
    folder="firmware/.deps/$1"
    [ -d "$folder/.git" ] || git init --quiet "$folder"
    if [ "$(git -C "$folder" rev-parse --quiet --verify HEAD)" != "$3" ]; then
        git -C "$folder" fetch --quiet --depth 1 "$2" "$3"
    fi
    git -C "$folder" -c advice.detachedHead=false checkout --quiet --force "$3"
}

# littlefs 2.11.3 (BSD-3-Clause): the version inside esp_littlefs 1.23.1, which the Arduino core 3.3.13 brings
fetch littlefs https://github.com/littlefs-project/littlefs 6cb4e86540eca0d9ba62500a298385c9d863c8be

echo "Everything for the tests is installed."
