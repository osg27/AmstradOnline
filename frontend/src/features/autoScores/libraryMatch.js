import titles from './supportedTitles.json';

const ROMAN = { ii: '2', iii: '3', iv: '4', v: '5', vi: '6', vii: '7', viii: '8', ix: '9', x: '10' };

// Loose title key: library names ("Gradius III (USA)") and Stable-Retro names
// ("Gradius III") should meet. Library support is an estimate from the title only;
// the room confirms it from the ROM hash once the game starts.
export function titleKey(title) {
  return String(title || '')
    .trim()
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

export function likelyHasAutoScoreboard(system, title) {
  return Boolean(index[system]?.has(titleKey(title)));
}
