// Keyboard focus helpers shared by the room page's emulator input handling.

const NON_TEXT_INPUT_TYPES = new Set(['button', 'checkbox', 'color', 'file', 'image', 'radio', 'range', 'reset', 'submit']);

// True for elements that take typed text (chat box, forms), where key presses
// belong to the element rather than to the emulator.
export function isTextEntryElement(element) {
  if (!element) return false;
  if (element.isContentEditable) return true;
  const tag = element.tagName?.toLowerCase();
  if (tag === 'textarea' || tag === 'select') return true;
  if (tag !== 'input') return false;
  return !NON_TEXT_INPUT_TYPES.has((element.type || 'text').toLowerCase());
}

// The game screen cancels pointerdown (mouse computers), which also cancels
// the browser's usual focus change, so a click on the game would otherwise
// leave the chat box focused and keep swallowing keys.
export function releaseTextEntryFocus(doc = globalThis.document) {
  const active = doc?.activeElement;
  if (!isTextEntryElement(active) || typeof active.blur !== 'function') return false;
  active.blur();
  return true;
}

// Remembers which emulator keys are held so they can be released when key-up
// events can no longer reach the emulator (focus moved to chat, window blur,
// tab hidden), preventing stuck keys.
export function createHeldKeyTracker() {
  const held = new Map();
  return {
    down(code, key) {
      if (code) held.set(code, key ?? '');
    },
    up(code) {
      held.delete(code);
    },
    releaseAll(sendKeyUp) {
      const entries = [...held.entries()];
      held.clear();
      entries.forEach(([code, key]) => sendKeyUp(code, key));
      return entries.length;
    },
    get size() {
      return held.size;
    },
  };
}
