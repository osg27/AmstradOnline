// Browser half of encrypted Developer Showcase delivery (practical copy protection, not
// unbreakable DRM). The game is only ever held decrypted in memory: no Blob URLs, no
// Cache Storage, IndexedDB, localStorage or sessionStorage.
import { API_BASE_URL, apiFetch } from '../../api/client';
import { chooseAmigaRoomSystem } from './amigaRoomChoice';
import { createBrowserKeys, decryptGrant, safeProtectedReturn, toBase64 } from './protectedCrypto';

const base = '/auth/developers';
async function authorised(path, options = {}) {
  const token = localStorage.getItem('token');
  return fetch(`${API_BASE_URL}${base}${path}`, {
    cache: 'no-store', credentials: 'omit', ...options,
    headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(options.headers || {}) },
  });
}

/** Authorise, download ciphertext and decrypt in memory. The demo clock has NOT started yet. */
export async function openProtectedGame(gameId, mode = 'preview') {
  const keys = await createBrowserKeys();
  const grant = await apiFetch(`${base}/games/${gameId}/sessions`, {
    method: 'POST', body: JSON.stringify({ client_key: toBase64(keys.publicRaw), mode }),
  });
  try {
    const response = await authorised(`/sessions/${grant.session_id}/content`);
    if (!response.ok) {
      const body = await response.json().catch(() => null);
      throw new Error(body?.detail || 'Could not download the demo');
    }
    const bytes = await decryptGrant(grant, new Uint8Array(await response.arrayBuffer()), keys.privateKey);
    return { grant, bytes };
  } catch (error) {
    endProtectedSession(grant.session_id);
    throw error;
  }
}

/** Call once the emulator has loaded the game: this is when the countdown begins. */
export async function reportProtectedLoaded(sessionId) {
  return apiFetch(`${base}/sessions/${sessionId}/started`, { method: 'POST' });
}

/** Best-effort, also safe during page unload. */
export function endProtectedSession(sessionId) {
  if (!sessionId) return;
  authorised(`/sessions/${sessionId}`, { method: 'DELETE', keepalive: true }).catch(() => {});
}

/** Remember what to launch. Metadata only: no game bytes ever touch storage. */
export async function launchProtectedGame({ game, mode = 'preview', returnTo, navigate }) {
  if (!game.room_system) throw new Error('Playback is not enabled for this system yet');
  // Use whichever Amiga Kickstart the player has saved on their profile (A500, else A1200).
  const roomSystem = game.room_system === 'amiga' ? await chooseAmigaRoomSystem() : game.room_system;
  const room = await apiFetch('/rooms/create', {
    method: 'POST',
    body: JSON.stringify({ system: roomSystem, hosting_mode: 'solo', party_max_players: 2, arcade_multiplayer: false }),
  });
  const id = `developer-${game.id}`;
  sessionStorage.setItem('oldstylegaming:pendingLocalGame', JSON.stringify({
    id, source: 'developer-showcase', title: game.title, system: game.system, roomSystem,
    developerGameId: game.id, mode, purchaseUrl: game.purchase_url || '', returnTo: safeProtectedReturn(returnTo),
  }));
  navigate(`/room/${room.room_code}?localGame=${encodeURIComponent(id)}`);
}
