import React, { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '../api/client';

const SYSTEMS = [['', 'All systems'], ['nes', 'NES'], ['snes', 'SNES'], ['megadrive', 'Mega Drive'], ['mastersystem', 'Master System']];

// Lets an administrator switch an imported automatic-scoreboard definition off when
// its scores turn out to be wrong. A disabled definition stops accepting scores and
// its leaderboard is hidden; nothing is deleted, so it can be switched back on.
export default function AutoScoreAdmin() {
  const [system, setSystem] = useState('');
  const [search, setSearch] = useState('');
  const [onlyDisabled, setOnlyDisabled] = useState(false);
  const [result, setResult] = useState({ total: 0, items: [], attribution: null });
  const [error, setError] = useState('');
  const [busyId, setBusyId] = useState(null);

  const load = useCallback(async () => {
    const params = new URLSearchParams({ limit: '50' });
    if (system) params.set('system', system);
    if (search.trim()) params.set('search', search.trim());
    if (onlyDisabled) params.set('disabled', 'true');
    try { setResult(await apiFetch(`/auth/admin/auto-scores?${params}`)); setError(''); }
    catch (caught) { setError(caught.message); }
  }, [system, search, onlyDisabled]);

  useEffect(() => { const timer = setTimeout(load, 250); return () => clearTimeout(timer); }, [load]);

  async function toggle(item) {
    let reason = null;
    if (!item.disabled) {
      reason = window.prompt(`Disable the automatic scoreboard for ${item.title}? Optional reason:`, '');
      if (reason === null) return;
    }
    setBusyId(item.id);
    try {
      await apiFetch(`/auth/admin/auto-scores/${encodeURIComponent(item.id)}`, {
        method: 'PATCH', body: JSON.stringify({ disabled: !item.disabled, reason: reason || null }),
      });
      await load();
    } catch (caught) { setError(caught.message); } finally { setBusyId(null); }
  }

  async function toggleGlobal() {
    const turnOff = !result.globally_disabled;
    if (turnOff && !window.confirm('Switch OFF all automatic scoreboards? No scores will be recorded or shown until you switch them back on.')) return;
    try {
      await apiFetch('/auth/admin/auto-scores-global', { method: 'PUT', body: JSON.stringify({ disabled: turnOff }) });
      await load();
    } catch (caught) { setError(caught.message); }
  }

  return (
    <div className="panel admin-auto-scores-panel">
      <h2>Automatic scoreboards</h2>
      <p>
        <strong>{result.globally_disabled ? 'All automatic scoreboards are OFF.' : 'Automatic scoreboards are on.'}</strong>{' '}
        <button type="button" className={result.globally_disabled ? '' : 'danger'} onClick={toggleGlobal}>
          {result.globally_disabled ? 'Switch all on' : 'Switch all off'}
        </button>
      </p>
      <p>
        Definitions imported from Stable-Retro (MIT licence, Copyright (c) 2017-2018 OpenAI).
        {result.attribution?.commit ? ` Source commit ${result.attribution.commit.slice(0, 8)}.` : ''}
      </p>
      <div className="admin-filters">
        <select aria-label="System" value={system} onChange={(event) => setSystem(event.target.value)}>
          {SYSTEMS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        <input aria-label="Search definitions" placeholder="Search title" value={search} onChange={(event) => setSearch(event.target.value)} />
        <label><input type="checkbox" checked={onlyDisabled} onChange={(event) => setOnlyDisabled(event.target.checked)} /> Disabled only</label>
        <span>{result.total} definitions</span>
      </div>
      {error ? <p role="alert">{error}</p> : null}
      <div className="admin-table-wrap">
        <table className="admin-table">
          <thead><tr><th>Game</th><th>System</th><th>Scores</th><th>Status</th><th>Action</th></tr></thead>
          <tbody>
            {result.items.map((item) => (
              <tr key={item.id}>
                <td>{item.title}</td>
                <td>{item.system}</td>
                <td>{item.has_scores ? 'Yes' : 'None yet'}</td>
                <td>{item.disabled ? `Disabled${item.reason ? `: ${item.reason}` : ''}` : 'Enabled'}</td>
                <td>
                  <button type="button" className={item.disabled ? '' : 'danger'} disabled={busyId === item.id} onClick={() => toggle(item)}>
                    {item.disabled ? 'Enable' : 'Disable'}
                  </button>
                </td>
              </tr>
            ))}
            {!result.items.length ? <tr><td colSpan="5">No definitions match.</td></tr> : null}
          </tbody>
        </table>
      </div>
      {result.total > result.items.length ? <p>Showing the first {result.items.length}. Narrow the search to find others.</p> : null}
    </div>
  );
}
