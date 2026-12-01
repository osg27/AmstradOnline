import { describe, expect, it, vi } from 'vitest';
import { createHeldKeyTracker, isTextEntryElement, releaseTextEntryFocus } from './inputFocus';

const element = (tagName, extra = {}) => ({ tagName, ...extra });

describe('isTextEntryElement', () => {
  it('treats chat inputs, textareas, selects and editable content as text entry', () => {
    expect(isTextEntryElement(element('INPUT'))).toBe(true);
    expect(isTextEntryElement(element('INPUT', { type: 'text' }))).toBe(true);
    expect(isTextEntryElement(element('INPUT', { type: 'password' }))).toBe(true);
    expect(isTextEntryElement(element('TEXTAREA'))).toBe(true);
    expect(isTextEntryElement(element('SELECT'))).toBe(true);
    expect(isTextEntryElement(element('DIV', { isContentEditable: true }))).toBe(true);
  });

  it('does not treat the game screen, buttons or toggles as text entry', () => {
    expect(isTextEntryElement(null)).toBe(false);
    expect(isTextEntryElement(element('BODY'))).toBe(false);
    expect(isTextEntryElement(element('CANVAS'))).toBe(false);
    expect(isTextEntryElement(element('BUTTON'))).toBe(false);
    expect(isTextEntryElement(element('INPUT', { type: 'checkbox' }))).toBe(false);
    expect(isTextEntryElement(element('INPUT', { type: 'range' }))).toBe(false);
  });
});

describe('releaseTextEntryFocus', () => {
  it('blurs a focused chat input so keys reach the emulator again', () => {
    const chat = element('INPUT', { blur: vi.fn() });
    expect(releaseTextEntryFocus({ activeElement: chat })).toBe(true);
    expect(chat.blur).toHaveBeenCalledOnce();
  });

  it('leaves other focus alone', () => {
    const frame = element('IFRAME', { blur: vi.fn() });
    expect(releaseTextEntryFocus({ activeElement: frame })).toBe(false);
    expect(frame.blur).not.toHaveBeenCalled();
    expect(releaseTextEntryFocus({ activeElement: null })).toBe(false);
  });
});

describe('createHeldKeyTracker', () => {
  it('releases exactly the keys still held, once', () => {
    const tracker = createHeldKeyTracker();
    tracker.down('KeyA', 'a');
    tracker.down('ArrowUp', 'ArrowUp');
    tracker.down('Space', ' ');
    tracker.up('KeyA');
    const sent = [];
    expect(tracker.releaseAll((code, key) => sent.push([code, key]))).toBe(2);
    expect(sent).toEqual([['ArrowUp', 'ArrowUp'], ['Space', ' ']]);
    expect(tracker.size).toBe(0);
    expect(tracker.releaseAll(() => { throw new Error('nothing should be released'); })).toBe(0);
  });

  it('ignores events without a key code', () => {
    const tracker = createHeldKeyTracker();
    tracker.down('', 'x');
    expect(tracker.size).toBe(0);
  });
});
