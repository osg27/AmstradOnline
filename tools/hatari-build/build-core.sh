#!/bin/bash
# Builds hatari-wasm.data (EmulatorJS core archive) inside the container.
#   /work   : persistent volume with the source checkouts (fast, case-sensitive)
#   /out    : host folder that receives the finished archive
#   /patches: host folder with Hatari patches (applied when SERIAL_PATCH=1)
#   /meta   : core.json, license.txt and build.json copied from the shipped core
set -euo pipefail
source /emsdk/emsdk_env.sh >/dev/null

# Pinned sources (closest to the production core, compiled 2026-06-20 22:28).
HATARI_REPO=https://github.com/libretro/hatari.git
HATARI_COMMIT=${HATARI_COMMIT:-c605d3aa342f2ad8f915f94bf03bae018e1be7b7}   # branch hitari2014-mercurial
RA_REPO=https://github.com/EmulatorJS/RetroArch.git
RA_COMMIT=${RA_COMMIT:-5a21e08a5de7649cfa6416d6843c0c40de27714e}
SERIAL_PATCH=${SERIAL_PATCH:-0}
VARIANT=${VARIANT:-modern}   # modern (WebGL2) or legacy
DEBUG_FLAG=""; [ "${LIGHT_DEBUG:-0}" = "1" ] && DEBUG_FLAG=--light-debug   # -O2 -g, ASSERTIONS

fetch() { # dir repo commit
  if [ ! -d "$1/.git" ]; then git init -q "$1"; git -C "$1" remote add origin "$2"; fi
  git -C "$1" fetch -q --depth 1 origin "$3"
  git -C "$1" checkout -q -f FETCH_HEAD
  git -C "$1" clean -q -fdx
}

cd /work
fetch RetroArch "$RA_REPO" "$RA_COMMIT"
fetch hatari "$HATARI_REPO" "$HATARI_COMMIT"
mkdir -p EmulatorJS/data/cores

# Always: build compatibility with this RetroArch (does not change emulation).
git -C hatari apply --whitespace=nowarn /patches/hatari-build-compat.patch
echo "Applied hatari-build-compat.patch"
if [ "$SERIAL_PATCH" = "1" ]; then
  git -C hatari apply --whitespace=nowarn /patches/hatari-serial-bridge.patch
  echo "Applied hatari-serial-bridge.patch"
fi

cd /work/hatari
emmake make -f Makefile.libretro platform=emscripten EXTERNAL_ZLIB=1 -j"$(nproc)"
cp hatari_libretro_emscripten.bc /work/RetroArch/emulatorjs/

cd /work/RetroArch/emulatorjs
# Hatari's libretro port runs the emulator in a libco coroutine (emscripten
# fibers), which needs ASYNCIFY. Since EmulatorJS/RetroArch e098e607 (May 2026)
# ASYNCIFY is only enabled for cores in needsAsync, and hatari is missing from
# it; without this the core traps ("unreachable") in retro_load_game.
grep -q '"hatari"' build-emulatorjs.sh || sed -i 's/^needsAsync=(\(.*\))$/needsAsync=(\1 "hatari")/' build-emulatorjs.sh
grep '^needsAsync=' build-emulatorjs.sh
rm -f /work/EmulatorJS/data/cores/hatari*-wasm.data
if [ "$VARIANT" = "legacy" ]; then
  emmake ./build-emulatorjs.sh --clean --legacy $DEBUG_FLAG
  archive=hatari-legacy-wasm.data
else
  emmake ./build-emulatorjs.sh --clean $DEBUG_FLAG
  archive=hatari-wasm.data
fi
rm -f hatari_libretro_emscripten.bc

cd /work/EmulatorJS/data/cores
if [ "$SERIAL_PATCH" = "1" ]; then
  # Link Play: expose Emscripten's main loop and Asyncify state so the launcher
  # can keep the emulator running while the tab is hidden (requestAnimationFrame
  # stops there). Only the Link Play core gets this; it adds no behaviour itself.
  7z x -y "$archive" hatari_libretro.js >/dev/null
  sed -i 's/Module\["Browser"\]=Browser;/Module["Browser"]=Browser;Module["OSG_MainLoop"]=MainLoop;Module["OSG_Asyncify"]=Asyncify;/' hatari_libretro.js
  grep -q 'Module\["OSG_MainLoop"\]=MainLoop' hatari_libretro.js || { echo "main loop hook not applied"; exit 1; }
  # RetroArch drops every main-loop iteration while it believes the page is
  # hidden (platform_emscripten_should_drop_iter), which would undo the
  # launcher's background stepping. The Link Play core never reports hidden.
  sed -i 's/_platform_emscripten_update_window_hidden_cb(document.visibilityState=="hidden")/_platform_emscripten_update_window_hidden_cb(false)/' hatari_libretro.js
  grep -q '_platform_emscripten_update_window_hidden_cb(false)' hatari_libretro.js || { echo "visibility hook not applied"; exit 1; }
  7z u "$archive" hatari_libretro.js >/dev/null
  rm -f hatari_libretro.js
fi
cp /meta/core.json /meta/license.txt /meta/build.json .
7z a -t7z "$archive" ./core.json ./license.txt ./build.json >/dev/null
suffix=$([ "$SERIAL_PATCH" = "1" ] && echo "serial" || echo "baseline")
cp "$archive" "/out/${archive%.data}-$suffix.data"
sha256sum "/out/${archive%.data}-$suffix.data"
