import { useEffect, useState } from 'react';
import { apiFetch } from '../../api/client';

const TTL_MS = 5 * 60 * 1000;

function isAdmin() {
  return localStorage.getItem('isAdmin') === 'true' || localStorage.getItem('isSuperAdmin') === 'true';
}

function cacheKey() {
  return `osg-developer-role:${localStorage.getItem('username') || ''}`;
}

function readCache() {
  try {
    const cached = JSON.parse(sessionStorage.getItem(cacheKey()) || 'null');
    return cached && Date.now() - cached.at < TTL_MS ? { developer: cached.developer, admin: false } : null;
  } catch {
    return null;
  }
}

/**
 * Who sees the developer header. Developers are ordinary users with the Developer role added:
 * `developer` shows the developer tools, `admin` additionally shows the review/approval links.
 * The API enforces all of this; this only decides what to display. Role flags only, never game data.
 */
export function useDeveloperRole() {
  const admin = isAdmin();
  const [role, setRole] = useState(() => (admin ? { developer: true, admin: true } : readCache()));
  useEffect(() => {
    if (admin || role || !localStorage.getItem('token')) return undefined;
    let cancelled = false;
    apiFetch('/auth/developers/me').then((result) => {
      try { sessionStorage.setItem(cacheKey(), JSON.stringify({ developer: Boolean(result.developer), at: Date.now() })); } catch { /* storage unavailable */ }
      if (!cancelled) setRole({ developer: Boolean(result.developer), admin: false });
    }).catch(() => { if (!cancelled) setRole({ developer: false, admin: false }); });
    return () => { cancelled = true; };
  }, [admin, role]);
  return role;
}
