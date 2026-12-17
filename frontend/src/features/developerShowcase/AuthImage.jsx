import React, { useEffect, useState } from 'react';
import { API_BASE_URL } from '../../api/client';

// Cover art only (never game data). Fetched with the player's token so unapproved art stays private.
export default function AuthImage({ src, alt = '', className }) {
  const [url, setUrl] = useState('');
  useEffect(() => {
    if (!src) return undefined;
    let cancelled = false;
    let objectUrl = '';
    const token = localStorage.getItem('token');
    fetch(`${API_BASE_URL}${src}`, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
      .then((response) => (response.ok ? response.blob() : null))
      .then((blob) => {
        if (!blob || cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [src]);
  return url ? <img className={className} src={url} alt={alt} loading="lazy" /> : <div className={`${className || ''} dev-art-empty`} aria-hidden="true" />;
}
