import React, { useCallback, useEffect, useRef, useState } from 'react';
import { apiFetch } from '../api/client';

const CHUNK_BYTES = 32 * 1024 * 1024; // the proxy caps request bodies at ~260 MB, so large sets go in pieces

const mb = (bytes) => `${(bytes / 1048576).toFixed(bytes < 10485760 ? 1 : 0)} MB`;

// Admin tool: upload the MAME samples folder once and every arcade game shares it from the server.
export default function ArcadeSamplesAdmin() {
  const [info, setInfo] = useState({ known: [], stored: [] });
  const [rows, setRows] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const cancelRef = useRef(false);

  const load = useCallback(async () => {
    try { setInfo(await apiFetch('/auth/arcade/samples/admin/list')); setError(''); }
    catch (caught) { setError(caught.message); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const patchRow = (name, patch) => setRows((current) => current.map((row) => (row.name === name ? { ...row, ...patch } : row)));

  async function uploadFile(row, file) {
    const total = Math.max(1, Math.ceil(file.size / CHUNK_BYTES));
    for (let index = 0; index < total; index += 1) {
      if (cancelRef.current) throw new Error('Stopped');
      const piece = file.slice(index * CHUNK_BYTES, (index + 1) * CHUNK_BYTES);
      await apiFetch(`/auth/arcade/samples/admin/${encodeURIComponent(row.name)}/chunk?index=${index}&total=${total}`, {
        method: 'POST', body: piece, headers: { 'Content-Type': 'application/octet-stream' },
      });
      patchRow(row.name, { progress: Math.round(((index + 1) / total) * 100) });
    }
  }

  async function onPick(event) {
    const files = Array.from(event.target.files || []).filter((file) => /\.zip$/i.test(file.name));
    event.target.value = '';
    if (!files.length) return;
    const known = new Set(info.known);
    const stored = new Map(info.stored.map((item) => [item.name, item.size]));
    const plan = files.map((file) => {
      const name = file.name.replace(/\.zip$/i, '').toLowerCase();
      const state = !known.has(name) ? 'unused' : stored.get(name) === file.size ? 'present' : 'queued';
      return { name, file, size: file.size, state, progress: 0 };
    });
    setRows(plan.map(({ file, ...row }) => row));
    cancelRef.current = false;
    setBusy(true);
    setError('');
    for (const entry of plan.filter((item) => item.state === 'queued')) {
      patchRow(entry.name, { state: 'uploading' });
      try {
        await uploadFile(entry, entry.file);
        patchRow(entry.name, { state: 'done', progress: 100 });
      } catch (caught) {
        patchRow(entry.name, { state: 'failed', note: caught.message });
        if (caught.message === 'Stopped') break;
      }
    }
    setBusy(false);
    load();
  }

  async function remove(name) {
    if (!window.confirm(`Remove the shared sample set "${name}" from the server?`)) return;
    try { await apiFetch(`/auth/arcade/samples/admin/${encodeURIComponent(name)}`, { method: 'DELETE' }); await load(); }
    catch (caught) { setError(caught.message); }
  }

  const label = { queued: 'Waiting', uploading: 'Uploading', done: 'Uploaded', failed: 'Failed', present: 'Already on the server', unused: 'Not used by any game, skipped' };
  const storedBytes = info.stored.reduce((sum, item) => sum + item.size, 0);

  return (
    <section className="admin-card" style={{ marginTop: 24 }}>
      <h2>Shared arcade samples</h2>
      <p>
        Upload your MAME <code>samples</code> folder once and every arcade game uses it automatically, whichever way the game was loaded.
        The server holds {info.stored.length} of {info.known.length} known sets ({mb(storedBytes)}). Sets no game uses are skipped, and sets that are already
        on the server at the same size are not sent again.
      </p>
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 12 }}>
        <label className="button-like">
          Choose the samples folder
          <input type="file" webkitdirectory="" directory="" multiple hidden disabled={busy} onChange={onPick} />
        </label>
        <label className="button-like secondary">
          Choose individual zips
          <input type="file" accept=".zip" multiple hidden disabled={busy} onChange={onPick} />
        </label>
        {busy ? <button type="button" className="secondary" onClick={() => { cancelRef.current = true; }}>Stop after this file</button> : null}
      </div>
      {error ? <p className="status-message" role="alert">{error}</p> : null}
      {rows.length ? (
        <table className="admin-table">
          <thead><tr><th>Set</th><th>Size</th><th>Status</th></tr></thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.name}>
                <td>{row.name}</td>
                <td>{mb(row.size)}</td>
                <td>{label[row.state]}{row.state === 'uploading' ? ` ${row.progress}%` : ''}{row.note ? ` — ${row.note}` : ''}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
      {info.stored.length ? (
        <details style={{ marginTop: 12 }}>
          <summary>On the server ({info.stored.length})</summary>
          <ul>
            {info.stored.map((item) => (
              <li key={item.name}>{item.name} — {mb(item.size)} <button type="button" className="danger" onClick={() => remove(item.name)}>Remove</button></li>
            ))}
          </ul>
        </details>
      ) : null}
    </section>
  );
}
