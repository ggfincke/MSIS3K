#!/usr/bin/env bash
# tools/verify/hosted-setup.sh
# prepare a fresh ubuntu 24.04 machine for private builds & replays: toolkit, browser, encoders & the job queue

set -euo pipefail
cd "$(dirname "$0")/../.."
tools="${RUNNER_TEMP:-/tmp}/msis3-tools"
mkdir -p "$tools"

fetch() {
  curl -sSfL --retry 3 -o "$tools/$3" "$1"
  echo "$2  $tools/$3" | sha256sum -c --quiet
}

sudo apt-get update -qq
sudo apt-get install -qq -y --no-install-recommends build-essential dbus-user-session ffmpeg lame unzip xz-utils > /dev/null

# assets/flac-pins.json names this encoder, & ubuntu ships an older one
fetch https://github.com/xiph/flac/releases/download/1.5.0/flac-1.5.0.tar.xz \
  f2c1c76592a82ffff8413ba3c4a1299b6c7ab06c734dee03fd88630485c2b920 flac.tar.xz
tar -xJf "$tools/flac.tar.xz" -C "$tools"
(cd "$tools/flac-1.5.0" && ./configure --quiet --disable-ogg --disable-cpplibs --disable-shared --disable-programs-docs \
  > /dev/null 2>&1 && make -s -j"$(nproc)" > /dev/null 2>&1 && sudo make -s install > /dev/null 2>&1)
flac --version

fetch https://downloads.rclone.org/v1.76.0/rclone-v1.76.0-linux-amd64.zip \
  b00f00b3266c3764413afe599d3ec316f6f43b3e0ea8a0bc1d186d2133e46df7 rclone.zip
unzip -qjo "$tools/rclone.zip" '*/rclone' -d "$tools"
sudo install -m 755 "$tools/rclone" /usr/local/bin/rclone

commit="$(node -p "require('./tools/core/toolkit-pin.json').commit")"
tree="$(node -p "require('./tools/core/toolkit-pin.json').baseTree")"
export SA3_TOOLKIT="$tools/toolkit"
git init --quiet "$SA3_TOOLKIT"
# the whole history, since a pull request that moves the pin still builds its base, which looks for the older commit
git -C "$SA3_TOOLKIT" fetch --quiet --no-tags https://github.com/ggfincke/agentic-scratch.git "$commit"
git -C "$SA3_TOOLKIT" checkout --quiet --detach FETCH_HEAD
test "$(git -C "$SA3_TOOLKIT" rev-parse 'HEAD^{tree}')" = "$tree"
(cd "$SA3_TOOLKIT" && npm ci --silent --no-audit --no-fund && uv sync --quiet --locked --python 3.14 \
  && npm run --silent build:authoritative > /dev/null && npx playwright install --with-deps chromium > /dev/null)

# the queue starts its jobs through the user's own systemd, which needs a session or this
sudo loginctl enable-linger "$USER"
runtime="/run/user/$(id -u)"
for _ in $(seq 30); do [[ -S "$runtime/bus" ]] && break; sleep 1; done
test -S "$runtime/bus"

{
  echo "SA3_TOOLKIT=$SA3_TOOLKIT"
  echo "XDG_RUNTIME_DIR=$runtime"
  echo "DBUS_SESSION_BUS_ADDRESS=unix:path=$runtime/bus"
} >> "${GITHUB_ENV:-$tools/env}"
