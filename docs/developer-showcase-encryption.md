# Developer Showcase: encrypted game delivery

Practical copy protection for developer demos using the existing browser emulators.
It is **not** unbreakable DRM: a skilled person can still extract decrypted data from the
browser's memory. What it does give you is that games are never stored or sent in the clear,
playback needs an authorised, per-user, time-limited session, and the demo allowance is
enforced by the server.

## How it works

1. **Upload** (`POST /auth/developers/games`): the upload is validated (ZIP safety, launch
   file, size) in a scratch directory that is then discarded. Only the original bytes,
   encrypted with a random per-upload AES-256-GCM key, are stored:
   `<DEVELOPER_ASSET_ROOT>/<key>.enc` plus `<key>.json` (that key wrapped by
   `DEVELOPER_MASTER_KEY`, and the original file name). No plaintext copy exists.
2. **Start** (`POST /auth/developers/games/{id}/sessions`): the browser creates a temporary,
   non-extractable ECDH P-256 key pair and sends the public half. The server checks the
   entitlement (published and approved, or owner, or admin) and the user's remaining demo
   time, then returns the content key wrapped for that browser key (ECDH, HKDF-SHA256,
   AES-256-GCM, bound to the session id).
3. **Download** (`GET /auth/developers/sessions/{id}/content`): ciphertext only, `no-store`,
   at most two downloads per session. The browser decrypts into a `Uint8Array`, wraps it in a
   `File` and hands it to the existing `RoomPage` loader (`handleDiskSelected`), exactly like
   tournament and VIP games. No object URLs, Cache Storage, IndexedDB or localStorage.
4. **Clock** (`POST /auth/developers/sessions/{id}/started`): called only after the emulator
   is running. The server then sets `expires_at`. Time already used by the same user on the
   same game (across refreshes and new sessions) is subtracted, so refreshing cannot reset the
   allowance. A session that does not reach "loaded" within `STARTUP_SECONDS` (150 s) fails.
5. **Expiry**: the client navigates away (tearing the emulator iframe down) and calls
   `DELETE .../sessions/{id}`. The server independently refuses content/start requests for
   an ended or expired session.

Only developer showcase games use this path. Normal games, tournaments and multiplayer rooms
are unchanged; the protected behaviour in `RoomPage` is keyed on `protectedLaunch`, which is
only set by a Showcase/Portal launch.

## DEVELOPER_MASTER_KEY

* 32 random bytes, base64 (or 64 hex characters). Required for uploads and playback.
* Generate it **once**, on the server, and keep it only in the untracked `.env` (it is
  gitignored) or your secret store:

  ```
  python3 -c "import base64,secrets;print('DEVELOPER_MASTER_KEY='+base64.b64encode(secrets.token_bytes(32)).decode())" >> .env
  ```
* **Never regenerate it, and never let a deploy script do so.** It unwraps every upload's
  content key; a new key makes all existing encrypted uploads permanently undecryptable.
  Back it up somewhere safe (a password manager or secret store), separate from the uploads.
* If it is missing or malformed the API still starts, but uploads and playback return
  `503 Developer game encryption is not configured`. A different valid key also fails closed.
* Rotating it would need a re-wrap tool (decrypt each `.json` key with the old master key and
  re-wrap with the new one). Not implemented.

## Storage

`DEVELOPER_ASSET_ROOT` (default `/var/lib/osg-protected/assets`) must be a persistent private
directory writable by the backend. `docker-compose.yml` mounts the `developer_assets` volume
there. For a systemd deployment make sure the backend user owns the directory (mode 700).
Uploads made before encryption (extracted directories) are left untouched and return
`409 This game must be re-uploaded` when someone tries to play them.

## Enabling more systems

Playback is enabled per system in `PLAYABLE_ROOM_SYSTEMS` (`developer_showcase.py`); only
`amiga` is on. Before adding a system, audit its launcher and `RoomPage` path:

* No game bytes written to Cache Storage, IndexedDB, localStorage or the Emscripten IDBFS.
  Known to need guarding: NES/SNES launchers (`saveRomForCleanReload` writes the ROM to Cache
  Storage when a game is replaced in a live iframe; showcase launches always use a fresh
  iframe, but verify), and check Amiga-Link, PC Engine, PlayStation, X68000, arcade, Atari ST
  and C64 launchers (`EJS_cacheConfig`).
* EmulatorJS-based launchers: make sure save-state download / ROM export controls are
  hidden or disabled for protected launches.
* Multi-file systems (PlayStation, Saturn, X68000, C64 sets) pass `files`/`media` instead of a
  single `bytes` payload; confirm a single uploaded ZIP expands correctly.

Amiga audit result: the PUAE launcher (`public/amiga-aga/launcher.html`) holds game data only
in in-memory Emscripten storage (no IDBFS mount, no Cache Storage, no localStorage);
`RoomPage` persists only Kickstart/BIOS files, never game data. RoomPage protected launches
disable the load-game and swap-disk pickers and gameplay recording, and there is no save
state or ROM export control in the Amiga UI.

## Discover New Games, artwork, deletion and allowances

* **Where games appear:** `/new-games` ("Discover New Games", linked in the main navigation as
  "New Games"). Admin-only for now: the link is hidden for non-admins, the page refuses them, and
  the API enforces it through `PROTECTED_ADMIN_ONLY` (default on). Old `/showcase` and
  `/developers/showcase` URLs redirect there. Only approved, publication-requested games are listed.
* **Artwork:** optional cover image at upload (PNG/JPEG/WebP/GIF, up to 2 MB). It is re-encoded
  to JPEG (strips metadata and hidden payloads) and stored as `<key>.art` next to the encrypted
  files. It is not secret, but unapproved art is only served to the owner and admins.
* **Delete:** owners delete their own games, admins any game (`DELETE /auth/developers/games/{id}`).
  The listing, sessions, `.enc`, `.json` and `.art` for that one game are removed. Nothing else in
  the storage directory is touched.
* **Reset a demo allowance (admin testing):** `POST /auth/developers/games/{id}/reset-allowance`
  with an optional `{"username": "..."}`. It clears that one player's demo history for that one
  game (default: the admin). Unlimited preview and the timed test still work.
* **Test purchase page:** `https://oldstylegaming.co.uk/buy/test-game` is a placeholder page with no
  forms or payment fields, for testing purchase links.
