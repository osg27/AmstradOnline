import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import AutoScoreAdmin from '../components/AutoScoreAdmin';
import ArcadeSamplesAdmin from '../components/ArcadeSamplesAdmin';
import { apiFetch } from '../api/client';
import AppShell from '../components/AppShell';
import AdminPlayHistory from '../components/AdminPlayHistory';

function formatDate(value) {
  if (!value) return 'Never';

  return new Date(value).toLocaleString();
}

export default function AdminPage() {
  const [stats, setStats] = useState(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(true);
  const [deletingUserId, setDeletingUserId] = useState(null);
  const [savingRoleUserId, setSavingRoleUserId] = useState(null);

  useEffect(() => {
    let cancelled = false;

    async function loadStats() {
      try {
        const data = await apiFetch('/auth/admin/stats');
        if (!data?.totals) {
          throw new Error('Admin stats endpoint did not return stats');
        }
        if (!cancelled) {
          setStats(data);
          setError('');
        }
      } catch (err) {
        if (!cancelled) setError(err.message);
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    loadStats();
    const timer = window.setInterval(loadStats, 15000);

    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, []);

  async function deleteUser(user) {
    if (!window.confirm(`Delete ${user.username}? Their rooms and feedback will also be deleted.`)) return;

    setError('');
    setDeletingUserId(user.id);
    try {
      await apiFetch(`/auth/admin/users/${user.id}`, { method: 'DELETE' });
      setStats((current) => ({
        ...current,
        totals: {
          ...current.totals,
          users: Math.max(0, current.totals.users - 1),
        },
        recent_users: current.recent_users.filter((item) => item.id !== user.id),
      }));
    } catch (err) {
      setError(err.message);
    } finally {
      setDeletingUserId(null);
    }
  }

  async function updateRole(user, role) {
    setError('');
    setSavingRoleUserId(user.id);
    try {
      const updated = await apiFetch(`/auth/admin/users/${user.id}/role`, {
        method: 'PATCH',
        body: JSON.stringify({ role }),
      });
      setStats((current) => ({
        ...current,
        recent_users: current.recent_users.map((item) => (
          item.id === user.id ? { ...item, role: updated.role } : item
        )),
      }));
    } catch (err) {
      setError(err.message);
    } finally {
      setSavingRoleUserId(null);
    }
  }

  async function toggleTournaments(user) {
    setError('');
    setSavingRoleUserId(user.id);
    try {
      const grant = !user.tournament_granted;
      const updated = await apiFetch(
        grant
          ? `/auth/admin/users/${user.id}/entitlements`
          : `/auth/admin/users/${user.id}/entitlements/create_tournaments`,
        grant
          ? { method: 'POST', body: JSON.stringify({ entitlement: 'create_tournaments' }) }
          : { method: 'DELETE' },
      );
      const effective = (updated.entitlements || []).includes('create_tournaments');
      setStats((current) => ({
        ...current,
        recent_users: current.recent_users.map((item) => (
          item.id === user.id ? { ...item, tournament_granted: grant, can_create_tournaments: effective } : item
        )),
      }));
    } catch (err) {
      setError(err.message);
    } finally {
      setSavingRoleUserId(null);
    }
  }

  async function toggleDeveloper(user) {
    setError('');
    setNotice('');
    setSavingRoleUserId(user.id);
    try {
      const enabled = !user.developer;
      await apiFetch('/auth/developers/role', {
        method: 'POST',
        body: JSON.stringify({ user_id: user.id, enabled }),
      });
      setStats((current) => ({
        ...current,
        recent_users: current.recent_users.map((item) => (
          item.id === user.id ? { ...item, developer: enabled } : item
        )),
      }));
      setNotice(enabled ? `${user.username} is now a developer.` : `${user.username} is no longer a developer.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setSavingRoleUserId(null);
    }
  }

  return (
    <AppShell className="osg-legacy-page">
    <div className="page admin-page">
      <div className="card admin-card">

        <div className="lobby-intro">
          <h1>Admin dashboard</h1>
          <p>Gameplay insights, room history and account management.</p>
        </div>

        {loading ? <p className="muted">Loading stats...</p> : null}
        {error ? <p className="error">{error}</p> : null}

        {stats ? (
          <>
            <div className="panel" style={{ marginBottom: 20 }}>
              <h2>Developer Showcase testing</h2>
              <p>Private admin access to developer uploads, review and approvals.</p>
              <Link to="/developers">Open Developer Portal</Link>
            </div>
            <AdminPlayHistory />
            <div className="admin-stat-grid">
              <div className="panel admin-stat">
                <span>Users</span>
                <strong>{stats.totals.users}</strong>
              </div>
              <div className="panel admin-stat">
                <span>Total logins</span>
                <strong>{stats.totals.logins}</strong>
              </div>
              <div className="panel admin-stat">
                <span>Active today</span>
                <strong>{stats.totals.active_today}</strong>
              </div>
              <div className="panel admin-stat">
                <span>Active week</span>
                <strong>{stats.totals.active_week}</strong>
              </div>
              <div className="panel admin-stat">
                <span>Rooms created</span>
                <strong>{stats.totals.rooms}</strong>
              </div>
            </div>

            {stats.is_super_admin ? (
              <div className="panel admin-users-panel">
                <h2>Live rooms</h2>
                <div className="admin-table-wrap">
                  <table className="admin-table">
                    <thead>
                      <tr>
                        <th>Room</th>
                        <th>System</th>
                        <th>Players</th>
                        <th>Game</th>
                        <th>Created</th>
                      </tr>
                    </thead>
                    <tbody>
                      {stats.active_rooms?.length ? stats.active_rooms.map((room) => (
                        <tr key={room.room_code}>
                          <td>{room.room_code}</td>
                          <td>{room.system}</td>
                          <td>{room.players.map((player) => `${player.username} (${player.role})`).join(', ')}</td>
                          <td>{room.game_name || 'No game loaded'}</td>
                          <td>{formatDate(room.created_at)}</td>
                        </tr>
                      )) : (
                        <tr>
                          <td colSpan="5">No active rooms</td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            ) : null}

            <div className="panel admin-users-panel">
              <h2>Users</h2>
              {error ? <p className="error" role="alert">{error}</p> : null}
              {notice ? <p role="status">{notice}</p> : null}
              <div className="admin-table-wrap">
                <table className="admin-table">
                  <thead>
                    <tr>
                      <th>User</th>
                      <th>Email</th>
                      <th>Joined</th>
                      <th>Last login</th>
                      <th>Logins</th>
                      <th>Role</th>
                      <th>Tournaments</th>
                      <th>Developer</th>
                      <th>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {stats.recent_users.map((user) => (
                      <tr key={user.id}>
                        <td>{user.username}</td>
                        <td>{user.email}</td>
                        <td>{formatDate(user.created_at)}</td>
                        <td>{formatDate(user.last_login_at)}</td>
                        <td>{user.login_count}</td>
                        <td>
                          {user.is_super_admin ? <strong>Super admin</strong> : (
                            <select
                              aria-label={`${user.username} role`}
                              value={user.role || 'user'}
                              disabled={savingRoleUserId === user.id || user.username === stats.admin}
                              onChange={(event) => updateRole(user, event.target.value)}
                            >
                              <option value="user">User</option>
                              <option value="tester">Tester</option>
                              <option value="admin">Admin</option>
                            </select>
                          )}
                        </td>
                        <td>
                          <label
                            title={user.can_create_tournaments && !user.tournament_granted
                              ? 'Included with their admin role or Supporter plan'
                              : 'Allow this user to create tournaments'}
                          >
                            <input
                              type="checkbox"
                              aria-label={`${user.username} can create tournaments`}
                              checked={Boolean(user.can_create_tournaments)}
                              disabled={savingRoleUserId === user.id
                                || (user.can_create_tournaments && !user.tournament_granted)}
                              onChange={() => toggleTournaments(user)}
                            />
                          </label>
                        </td>
                        <td>
                          <label
                            title={user.role === 'admin' || user.is_super_admin
                              ? 'Included with their admin role'
                              : 'Give this user the Developer role'}
                          >
                            <input
                              type="checkbox"
                              aria-label={`${user.username} is a developer`}
                              checked={Boolean(user.developer) || user.role === 'admin' || user.is_super_admin}
                              disabled={savingRoleUserId === user.id || user.role === 'admin' || user.is_super_admin}
                              onChange={() => toggleDeveloper(user)}
                            />
                          </label>
                        </td>
                        <td>
                          <button
                            className="danger"
                            type="button"
                            disabled={deletingUserId === user.id || user.is_super_admin}
                            onClick={() => deleteUser(user)}
                          >
                            {deletingUserId === user.id ? 'Deleting...' : 'Delete'}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
            <AutoScoreAdmin />
            <ArcadeSamplesAdmin />
          </>
        ) : null}
      </div>
    </div>
    </AppShell>
  );
}
