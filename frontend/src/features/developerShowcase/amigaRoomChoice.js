// Demos use the Amiga Kickstart the player has already saved in their own browser profile
// (the same IndexedDB store and Kickstart URL source the normal Amiga rooms use). Nothing is
// uploaded or served by the site. Room 'amiga' wants the A500 Kickstart, 'amiga_aga' the A1200 one.
const DB_NAME = 'oldstylegaming-kickstarts';
const STORE = 'roms';
export const A500_KEY = 'amiga-a500-kickstart-clean';
export const A1200_KEY = 'amiga-aga-a1200-kickstart-clean';
export const KICKSTART_URL_KEY = 'amiga-kickstart-source-url';

/** Pure choice so it can be tested: prefer A500, fall back to a saved A1200, else try the URL source. */
export function pickAmigaRoom({ hasA500, hasA1200 }) {
  if (hasA500) return 'amiga';
  if (hasA1200) return 'amiga_aga';
  return 'amiga';
}

function hasStoredKey(key) {
  return new Promise((resolve) => {
    try {
      const open = indexedDB.open(DB_NAME, 1);
      open.onupgradeneeded = () => open.result.createObjectStore(STORE);
      open.onerror = () => resolve(false);
      open.onsuccess = () => {
        const db = open.result;
        const request = db.transaction(STORE, 'readonly').objectStore(STORE).count(key); // existence only; no ROM bytes read
        request.onsuccess = () => { db.close(); resolve(request.result > 0); };
        request.onerror = () => { db.close(); resolve(false); };
      };
    } catch {
      resolve(false);
    }
  });
}

export async function chooseAmigaRoomSystem() {
  const [hasA500, hasA1200] = await Promise.all([hasStoredKey(A500_KEY), hasStoredKey(A1200_KEY)]);
  return pickAmigaRoom({ hasA500, hasA1200 });
}
