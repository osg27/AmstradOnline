import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import './help.css';

const STORAGE_KEY = 'osg-getting-started';

const STEPS = [
  { id: 'games', icon: 'bi-folder-plus', title: 'Add your games', text: 'Point the site at the game files you own. They stay on your computer.', to: '/library', cta: 'Open Library' },
  { id: 'play', icon: 'bi-play-circle-fill', title: 'Play your first game', text: 'Pick anything from your library and press Play.', to: '/lobby', cta: 'Pick a game', auto: true },
  { id: 'friend', icon: 'bi-people-fill', title: 'Add a friend', text: 'Friends can invite you to rooms and chat with you.', to: '/messages', cta: 'Find friends' },
  { id: 'compete', icon: 'bi-trophy-fill', title: 'Try a tournament', text: 'Chase the top of a leaderboard against other players.', to: '/tournaments', cta: 'See tournaments' },
];

function readState() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY));
    return { dismissed: Boolean(saved?.dismissed), visited: Array.isArray(saved?.visited) ? saved.visited : [] };
  } catch {
    return { dismissed: false, visited: [] };
  }
}

function writeState(state) {
  try { localStorage.setItem(STORAGE_KEY, JSON.stringify(state)); } catch { /* private mode: just don't remember */ }
}

/**
 * A short, dismissible checklist for new players on the Play page.
 * "Add games" and "first game" tick themselves from real data; the other two tick when visited.
 */
export default function GettingStarted({ hasGames, hasPlayed, ready }) {
  const [state, setState] = useState(readState);
  if (state.dismissed || !ready) return null;

  const isDone = (step) => {
    if (step.id === 'games') return hasGames;
    if (step.id === 'play') return hasPlayed;
    return state.visited.includes(step.id);
  };
  const doneCount = STEPS.filter(isDone).length;
  const allDone = doneCount === STEPS.length;
  // The next thing to do gets the highlighted button.
  const nextId = STEPS.find((step) => !isDone(step))?.id;

  function visit(step) {
    if (state.visited.includes(step.id)) return;
    const next = { ...state, visited: [...state.visited, step.id] };
    setState(next);
    writeState(next);
  }

  function dismiss() {
    const next = { ...state, dismissed: true };
    setState(next);
    writeState(next);
  }

  return (
    <section className="osg-gs" aria-labelledby="osg-gs-title">
      <div className="osg-gs-head">
        <div>
          <span className="osg-eyebrow">New here?</span>
          <h2 id="osg-gs-title">{allDone ? 'You’re all set. Have fun!' : 'Get started in four steps'}</h2>
        </div>
        <div className="osg-gs-meta">
          <span className="osg-gs-count">{doneCount} of {STEPS.length} done</span>
          <Link to="/help" className="osg-gs-link">Full guide</Link>
          <button type="button" className="secondary osg-gs-dismiss" onClick={dismiss}>{allDone ? 'Close' : 'Hide'}</button>
        </div>
      </div>
      <div className="osg-gs-bar" role="progressbar" aria-valuemin={0} aria-valuemax={STEPS.length} aria-valuenow={doneCount} aria-label="Getting started progress">
        <i style={{ width: `${(doneCount / STEPS.length) * 100}%` }} />
      </div>
      <ol className="osg-gs-steps">
        {STEPS.map((step) => {
          const done = isDone(step);
          return (
            <li key={step.id} className={`${done ? 'is-done' : ''} ${step.id === nextId ? 'is-next' : ''}`}>
              <span className="osg-gs-icon" aria-hidden="true"><i className={`bi ${done ? 'bi-check-lg' : step.icon}`} /></span>
              <div>
                <strong>{step.title}</strong>
                <p>{step.text}</p>
              </div>
              <Link to={step.to} className="osg-gs-go" onClick={() => visit(step)} aria-label={`${step.cta}${done ? ' (done)' : ''}`}>
                {done ? 'Open' : step.cta}<i className="bi bi-arrow-right" aria-hidden="true" />
              </Link>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
