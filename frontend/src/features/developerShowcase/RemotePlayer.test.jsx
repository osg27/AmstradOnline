import { describe, it, expect, vi } from 'vitest';
vi.mock('../../api/client', () => ({ API_BASE_URL: '', apiFetch: vi.fn() }));
import { readFileSync } from 'node:fs';
import { retroKey } from './RemotePlayer';

describe('protected remote player', () => {
  it('maps browser physical keys to libretro keyboard codes', () => {
    expect(retroKey('KeyA')).toBe(97);
    expect(retroKey('Digit3')).toBe(51);
    expect(retroKey('F12')).toBe(293);
    expect(retroKey('ArrowLeft')).toBe(276);
    expect(retroKey('Unknown')).toBe(0);
  });
  it('has a media-only player without an emulator or content loading interface', () => {
    const source = readFileSync(new URL('./RemotePlayer.jsx', import.meta.url), 'utf8');
    expect(source).toContain("direction: 'recvonly'");
    expect(source).toContain("state?.status === 'expired'");
    expect(source).not.toMatch(/iframe|arrayBuffer|unzip|loadRom|emulator_start|\.wasm|\.slave|\/assets\//i);
    expect(source).toContain('bufferedAmount < 4096');
  });
});
