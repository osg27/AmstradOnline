import React, { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { apiFetch } from '../../api/client';
import { launchProtectedGame } from './securePlay';
import './showcase.css';

export default function Showcase() {
  const [games, setGames] = useState([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();
  const location = useLocation();
  const ended = location.state?.demoEnded;
  useEffect(() => { apiFetch('/auth/developers/games').then(a => setGames(a.games)).catch(e => setError(e.message)); }, []);
  async function play(game) {
    if (!localStorage.getItem('token')) { navigate('/login'); return; }
    setBusy(true); setError('');
    try {
      await launchProtectedGame({ game, mode: 'demo', returnTo: location.pathname, navigate });
    } catch (e) { setError(e.message); setBusy(false); }
  }
  return <main className="developer-shell"><nav><Link to="/lobby">← Old Style Gaming</Link><Link to="/developers">Developer Portal</Link></nav>
    <p className="developer-eyebrow">Independent games</p><h1>Developer Showcase</h1><p>Discover games, try a demo, and support their creators.</p>
    {ended && <p role="status">Demo finished: {ended.title}. {ended.purchaseUrl && <a href={ended.purchaseUrl} target="_blank" rel="noopener noreferrer">Get the full game ↗</a>}</p>}
    {error && <p role="alert">{error}</p>}
    <div className="developer-grid">{games.map(game => <article key={game.id}>
      <small>{game.system}</small><h2>{game.title}</h2><p>{game.description}</p>
      <p>{game.demo_seconds == null ? 'Unlimited play' : `${game.demo_seconds} second demo`}</p>
      <button disabled={busy || !game.room_system} onClick={() => play(game)}>Play demo</button>
      {!game.room_system && <p>Playback for this system is coming soon.</p>}
      {game.purchase_url && <a href={game.purchase_url} target="_blank" rel="noopener noreferrer">Get the full game ↗</a>}
    </article>)}</div>{!games.length && !error && <p>No published games yet.</p>}
  </main>;
}
