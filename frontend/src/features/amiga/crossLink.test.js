import { describe, expect, it } from 'vitest';
import { createCrossLinkFraming, linkOptionsFromGame, oddParityBit, resolveLinkPlay } from './crossLink';

// Real SERDAT words from Stunt Car Racer (Amiga) in
// tests/amiga-link/evidence/stuntcar-after-9bit-fix.json: preamble, then the
// packet bytes, each with odd parity in bit 8 and the stop bit in bit 9.
const STUNT_CAR_WORDS = [0x280, 0x312, 0x356, 0x234, 0x300, 0x240, 0x2e3, 0x347, 0x2c7, 0x3aa, 0x38e];

describe('Cross Platform Link Play framing', () => {
  it('computes the parity bit that makes the 9-bit total odd', () => {
    expect(oddParityBit(0x80)).toBe(0);
    expect(oddParityBit(0x12)).toBe(1);
    expect(oddParityBit(0x00)).toBe(1);
    STUNT_CAR_WORDS.forEach((word) => expect((word >> 8) & 1).toBe(oddParityBit(word & 0xff)));
  });

  it('rebuilds ST bytes exactly as the Amiga game sent them once its framing is learned', () => {
    const framing = createCrossLinkFraming();
    framing.observeAmigaTx(STUNT_CAR_WORDS);
    expect(framing.mode()).toEqual({ bits: 9, parity: 'odd', source: 'amiga' });
    expect(framing.toAmiga(STUNT_CAR_WORDS.map((word) => word & 0xff))).toEqual(STUNT_CAR_WORDS);
  });

  it('uses plain 8N1 for 8-bit Amiga programs', () => {
    const framing = createCrossLinkFraming();
    framing.observeAmigaTx([0x100, 0x102, 0x1ff]);
    expect(framing.mode().bits).toBe(8);
    expect(framing.toAmiga([0x00, 0x41])).toEqual([0x100, 0x141]);
  });

  it('falls back to the ST UCR before the Amiga has transmitted', () => {
    const framing = createCrossLinkFraming();
    expect(framing.mode()).toEqual({ bits: 8, parity: 'none', source: 'default' });
    framing.setRemoteUcr(0x8c); // /16, 8 bits, 1 stop, parity enabled, odd
    expect(framing.mode()).toEqual({ bits: 9, parity: 'odd', source: 'st-ucr' });
    framing.setRemoteUcr(0x8e); // even parity
    expect(framing.toAmiga([0x12])).toEqual([0x212]);
    framing.setRemoteUcr(0x88); // no parity
    expect(framing.mode().bits).toBe(8);
  });
});

describe('Cross Platform Link Play platform choice', () => {
  const both = { amiga: 'a'.repeat(32), atarist: 'b'.repeat(32) };

  it('asks a guest to choose a computer when the game exists for both', () => {
    const waiting = resolveLinkPlay({ roomSystem: 'amiga_link', sharedGameId: both.amiga, playParam: null, options: both, isHost: false });
    expect(waiting).toMatchObject({ pending: true, crossAvailable: true, sharedGameId: null, system: 'amiga_link' });
    const st = resolveLinkPlay({ roomSystem: 'amiga_link', sharedGameId: both.amiga, playParam: 'atarist', options: both, isHost: false });
    expect(st).toMatchObject({ pending: false, localPlatform: 'atarist', system: 'atarist_link', sharedGameId: both.atarist, roomPlatform: 'amiga' });
  });

  it('keeps the host and single-platform rooms on the room computer without asking', () => {
    expect(resolveLinkPlay({ roomSystem: 'atarist_link', sharedGameId: both.atarist, playParam: null, options: both, isHost: true }))
      .toMatchObject({ pending: false, localPlatform: 'atarist', sharedGameId: both.atarist });
    expect(resolveLinkPlay({ roomSystem: 'amiga_link', sharedGameId: both.amiga, playParam: 'atarist', options: { amiga: both.amiga }, isHost: false }))
      .toMatchObject({ pending: false, localPlatform: 'amiga', system: 'amiga_link' });
  });

  it('waits for the game details before a guest connects, and ignores non-link rooms', () => {
    expect(resolveLinkPlay({ roomSystem: 'amiga_link', sharedGameId: both.amiga, playParam: null, options: null, isHost: false }).pending).toBe(true);
    expect(resolveLinkPlay({ roomSystem: 'amiga_link', sharedGameId: null, playParam: null, options: null, isHost: false }).pending).toBe(false);
    expect(resolveLinkPlay({ roomSystem: 'atarist', sharedGameId: null, playParam: 'amiga', options: null, isHost: false }))
      .toMatchObject({ roomPlatform: null, system: 'atarist', pending: false });
  });

  it('builds the choices from the catalogue entry and its partners', () => {
    const game = { id: both.amiga, platform: 'amiga', cross_platform: [{ id: both.atarist, platform: 'atarist' }] };
    expect(linkOptionsFromGame(game, both.amiga, 'amiga')).toEqual(both);
    expect(linkOptionsFromGame(game, both.amiga, 'amiga', false)).toEqual({ amiga: both.amiga });
    expect(linkOptionsFromGame(null, both.amiga, 'amiga')).toEqual({ amiga: both.amiga });
  });
});
