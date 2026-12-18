// How the developer says AI was involved. Shown to reviewers and players.
export const AI_USE_OPTIONS = [
  ['none', 'No AI was used'],
  ['assisted', 'AI-assisted: a person wrote it, AI helped with the code'],
  ['assets', 'AI-made art, music or text, with code written by a person'],
  ['created', 'Created by AI: AI wrote most of the game'],
];

export const AI_USE_SHORT = {
  none: 'No AI used',
  assisted: 'Code AI-assisted',
  assets: 'AI-made art/audio',
  created: 'Made with AI',
};

export function aiUseLabel(value) {
  return AI_USE_SHORT[value] || 'AI use not declared';
}
