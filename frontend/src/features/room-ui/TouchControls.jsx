import React, { useCallback, useEffect, useRef } from 'react';
import Icon from './icons';
import { dpadMaskFromOffset } from './roomUiConfig';

// Floating thumbstick geometry (CSS px). The base appears under the thumb; if the thumb drags
// past STICK_RADIUS the base follows it, so the stick "moves with your thumb".
const STICK_RADIUS = 46;
const STICK_DEADZONE = 12;
const STICK_EDGE = STICK_RADIUS + 8;

/**
 * On-screen touch controls for phones. Produces the same joystick mask bits as
 * a gamepad and hands them to `onMaskChange` (RoomPage → sendLocalJoystickMask).
 * Hidden while a controller is connected; shows a fallback card for systems
 * where touch play is not safe.
 */
export default function TouchControls({ profile, onMaskChange, onFirstTouch, padConnected, padName, padKind, disabled, menuHint }) {
  const pointersRef = useRef(new Map()); // pointerId -> mask bits
  const lastMaskRef = useRef(0);
  const zoneRef = useRef(null);
  const baseRef = useRef(null);
  const knobRef = useRef(null);
  const stickRef = useRef(null); // { pointerId, ox, oy } in client coords while the stick is held
  const onMaskChangeRef = useRef(onMaskChange);
  onMaskChangeRef.current = onMaskChange;

  const publish = useCallback(() => {
    let mask = 0;
    pointersRef.current.forEach((bits) => { mask |= bits; });
    if (mask !== lastMaskRef.current) {
      lastMaskRef.current = mask;
      onMaskChangeRef.current(mask);
    }
  }, []);

  const releaseAll = useCallback(() => {
    pointersRef.current.clear();
    if (lastMaskRef.current !== 0) {
      lastMaskRef.current = 0;
      onMaskChangeRef.current(0);
    }
  }, []);

  useEffect(() => {
    if (disabled || padConnected) releaseAll();
  }, [disabled, padConnected, releaseAll]);

  useEffect(() => () => releaseAll(), [releaseAll]);

  function resetStickVisuals() {
    const base = baseRef.current;
    const knob = knobRef.current;
    if (base) {
      base.style.left = '';
      base.style.top = '';
      base.classList.remove('held');
    }
    if (knob) knob.style.transform = '';
  }

  function stickDown(event) {
    if (stickRef.current) return;
    const rect = zoneRef.current?.getBoundingClientRect();
    if (!rect) return;
    // Keep the whole base inside the zone, then centre it where the thumb landed.
    const ox = Math.min(Math.max(event.clientX, rect.left + STICK_EDGE), Math.max(rect.left + STICK_EDGE, rect.right - STICK_EDGE));
    const oy = Math.min(Math.max(event.clientY, rect.top + STICK_EDGE), Math.max(rect.top + STICK_EDGE, rect.bottom - STICK_EDGE));
    stickRef.current = { pointerId: event.pointerId, ox, oy };
    const base = baseRef.current;
    if (base) {
      base.style.left = `${ox - rect.left}px`;
      base.style.top = `${oy - rect.top}px`;
      base.classList.add('held');
    }
    start(event, 0);
    stickMove(event);
  }

  function stickMove(event) {
    const stick = stickRef.current;
    if (!stick || stick.pointerId !== event.pointerId) return;
    let dx = event.clientX - stick.ox;
    let dy = event.clientY - stick.oy;
    const distance = Math.hypot(dx, dy);
    if (distance > STICK_RADIUS) {
      // Drag the base along behind the thumb instead of letting the thumb run off the stick.
      const pull = (distance - STICK_RADIUS) / distance;
      stick.ox += dx * pull;
      stick.oy += dy * pull;
      dx = event.clientX - stick.ox;
      dy = event.clientY - stick.oy;
      const rect = zoneRef.current?.getBoundingClientRect();
      if (rect && baseRef.current) {
        baseRef.current.style.left = `${stick.ox - rect.left}px`;
        baseRef.current.style.top = `${stick.oy - rect.top}px`;
      }
    }
    const reach = Math.min(Math.hypot(dx, dy), STICK_RADIUS);
    const angle = Math.atan2(dy, dx);
    if (knobRef.current) knobRef.current.style.transform = `translate(${Math.cos(angle) * reach}px, ${Math.sin(angle) * reach}px)`;
    if (pointersRef.current.has(event.pointerId)) {
      pointersRef.current.set(event.pointerId, dpadMaskFromOffset(dx, dy, STICK_DEADZONE));
      publish();
    }
  }

  function stickUp(event) {
    if (stickRef.current?.pointerId !== event.pointerId) return;
    stickRef.current = null;
    resetStickVisuals();
    end(event);
  }

  function start(event, bits) {
    event.preventDefault();
    onFirstTouch?.();
    event.currentTarget.setPointerCapture?.(event.pointerId);
    pointersRef.current.set(event.pointerId, bits);
    publish();
  }

  function end(event) {
    if (!pointersRef.current.has(event.pointerId)) return;
    pointersRef.current.delete(event.pointerId);
    publish();
  }

  if (!profile) {
    if (padConnected) return null;
    return (
      <div className="osg-pad-hint osg-touch-fallback">
        <Icon name="kb" />
        <b>Connect a controller or keyboard</b>
        <small>This system needs a keyboard, mouse or controller. On-screen controls aren’t available for it yet.</small>
      </div>
    );
  }

  if (padConnected) {
    return (
      <div className="osg-pad-hint">
        <Icon name={padKind === 'stick' ? 'stick' : 'pad'} />
        <b>{padName || 'Controller'} connected</b>
        <small>On-screen controls are hidden. {menuHint}</small>
      </div>
    );
  }

  const faceClass = ['', 'one', 'two', 'three', 'four', 'five', 'six'][profile.face.length] || 'six';

  return (
    <div className="osg-touch" aria-hidden="true">
      <div
        ref={zoneRef}
        className="osg-stick-zone"
        onPointerDown={stickDown}
        onPointerMove={stickMove}
        onPointerUp={stickUp}
        onPointerCancel={stickUp}
        onLostPointerCapture={stickUp}
        onContextMenu={(event) => event.preventDefault()}
      >
        <div ref={baseRef} className="osg-stick-base"><div ref={knobRef} className="osg-stick-knob" /></div>
      </div>
      {profile.face.length ? <div className={`osg-face ${faceClass}`}>
        {profile.face.map((button, index) => (
          <span
            key={button.label}
            className={`f${index + 1} ${button.tone}`}
            onPointerDown={(event) => start(event, button.mask)}
            onPointerUp={end}
            onPointerCancel={end}
            onLostPointerCapture={end}
            onContextMenu={(event) => event.preventDefault()}
          >
            {button.label}
          </span>
        ))}
      </div> : <div />}
      {profile.keys.length ? (
        <div className="osg-sys-keys">
          {profile.keys.map((key) => (
            <span
              key={key.label}
              onPointerDown={(event) => start(event, key.mask)}
              onPointerUp={end}
              onPointerCancel={end}
              onLostPointerCapture={end}
              onContextMenu={(event) => event.preventDefault()}
            >
              {key.label}
            </span>
          ))}
        </div>
      ) : null}
    </div>
  );
}
