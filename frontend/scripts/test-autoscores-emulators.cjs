// Runs the real Genesis Plus GX core (public/megadrive/genplus.wasm) headlessly with two
// tiny hand-assembled ROMs. They write known bytes to RAM; the test then reads them back
// through the same memory readers and address translation the site uses.
// Entirely offline. No commercial ROMs are involved.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { pathToFileURL } = require('node:url');

const root = path.resolve(__dirname, '..');
const load = (relative) => import(pathToFileURL(path.join(root, relative)).href);

async function boot(system, rom) {
  // The package is "type": "module", so evaluate the CommonJS-style Emscripten file ourselves.
  const file = path.join(root, 'public/megadrive/genplus.js');
  const context = vm.createContext({ module: { exports: {} }, exports: {}, require, __dirname: path.dirname(file), __filename: file,
    process, console, TextDecoder, TextEncoder, setTimeout, clearTimeout, performance, WebAssembly, URL });
  vm.runInContext(fs.readFileSync(file, 'utf8'), context);
  const factory = context.module.exports;
  const gens = await factory({ locateFile: (file) => path.join(root, 'public/megadrive', file), print() {}, printErr() {} });
  gens._init();
  gens._set_system(system);
  const buffer = new Uint8Array(gens.HEAPU8.buffer, gens._get_rom_buffer_ref(rom.length), rom.length);
  buffer.set(rom);
  gens._start();
  for (let frame = 0; frame < 20; frame++) gens._tick();
  return gens;
}

function megaDriveRom() {
  const rom = new Uint8Array(0x20000);
  const view = new DataView(rom.buffer);
  view.setUint32(0, 0x00fffe00); // initial stack pointer
  view.setUint32(4, 0x200); // reset vector
  rom.set(new TextEncoder().encode('SEGA MEGA DRIVE '), 0x100);
  const code = [
    0x23, 0xfc, 0x12, 0x34, 0x56, 0x78, 0x00, 0xff, 0x00, 0x10, // move.l #$12345678,$FF0010
    0x33, 0xfc, 0xab, 0xcd, 0x00, 0xff, 0x00, 0x20,             // move.w #$ABCD,$FF0020
    0x13, 0xfc, 0x00, 0x5a, 0x00, 0xff, 0x00, 0x31,             // move.b #$5A,$FF0031 (odd address)
    0x60, 0xfe,                                                 // bra.s *
  ];
  rom.set(code, 0x200);
  return rom;
}

function masterSystemRom() {
  const rom = new Uint8Array(0x8000);
  rom.set([
    0xf3,                   // di
    0x31, 0xf0, 0xdf,       // ld sp,$DFF0
    0x3e, 0x12, 0x32, 0x10, 0xc0, // ld a,$12 ; ld ($C010),a
    0x3e, 0x34, 0x32, 0x11, 0xc0, // ld a,$34 ; ld ($C011),a
    0x18, 0xfe,             // jr *
  ], 0);
  rom.set(new TextEncoder().encode('TMR SEGA'), 0x7ff0);
  return rom;
}

test('Mega Drive RAM is word-swapped in the core and the translation restores 68000 byte order', async () => {
  const { readMegaDriveMemory } = await load('src/features/retroachievements/memory.js');
  const { readBusBytes } = await load('src/features/autoScores/translate.js');
  const { decodeVariable } = await load('src/features/autoScores/codec.js');
  const gens = await boot(0, megaDriveRom());
  const raw = (offset, length) => readMegaDriveMemory(gens, offset, length);

  // The core really stores 16-bit words natively: the 68000 wrote 12 34 56 78 but the
  // host memory holds 34 12 78 56. This is what makes un-swapping necessary.
  assert.deepEqual([...raw(0x10, 4)], [0x34, 0x12, 0x78, 0x56]);
  assert.deepEqual([...raw(0x20, 2)], [0xcd, 0xab]);

  const bus = (address, size) => [...readBusBytes('megadrive', raw, address, size)];
  assert.deepEqual(bus(0xff0010, 4), [0x12, 0x34, 0x56, 0x78]);
  assert.deepEqual(bus(0xff0020, 2), [0xab, 0xcd]);
  assert.deepEqual(bus(0xff0031, 1), [0x5a]); // odd byte lands at raw index 0x30
  assert.deepEqual(bus(0xff0011, 3), [0x34, 0x56, 0x78]);
  assert.equal(decodeVariable(readBusBytes('megadrive', raw, 0xff0010, 4), { kind: 'd', size: 4, endian: '>' }), 12345678);
  assert.equal(decodeVariable(readBusBytes('megadrive', raw, 0xff0010, 4), { kind: 'u', size: 4, endian: '>' }), 0x12345678);
  assert.equal(decodeVariable(readBusBytes('megadrive', raw, 0xff0020, 2), { kind: 'u', size: 2, endian: '<' }), 0xcdab);
});

test('Master System RAM needs no swapping: 0xC000 maps to offset 0', async () => {
  const { readMasterSystemMemory } = await load('src/features/retroachievements/memory.js');
  const { readBusBytes } = await load('src/features/autoScores/translate.js');
  const gens = await boot(1, masterSystemRom());
  const raw = (offset, length) => readMasterSystemMemory(gens, offset, length);
  assert.deepEqual([...readBusBytes('mastersystem', raw, 0xc010, 2)], [0x12, 0x34]);
  assert.deepEqual([...raw(0x10, 2)], [0x12, 0x34]);
});
