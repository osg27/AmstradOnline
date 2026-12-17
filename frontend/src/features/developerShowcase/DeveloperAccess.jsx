import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { apiFetch } from '../../api/client';

export default function DeveloperAccess({ children }) {
  const [allowed, setAllowed] = useState(null);
  useEffect(() => {
    let cancelled = false;
    apiFetch('/auth/developers/me').then(user => {
      // Admins and users with the Developer role. Everyone else is an ordinary player.
      if (!cancelled) setAllowed(Boolean(user.admin || user.developer));
    }).catch(() => { if (!cancelled) setAllowed(false); });
    return () => { cancelled = true; };
  }, []);
  if (allowed === null) return <main className="developer-shell">Checking Developer Portal access…</main>;
  if (!allowed) return <main className="developer-shell"><h1>The Developer area is for developers and administrators</h1><Link to="/lobby">Back to Old Style Gaming</Link></main>;
  return children;
}
