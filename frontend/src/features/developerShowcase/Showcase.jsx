import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { apiFetch } from '../../api/client';
import './showcase.css';

export default function Showcase() {
  const [games, setGames] = useState([]);
  const [error, setError] = useState('');
  useEffect(() => { apiFetch('/auth/developers/games').then(a => setGames(a.games)).catch(e => setError(e.message)); }, []);
  return <main className="developer-shell"><nav><Link to="/lobby">← Old Style Gaming</Link><Link to="/developers">Developer Portal</Link></nav>
    <p className="developer-eyebrow">Independent games</p><h1>Developer Showcase</h1><p>Discover games, try a demo, and support their creators.</p>
    {error && <p role="alert">{error}</p>}
    <div className="developer-grid">{games.map(game => <article key={game.id}>
      <small>{game.system}</small><h2>{game.title}</h2><p>{game.description}</p>
      <p>{game.demo_seconds == null ? 'Unlimited play' : `${game.demo_seconds} second demo`}</p>
      <button disabled title="Playback is temporarily unavailable">Play demo</button>
      <p>Playback is temporarily unavailable.</p>
      {game.purchase_url && <a href={game.purchase_url} target="_blank" rel="noopener noreferrer">Get the full game ↗</a>}
    </article>)}</div>{!games.length && !error && <p>No published games yet.</p>}
  </main>;
}
