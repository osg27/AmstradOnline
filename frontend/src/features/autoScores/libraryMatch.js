import titles from './supportedTitles.json';
import aliases from './titleAliases.json';

const ROMAN = { ii: '2', iii: '3', iv: '4', v: '5', vi: '6', vii: '7', viii: '8', ix: '9', x: '10' };

// Loose title key: library names ("Gradius III (USA)") and Stable-Retro names
// ("Gradius III") should meet. Library support is an estimate from the title only;
// the room confirms it from the ROM hash once the game starts.
export function titleKey(title) {
  return String(title || '')
    .trim()
    // Room titles read "<file>.md from <library name>": keep the file name.
    .replace(/^(.*?\.(?:nes|sfc|smc|md|gen|smd|bin|sms|zip|7z))\s+from\s+.*$/i, '$1')
    .replace(/\.(?:nes|sfc|smc|md|gen|smd|bin|sms|zip|7z)$/i, '')
    .toLowerCase()
    .replace(/\([^)]*\)|\[[^\]]*\]/g, ' ')
    .replace(/&/g, ' and ')
    .replace(/[^a-z0-9]+/g, ' ')
    .trim()
    .split(' ')
    .map((word) => ROMAN[word] || word)
    .filter((word) => word !== 'the')
    .join('');
}

const index = Object.fromEntries(Object.entries(titles).map(([system, list]) => [system, new Set(list.map(titleKey))]));

const aliasKeys = Object.fromEntries(Object.entries(aliases).map(([system, byTitle]) => [
  system, Object.entries(byTitle).flatMap(([title, names]) => names.map((name) => [titleKey(name), titleKey(title)])),
]));

// Another name for the same game: regional titles match as a prefix ("Bare Knuckle II - ...").
function canonicalKey(system, title) {
  const key = titleKey(title);
  if (index[system]?.has(key)) return key;
  const hit = (aliasKeys[system] || []).find(([aliasKey]) => aliasKey && key.startsWith(aliasKey));
  return hit ? hit[1] : key;
}

export function likelyHasAutoScoreboard(system, title) {
  return Boolean(index[system]?.has(canonicalKey(system, title)));
}

/** True when a library title is the scoreboard game, under its own name or an alias. */
export function sameScoreboardGame(system, libraryTitle, scoreboardTitle) {
  return canonicalKey(system, libraryTitle) === titleKey(scoreboardTitle);
}
