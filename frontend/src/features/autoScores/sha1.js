// SHA-1 of ROM bytes, matching Stable-Retro's rom.sha. WebCrypto where available,
// with a small fallback so plain-HTTP development servers still work.
export function sha1Fallback(bytes) {
  const words = new Uint32Array(80);
  let h0 = 0x67452301, h1 = 0xefcdab89, h2 = 0x98badcfe, h3 = 0x10325476, h4 = 0xc3d2e1f0;
  const total = bytes.length;
  const padded = new Uint8Array(((total + 9 + 63) >> 6) << 6);
  padded.set(bytes);
  padded[total] = 0x80;
  const view = new DataView(padded.buffer);
  view.setUint32(padded.length - 8, Math.floor(total / 0x20000000));
  view.setUint32(padded.length - 4, (total << 3) >>> 0);
  const rotl = (value, bits) => ((value << bits) | (value >>> (32 - bits))) >>> 0;
  for (let block = 0; block < padded.length; block += 64) {
    for (let i = 0; i < 16; i++) words[i] = view.getUint32(block + i * 4);
    for (let i = 16; i < 80; i++) words[i] = rotl(words[i - 3] ^ words[i - 8] ^ words[i - 14] ^ words[i - 16], 1);
    let a = h0, b = h1, c = h2, d = h3, e = h4;
    for (let i = 0; i < 80; i++) {
      let f, k;
      if (i < 20) { f = (b & c) | (~b & d); k = 0x5a827999; }
      else if (i < 40) { f = b ^ c ^ d; k = 0x6ed9eba1; }
      else if (i < 60) { f = (b & c) | (b & d) | (c & d); k = 0x8f1bbcdc; }
      else { f = b ^ c ^ d; k = 0xca62c1d6; }
      const temp = (rotl(a, 5) + (f >>> 0) + e + k + words[i]) >>> 0;
      e = d; d = c; c = rotl(b, 30); b = a; a = temp;
    }
    h0 = (h0 + a) >>> 0; h1 = (h1 + b) >>> 0; h2 = (h2 + c) >>> 0; h3 = (h3 + d) >>> 0; h4 = (h4 + e) >>> 0;
  }
  return [h0, h1, h2, h3, h4].map((value) => value.toString(16).padStart(8, '0')).join('');
}

export async function sha1Hex(bytes) {
  const subtle = globalThis.crypto?.subtle;
  if (subtle) {
    try {
      const digest = await subtle.digest('SHA-1', bytes);
      return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('');
    } catch { /* fall through to the pure JS version */ }
  }
  return sha1Fallback(bytes);
}

// Stable-Retro hashes an .nes body without its 16-byte iNES header, and every
// other format as the raw file. Offer both the file as supplied and the
// headerless forms so copier-headered SNES files still match.
export async function romSha1Candidates(system, input) {
  const bytes = input instanceof Uint8Array ? input : new Uint8Array(input);
  const variants = [];
  if (system === 'nes' && bytes.length > 16 && bytes[0] === 0x4e && bytes[1] === 0x45 && bytes[2] === 0x53 && bytes[3] === 0x1a) {
    variants.push(bytes.subarray(16));
  }
  variants.push(bytes);
  if (system === 'snes' && bytes.length % 1024 === 512) variants.push(bytes.subarray(512));
  const hashes = [];
  for (const variant of variants) {
    const hash = await sha1Hex(variant);
    if (!hashes.includes(hash)) hashes.push(hash);
  }
  return hashes;
}
