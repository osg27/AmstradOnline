# Atari ST Link Play: milestone 1 (Hatari build and serial bridge)

Prepared on branch `feature/atari-st-link-play`. Not committed or deployed. The
production core in `frontend/public/emulatorjs/data/cores/` is unchanged.

## Sources (pinned)

| Component | Source | Version |
|---|---|---|
| Hatari core | `libretro/hatari`, branch `hitari2014-mercurial` | `c605d3aa342f2ad8f915f94bf03bae018e1be7b7` (Hatari v1.8.0, 2026-06-10) |
| RetroArch frontend | `EmulatorJS/RetroArch`, branch `v1.22.2` | `5a21e08a5de7649cfa6416d6843c0c40de27714e` (2026-05-16) |
| Emscripten | emsdk | 3.1.74 (as EmulatorJS/build) |
| Base image | `debian:bookworm` | |

How the versions were identified: the production core reports
`Hatari v1.8.0, compiled on Jun 20 2026 22:28` and RetroArch 1.22.2. The
libretro fork's own history (the 1.8 line) lives on `hitari2014-mercurial`; its
first-parent head at that time is `c605d3aa`, the commit that added the
emscripten platform and the fibre-based libco. The repository's default `main`
branch is now upstream Hatari 2.x and has no `Makefile.libretro`. Feature
strings, exports and the Asyncify-based glue match the production core; the
production build's exact RetroArch commit is not recorded in the binary, so
`5a21e08` (the last commit on the fork's branch before the build date) is the
closest known match.

## Build (Docker Desktop, Windows host)

```
cd tools/hatari-build
docker build -t osg-hatari-build .
# from the repo root; output lands in .tmp-hatari-build/out (git-ignored)
mkdir .tmp-hatari-build\out .tmp-hatari-build\meta
# meta = core.json, license.txt, build.json taken from the shipped core archive:
7z e frontend/public/emulatorjs/data/cores/hatari-wasm.data -o.tmp-hatari-build/meta core.json license.txt build.json
docker run --rm -e SERIAL_PATCH=0|1 -e VARIANT=modern|legacy [-e LIGHT_DEBUG=1] ^
  -v osg-hatari-work:/work -v %CD%\.tmp-hatari-build\out:/out ^
  -v %CD%\.tmp-hatari-build\meta:/meta:ro -v %CD%\patches:/patches:ro osg-hatari-build
```

(From Git Bash, prefix with `MSYS_NO_PATHCONV=1`.) Produces
`hatari-wasm-{baseline,serial}.data` (WebGL2) and
`hatari-legacy-wasm-{baseline,serial}.data` (no WebGL2; also what headless Chrome
uses). Each build takes a few minutes; sources are cached in the `osg-hatari-work`
volume. `LIGHT_DEBUG=1` builds `-O2 -g` with assertions and function names, which
is how the faults below were located.

### Build fixes needed (both reproducible, both required for a working core)

1. **ASYNCIFY.** Hatari's libretro port runs the emulator in a libco coroutine
   (emscripten fibres). Since EmulatorJS/RetroArch `e098e607` (May 2026)
   ASYNCIFY is only enabled for cores in `needsAsync`, and `hatari` is missing.
   `build-core.sh` adds it. Without it the core never starts.
2. **`patches/hatari-build-compat.patch`** (6 lines, always applied):
   - Hatari bundles an old libretro-common with `void fill_pathname()`; RetroArch's
     copy is `size_t fill_pathname()`. Linked statically together, the call from
     `dc_add_file` trapped (`signature_mismatch:fill_pathname`, "unreachable") in
     `retro_load_game`.
   - The emscripten block in `Makefile.libretro` lacks `-DLSB_FIRST -DALIGN_DWORD`
     (set for every other little-endian platform), so Hatari assumed a
     big-endian host and rejected EmuTOS ("not a valid TOS, version 401, address
     $fc00": byte-swapped). The production core does not show this, so it was
     built with little-endian flags by some route not visible in the sources.

## Serial bridge: `patches/hatari-serial-bridge.patch`

Only `src/rs232.c` changes, all under `#ifdef __EMSCRIPTEN__`. The desktop
RS-232 path (host files plus an SDL input thread) is untouched and still
unavailable in WASM; no pthreads or SharedArrayBuffer are used. The bridge is
off until JavaScript enables it, so normal ST rooms behave as before.

JavaScript interface (on the EmulatorJS core module, `EJS_emulator.Module`):

| Function | Purpose |
|---|---|
| `_hatari_serial_enable(1/0)` | Turn the bridge on/off; clears queues and counters. |
| `_hatari_serial_push(byte)` | Queue one byte received from the other machine. Returns 0 if the bridge is off or the queue is full (counted as lost). |
| `_hatari_serial_pop()` | Next byte the ST wrote to UDR, or -1. |
| `_hatari_serial_get(n)` | 0 UCR (-1 = never written), 1 baud from Timer D, 2/3 RX/TX queued, 4/5 RX/TX totals, 6/7 RX/TX lost, 8 RSR, 9 TSR, 10 enabled, 11 UCR writes, 12/13 Timer D control/data. |

Behaviour:
- Queues are 8 KB ring buffers each way; strict FIFO; overflow is counted, never reordered.
- Receive: when a byte arrives in an empty queue the MFP receive-buffer-full
  interrupt is raised; Hatari's existing UDR read re-raises it while bytes remain
  (unchanged code). RSR bit 7 reflects queued data as before.
- Transmit: each UDR write is queued and transmit-buffer-empty is raised, as the
  file path did. Like the original Hatari code there is no baud-rate timing.
- Parity and word length are not applied to the data (Hatari never emulated
  them); the UCR is exposed so the actual framing can be read and translated.
- Push/pop must be called on the main thread between frames (as the Amiga
  launcher bridge does), which avoids the original thread's MFP data race.

## Test harness: `frontend/tests/atarist-link/`

| File | Purpose |
|---|---|
| `serial-pingpong-st.s`, `build-pingpong-st.py` | Original ST boot-sector test disk (vasm). Configures the USART (UCR $88, Timer D 9600 baud), receives through the MFP **interrupt**, shows each byte as the background colour and transmits byte+1; sends $00 after a silence. |
| `serve-st.py` | Serves `frontend/public` and substitutes a test core for `hatari-wasm.data` / `hatari-legacy-wasm.data` (production file untouched). Optional `--game` path. |
| `st-host.html` | Hosts the real ST launcher; JavaScript is the far end of the cable (`peer=echo` replies byte+1). |
| `run-st-serial.mjs` | Headless Chrome driver: fps, serial counters, UCR log, ping-pong chain check, screenshots, scripted joystick/keyboard/mouse. |

```
python build-pingpong-st.py C:/amiga-dev/bin/vasmm68k_mot
python serve-st.py --core <out>/hatari-wasm-serial.data --legacy-core <out>/hatari-legacy-wasm-serial.data [--game <disk.st>]
node run-st-serial.mjs <outDir> "disk=pingpong&peer=echo" 25
```

## Results (2026-12-01, Chrome 158)

- Serial (legacy serial core, headless): 50.2 fps; the ST sent 895 bytes and
  received 894 replies, 893 consecutive correct chain steps, 0 kick-offs, 0 lost.
  UCR captured as `$88` and baud as 9600, exactly as the test program set them
  (EmuTOS first writes UCR `$00`).
- Baseline rebuild vs production with Stunt Car Racer `[a3]` `.st`: both stop at
  the EmuTOS 1.4 boot screen in this harness, so the game could not be compared;
  the disk may need a real Atari TOS. Both run the test disk at 50 fps.
- Headed Chrome (serial core): 19 bytes each way word-exact, UCR `$88`, 9600 baud;
  a 10 s hidden tab ran **0 frames** (same freeze as production). The window was
  covered on the desktop, so its frame rate was throttled and is not a measure of
  the core.
- The ST launcher runs EmulatorJS with WebGL2 disabled, so players actually load
  `hatari-legacy-wasm.data`; the legacy variant is the one that matters and is the
  one tested. The modern variant builds identically.
- Not yet verified: audio, controller and real gameplay on the rebuilt core
  (needs a game that boots under EmuTOS, or a TOS image, and a headed run).

## Not done / next

- Hatari, like vAmiga, stops completely in hidden tabs (0 frames measured on the
  production core). A worker-driven stepper for the EmulatorJS main loop is still needed.
- Stunt Car Racer ST's real UCR/baud is still unknown until the game boots.

## Experimental Atari ST Link Play (ST to ST), 2026-12-01

Each player runs their own serial-patched Hatari; the room's existing WebRTC
serial channel, signalling and chat are reused. Amiga Link Play, normal Atari ST
rooms and the production Hatari cores are unchanged.

- Room system `atarist_link` (multiplayer only). Server switch:
  `ATARIST_LINK_ENABLED=0` blocks creating/switching to it; build-time
  `VITE_ATARIST_LINK_ENABLED=0` hides ST games in Link Games.
- Link Games catalogue is platform-aware (`link_games.platform`, added on
  startup; existing rows become `amiga`). Admins choose Amiga (ADF) or Atari ST
  (`.st` 360 KB-1 MB, or `.msa`). ST disks are stored as `<sha256>.st/.msa`.
- Launcher: `public/atarist/link-launcher.html` = the normal ST launcher
  (`launcher.js`, with an opt-in core override) + `link-bridge.js` + the Link
  Play cores `emulatorjs/data/cores/hatari-link[-legacy]-wasm.data`
  (`SERIAL_PATCH=1` build). EmulatorJS looks cores up in `EJS_paths` by
  `<file>?v=<reports/hatari.json buildStart>`, so the launcher registers that key.
- Background play: a worker runs one main-loop iteration per 20 ms while
  requestAnimationFrame is stalled (skips while paused or mid-Asyncify). The Link
  core build also exposes `MainLoop`/`Asyncify` and stops RetroArch treating the
  page as hidden (`platform_emscripten_should_drop_iter` otherwise discards every
  iteration after a visibility change; this froze both machines in testing).
- Diagnostics: game menu > system panel shows serial counters and `ST USART:
  UCR $xx, nnnn baud`; "Serial log" downloads everything (streams, UCR history,
  background stepping, stalls).

Tests (automated, ping-pong test disk, not a game): two patched Hatari pair
word-exact both ways with correct replies; headed Chrome hide/minimise/rapid
switching kept the hidden ST at ~50 fps with an intact chain; full site flow
(admin upload, host from Link Games, guest joins by code, both load the disk,
WebRTC serial word-exact, UCR $88 / 9600, chat present): 14/14. Real Stunt Car
Racer races are for manual testing.

## Cross Platform Link Play (Amiga <-> Atari ST), 2026-12-02

The same room links an Amiga player (vAmiga) and an Atari ST player (patched
Hatari) over the existing WebRTC serial channel.

- **Pairing:** Link Games entries for different computers pair when their titles
  match ignoring case, punctuation, bracketed details and a trailing computer
  name (`Stunt Car Racer` = `Stunt Car Racer (1989)(Micro Style)` =
  `Stunt Car Racer ST`). The API returns `cross_platform` partners; the card
  shows "Cross Platform Link Play".
- **Choosing a computer:** the host's computer is the room's system. A guest
  joining a paired game is asked "Play on Amiga / Play on Atari ST" before the
  room connects (`?play=`), so the serial link is never rebuilt; each player
  then loads their own computer's disk and firmware (Kickstart 1.3 for Amiga,
  saved TOS or EmuTOS for ST).
- **Hello:** on connect each side sends `{type:"link-platform", platform, ucr}`
  as a JSON message on the serial channel (the ST repeats it when its UCR changes).
- **Framing:** an ST receiver takes the low 8 bits of each word. An Amiga
  receiver rebuilds each ST byte as a SERDAT word using the framing learned from
  its own Amiga's transmissions: 9 bits with parity in bit 8 and stop in bit 9
  (Stunt Car Racer: odd parity, confirmed on 400/400 captured words), or 8N1.
  Before the Amiga has sent anything the ST's announced UCR is used, then 8N1.
- **Diagnostics:** the system panel shows "Cross Platform Link Play: Amiga <->
  Atari ST" and, on the Amiga side, the framing in use and where it came from;
  `__amigaLinkDiagnostics().crossPlatform` and the serial log include it.

Tests: framing unit tests rebuild real Stunt Car Racer words exactly from their
bytes; `run-cross-link-room.mjs` (Amiga ping-pong ADF host, guest chooses Atari
ST with the ST ping-pong disk) passes 13/13: bytes exact both ways over WebRTC
and each CPU answered the other's bytes. A real Stunt Car Racer race across
computers is for manual testing.
