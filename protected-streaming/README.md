# Protected Developer Showcase - automated deployment

Protected games execute in native server containers. The player receives only
WebRTC video/audio and returns input. There is no ROM download endpoint, browser
emulator, state export or client-side fallback in this feature.

## Production command

From your existing checkout on the Debian/Ubuntu x86-64 VPS:

```sh
cd /opt/amstrad-multiplayer
git pull --ff-only
sudo env APP_DIR="$PWD" bash scripts/deploy-vps.sh
```

Use the actual checkout directory if it differs from the existing script default.
Future updates use the same command. No separate worker commands or hand-written
core manifests are needed. First installation takes longer because native cores
and container images are compiled; subsequent deployments reuse the caches.

The normal deployment now calls `scripts/setup-protected-streaming.sh` before
restarting the application. It installs Docker when missing, builds services,
generates private credentials, creates protected storage, installs network policy,
installs and tests priority cores, starts systemd services and checks authenticated
worker health. It does not start the normal Compose stack merely because Docker
was installed: the existing application restart method is preserved.

## Admin experience

1. Open Admin dashboard -> Developer Portal.
2. Choose a game ZIP. Its title and launch file are detected automatically.
3. Select its gaming system.
4. Choose unlimited play or a demo duration.
5. Optionally enter a purchase URL.
6. Press **Play**.

Your logged-in admin account owns the upload automatically. The upload starts a
private session and opens the remote player automatically. A browser may require
one additional click to enable audio; this is a browser autoplay restriction.
There are no user-ID, entry-point, emulator-core or streaming-setting fields.

The deployment enforces `PROTECTED_ADMIN_ONLY=1` server-side. Ordinary users and
other developers cannot browse or launch these games, even if a public-rollout
flag was accidentally set elsewhere. Public showcase deployment remains off.

## Services and isolation

- `osg-protected-worker.service`: private Unix-socket API and session supervisor.
  There is no public worker TCP listener. It runs disposable nonroot native
  runner and media containers with distinct mounts.
- `osg-protected-turn.service`: dedicated relay, created automatically unless an
  existing protected relay is configured. Ordinary site WebRTC remains unchanged.
- `osg-protected-network.service`: dedicated bridge and atomic deny-by-default
  media egress rules, reapplied after restart. Media can contact only its relay;
  emulator containers have no network.
- `osg-protected-health.timer`: periodic health checks and worker recovery.
- `osg-protected-core-install.service`: installs remaining cores in the background
  with low priority, one CPU and 2 GiB maximum build memory.

Only UDP ports **49160-49179** are published for encrypted gameplay media. The
TURN control listener is internal; the private worker is accessed through
`/run/osg-protected/control.sock` with a generated service credential. The setup
adds the local UFW rule if UFW is active. A hosting-provider firewall is outside
the VPS: if it filters these ports, allow that UDP range in the provider panel.
The website's HTTPS API continues to carry authenticated SDP signaling.

The server public IPv4 address is detected automatically and retained for retry
if the detection service is temporarily unavailable. Dedicated network allocation
avoids existing VPS private routes. Existing nginx configuration, browser games,
ordinary ROM libraries and ordinary STUN behavior are preserved.

Default runtime limits: one protected session, runner 2 CPUs/1 GiB, media 1 CPU/
384 MiB, controller 0.5 CPU/256 MiB, relay 0.5 CPU/128 MiB. Each container drops
capabilities, uses a read-only root filesystem, limits PIDs and disables core and
container logs. Runner/media have independent expiring supervisor leases; a hung
core is terminated when its lease expires. Cleanup includes process trees,
containers, session disks, buffers and reservations, including restart recovery.

## Persistent data and configuration

- `/var/lib/osg-protected/assets`: immutable private uploaded games.
- `/var/lib/osg-protected/cores`: native binaries and build fingerprints.
- `/var/lib/osg-protected/source-cache`: pinned upstream sources and notices.
- `/var/lib/osg-protected/bios/<system>`: privately supplied firmware, if required.
- `/var/lib/osg-protected/state`: session ledger and temporary runtime mounts.
- `/var/lib/osg-protected/reports`: qualification and installation results.
- `/etc/osg-protected`: credentials and generated configuration.

These live outside the Git checkout, website roots and existing game APIs.
Deployments do not delete uploaded games, configuration or credentials. Existing
application `.env` values are retained; only managed protected-service values are
updated. No secrets are printed in deployment output or returned to browsers.
Back up the assets, configuration and application database privately together.

Defaults are native cadence (50/60 Hz as reported by the core), up to 480p, H.264
at 2.5 Mb/s and Opus. Operators can optionally retain quality overrides in
`/etc/osg-protected/overrides.json`; this is not part of uploading games. An
existing `PROTECTED_TURN_URI` override reuses that relay with matching egress
rules and skips starting the dedicated relay. Browser STUN configuration is reused.

## Automatic native cores

`core-sources.json` covers all 16 existing system families, using pinned revisions
and the site's existing libretro core choices, including Genesis Plus GX,
Snes9x and MAME 2003-Plus. Corresponding native libraries are built rather than
trying to run browser WASM binaries as native cores. Sources and notices persist
with their builds. Restricted core entries are explicitly scoped to private
administrator testing; that scope does not grant public/commercial approval.

Installing a binary does not pretend that compatibility tests passed. CPC and NES
have original generated compatibility fixtures and are qualified automatically
in the actual restricted runner: video, PCM, cadence, input or CPU execution,
read-only isolation and lease shutdown are checked. These two real native cores
passed locally. The remaining systems install in the background and stay
unavailable until their compatibility fixture and required firmware checks pass.
No administrator has to type core paths or entry-point paths to upload a game.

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

## Operational checks

```sh
sudo systemctl status osg-protected-worker osg-protected-turn
sudo systemctl status osg-protected-core-install
sudo python3 /opt/amstrad-multiplayer/protected-streaming/deploy/health.py \
  /run/osg-protected/control.sock /etc/osg-protected/worker.env
sudo cat /var/lib/osg-protected/reports/installation.json
```

The controller remains independently deployable. The API client also supports a
private HTTPS worker endpoint for a future separate VPS; game storage and native
execution remain on that worker host. Do not expose its control API publicly.

## Tests

- `python3 -m unittest discover -s protected-streaming/deploy -p test_automation.py`
- Backend protected API/storage and transport tests under `backend/tests`.
- Frontend tests under `frontend/src/features/developerShowcase`.
- Native 50/60 Hz, input, PCM and hung-core watchdog tests in `Dockerfile.runner`.
- Original generated programs in `deploy/fixtures.py`; actual CPC/NES native-core
  qualification in `deploy/qualify.py`, with no commercial game test data.
- Synthetic TURN/WebRTC H.264 and VP8 decoded media/input tests in `tests`.

`native/libretro.h` retains its upstream MIT notice. Its source SHA-256 is
`62efefceb9a3ea450794eea1e53c64add68ead0f5f10fe219e54a9b7e2b6b545`.
