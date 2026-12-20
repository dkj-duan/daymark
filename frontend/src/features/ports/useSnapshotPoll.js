import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../../lib/api.js';

// 同一视图的请求串行执行，离开当前视图或隐藏页面时停止轮询。
export default function useSnapshotPoll(active, path, accept, seconds) {
  const [interval, setIntervalSeconds] = useState(seconds);
  const [paused, setPaused] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const trigger = useRef(null);
  const refreshNow = useCallback(() => trigger.current?.(), []);

  useEffect(() => {
    if (!active) return undefined;
    let timer;
    let request;
    setBusy(false);
    async function refresh() {
      if (request || document.hidden) return;
      clearTimeout(timer);
      request = new AbortController();
      const { signal } = request;
      setBusy(true);
      try {
        const data = await api('GET', path, undefined, { signal });
        if (!signal.aborted) {
          accept(data);
          setError('');
        }
      } catch (e) {
        if (!signal.aborted) setError(e.message || '刷新失败');
      } finally {
        if (!signal.aborted) {
          request = null;
          setBusy(false);
          if (!paused && !document.hidden) timer = setTimeout(refresh, interval * 1000);
        }
      }
    }
    function visibility() {
      if (document.hidden) clearTimeout(timer);
      else if (!paused) refresh();
    }
    trigger.current = refresh;
    visibility();
    document.addEventListener('visibilitychange', visibility);
    return () => {
      document.removeEventListener('visibilitychange', visibility);
      trigger.current = null;
      clearTimeout(timer);
      request?.abort();
    };
  }, [active, paused, interval, accept, path]);

  return { interval, setIntervalSeconds, paused, setPaused, busy, error, refresh: refreshNow };
}
