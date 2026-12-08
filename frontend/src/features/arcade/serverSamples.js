import { arcadeSampleCandidates } from './sampleLookup';
import { API_BASE_URL } from '../../api/client';

// Shared MAME samples live on the server. A launching game fetches only the one set it needs and
// keeps it in the browser cache, so repeat launches (and big sets) don't download again.
const CACHE_NAME = 'osg-arcade-samples-v1';
export const LARGE_SAMPLE_BYTES = 100 * 1024 * 1024;

function cacheRequest(name) {
  return new Request(`${window.location.origin}/__arcade-samples__/${encodeURIComponent(name)}.zip`);
}

async function readBody(response, onProgress) {
  const total = Number(response.headers.get('Content-Length')) || 0;
  if (!response.body?.getReader) return response.blob();
  const reader = response.body.getReader();
  const parts = [];
  let loaded = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    parts.push(value);
    loaded += value.length;
    onProgress?.({ loaded, total });
  }
  return new Blob(parts, { type: 'application/zip' });
}

/**
 * Fetch the shared sample zip a game needs. Returns [{ fileName, bytes }] (empty when the server
 * has none, the player declines a large download, or anything goes wrong). Sets named in
 * `alreadyHave` are skipped, e.g. when the player's own folder already supplied them.
 * Never throws: samples are optional and must not stop a game starting.
 */
export async function fetchServerSamples(romFileName, { alreadyHave = [], onProgress, confirmLarge } = {}) {
  const have = new Set(alreadyHave.map((name) => String(name).toLowerCase()));
  const cache = 'caches' in window ? await caches.open(CACHE_NAME).catch(() => null) : null;
  for (const name of arcadeSampleCandidates(romFileName)) {
    if (have.has(`${name}.zip`)) return [];
    try {
      const request = cacheRequest(name);
      const cached = await cache?.match(request);
      if (cached) return [{ fileName: `${name}.zip`, bytes: new Uint8Array(await cached.arrayBuffer()) }];

      const token = localStorage.getItem('token');
      const controller = new AbortController();
      const response = await fetch(`${API_BASE_URL}/auth/arcade/samples/${encodeURIComponent(name)}.zip`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        credentials: 'include',
        signal: controller.signal,
      });
      if (response.status === 404) continue; // not on the server; the core then tries the parent set
      if (!response.ok) return [];
      const size = Number(response.headers.get('Content-Length')) || 0;
      if (size >= LARGE_SAMPLE_BYTES && confirmLarge && !confirmLarge({ name, size })) {
        controller.abort();
        return [];
      }
      const blob = await readBody(response, (progress) => onProgress?.({ name, ...progress }));
      await cache?.put(request, new Response(blob, { headers: { 'Content-Type': 'application/zip' } })).catch(() => {});
      return [{ fileName: `${name}.zip`, bytes: new Uint8Array(await blob.arrayBuffer()) }];
    } catch {
      return [];
    }
  }
  return [];
}
