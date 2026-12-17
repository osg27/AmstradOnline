import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';

// Guards the "never persist decrypted game data" rule for the protected-play modules.
describe('protected play never persists game data', () => {
  for (const file of ['securePlay.js', 'protectedCrypto.js']) {
    it(`${file} touches no browser storage or object URLs`, () => {
      const source = readFileSync(new URL(`./${file}`, import.meta.url), 'utf8')
        .replace(/\/\/.*$/gm, '');
      for (const forbidden of ['indexedDB', 'caches.', 'localStorage.setItem', 'createObjectURL', 'FileReader', 'showSaveFilePicker']) {
        expect(source).not.toContain(forbidden);
      }
    });
  }
  it('securePlay only writes launch metadata (no bytes) to sessionStorage', () => {
    const source = readFileSync(new URL('./securePlay.js', import.meta.url), 'utf8').replace(/\/\/.*$/gm, '');
    expect(source.match(/sessionStorage/g)).toHaveLength(1);
    expect(source).toMatch(/sessionStorage\.setItem\('oldstylegaming:pendingLocalGame'/);
    expect(source).not.toMatch(/sessionStorage\.setItem\([^)]*bytes/);
  });
  it('the demo clock waits for the launcher ready signal, not merely a canvas', () => {
    const room = readFileSync(new URL('../../pages/RoomPage.jsx', import.meta.url), 'utf8');
    const flow = room.slice(room.indexOf('async function loadProtectedShowcaseGame'));
    expect(flow.indexOf('await emulatorRunning')).toBeGreaterThan(0);
    expect(flow.indexOf('await emulatorRunning')).toBeLessThan(flow.indexOf('reportProtectedLoaded(grant.session_id)'));
    expect(room).toContain("requirement !== 'ready'");
  });
  it('the protected launch path in RoomPage blocks loading, swapping and recording', () => {
    const room = readFileSync(new URL('../../pages/RoomPage.jsx', import.meta.url), 'utf8');
    expect(room).toContain("if (!canControlLocalEmulator || protectedLaunch) return;");
    expect(room).toContain('protectedLaunch || (!isAmigaFamily');
    expect(room).toContain('GAME_RECORDING_ENABLED && !protectedLaunch');
  });
});
