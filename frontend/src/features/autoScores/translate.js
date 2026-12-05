// Stable-Retro addresses are bus addresses; our existing memory readers
// (features/retroachievements/memory.js) take offsets into each emulator's RAM.
//   NES           CPU address 0x0000-0x07FF, read directly (FCEUmm Page[] mapping).
//   SNES          0x7E0000-0x7FFFFF -> WRAM offset 0x00000-0x1FFFF.
//   Mega Drive    0xFF0000-0xFFFFFF -> work RAM offset, then each byte pair is
//                 swapped: Genesis Plus GX keeps work RAM as host 16-bit words, so
//                 the 68000 byte at even offset N lives at raw index N^1.
//   Master System 0xC000-0xDFFF -> Z80 RAM offset 0x0000-0x1FFF.
export const WINDOWS = {
  nes: { base: 0x0000, size: 0x0800, swapPairs: false },
  snes: { base: 0x7e0000, size: 0x20000, swapPairs: false },
  megadrive: { base: 0xff0000, size: 0x10000, swapPairs: true },
  mastersystem: { base: 0xc000, size: 0x2000, swapPairs: false },
};

export function translateRange(system, address, size) {
  const window = WINDOWS[system];
  if (!window || !Number.isInteger(address) || !Number.isInteger(size) || size < 1) return null;
  const offset = address - window.base;
  if (offset < 0 || offset + size > window.size) return null;
  return { offset, size, swapPairs: window.swapPairs };
}

// rawRead(offset, length) -> Uint8Array | null, in the reader's own layout.
// Returns the `size` bytes starting at bus `address`, in ascending bus order.
export function readBusBytes(system, rawRead, address, size) {
  const range = translateRange(system, address, size);
  if (!range) return null;
  if (!range.swapPairs) {
    const raw = rawRead(range.offset, range.size);
    return raw && raw.length === range.size ? raw : null;
  }
  const start = range.offset & ~1;
  const end = ((range.offset + range.size - 1) | 1) + 1;
  const raw = rawRead(start, end - start);
  if (!raw || raw.length !== end - start) return null;
  const bytes = new Uint8Array(range.size);
  for (let index = 0; index < range.size; index++) bytes[index] = raw[((range.offset + index) ^ 1) - start];
  return bytes;
}
