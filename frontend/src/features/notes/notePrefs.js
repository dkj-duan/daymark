import { useEffect, useState } from 'react';

export const AUTOSAVE_MS = 1500;
export const LIST_HASH = '#/notes';
export const LAST_NOTE_KEY = 'daymark_notes_last_uid';
export const RAIL_MIN = 220;
export const RAIL_MAX = 420;
export const RAIL_DEFAULT = 292;
export const MAX_NOTE_CACHE = 12;

export function readLastNoteUid() {
  try {
    return (localStorage.getItem(LAST_NOTE_KEY) || '').trim();
  } catch {
    return '';
  }
}

export function writeLastNoteUid(uid) {
  try {
    if (uid) localStorage.setItem(LAST_NOTE_KEY, String(uid));
    else localStorage.removeItem(LAST_NOTE_KEY);
  } catch {
    /* ignore */
  }
}

export function prefBool(key, fallback) {
  try {
    const v = localStorage.getItem(key);
    return v == null ? fallback : v !== '0';
  } catch {
    return fallback;
  }
}

export function prefNum(key, fallback, min, max) {
  try {
    const raw = localStorage.getItem(key);
    if (raw == null || raw === '') return fallback;
    const n = Number(raw);
    if (Number.isFinite(n)) return Math.max(min, Math.min(max, n));
  } catch {
    /* ignore */
  }
  return fallback;
}

export function useMediaQuery(query) {
  const [matches, setMatches] = useState(() => (
    typeof window !== 'undefined' && window.matchMedia
      ? window.matchMedia(query).matches
      : false
  ));
  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return undefined;
    const m = window.matchMedia(query);
    const onChange = () => setMatches(m.matches);
    onChange();
    m.addEventListener?.('change', onChange);
    return () => m.removeEventListener?.('change', onChange);
  }, [query]);
  return matches;
}

export function isImageFile(f) {
  return (f?.type || '').startsWith('image/')
    || /\.(png|jpe?g|gif|webp|bmp|svg|avif)$/i.test(f?.name || '');
}
