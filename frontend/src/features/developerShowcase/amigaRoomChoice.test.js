import { describe, it, expect } from 'vitest';
import { pickAmigaRoom } from './amigaRoomChoice';

describe('Amiga demo room follows the Kickstart saved on the profile', () => {
  it('prefers the A500 Kickstart, falls back to a saved A1200, else lets the URL source fill in', () => {
    expect(pickAmigaRoom({ hasA500: true, hasA1200: true })).toBe('amiga');
    expect(pickAmigaRoom({ hasA500: true, hasA1200: false })).toBe('amiga');
    expect(pickAmigaRoom({ hasA500: false, hasA1200: true })).toBe('amiga_aga');
    expect(pickAmigaRoom({ hasA500: false, hasA1200: false })).toBe('amiga');
  });
});
