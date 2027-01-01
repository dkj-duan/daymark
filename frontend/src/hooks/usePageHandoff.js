import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';

const MIN_SKELETON_VISIBLE = 220;
const PREPARATION_TIMEOUT = 25000;

export default function usePageHandoff(initial = false) {
  const [entry, setEntry] = useState(() => initial ? { token: {} } : null);
  const token = entry?.token;
  const shownAt = useRef(0);
  const start = useCallback(() => setEntry({ token: {} }), []);
  const cancel = useCallback(() => setEntry(null), []);

  useLayoutEffect(() => {
    if (entry && !entry.readyAt && !entry.timedOut) shownAt.current = performance.now();
  }, [entry]);

  const ready = useCallback(() => {
    const readyAt = shownAt.current + MIN_SKELETON_VISIBLE;
    const now = performance.now();
    setEntry((old) => {
      if (!old || old.token !== token || old.timedOut || old.readyAt) return old;
      return now >= readyAt ? null : { ...old, readyAt };
    });
  }, [token]);

  useEffect(() => {
    if (!entry || entry.timedOut) return undefined;
    const contentReady = !!entry.readyAt;
    const delay = contentReady ? Math.max(0, entry.readyAt - performance.now()) : PREPARATION_TIMEOUT;
    const timer = setTimeout(() => {
      setEntry((old) => old !== entry ? old : contentReady ? null : { ...entry, timedOut: true });
    }, delay);
    return () => clearTimeout(timer);
  }, [entry]);

  return { entry, start, cancel, ready };
}
