import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { apiFetch } from '../../api/client';
import './showcase.css';

const base = '/auth/developers';
export default function DeveloperPortal() {
  const [me, setMe] = useState(null), [games, setGames] = useState([]), [review, setReview] = useState([]);
  const [cores, setCores] = useState([]), [sessions, setSessions] = useState([]);
  const [error, setError] = useState(''), [busy, setBusy] = useState(false), [message, setMessage] = useState('');
  const [selected, setSelected] = useState('cpc');
  const [health, setHealth] = useState(null);
  const navigate = useNavigate();
  async function refresh() {
    const roles = await apiFetch(base + '/me'); setMe(roles);
    setCores((await apiFetch(base + '/cores')).cores);
    if (roles.developer) setGames((await apiFetch(base + '/portal')).games);
    if (roles.admin) {
      setHealth(await apiFetch(base + '/admin/health'));
      setReview((await apiFetch(base + '/admin/games')).games);
      try { setSessions((await apiFetch(base + '/admin/sessions')).sessions); } catch { setSessions([]); }
    }
  }
  useEffect(() => { refresh().catch(e => setError(e.message)); }, []);
  async function action(task) {
    setBusy(true); setError(''); setMessage('');
    try { await task(); await refresh(); } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  async function upload(event) {
    event.preventDefault(); const form = event.currentTarget;
    await action(async () => {
      const data = new FormData(form);
      data.set('metadata', JSON.stringify({ title: data.get('title'), description: data.get('description'),
        purchase_url: data.get('purchase_url'), demo_seconds: data.get('unlimited') ? null : Number(data.get('demo_seconds')), published: false }));
      await apiFetch(base + '/games', { method: 'POST', body: data }); form.reset(); setMessage('Game uploaded privately. You can preview it once its core is approved.');
    });
  }
  async function play(game) {
    await action(async () => {
      const session = await apiFetch(base + '/sessions', { method: 'POST', body: JSON.stringify({ game_id: game.id }) });
      navigate(`/developer-play/${session.id}`);
    });
  }
  const card = (game, admin = false) => <article key={game.id}><h3>{game.title}</h3><p>{game.system} · {game.approved ? 'Approved' : 'Awaiting review'} · {game.published ? 'Publication requested' : 'Private'}</p>
    <button disabled={busy || !cores.some(c => c.system === game.system && c.available)} onClick={() => play(game)}>{admin ? 'Admin test' : 'Private preview'}</button>
    <form onSubmit={event => { event.preventDefault(); const values = new FormData(event.currentTarget);
      action(() => apiFetch(base + '/games/' + game.id, { method: 'PUT', body: JSON.stringify({ title: game.title,
        description: game.description, purchase_url: values.get('purchase_url'), demo_seconds: values.get('unlimited') ? null : Number(values.get('demo_seconds')),
        published: Boolean(values.get('published')) }) })); }}>
      <label>Demo duration (seconds)<input name="demo_seconds" type="number" min="10" max="86400" defaultValue={game.demo_seconds || 300} /></label>
      <label><input name="unlimited" type="checkbox" defaultChecked={game.demo_seconds == null} /> Unlimited play</label>
      <label>Purchase URL<input name="purchase_url" type="url" pattern="https://.*" defaultValue={game.purchase_url} /></label>
      <label><input name="published" type="checkbox" defaultChecked={game.published} /> Request public listing</label>
      <button disabled={busy}>Save settings for review</button>
    </form>{admin && <button disabled={busy} onClick={() => action(() => apiFetch(base + '/games/' + game.id + '/approve', { method: 'POST' }))}>Approve game and listing</button>}</article>;
  return <main className="developer-shell"><nav><Link to="/developers/showcase">← Showcase preview</Link><Link to="/lobby">Old Style Gaming</Link></nav>
    <h1>Developer Portal</h1>{error && <p role="alert">{error}</p>}{message && <p role="status">{message}</p>}
    {health && <section><h2>Admin testing</h2><p>{health.public_enabled ? 'Public rollout enabled' : 'Admin-only testing · public Showcase remains closed'}</p>
      <p role="status">{health.message} · {health.ready_systems} approved systems ready</p>
      {!health.reachable && <p>Actual gameplay needs the private streaming worker configured and running. The browser will not receive game files or run a local emulator.</p>}</section>}
    {me?.admin && <section><h2>Developer permissions</h2>
      {!me.developer && <button disabled={busy} onClick={() => action(() => apiFetch(base + '/role', { method: 'POST', body: JSON.stringify({ enabled: true }) }))}>Assign myself the Developer role</button>}
      <form onSubmit={event => { event.preventDefault(); const data = new FormData(event.currentTarget); action(() => apiFetch(base + '/role', { method: 'POST', body: JSON.stringify({ user_id: Number(data.get('user_id')), enabled: data.get('enabled') === 'yes' }) })); }}>
        <label>User ID<input name="user_id" required type="number" min="1" /></label><label>Developer access<select name="enabled"><option value="yes">Enabled</option><option value="no">Disabled</option></select></label><button disabled={busy}>Update role</button></form></section>}
    {me && !me.developer && <p>A site administrator must assign you the Developer role before uploading.</p>}
    {me?.developer && <><section><h2>Upload an authorised game</h2><form onSubmit={upload}>
      <label>Game title<input name="title" required maxLength="120" /></label><label>Description<textarea name="description" maxLength="4000" /></label>
      <label>System<select name="system" value={selected} onChange={e => setSelected(e.target.value)}>{cores.map(c => <option key={c.system} value={c.system}>{c.system} · {c.available ? 'Playback approved' : 'Not qualified'}</option>)}</select></label>
      <label>ZIP package<input name="file" type="file" accept=".zip" required /></label>
      <label>Entrypoint path inside ZIP<input name="entrypoint" required placeholder="Game/game.nes" maxLength="512" /></label>
      <p>Entrypoint formats: {cores.find(c => c.system === selected)?.extensions.join(', ')}. Keep related files and folders in the ZIP.</p>
      <label>Demo duration (seconds)<input name="demo_seconds" type="number" min="10" max="86400" defaultValue="300" /></label>
      <label><input name="unlimited" type="checkbox" /> Unlimited play</label>
      <label>Purchase URL<input name="purchase_url" type="url" pattern="https://.*" placeholder="https://your-store.example/game" /></label>
      <label><input name="rights_confirmed" type="checkbox" value="true" required /> I am authorised to upload and stream this game.</label>
      <button disabled={busy}>{busy ? 'Working…' : 'Upload privately'}</button>
    </form></section><h2>Your games</h2><div className="developer-grid">{games.map(g => card(g))}</div></>}
    <section><h2>System readiness</h2><div className="developer-grid">{cores.map(c => <p key={c.system}><strong>{c.system}</strong> · {c.name}<br />{c.available ? 'Approved build installed' : 'Unavailable pending build, compatibility, security and license approval'}</p>)}</div></section>
    {me?.admin && <><h2>Admin review and testing</h2><div className="developer-grid">{review.map(g => card(g, true))}</div>
      <section><h2>Protected sessions (pilot limit: 1)</h2><button onClick={() => action(refresh)}>Refresh monitoring</button>
        {sessions.map(s => <div key={s.id}><p>{s.id} · {s.status} · {s.remaining_seconds == null ? 'No demo expiry' : `${s.remaining_seconds}s remaining`}</p>
          {s.resources?.map((resource, index) => <p key={index}>CPU {resource.CPUPerc} · RAM {resource.MemUsage} · processes {resource.PIDs}</p>)}
          <button onClick={() => action(() => apiFetch(base + '/admin/sessions/' + s.id, { method: 'DELETE' }))}>Stop session</button></div>)}</section></>}
  </main>;
}
