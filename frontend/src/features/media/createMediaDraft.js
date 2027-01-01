import { useCallback, useSyncExternalStore } from 'react';

export function createMediaDraft() {
  const values = new Map();
  const listeners = new Set();
  const subscribe = (listener) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  };

  return function useDraft(key, initial) {
    if (!values.has(key)) values.set(key, typeof initial === 'function' ? initial() : initial);
    const get = useCallback(() => values.get(key), [key]);
    const set = useCallback((update) => {
      const next = typeof update === 'function' ? update(values.get(key)) : update;
      if (Object.is(next, values.get(key))) return;
      values.set(key, next);
      listeners.forEach((listener) => listener());
    }, [key]);
    return [useSyncExternalStore(subscribe, get), set];
  };
}
