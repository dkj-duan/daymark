import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../../lib/api.js';

const endpoint = '/api/home/closeout/draft';

export default function useCloseoutDraft(day) {
  const [view, setView] = useState({ md: '', saved: null, base: null });
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const model = useRef(null);
  const timer = useRef(null);
  const inFlight = useRef(null);
  const mounted = useRef(false);

  const hydrate = useCallback(({ saved, draft }) => {
    const md = draft?.content_md ?? saved ?? '';
    const base = draft ? draft.base_md : saved;
    model.current = { md, saved, base, persisted: md, revision: draft?.revision ?? null };
    setView({ md, saved, base });
    setError('');
    setStatus(draft ? '已恢复草稿' : saved !== null ? '已保存' : '');
  }, []);

  const flush = useCallback((keepalive = false) => {
    clearTimeout(timer.current);
    timer.current = null;
    if (inFlight.current) return inFlight.current;
    if (!model.current || model.current.md === model.current.persisted) return Promise.resolve(model.current);

    // 同一个编辑器串行落盘。写入期间继续输入时，上一笔完成后再写最新内容。
    const write = async () => {
      const current = model.current;
      if (mounted.current) { setError(''); setStatus('保存草稿中'); }
      try {
        while (current.md !== current.persisted) {
          const payload = { day, md: current.md, base_md: current.base, draft_revision: current.revision };
          const result = await api('PUT', endpoint, payload, {
            keepalive: keepalive && new TextEncoder().encode(JSON.stringify(payload)).length < 60000,
          });
          current.revision = result.draft?.revision ?? null;
          current.persisted = payload.md;
        }
        if (mounted.current) setStatus(current.revision ? '草稿已暂存' : current.saved !== null ? '已保存' : '');
        return current;
      } catch (e) {
        if (mounted.current) {
          setError(e.message || '无法保存草稿');
          setStatus('草稿未暂存');
        }
        throw e;
      }
    };
    inFlight.current = write().finally(() => { inFlight.current = null; });
    return inFlight.current;
  }, [day]);

  const change = (md) => {
    if (!model.current || model.current.md === md) return;
    model.current.md = md;
    setView((prior) => ({ ...prior, md }));
    if (inFlight.current || timer.current !== null) return;
    setStatus('待暂存');
    timer.current = setTimeout(() => { flush().catch(() => { /* 编辑器已提示失败，保留正文供重试。 */ }); }, 450);
  };

  const markSaved = (md) => {
    model.current = { md, saved: md, base: md, persisted: md, revision: null };
    setView({ md, saved: md, base: md });
    setError('');
    setStatus('已保存');
  };

  useEffect(() => {
    mounted.current = true;
    const flushInBackground = () => flush(true).catch((e) => console.warn('日报草稿暂存失败', e.message));
    const onVisibility = () => { if (document.hidden) flushInBackground(); };
    window.addEventListener('pagehide', flushInBackground);
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      mounted.current = false;
      window.removeEventListener('pagehide', flushInBackground);
      document.removeEventListener('visibilitychange', onVisibility);
      flushInBackground();
    };
  }, [flush]);

  return { ...view, status, error, hydrate, change, flush, markSaved };
}
