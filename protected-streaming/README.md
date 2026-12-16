# Protected Developer Showcase ? native systemd deployment

Protected games execute on the server in native libretro processes. Only WebRTC
video/audio and input messages cross the player connection. There is no game
file download endpoint or client-side emulation fallback. Production setup does
not install, start or require Docker.

## Deployment

From the existing Debian/Ubuntu x86-64 VPS checkout:

```sh
cd /opt/amstrad-multiplayer
git pull --ff-only
sudo env APP_DIR="$PWD" bash scripts/deploy-vps.sh
```

The normal deploy invokes `setup-protected-native.sh`: installs native packages,
builds the runner and pinned cores, generates persistent credentials, configures
private storage, installs systemd services, and performs actual isolation/core
checks before enabling session admission. Existing website services and browser
emulators keep their existing deployment method. The compatibility entry point
`setup-protected-streaming.sh` also invokes native setup.

First installation takes longer while cores compile. Future deployments reuse
source/build caches. The installer never deletes uploaded games or rotates
working credentials merely because a deploy was repeated.

## Portal

Admin dashboard ? Developer Portal ? select ZIP and system ? choose unlimited or
demo duration ? optional purchase URL ? Play. Launch paths and ownership are
automatic. No user IDs, emulator paths or streaming settings are required.

Server access is restricted to real administrators; public rollout stays off.
The pilot hard cap is one concurrent session. All 16 system families are in the
common pinned core registry. Only systems passing native compatibility and
security qualification are enabled. CPC and NES have generated original tests;
other cores build in the background and stay unavailable until their own tests
and required firmware checks pass. Successful compilation alone is insufficient.

## Native service isolation

- Controller: private authenticated Unix socket; no public TCP listener.
- Emulator: separate unprivileged user, minimal read-only root, selected game,
  approved core and BIOS mounted read-only; private network with no connections.
- Media: a different unprivileged user and root with only shared frames, input
  FIFO and lease; no game, BIOS, core, credentials file or other sessions mounted.
- Relay: native coturn inside a dedicated network namespace. Its control listener
  is loopback-only within that namespace. Only encrypted relay media UDP ports
  49160?49179 are routed externally. Namespace firewall permits media to reach
  only relay control and permits only the relay account to send public UDP.
  Private destinations, metadata and loopback peers are blocked.
- systemd cgroups enforce CPU, RAM, process, lifetime and whole-process-tree
  cleanup limits. Core dumps and native process logs are disabled. The controller
  enforces demo expiry; independent leases terminate orphaned runner/media.

Services: `osg-protected-network`, `osg-protected-turn`, `osg-protected-worker`,
`osg-protected-health.timer`, and low-priority `osg-protected-core-install`.
Defaults: runner 2 CPUs/1 GiB; media 1 CPU/384 MiB; controller 0.5 CPU/256 MiB;
relay 0.5 CPU/128 MiB; background builds 1 CPU/2 GiB. Video follows native 50/60 Hz
cadence, up to 480p H.264 at 2.5 Mb/s, with Opus audio.

The setup adds a local UFW relay rule when active. If the hosting provider also
filters traffic, allow UDP 49160?49179 there. Existing website WebRTC remains
unchanged. The native protected relay is managed separately from any existing
operator coturn service.

## Persistent private state

`/var/lib/osg-protected/assets` holds private uploaded games; `cores`,
`source-cache`, `bios/<system>`, `state`, `reports` and `build-logs` are siblings.
`/etc/osg-protected` holds restricted service credentials and configuration.
`/opt/osg-protected` holds generated native service code, minimal sandbox roots,
binaries and the controller virtual environment. These are outside website and
normal game API roots. Back up assets, configuration and application DB together.

Quality overrides in `/etc/osg-protected/overrides.json` survive updates. Native
setup manages its own isolated relay automatically; old container relay addresses
are replaced. Uploaders never choose core binaries or supply executable cores.
Pinned upstream sources and notices remain cached. Restricted core entries remain
scoped to private administrator tests and do not grant public/commercial approval.

## Firmware that is not automatically downloaded

Original BIOS files are not fetched from ROM sites, copied into public assets or
sent to the player. Depending on the selected machine/game, these are needed:

| System | Private firmware/data directory and typical files |
| --- | --- |
| MSX/MSX2 | `bios/msx/Databases/msxromdb.xml`, `bios/msx/Machines/Shared Roms/MSX.rom` and the matching machine files |
| Atari 8-bit | Licensed Atari OS/BASIC ROMs when the selected machine cannot use its built-in replacement firmware |
| Atari ST | `bios/atarist/tos.img` |
| Amiga | `bios/amiga/kick34005.A500`, `kick40068.A1200`; CD32 additionally `kick40060.CD32` and `kick40060.CD32.ext` |
| X68000 | `bios/x68000/keropi/iplrom.dat`, `keropi/cgrom.dat` |
| PlayStation | An appropriate licensed PS1 BIOS, e.g. `scph5500.bin`, `scph5501.bin` or `scph5502.bin`, under `bios/playstation` |
| Saturn | `bios/saturn/sega_101.bin` and/or `mpr-17933.bin` for the selected region |
| Arcade | Some games need their matching BIOS ROM set alongside their game package |
| SNES | Certain enhancement-chip games need their matching DSP firmware |

Ordinary NES cartridge tests and the generated CPC snapshot require no separately
supplied BIOS. Any needed firmware is a one-time private server asset, never a
per-game path field. Systems requiring missing firmware remain unavailable and
the installation report identifies the missing files. The installer does not
fabricate compatibility or firmware approval.

## Checks and tests

```sh
systemctl status osg-protected-worker osg-protected-turn --no-pager
sudo python3 /opt/osg-protected/deploy/health.py /run/osg-protected/control.sock /etc/osg-protected/worker.env
sudo cat /var/lib/osg-protected/reports/installation.json
```

Deployment runs `native_preflight.py` against actual systemd roots, identities,
read-only mounts and network namespaces, then real-core video/audio/input/lease
qualification. Unit tests cover native mount separation, credential transport,
cleanup failure, legacy qualification rejection and shared session supervision.
Backend security and frontend portal/player tests remain applicable. Generated
fixtures contain no commercial game data. The local CI Dockerfile is solely a
disposable systemd test harness, never used by production setup.

The worker remains independently deployable, with private HTTPS control transport
available for a later dedicated VPS. Never expose the worker control API publicly.
