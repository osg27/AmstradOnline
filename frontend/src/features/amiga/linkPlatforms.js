// Link Play platforms. Atari ST Link Play is experimental and can be hidden
// with VITE_ATARIST_LINK_ENABLED=0 at build time (the backend's
// ATARIST_LINK_ENABLED=0 blocks the rooms themselves).
export const ATARIST_LINK_ENABLED = import.meta.env?.VITE_ATARIST_LINK_ENABLED !== '0';

export const LINK_PLATFORMS = {
  amiga: { system: 'amiga_link', label: 'Amiga', format: 'AMIGA · ADF', accept: '.adf', fileLabel: 'ADF disk', hint: 'Upload a standard 880 KB ADF. Kickstart ROMs and WHDLoad archives are not accepted.' },
  atarist: { system: 'atarist_link', label: 'Atari ST', format: 'ATARI ST · EXPERIMENTAL', accept: '.st,.msa', fileLabel: 'Atari ST disk (.st or .msa)', hint: 'Upload an Atari ST floppy image (.st or .msa). Atari ST Link Play is experimental.', experimental: true },
};

export function linkPlatform(game) {
  return LINK_PLATFORMS[game?.platform] ? game.platform : 'amiga';
}

export function linkSystemFor(platform) {
  return (LINK_PLATFORMS[platform] || LINK_PLATFORMS.amiga).system;
}

export function visibleLinkGames(games, enabled = ATARIST_LINK_ENABLED) {
  return games.filter((game) => enabled || linkPlatform(game) !== 'atarist');
}
