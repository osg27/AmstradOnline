import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { applyOperator, decodeVariable, evaluateGameOver } from './codec';
import { readBusBytes, translateRange, WINDOWS } from './translate';
import { romSha1Candidates, sha1Fallback, sha1Hex } from './sha1';
import { AutoScoreTracker } from './tracker';
import { combineTrackers } from './lifecycle';
import { readMegaDriveMemory, readMasterSystemMemory, readSnesMemory, readNesMemory } from '../retroachievements/memory';

const encoder = (text) => new TextEncoder().encode(text);
const v = (kind, size, endian = size === 1 ? '|' : '>') => ({ kind, size, endian });

describe('Stable-Retro variable encodings', () => {
  it('decodes unsigned integers in both byte orders and odd sizes', () => {
    expect(decodeVariable(Uint8Array.of(0x01, 0x02), v('u', 2, '>'))).toBe(0x0102);
    expect(decodeVariable(Uint8Array.of(0x01, 0x02), v('u', 2, '<'))).toBe(0x0201);
    expect(decodeVariable(Uint8Array.of(0x01, 0x02, 0x03), v('u', 3, '<'))).toBe(0x030201);
    expect(decodeVariable(Uint8Array.of(0xff, 0xff, 0xff, 0xff), v('u', 4, '>'))).toBe(4294967295);
    expect(decodeVariable(Uint8Array.of(0xfe), v('u', 1))).toBe(254);
  });
  it('decodes signed integers', () => {
    expect(decodeVariable(Uint8Array.of(0xff), v('i', 1))).toBe(-1);
    expect(decodeVariable(Uint8Array.of(0x7f), v('i', 1))).toBe(127);
    expect(decodeVariable(Uint8Array.of(0xff, 0xfe), v('i', 2, '>'))).toBe(-2);
    expect(decodeVariable(Uint8Array.of(0xfe, 0xff), v('i', 2, '<'))).toBe(-2);
  });
  it('decodes packed BCD (two digits per byte)', () => {
    expect(decodeVariable(Uint8Array.of(0x12, 0x34), v('d', 2, '>'))).toBe(1234);
    expect(decodeVariable(Uint8Array.of(0x34, 0x12), v('d', 2, '<'))).toBe(1234);
    expect(decodeVariable(Uint8Array.of(0x99, 0x99, 0x99, 0x99), v('d', 4, '>'))).toBe(99999999);
    expect(decodeVariable(Uint8Array.of(0x05), v('d', 1))).toBe(5);
  });
  it('decodes digit-per-byte values from the low nibble', () => {
    expect(decodeVariable(Uint8Array.of(0, 0, 1, 2, 3, 0), v('n', 6, '>'))).toBe(1230);
    expect(decodeVariable(Uint8Array.of(0, 3, 2, 1, 0, 0), v('n', 6, '<'))).toBe(1230);
    expect(decodeVariable(Uint8Array.of(0x10, 0x20, 0x31), v('n', 3, '>'))).toBe(1);
  });
  it('rejects invalid BCD digits and wrong lengths instead of guessing', () => {
    expect(decodeVariable(Uint8Array.of(0x1a), v('d', 1))).toBeNull();
    expect(decodeVariable(Uint8Array.of(0xa1), v('d', 1))).toBeNull();
    expect(decodeVariable(Uint8Array.of(0x0b), v('n', 1))).toBeNull();
    expect(decodeVariable(Uint8Array.of(1, 2, 3), v('u', 2, '>'))).toBeNull();
    expect(decodeVariable(null, v('u', 1))).toBeNull();
  });
  it('applies every game-over operator and any/all conditions', () => {
    const cases = [
      ['zero', 0, 0, true], ['zero', 1, 0, false], ['nonzero', 3, 0, true], ['positive', 1, 0, true],
      ['negative', -1, 0, true], ['negative', 255, 0, false], ['equal', 2, 2, true], ['not-equal', 2, 2, false],
      ['less-than', 1, 2, true], ['greater-than', 3, 2, true], ['less-or-equal', 2, 2, true], ['greater-or-equal', 1, 2, false],
    ];
    for (const [op, value, reference, expected] of cases) expect(applyOperator(op, value, reference), op).toBe(expected);
    expect(applyOperator('bogus', 1, 1)).toBeNull();
    const checks = [
      { variable: { name: 'lives' }, op: 'zero', reference: 0 },
      { variable: { name: 'gameover' }, op: 'nonzero', reference: 0 },
    ];
    const read = (values) => (variable) => values[variable.name];
    expect(evaluateGameOver({ condition: 'any', checks }, read({ lives: 0, gameover: 0 }))).toBe(true);
    expect(evaluateGameOver({ condition: 'all', checks }, read({ lives: 0, gameover: 0 }))).toBe(false);
    expect(evaluateGameOver({ condition: 'all', checks }, read({ lives: 0, gameover: 1 }))).toBe(true);
    expect(evaluateGameOver({ condition: 'any', checks }, read({ lives: null, gameover: 1 }))).toBeNull();
  });
});

describe('address translation', () => {
  const rawFrom = (memory) => (offset, length) => (offset + length <= memory.length ? memory.slice(offset, offset + length) : null);

  it('maps each system window and rejects addresses outside RAM', () => {
    expect(translateRange('nes', 0x0427, 1).offset).toBe(0x427);
    expect(translateRange('nes', 0x0800, 1)).toBeNull();
    expect(translateRange('snes', 0x7e0000, 2).offset).toBe(0);
    expect(translateRange('snes', 0x7fffff, 1).offset).toBe(0x1ffff);
    expect(translateRange('snes', 0x7ffffe, 4)).toBeNull();
    expect(translateRange('snes', 0x7dffff, 1)).toBeNull();
    expect(translateRange('mastersystem', 0xc000, 1).offset).toBe(0);
    expect(translateRange('mastersystem', 0xdfff, 2)).toBeNull();
    expect(translateRange('megadrive', 0xff0004, 4).offset).toBe(4);
    expect(translateRange('megadrive', 0xfeffff, 1)).toBeNull();
    expect(translateRange('c64', 0, 1)).toBeNull();
    expect(Object.keys(WINDOWS).sort()).toEqual(['megadrive', 'mastersystem', 'nes', 'snes'].sort());
  });

  it('reads SNES, SMS and NES RAM at the translated offset', () => {
    const memory = new Uint8Array(0x20000);
    memory.set([0xaa, 0xbb], 0x0104);
    expect([...readBusBytes('snes', rawFrom(memory), 0x7e0104, 2)]).toEqual([0xaa, 0xbb]);
    expect([...readBusBytes('mastersystem', rawFrom(memory), 0xc104, 2)]).toEqual([0xaa, 0xbb]);
    expect([...readBusBytes('nes', rawFrom(memory), 0x0104, 2)]).toEqual([0xaa, 0xbb]);
  });

  it('un-swaps Mega Drive word-swizzled work RAM so bytes come back in 68000 order', () => {
    // Genesis Plus GX stores 16-bit words natively: bus bytes 12 34 56 78 at $FF0010
    // sit in host memory as 34 12 78 56.
    const raw = new Uint8Array(0x10000);
    raw.set([0x34, 0x12, 0x78, 0x56], 0x10);
    expect([...readBusBytes('megadrive', rawFrom(raw), 0xff0010, 4)]).toEqual([0x12, 0x34, 0x56, 0x78]);
    // Odd start and odd length straddle pair boundaries.
    expect([...readBusBytes('megadrive', rawFrom(raw), 0xff0011, 3)]).toEqual([0x34, 0x56, 0x78]);
    expect([...readBusBytes('megadrive', rawFrom(raw), 0xff0013, 1)]).toEqual([0x78]);
    expect(decodeVariable(readBusBytes('megadrive', rawFrom(raw), 0xff0010, 4), v('d', 4, '>'))).toBe(12345678);
  });

  it('goes through the real memory readers for every system', () => {
    // Mega Drive: work RAM is read raw from the core heap, then un-swizzled.
    const md = { HEAPU8: new Uint8Array(0x30000), _ra_get_work_ram: () => 0x1000, _ra_get_save_ram: () => 0 };
    md.HEAPU8.set([0x34, 0x12], 0x1000 + 0x20);
    expect([...readBusBytes('megadrive', (o, l) => readMegaDriveMemory(md, o, l), 0xff0020, 2)]).toEqual([0x12, 0x34]);
    const sms = { HEAPU8: new Uint8Array(0x20000), _ra_get_work_ram: () => 0x1000, _ra_get_save_ram: () => 0 };
    sms.HEAPU8[0x1000 + 0x1e00] = 7;
    expect([...readBusBytes('mastersystem', (o, l) => readMasterSystemMemory(sms, o, l), 0xde00, 1)]).toEqual([7]);
    const snes = { HEAPU8: new Uint8Array(0x40000), _ra_memory_size: () => 0x20000, _ra_memory_data: (id) => (id === 2 ? 0x1000 : 0) };
    snes.HEAPU8[0x1000 + 0x9a2] = 9;
    expect([...readBusBytes('snes', (o, l) => readSnesMemory(snes, o, l), 0x7e09a2, 1)]).toEqual([9]);
    const nes = { HEAPU8: new Uint8Array(0x50000), _ra_memory_data: () => 0x1000, _ra_memory_size: () => 0x800,
      _ra_nes_pages: () => 0x4000, _ra_nes_unmapped: () => 0x5000 };
    nes.HEAPU8[0x1000 + 0x427] = 5;
    expect([...readBusBytes('nes', (o, l) => readNesMemory(nes, o, l), 0x0427, 1)]).toEqual([5]);
  });
});

describe('ROM matching', () => {
  it('computes SHA-1 identically with WebCrypto and the fallback', async () => {
    expect(await sha1Hex(encoder('abc'))).toBe('a9993e364706816aba3e25717850c26c9cd0d89d');
    expect(sha1Fallback(encoder('abc'))).toBe('a9993e364706816aba3e25717850c26c9cd0d89d');
    expect(sha1Fallback(new Uint8Array())).toBe('da39a3ee5e6b4b0d3255bfef95601890afd80709');
    const big = new Uint8Array(100000).map((_, index) => (index * 7) & 0xff);
    expect(sha1Fallback(big)).toBe(await sha1Hex(big));
  });
  it('hashes an NES ROM without its 16-byte header, as Stable-Retro does', async () => {
    const body = encoder('PRG');
    const rom = new Uint8Array([0x4e, 0x45, 0x53, 0x1a, ...new Uint8Array(12), ...body]);
    const hashes = await romSha1Candidates('nes', rom);
    expect(hashes[0]).toBe(await sha1Hex(body));
    expect(hashes).toHaveLength(2);
  });
  it('also tries a SNES ROM without a 512-byte copier header', async () => {
    const body = new Uint8Array(1024).fill(3);
    const headered = new Uint8Array([...new Uint8Array(512), ...body]);
    const hashes = await romSha1Candidates('snes', headered);
    expect(hashes).toContain(await sha1Hex(body));
    expect(hashes).toContain(await sha1Hex(headered));
    expect(await romSha1Candidates('megadrive', body)).toEqual([await sha1Hex(body)]);
  });
});

// A tiny fake game: score digits in a BCD word, lives in a byte.
function harness({ condition = 'any' } = {}) {
  const definition = {
    id: 'nes:Test', max_score: 99999999,
    score: { name: 'score', address: 0, endian: '>', kind: 'd', size: 4 },
    gameover: { condition, checks: [{ variable: { name: 'lives', address: 8, endian: '|', kind: 'i', size: 1 }, op: 'negative', reference: 0 }] },
  };
  const ram = new Uint8Array(16);
  const setScore = (value) => {
    const digits = String(value).padStart(8, '0');
    for (let i = 0; i < 4; i++) ram[i] = (Number(digits[i * 2]) << 4) | Number(digits[i * 2 + 1]);
  };
  const submissions = [];
  const states = [];
  const tracker = new AutoScoreTracker({
    definition, sampleInterval: 1, stableSamples: 3,
    readBytes: (variable) => ram.slice(variable.address, variable.address + variable.size),
    submit: (run) => submissions.push(run),
    onChange: (state) => states.push(state.state),
  });
  const run = (frames = 1) => { for (let i = 0; i < frames; i++) tracker.frame(); };
  return { ram, setScore, tracker, run, submissions, states, setLives: (n) => { ram[8] = n & 0xff; } };
}

describe('run attribution', () => {
  it('checkpoints an improved score during a long run so leaving early keeps it', () => {
    const game = harness();
    game.setScore(0); game.setLives(3); game.run(2);
    game.setScore(1700); game.run(500);
    expect(game.submissions).toEqual([]);
    game.run(200);
    expect(game.submissions).toHaveLength(1);
    expect(game.submissions[0]).toMatchObject({ score: 1700, started_at_zero: true });
    game.run(1000);
    expect(game.submissions).toHaveLength(1);
    game.setScore(2500); game.run(1000);
    expect(game.submissions).toHaveLength(2);
  });

  it('ignores stale memory until a game starts at score zero', () => {
    const game = harness();
    game.setScore(450000); game.setLives(3);
    game.run(5);
    expect(game.tracker.state).toBe('waiting');
    game.setLives(0xff); game.run(5);
    expect(game.tracker.state).toBe('waiting');
    game.setScore(450000); game.setLives(0xff); game.run(5);
    expect(game.submissions).toEqual([]);
  });

  it('submits the final score once game over is confirmed and stable', () => {
    const game = harness();
    game.setScore(0); game.setLives(3); game.run(2);
    expect(game.tracker.state).toBe('running');
    game.setScore(1500); game.run(10);
    game.setScore(23400); game.run(10);
    game.setLives(0xff); game.run(1);
    expect(game.tracker.state).toBe('running');
    game.run(1);
    expect(game.tracker.state).toBe('ended');
    expect(game.submissions).toEqual([]);
    game.run(5);
    expect(game.submissions).toHaveLength(1);
    expect(game.submissions[0]).toMatchObject({ score: 23400, started_at_zero: true });
    expect(game.submissions[0].run_frames).toBeGreaterThanOrEqual(20);
    game.run(20);
    expect(game.submissions).toHaveLength(1);
  });

  it('submits when the game wipes its memory right after game over', () => {
    const game = harness();
    game.setScore(0); game.setLives(3); game.run(2);
    game.setScore(8800); game.run(5);
    game.setLives(0xff); game.run(2);
    game.setScore(0); game.setLives(3); game.run(1);
    expect(game.submissions.map((item) => item.score)).toEqual([8800]);
  });

  it('submits a finished score when the emulator is reset or closed', () => {
    const game = harness();
    game.setScore(0); game.setLives(3); game.run(2);
    game.setScore(700); game.run(3);
    game.setLives(0xff); game.run(2);
    game.tracker.reset();
    expect(game.submissions.map((item) => item.score)).toEqual([700]);
    expect(game.tracker.state).toBe('waiting');
  });

  it('discards a run in progress on reset, and never re-arms from leftover score', () => {
    const game = harness();
    game.setScore(0); game.setLives(3); game.run(2);
    game.setScore(900); game.run(3);
    game.tracker.reset();
    expect(game.submissions).toEqual([]);
    game.run(10);
    expect(game.tracker.state).toBe('waiting');
  });

  it('invalidates a run when the score goes down (state load, rewind, memory wipe)', () => {
    const game = harness();
    game.setScore(0); game.setLives(3); game.run(2);
    game.setScore(5000); game.run(3);
    game.setScore(1200); game.run(2);
    expect(game.tracker.state).toBe('waiting');
    game.setLives(0xff); game.run(20);
    expect(game.submissions).toEqual([]);
  });

  it('keeps the same run when the player continues after game over, and submits the better score', () => {
    const game = harness();
    game.setScore(0); game.setLives(3); game.run(2);
    game.setScore(300); game.run(2);
    game.setLives(0xff); game.run(3);
    game.setLives(2); game.run(1);
    expect(game.submissions.map((item) => item.score)).toEqual([300]);
    expect(game.tracker.state).toBe('running');
    game.setScore(900); game.run(2);
    game.setLives(0xff); game.run(10);
    expect(game.submissions.map((item) => item.score)).toEqual([300, 900]);
  });

  it('locks out the session after cheats or state loads', () => {
    const game = harness();
    game.setScore(0); game.setLives(3); game.run(2);
    game.setScore(100); game.run(2);
    game.tracker.invalidate('loadState used', { permanent: true });
    game.setScore(0); game.setLives(3); game.run(5);
    expect(game.tracker.state).toBe('waiting');
    game.setScore(400); game.setLives(0xff); game.run(10);
    expect(game.submissions).toEqual([]);
  });

  it('does not submit zero scores or unreadable memory', () => {
    const game = harness();
    game.setScore(0); game.setLives(3); game.run(2);
    game.setLives(0xff); game.run(10);
    expect(game.submissions).toEqual([]);
    game.ram[0] = 0xff; // invalid BCD
    game.setLives(3); game.run(5);
    expect(game.submissions).toEqual([]);
  });

  it('honours all-conditions game over', () => {
    const game = harness({ condition: 'all' });
    game.setScore(0); game.setLives(3); game.run(2);
    game.setScore(10); game.setLives(0xff); game.run(10);
    expect(game.submissions.map((item) => item.score)).toEqual([10]);
  });
});

describe('launcher lifecycle sharing', () => {
  it('forwards every call to each tracker and tolerates missing ones', () => {
    const calls = [];
    const make = (name) => Object.fromEntries(['romLoaded', 'started', 'reset', 'stop', 'frame', 'tainted'].map((method) => [method, (...args) => calls.push([name, method, ...args])]));
    const combined = combineTrackers(make('ra'), null, make('auto'));
    combined.romLoaded('rom'); combined.frame(); combined.stop('why');
    expect(calls).toEqual([
      ['ra', 'romLoaded', 'rom'], ['auto', 'romLoaded', 'rom'],
      ['ra', 'frame'], ['auto', 'frame'],
      ['ra', 'stop', 'why'], ['auto', 'stop', 'why'],
    ]);
    expect(() => combineTrackers(undefined, make('only')).reset()).not.toThrow();
  });
});

describe('imported definitions', () => {
  const file = fileURLToPath(new URL('../../../../backend/app/data/auto_scores/definitions.json', import.meta.url));
  const { definitions } = JSON.parse(readFileSync(file, 'utf8'));

  it('can be read through the real translation and decoding for every imported variable', () => {
    expect(definitions.length).toBeGreaterThan(600);
    const kinds = new Set();
    for (const definition of definitions) {
      const variables = [definition.score, ...definition.gameover.checks.map((check) => check.variable)];
      for (const variable of variables) {
        kinds.add(`${variable.endian}${variable.kind}`);
        const bytes = readBusBytes(definition.system, (offset, length) => new Uint8Array(length), variable.address, variable.size);
        expect(bytes, `${definition.id}:${variable.name}`).not.toBeNull();
        expect(decodeVariable(bytes, variable) ?? 0, definition.id).not.toBeNaN();
      }
      const maxDecoded = (() => {
        const variable = definition.score;
        if (variable.kind === 'd') return decodeVariable(new Uint8Array(variable.size).fill(0x99), variable);
        if (variable.kind === 'n') return decodeVariable(new Uint8Array(variable.size).fill(9), variable);
        const top = new Uint8Array(variable.size).fill(0xff);
        if (variable.kind === 'i') top[variable.endian === '<' ? variable.size - 1 : 0] = 0x7f;
        return decodeVariable(top, { ...variable, kind: variable.kind === 'i' ? 'i' : 'u' });
      })();
      expect(maxDecoded).toBe(definition.max_score / (definition.multiplier || 1));
    }
    // Every encoding family found in the dataset is exercised above.
    for (const kind of ['>d', '>n', '<n', '|u', '|i', '>u', '<u']) expect(kinds.has(kind), kind).toBe(true);
  });
});

describe('regional title aliases', () => {
  it('treats Bare Knuckle II as Streets Of Rage 2 on Mega Drive only', async () => {
    const { likelyHasAutoScoreboard, sameScoreboardGame } = await import('./libraryMatch');
    expect(likelyHasAutoScoreboard('megadrive', 'Bare Knuckle II - Shitou Heno Requiem ~ Streets of Rage II')).toBe(true);
    expect(likelyHasAutoScoreboard('megadrive', 'Bare Knuckle II (Japan)')).toBe(true);
    expect(sameScoreboardGame('megadrive', 'Bare Knuckle II (Japan)', 'Streets Of Rage 2')).toBe(true);
    expect(likelyHasAutoScoreboard('mastersystem', 'Bare Knuckle II (Japan)')).toBe(false);
  });
});
