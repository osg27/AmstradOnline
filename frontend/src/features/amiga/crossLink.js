// Cross Platform Link Play: an Amiga and an Atari ST linked by the same
// WebRTC serial channel as same-machine Link Play.
//
// Platform choice: the room's system is the host's computer. A guest joining a
// room whose game also exists for the other computer chooses one before the
// room connects (?play=amiga|atarist), then loads that computer's disk.
//
// Framing: the Amiga side exchanges full SERDAT words (data, an optional ninth
// bit, stop bit); Hatari carries plain bytes and does not model parity. An ST
// receiver therefore takes the low 8 bits (its launcher already does), and an
// Amiga receiver rebuilds each ST byte as the word its game expects. That
// framing is learned from the local Amiga's own transmissions (Stunt Car Racer:
// 9 bits, odd parity in bit 8, stop bit in bit 9); until the Amiga has sent
// anything, the ST's announced UCR (parity enable/even) is used, then 8N1.

export const LINK_SYSTEM_BY_PLATFORM = { amiga: 'amiga_link', atarist: 'atarist_link' };
export const PLATFORM_BY_LINK_SYSTEM = { amiga_link: 'amiga', atarist_link: 'atarist' };
export const LINK_PLATFORM_LABELS = { amiga: 'Amiga', atarist: 'Atari ST' };
export const CROSS_LINK_HELLO = 'link-platform';

// options: null while loading, else { [platform]: sharedGameId } for every
// computer this room's game can be played on.
export function resolveLinkPlay({ roomSystem, sharedGameId, playParam, options, isHost }) {
  const roomPlatform = PLATFORM_BY_LINK_SYSTEM[roomSystem] || null;
  if (!roomPlatform) {
    return { roomPlatform: null, localPlatform: null, system: roomSystem, sharedGameId, pending: false, crossAvailable: false, choices: [] };
  }
  const choices = options ? Object.keys(options) : [];
  const crossAvailable = choices.length > 1;
  const chosen = playParam && options?.[playParam] ? playParam : null;
  const pending = !isHost && Boolean(sharedGameId) && (options === null || (crossAvailable && !chosen));
  const localPlatform = chosen || roomPlatform;
  return {
    roomPlatform,
    localPlatform,
    system: LINK_SYSTEM_BY_PLATFORM[localPlatform],
    sharedGameId: pending ? null : (options?.[localPlatform] || sharedGameId),
    pending,
    crossAvailable,
    choices,
  };
}

export function linkOptionsFromGame(game, fallbackId, roomPlatform, allowAtariSt = true) {
  const options = {};
  if (game?.id && game.platform) options[game.platform] = game.id;
  for (const partner of game?.cross_platform || []) {
    if (partner?.id && LINK_SYSTEM_BY_PLATFORM[partner.platform] && !options[partner.platform]) options[partner.platform] = partner.id;
  }
  if (!allowAtariSt) delete options.atarist;
  if (!Object.keys(options).length && fallbackId && roomPlatform) options[roomPlatform] = fallbackId;
  return options;
}

// Bit that makes the total number of 1s in data + bit odd.
export function oddParityBit(byte) {
  let ones = 0;
  for (let bit = 0; bit < 8; bit += 1) ones += (byte >> bit) & 1;
  return ones % 2 === 0 ? 1 : 0;
}

export function createCrossLinkFraming() {
  const seen = { nine: 0, eight: 0, odd: 0, even: 0 };
  let stUcr = null;

  function observeAmigaTx(words) {
    for (const word of words) {
      if (word & 0x200) {
        seen.nine += 1;
        const ninth = (word >> 8) & 1;
        if (ninth === oddParityBit(word & 0xff)) seen.odd += 1;
        else seen.even += 1;
      } else if (word & 0x100) {
        seen.eight += 1;
      }
    }
  }

  function setRemoteUcr(ucr) {
    stUcr = Number.isInteger(ucr) && ucr >= 0 ? ucr : null;
  }

  function mode() {
    if (seen.nine || seen.eight) {
      if (seen.nine >= seen.eight) return { bits: 9, parity: seen.even > seen.odd ? 'even' : 'odd', source: 'amiga' };
      return { bits: 8, parity: 'none', source: 'amiga' };
    }
    if (stUcr !== null && (stUcr & 0x04)) return { bits: 9, parity: stUcr & 0x02 ? 'even' : 'odd', source: 'st-ucr' };
    return { bits: 8, parity: 'none', source: 'default' };
  }

  function toAmiga(bytes) {
    const current = mode();
    return Array.from(bytes, (value) => {
      const data = Number(value) & 0xff;
      if (current.bits === 8) return data | 0x100;
      const odd = oddParityBit(data);
      const ninth = current.parity === 'even' ? 1 - odd : odd;
      return data | (ninth << 8) | 0x200;
    });
  }

  return { observeAmigaTx, setRemoteUcr, mode, toAmiga };
}
