import { describe, expect, it } from 'vitest';
import { arcadeRomKey, arcadeSampleCandidates } from './sampleLookup';

describe('arcade sample lookup', () => {
  it('finds the exact set a game needs, including shared sets the old name matching missed', () => {
    expect(arcadeSampleCandidates('polepos2.zip')[0]).toBe('polepos');
    expect(arcadeSampleCandidates('radarscp.zip')[0]).toBe('dkong');
    expect(arcadeSampleCandidates('nrallyx.zip')[0]).toBe('rallyx');
    expect(arcadeSampleCandidates('C:\\Roms\\Polepos2.ZIP')[0]).toBe('polepos');
  });

  it('falls back to the parent set after the primary one, like the core does', () => {
    expect(arcadeSampleCandidates('battles.zip')).toEqual(['battles', 'xevious']);
  });

  it('returns nothing for games that use no samples or are unknown', () => {
    expect(arcadeSampleCandidates('pacman.zip')).toEqual([]);
    expect(arcadeSampleCandidates('')).toEqual([]);
    expect(arcadeRomKey('Some Game.7z')).toBe('some game');
  });
});
