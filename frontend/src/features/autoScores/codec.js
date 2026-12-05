// Decodes a Stable-Retro variable (data.json "type": [<>|][udni]<bytes>) from
// bytes given in ascending bus-address order. Returns null when the bytes are
// not a valid value (for example a BCD nibble above 9), so callers skip the sample.
//   u/i  unsigned / signed binary integer
//   d    packed BCD, two decimal digits per byte
//   n    one decimal digit per byte, in the low nibble
export function decodeVariable(bytes, variable) {
  const { kind, size, endian } = variable;
  if (!bytes || bytes.length !== size) return null;
  // Most significant byte first.
  const ordered = endian === '<' ? Array.from(bytes).reverse() : Array.from(bytes);
  if (kind === 'u' || kind === 'i') {
    let value = 0;
    for (const byte of ordered) value = value * 256 + byte;
    if (kind === 'i' && value >= 2 ** (8 * size - 1)) value -= 2 ** (8 * size);
    return value;
  }
  let value = 0;
  if (kind === 'd') {
    for (const byte of ordered) {
      const high = byte >> 4, low = byte & 0x0f;
      if (high > 9 || low > 9) return null;
      value = value * 100 + high * 10 + low;
    }
    return value;
  }
  if (kind === 'n') {
    for (const byte of ordered) {
      const digit = byte & 0x0f;
      if (digit > 9) return null;
      value = value * 10 + digit;
    }
    return value;
  }
  return null;
}

const OPERATORS = {
  nonzero: (value) => value !== 0,
  zero: (value) => value === 0,
  positive: (value) => value > 0,
  negative: (value) => value < 0,
  equal: (value, reference) => value === reference,
  'not-equal': (value, reference) => value !== reference,
  'less-than': (value, reference) => value < reference,
  'greater-than': (value, reference) => value > reference,
  'less-or-equal': (value, reference) => value <= reference,
  'greater-or-equal': (value, reference) => value >= reference,
};

export function applyOperator(op, value, reference = 0) {
  const operator = OPERATORS[op];
  return operator ? operator(value, reference) : null;
}

// Returns true/false, or null when any needed value cannot be read yet.
export function evaluateGameOver(gameover, readValue) {
  const results = [];
  for (const check of gameover.checks) {
    const value = readValue(check.variable);
    if (value === null || value === undefined) return null;
    const result = applyOperator(check.op, value, check.reference);
    if (result === null) return null;
    results.push(result);
  }
  if (!results.length) return null;
  return gameover.condition === 'all' ? results.every(Boolean) : results.some(Boolean);
}
