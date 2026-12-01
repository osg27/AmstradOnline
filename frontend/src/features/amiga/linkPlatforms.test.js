import { describe, expect, it } from 'vitest';
import { LINK_PLATFORMS, linkPlatform, linkSystemFor, visibleLinkGames } from './linkPlatforms';

describe('Link Play platforms', () => {
  it('maps catalogue platforms to their room systems', () => {
    expect(linkSystemFor('amiga')).toBe('amiga_link');
    expect(linkSystemFor('atarist')).toBe('atarist_link');
    expect(linkSystemFor('unknown')).toBe('amiga_link');
  });

  it('treats games without a platform as existing Amiga games', () => {
    expect(linkPlatform({ id: 'a' })).toBe('amiga');
    expect(linkPlatform({ platform: 'atarist' })).toBe('atarist');
    expect(LINK_PLATFORMS.atarist.experimental).toBe(true);
  });

  it('hides Atari ST games when the experimental feature is switched off', () => {
    const games = [{ id: 'a' }, { id: 'b', platform: 'atarist' }];
    expect(visibleLinkGames(games, true)).toHaveLength(2);
    expect(visibleLinkGames(games, false)).toEqual([{ id: 'a' }]);
  });
});
