import sampleSets from '../../data/arcadeSampleSets.json';

export function arcadeRomKey(fileName) {
  return String(fileName || '').split(/[\\/]/).pop().replace(/\.[a-z0-9]{1,4}$/i, '').toLowerCase();
}

/** Sample set names this game may use, in the order the core tries them (own set, then parent). */
export function arcadeSampleCandidates(fileName) {
  return sampleSets[arcadeRomKey(fileName)] || [];
}
