# Protected Developer Showcase

Public rollout is opt-in; authenticated administrators can access `/developers`
through the Admin dashboard even while public rollout is disabled. The normal browser
emulators, source libraries and ROM delivery APIs are not used by this feature.
No runtime core is approved by default. The registry covers 16 families, but
an unqualified or missing core is unavailable, including for developer/admin
previews. Native link-cable modes and hardware-rendered cores are not qualified.

## Components

- `backend/app/api/routes/developer_showcase.py`: role membership, game metadata,
  ownership checks, private uploads, public approved listings, sessions and SDP.
- `backend/app/protected`: shared registry, bounded ZIP packaging and input grammar.
- `native/runner.c`: dynamically loads operator-supplied Linux libretro cores,
  runs at core cadence, writes BGRx frames and S16 stereo samples to bounded
  memory, accepts bounded input, and enforces a read-only supervisor lease.
- `worker/media.py`: separate GStreamer process with no content/core/BIOS mounts;
  video and Opus audio leave through WebRTC. The pilot uses TURN relay-only ICE.
- `worker/supervisor.py`: one global worker slot, disposable runner/media
  containers, authoritative demo clock, startup/disconnect deadlines, recovery,
  resource limits and cleanup. No game bytes appear in its status protocol.
- `frontend/src/features/developerShowcase`: portal, public showcase and remote
  video player; no emulator, ROM loader, state download or local fallback.

Developer membership is additive, stored in `developer_profiles`. Administrators
already have upload and test access through their signed-in account; there is no
role-assignment step or user-ID field in the Portal. Regular users cannot
self-assign Developer. Existing user roles are unchanged.

## Build and local checks

Run from the repository root with a Linux Docker engine:

```sh
docker build -f protected-streaming/Dockerfile.runner --target test -t osg-protected-native-tests:dev .
docker build -f protected-streaming/Dockerfile.runner -t osg-protected-runner:dev .
docker build -f protected-streaming/Dockerfile.media -t osg-protected-media:dev .
docker build -f protected-streaming/Dockerfile.tests -t osg-protected-stream-tests:dev .
docker network create --internal osg-protected-tests
docker run --rm --network osg-protected-tests --memory 768m --cpus 3 osg-protected-stream-tests:dev
docker run --rm --network osg-protected-tests --memory 768m --cpus 3 -e VIDEO_CODEC=vp8 osg-protected-stream-tests:dev
```

The integration fixture uses only a synthetic core, four generated test bytes,
a local TURN process and a local GStreamer receiver. It does not certify any
commercial game, emulator core, server configuration or browser. Native tests
cover PAL/NTSC frame headers, audio, input and lease shutdown; worker tests live
in `tests/test_supervisor.py`. Backend tests:

```sh
cd backend
python -m unittest tests.test_developer_showcase -v
```

Frontend: `npm test -- src/features/developerShowcase/RemotePlayer.test.jsx`.
Build once with the feature off and once with `VITE_DEVELOPER_SHOWCASE_ENABLED=1`.

## Separate private test deployment

Nothing here is wired into `scripts/deploy-vps.sh` or the ordinary compose file.
The worker can run on another VPS: change the API's `PROTECTED_WORKER_URL` to
a private, authenticated TLS endpoint or a loopback SSH tunnel. Worker assets,
cores, firmware and session scratch stay on the worker machine. The API never
returns that URL or its service credential to the player.

Before enabling, review image and core/BIOS licenses and pin approved image
digests in the deployment. No emulator binaries or BIOS files are bundled.
Genesis Plus GX and MAME 2003-Plus are registry candidates, not commercial-use
permission. An operator must choose an appropriate licensed build/alternative
and provide recorded qualification evidence for the exact hash. Game upload
rights are confirmed independently.

Worker host setup:

1. Use a dedicated `/var/lib/osg-protected` root, with `assets`, `state`, `cores`
   and `bios` subdirectories. Keep the root mode 0700, outside every nginx/API
   static alias and existing library/cache directory. This path must be identical
   inside the controller and on the Docker host because child mounts use host paths.
2. Put approved native `.so` libraries in `cores`. Put each system's approved
   firmware in `bios/<system>`; create an empty directory for systems needing none.
   These are operator files, never upload endpoints.
3. Copy `cores.example.json` to `/etc/osg-protected/cores.json`. Add entries for
   the systems being qualified, matching keys in `app.protected.registry.CORES`.
   Specify the exact library filename/hash, full BIOS relative-path/hash map,
   fixed core options, reviewer and test evidence. All four qualification flags
   must be true. A missing flag, changed binary, extra BIOS file or missing BIOS
   blocks playback. The example intentionally qualifies nothing.
4. Configure a private TURN relay with authentication and appropriate peer
   restrictions. Use a literal public IPv4 endpoint in `PROTECTED_TURN_URI`, e.g.
   `turn://ENCODED_USER:ENCODED_PASSWORD@PUBLIC_IP:3478`. Never expose these
   credentials through player APIs. Scope relay credentials to this worker,
   rotate them and restrict allowed peer addresses/relay ranges at TURN.
5. Review and run `install-media-network.sh` on the Linux worker host with
   `PROTECTED_TURN_IP` set to that relay IP. It creates a dedicated bridge and
   DOCKER-USER egress rules permitting only the selected relay ports. Verify
   the rules against actual Docker firewall backend, block host/metadata/LAN
   access, disable IPv6 for this bridge, and persist the rules across reboot.
   Do not apply this to a host using an incompatible firewall backend.
6. Verify default Docker seccomp/AppArmor, namespace isolation, read-only mounts,
   cgroups and cleanup, then set `PROTECTED_ISOLATION_ATTESTED=1`. This is an
   operator attestation, not an automated host security certification. The
   controller otherwise refuses sessions. The controller's Docker socket is a
   trusted host-privilege boundary; it must never be public or available to game
   or media containers. Protect the control API with private TLS/network access.
7. Set a dedicated random `PROTECTED_WORKER_TOKEN` of at least 32 characters.
   Run the separate stack with
   `docker compose -f protected-streaming/compose.yml --profile protected up --build -d`.
   Bind 8091 only to loopback (default); a remote API needs a private TLS proxy
   or SSH tunnel. Never add a public nginx route to worker control/asset APIs.

The web API requires the worker URL and credential for actual streaming. Set the
rollout flag to 0 to keep testing administrator-only:

```dotenv
DEVELOPER_SHOWCASE_ENABLED=0
PROTECTED_WORKER_URL=http://127.0.0.1:8091
PROTECTED_WORKER_TOKEN=<same private random service secret>
```

Both rollout flags default off when absent. Admin Portal, showcase preview and
remote player routes remain available to authenticated administrators without a
special frontend build. The Portal reports worker connectivity and approved-core
readiness; opening the Portal does not imply the streaming worker is running.
For public launch, set `DEVELOPER_SHOWCASE_ENABLED=1` and build the frontend with
`VITE_DEVELOPER_SHOWCASE_ENABLED=1`. The separate URLs are `/showcase`,
`/developers`, `/developers/showcase` and `/developer-play/:sessionId`. No normal
library navigation or emulator is replaced. Once public rollout is enabled the
public listing is readable without login; playing still requires login.

## Owner test flow

1. Sign in as your existing administrator and open `/developers`.
2. Choose an authorised game ZIP and its system. The title fills from the filename
   and the server detects the launch file; no user ID or path is required.
   Choose a demo length or unlimited play, plus an optional HTTPS purchase link.
   Uploads are private initially; related graphics/disk files are retained.
   If the streaming service is offline, the Portal pauses uploads with an explicit
   server-setup message rather than offering a form that cannot succeed.
   ZIP limits are 128 MiB uploaded, 512 MiB expanded and 4096 entries. Multi-disc
   dependencies must be relative and contained in the package. Large CD images
   exceeding these pilot limits are intentionally rejected.
3. If its installed core is approved, choose **Private preview**. The player
   connects with **Start video and audio**, then click video to enable controls.
   Keyboard, relative mouse and two standard gamepad ports are supported.
   Disk selection sends only a bounded index; the core's preloaded media list
   decides whether the index exists. Arbitrary paths/replacement files are rejected.
4. The server starts the demo on WebRTC connection and counts through pauses or
   refreshes. Reconnect does not create a new offer/clock. At expiry the worker
   stops both containers; the player displays the purchase modal. Unlimited
   removes demo expiry, not disconnect/startup or worker-failure cleanup.
   A deliberate new session starts a new demo; this pilot does not implement
   one-demo-per-account purchase entitlements or payment verification.
5. Request publication in game settings; an admin reviews and approves the
   listing. Editing metadata invalidates approval. Other developers cannot
   preview private games. Admin tests create their own sessions, not control
   another user's session. Admin monitoring never grants media ownership.

## Runtime limits and safety

One controller owns a process-level filesystem lock and SQLite admission ledger;
it hard-caps active protected gameplay at one even if the configured maximum is
higher. `PROTECTED_MAX_SESSIONS=0` disables admission. Do not run another worker
host for the same pool without implementing shared admission first. The API may
have multiple callers; the worker serializes admission. Existing API room limits
are separate.

Default ceilings: runner 2 CPUs/1 GiB, media 1 CPU/384 MiB, controller 256 MiB,
128 PIDs each, no swap for runner/media, 64 MiB ephemeral runner save area.
These are limits, not measured usage on the production VPS. Persistent states,
save downloads, memory exports, core logs and container logs are disabled.
The private store defaults to a 160 GiB quota and rejects uploads with less than
2 GiB free disk. Configure `PROTECTED_STORAGE_QUOTA_BYTES` for a different quota.

Quality: `PROTECTED_VIDEO_QUALITY=native` or `480p` (default),
`PROTECTED_VIDEO_CODEC=h264` or `vp8`, `PROTECTED_VIDEO_KBPS=2500` (250–8000).
Core cadence is retained (45–65 Hz acceptance accommodates 50/59.94/60 Hz).
Raw frames are bounded at 1024x1024; unsupported geometry/sample-rate/interface
changes fail and require qualification. Both streams use the pipeline's running
clock; video drops stale frames and audio has bounded buffering.

Startup is limited to 60 seconds, WebRTC disconnect grace to 10 seconds, and
missing worker lease to approximately 10 seconds. Each sandbox has an independent
watchdog, including while a core blocks in a callback. On supervisor restart all
labelled containers and session runtime directories are removed before admission.
Failed cleanup retains the slot. Run one controller and keep its state volume.
Container scratch is tmpfs; immutable games persist privately until operator
retention/deletion. Protect private backups with the same access policy.

Before publishing protected games, complete the per-core qualification in the
evaluation, real-browser audio/input and purchase-modal checks, production-host
isolation/egress tests, crash/OOM/reboot cleanup tests and CPU/RAM/latency
benchmarks. Keep all qualification flags false until the relevant checks pass.
Recorded gameplay is inherently recordable; this is server-side asset isolation,
not a promise that players cannot record audiovisual output.

## Header provenance

`native/libretro.h` retains its upstream MIT notice and was copied from the
existing PUAE checkout's `libretro-common/include/libretro.h`.
SHA-256: `62efefceb9a3ea450794eea1e53c64add68ead0f5f10fe219e54a9b7e2b6b545`.
Its license does not grant rights to emulator cores or BIOS content.

## Validation recorded in this branch

- Backend protected API/packaging and normal source-library regression suite: 32 tests passed.
- Supervisor admission, ownership boundaries, expiry, unlimited-startup cleanup,
  core/BIOS fingerprints and sandbox command checks: 6 tests passed.
- Remote input/player boundary and existing Amiga media regressions: 8 tests passed.
- Native synthetic 50 Hz and 60 Hz frames, PCM, pad input, graceful lease shutdown
  and an intentionally hung core watchdog: passed.
- Actual separate nonroot runner/media containers with read-only private mounts,
  network isolation, resource limits and removal: passed locally.
- Synthetic TURN/WebRTC H.264/60 Hz and VP8/50 Hz streams decoded video/audio and
  returned controller input successfully; lease loss terminated both processes.
- Frontend production builds with the feature off and on: passed (existing Vite
  bundle-size and mixed-import warnings remain).

Real-browser/device checks, production VPS capacity/latency benchmarks, host
egress/isolation review and individual production core/BIOS approvals remain
release gates. No real system has been marked qualified by these synthetic tests.
