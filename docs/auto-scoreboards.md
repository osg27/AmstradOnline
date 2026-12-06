# Automatic scoreboards (NES, SNES, Mega Drive, Master System)

Solo rooms on these four systems record a player's score automatically when the loaded
game has an imported definition. Nothing changes for games without one. It uses only
the player's Old Style Gaming account: no RetroAchievements service, data or account.

## How a score gets recorded

1. The emulator iframe hashes the loaded ROM (SHA-1) and the room page asks
   `GET /scores/auto/definition?system=&sha1=` for a matching definition. NES hashes
   exclude the 16-byte iNES header, as Stable-Retro does; a 512-byte SNES copier header
   is also tried without. A match enables the "Auto scoreboard" pill and menu panel.
2. `frontend/src/features/autoScores/tracker.js` samples the score and game-over
   variables through the existing memory readers (`features/retroachievements/memory.js`)
   after address translation (`translate.js`) and decoding (`codec.js`).
3. At game over the iframe posts the score to the room page, which submits it to
   `POST /scores/auto/submit` as the logged-in player. The best score per player and game
   is kept in `auto_high_scores`; `GET /scores/auto/leaderboards/{id}` returns the top ten.

### Attribution rules (why a score might not count)

A run only counts if it was watched from a fresh start:

- Tracking starts when the score reads exactly 0 while game over is false, so leftover
  RAM from an earlier game, a reset, or someone else's session never becomes a score.
  The hi-score variable is never read.
- While tracking, the score may only rise. A decrease, an out-of-range value, a reset,
  a loaded save state, a rewind or an enabled cheat discards the run. Cheats, save-state
  loads and rewinds lock the rest of that ROM session.
- Game over must hold on consecutive samples. The score is submitted once it stops
  changing, when the player continues or starts again, or when the game is reset or
  closed after game over. A finished score survives a reset; an unfinished run does not.
- Solo play only. The server also requires a SHA-1 from the definition, a run that
  began at zero, at least 600 emulated frames, and a score within the encoding's range.

These checks stop accidents, not a determined cheater: memory is read in the browser.

## Imported definitions

`scripts/import-stable-retro.py --source <Stable-Retro checkout>` converts
`data.json`, `scenario.json` and `rom.sha` from the `stable` and `experimental`
integrations into `backend/app/data/auto_scores/definitions.json`, plus
`import-report.json` (every rejection and its reason). It reads no ROMs, save states, Lua
or cores. Rerunning on the same checkout produces identical files. Tests:
`python scripts/test_import_stable_retro.py`.

A definition is imported only when it has a primary `score` variable, at least one ROM
hash, a decodable type inside RAM we can read, and a variable-based game-over condition
that is life-based (`lives`, `gameover`, `terminal`). Health- or time-only conditions,
digit-split scores, delta measurements and Lua-defined game-over are rejected.

Source: https://github.com/Farama-Foundation/Stable-Retro (MIT, Copyright (c) 2017-2018
OpenAI). The licence text is kept in `backend/app/data/auto_scores/STABLE_RETRO_LICENSE.txt`
and must stay with any redistribution of the definitions. The admin panel also shows it.

### Encodings and address translation

Types are `[<>|][udni]<bytes>`: unsigned/signed integers (either byte order), `d` packed
BCD (two digits per byte) and `n` one digit per byte (low nibble). Invalid BCD digits
make a sample unreadable and it is skipped.

| System | Stable-Retro address | Reader offset |
| --- | --- | --- |
| NES | CPU `0x0000-0x07FF` | same |
| SNES | `0x7E0000-0x7FFFFF` | minus `0x7E0000` (WRAM) |
| Master System | `0xC000-0xDFFF` | minus `0xC000` |
| Mega Drive | `0xFF0000-0xFFFFFF` | minus `0xFF0000`, then swap each byte pair |

Mega Drive work RAM is stored by Genesis Plus GX as native 16-bit words, so the 68000
byte at offset N is at raw index N^1. `frontend/scripts/test-autoscores-emulators.cjs`
confirms this against the real core with a hand-assembled ROM. The NES launcher uses
EmulatorJS FCEUmm (the `fceumm-ra` core that exports `_ra_memory_data` / `_ra_nes_pages`),
which is exactly what `readNesMemory` expects.

## Administration

Admin panel, "Automatic scoreboards": search definitions, switch one off with an optional
reason. A disabled definition stops accepting scores, stops resolving for new games and
hides its leaderboard; nothing is deleted, so re-enabling restores it. API:
`GET/PATCH /auth/admin/auto-scores`. Settings live in `auto_score_settings`.

### Global kill switch

Admin panel "Switch all off" (`PUT /auth/admin/auto-scores-global`, stored as a
`__global__` row in `auto_score_settings`), or set `AUTO_SCORES_ENABLED=false` in the
backend environment. Either stops resolving, submitting and showing every automatic
leaderboard; nothing is deleted. Supported games: `docs/auto-scoreboards-supported-games.md`.

## Tests

- `python -m pytest backend/tests/test_auto_scores.py` (set `DATABASE_URL=sqlite://`
  and `JWT_SECRET` to any value)
- `npx vitest run src/features/autoScores`
- `node --test frontend/scripts/test-autoscores-emulators.cjs`
- `python scripts/test_import_stable_retro.py`

## Rebuilding

`npm run build` in `frontend` runs `build:autoscores`, which bundles
`src/features/autoScores/runtime.js` into `public/autoscores/runtime.js` (committed,
like the RetroAchievements runtime). The launchers load it before their own script.

## Limitations

- Solo rooms only; guests and party rooms are never tracked.
- Definitions come from AI-training integrations. A "score" variable can occasionally
  differ from the on-screen score (units, split digits); that is what the admin switch
  is for.
- Only the variables Stable-Retro defines are read. Games with no definition, or whose
  game over was rejected, are unchanged.
- The library shelf cannot show support before a game is loaded, because identification
  needs the ROM bytes. The room shows it once the game starts.
