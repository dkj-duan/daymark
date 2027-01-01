import { useEffect, useState } from 'react';
import { usePagePending } from '../components/PagePreparation.jsx';
import { api } from '../lib/api.js';

export default function useWorkspaceQuery(url, revision, isActive) {
  const [snapshot, setSnapshot] = useState(null);

  useEffect(() => {
    if (!url) return undefined;
    const controller = new AbortController();
    let timer;
    let fetching = false;
    const read = async () => {
      if (fetching || controller.signal.aborted) return;
      fetching = true;
      window.clearTimeout(timer);
      let delay = 4500;
      try {
        const result = await api('GET', url, undefined, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setSnapshot({ url, result, error: '' });
        if (isActive?.(result)) delay = 1200;
      } catch (error) {
        if (controller.signal.aborted) return;
        setSnapshot((previous) => ({ url,
          result: error.status !== 404 && previous?.url === url ? previous.result : null,
          error: error.message }));
      } finally {
        fetching = false;
        if (!controller.signal.aborted) timer = window.setTimeout(read, document.hidden ? 30000 : delay);
      }
    };
    const refreshVisible = () => { if (!document.hidden) read(); };
    read();
    window.addEventListener('focus', refreshVisible);
    document.addEventListener('visibilitychange', refreshVisible);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
      window.removeEventListener('focus', refreshVisible);
      document.removeEventListener('visibilitychange', refreshVisible);
    };
  }, [url, revision, isActive]);

  usePagePending(!!url && snapshot?.url !== url);
  return snapshot?.url === url ? snapshot : null;
}
