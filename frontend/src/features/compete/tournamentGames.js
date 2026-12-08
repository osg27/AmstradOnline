import { unzipSync } from 'fflate';
import { useEffect, useMemo, useState } from 'react';
import { apiFetch } from '../../api/client';
import { sameScoreboardGame } from '../autoScores/libraryMatch';
import { getLocalLibraryGames, readLocalLibraryFile } from '../../localLibraryDb';
import { prepareTournamentMameFile } from '../../vipMameCache';

const CONSOLE_ROM_PATTERN = /\.(?:nes|sfc|smc|md|gen|smd|bin|sms)$/i;
// Libraries often keep console ROMs zipped; the single ROM inside is unpacked before upload.
const CONSOLE_LIBRARY_PATTERN = /\.(?:nes|sfc|smc|md|gen|smd|bin|sms|zip)$/i;
const MAX_ZIPPED_CONSOLE_ROM_BYTES = 64 * 1024 * 1024;
const CONSOLE_SYSTEMS =['nes', 'snes', 'megadrive', 'mastersystem'];

export function tournamentRomKey(value) {
  return String(value || '').split(/[\\/]/).pop().replace(/\.(?:zip|7z)$/i, '').toLowerCase();
}

export function gameOptionLabel(game) {
  return game.console_system
    ? `${game.display_name} — ${game.system}${game.libraryFile ? ` (${game.libraryFile.fileName || game.libraryFile.path.split(/[\\/]/).pop()})` : ''}`
    : `${game.display_name} — MAME Arcade [${game.rom_name}]`;
}

export function gameOptionId(game) {
  return game.option_id || game.rom_name;
}

async function readTournamentLibraryFile(game) {
  if (game?.handle?.queryPermission && game.handle.requestPermission) {
    let permission = await game.handle.queryPermission({ mode: 'read' });
    if (permission !== 'granted') permission = await game.handle.requestPermission({ mode: 'read' });
    if (permission !== 'granted') throw new Error('Allow access to the connected MAME folder to create this tournament.');
  }
  return readLocalLibraryFile(game);
}

/**
 * Tournament-ready games the player can actually host: arcade games whose ROM is in the connected
 * MAME library, and console games with a matching unzipped ROM in the connected library.
 */
export function useTournamentGameOptions(enabled) {
  const [games, setGames] = useState([]);
  const [libraryGames, setLibraryGames] = useState([]);
  const [loading, setLoading] = useState(enabled);
  const [message, setMessage] = useState('');

  useEffect(() => {
    if (!enabled) { setLoading(false); return; }
    let cancelled = false;
    Promise.all([apiFetch('/auth/tournaments/games'), getLocalLibraryGames()]).then(([availableGames, localGames]) => {
      if (cancelled) return;
      const locals = Array.isArray(localGames) ? localGames : [];
      const localMameGames = locals.filter((game) => game.system === 'arcade' && /\.zip$/i.test(game.fileName || game.path || ''));
      const localRomNames = new Set(localMameGames.map((game) => tournamentRomKey(game.fileName || game.path)));
      const available = Array.isArray(availableGames) ? availableGames : [];
      const localConsoleGames = locals.filter((game) => (
        CONSOLE_SYSTEMS.includes(game.system) && CONSOLE_LIBRARY_PATTERN.test(game.fileName || game.path || '')
      ));
      const consoleOptions = available.filter((game) => game.console_system).flatMap((game) => localConsoleGames
        .filter((local) => local.system === game.console_system && sameScoreboardGame(game.console_system, local.title || local.fileName || local.path, game.display_name))
        .map((local) => ({ ...game, libraryFile: local, option_id: `${game.rom_name}|${local.id || local.fileName || local.path}` })));
      const options = [
        ...available.filter((game) => !game.console_system && localRomNames.has(game.rom_name)),
        ...consoleOptions,
      ];
      setLibraryGames(localMameGames);
      setGames(options);
      setMessage(options.length ? '' : 'No tournament-ready games were found in your connected MAME library.');
    }).catch((error) => { if (!cancelled) setMessage(`Could not load tournament games: ${error.message}`); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [enabled]);

  return { games, libraryGames, loading, message };
}

/** Resolve a picker value to the game option plus the library file that supplies its ROM. */
export function useSelectedGame(games, libraryGames, selectedId) {
  return useMemo(() => {
    const game = games.find((item) => gameOptionId(item) === selectedId);
    const libraryFile = game?.console_system
      ? game.libraryFile
      : libraryGames.find((item) => tournamentRomKey(item.fileName || item.path) === selectedId);
    return { game, libraryFile, ready: Boolean(game && libraryFile) };
  }, [games, libraryGames, selectedId]);
}

async function unpackConsoleRom(file, zipName) {
  if (file.size > MAX_ZIPPED_CONSOLE_ROM_BYTES) throw new Error(`${zipName} is too large to unpack here.`);
  let entries;
  try {
    entries = unzipSync(new Uint8Array(await file.arrayBuffer()));
  } catch {
    throw new Error(`Could not read ${zipName}. Make sure it is a normal ZIP file.`);
  }
  const names = Object.keys(entries).filter((entry) => CONSOLE_ROM_PATTERN.test(entry) && entries[entry].length);
  if (names.length !== 1) throw new Error(`${zipName} must contain exactly one ROM file (found ${names.length}).`);
  return { rom: new Blob([entries[names[0]]]), romFileName: names[0].split(/[\\/]/).pop() };
}

/** FormData for POST /auth/tournaments (shared by single tournaments and series rounds). */
export async function buildTournamentForm({ name, game, libraryFile, durationHours, isPublic, seriesCode }) {
  let rom = await readTournamentLibraryFile(libraryFile);
  let romFileName = game.console_system ? (libraryFile.fileName || libraryFile.path.split(/[\\/]/).pop()) : game.file_name;
  if (game.console_system && /\.zip$/i.test(romFileName)) {
    ({ rom, romFileName } = await unpackConsoleRom(rom, romFileName));
  }
  const form = new FormData();
  form.append('name', name);
  form.append('rom_name', game.rom_name);
  form.append('duration_hours', String(Number(durationHours)));
  form.append('is_public', String(isPublic));
  if (seriesCode) form.append('series_code', seriesCode);
  form.append('rom_file', rom, romFileName);
  return form;
}

/**
 * Start playing a tournament (or series round): console ROMs load in the matching emulator, MAME
 * ROMs are cached first. Navigates to the solo room that records the score.
 */
export async function launchTournamentGame(tournament, navigate, onProgress, returnTo) {
  const code = tournament.code;
  const game = await apiFetch(`/auth/tournaments/${encodeURIComponent(code)}/game`);
  returnTo = returnTo || `/tournaments/${code}`;
  if (game.system) {
    sessionStorage.setItem('oldstylegaming:pendingLocalGame', JSON.stringify({
      id: game.id, title: game.title, fileName: game.file_name, system: game.system, roomSystem: game.system,
      source: 'tournament-console', tournamentCode: code, tournamentName: tournament.name,
    }));
    const consoleRoom = await apiFetch('/rooms/create', {
      method: 'POST', body: JSON.stringify({ system: game.system, hosting_mode: 'solo', party_max_players: 2 }),
    });
    const params = new URLSearchParams({ localGame: game.id, tournament: code, returnTo, mode: 'solo' });
    navigate(`/room/${consoleRoom.room_code}?${params.toString()}`);
    return;
  }
  await prepareTournamentMameFile(code, game.file_name, ({ loaded, total }) => {
    onProgress?.({ loaded, total, percent: total ? Math.round((loaded / total) * 100) : 0 });
  });
  sessionStorage.setItem('oldstylegaming:pendingLocalGame', JSON.stringify({
    id: game.id, title: game.title, fileName: game.file_name,
    tournamentHiTemplate: game.hi_template, tournamentSaveNamespace: game.save_namespace,
    system: 'arcade', roomSystem: 'arcade', source: 'tournament-mame',
    tournamentCode: code, tournamentName: tournament.name,
  }));
  const room = await apiFetch('/rooms/create', {
    method: 'POST', body: JSON.stringify({ system: 'arcade', hosting_mode: 'solo', party_max_players: 8 }),
  });
  const params = new URLSearchParams({ localGame: game.id, tournament: code, returnTo, mode: 'solo' });
  navigate(`/room/${room.room_code}?${params.toString()}`);
}
