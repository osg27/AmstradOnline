import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { apiFetch } from '../../api/client';
import './showcase.css';

export default function Showcase() {
  const [games, setGames] = useState([]);
  const [cores, setCores] = useState([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();
  useEffect(() => { Promise.all([apiFetch('/auth/developers/games'), apiFetch('/auth/developers/cores')])
    .then(([a, b]) => { setGames(a.games); setCores(b.cores); }).catch(e => setError(e.message)); }, []);
  async function play(game) {
    if (!localStorage.getItem('token')) { navigate('/login'); return; }
    setBusy(true); setError('');
    try {
      const session = await apiFetch('/auth/developers/sessions', { method: 'POST', body: JSON.stringify({ game_id: game.id }) });
      navigate(`/developer-play/${session.id}`);
    } catch (e) { setError(e.message); setBusy(false); }
  }
  return <main className="developer-shell"><nav><Link to="/lobby">← Old Style Gaming</Link><Link to="/developers">Developer Portal</Link></nav>
    <p className="developer-eyebrow">Independent games</p><h1>Developer Showcase</h1><p>Discover games, try a demo, and support their creators.</p>
    {error && <p role="alert">{error}</p>}
    <div className="developer-grid">{games.map(game => <article key={game.id}>
      <small>{game.system}</small><h2>{game.title}</h2><p>{game.description}</p>
      <p>{game.demo_seconds == null ? 'Unlimited play' : `${game.demo_seconds} second demo`}</p>
      <button disabled={busy || !cores.some(c => c.system === game.system && c.available)} onClick={() => play(game)}>Play demo</button>
      {!cores.some(c => c.system === game.system && c.available) && <p>Playback is awaiting compatibility and security approval.</p>}
      {game.purchase_url && <a href={game.purchase_url} target="_blank" rel="noopener noreferrer">Get the full game ↗</a>}
    </article>)}</div>{!games.length && !error && <p>No published games yet.</p>}
  </main>;
}
