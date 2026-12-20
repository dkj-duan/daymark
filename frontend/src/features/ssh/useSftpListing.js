/* 远端目录按会话保存，只有该会话最新一次请求可以更新目录。 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../../lib/api.js';
import { visitDirectory } from './sftpFs.js';

export function useSftpListing(sessionId, enabled) {
  const [snapshots, setSnapshots] = useState({});
  const latest = useRef(snapshots);
  latest.current = snapshots;
  const requests = useRef(new Map());

  const load = useCallback(async (sid, path = '', step = 0) => {
    if (!sid) return;
    requests.current.get(sid)?.abort();
    const controller = new AbortController();
    requests.current.set(sid, controller);
    setSnapshots((old) => ({ ...old, [sid]: { list: old[sid]?.list, history: old[sid]?.history, busy: true } }));
    const params = new URLSearchParams({ session_id: sid, path });
    try {
      const list = await api('GET', `/api/ssh/sftp/list?${params}`, undefined, { signal: controller.signal });
      if (!controller.signal.aborted) setSnapshots((old) => ({
        ...old, [sid]: { list, history: visitDirectory(old[sid]?.history, list.path, step) },
      }));
    } catch (error) {
      if (!controller.signal.aborted) {
        setSnapshots((old) => ({
          ...old, [sid]: { list: old[sid]?.list, history: old[sid]?.history, failedPath: path,
            failedStep: step, error: error.message || '目录读取失败' },
        }));
      }
    } finally {
      if (requests.current.get(sid) === controller) requests.current.delete(sid);
    }
  }, []);

  useEffect(() => {
    if (enabled && sessionId && !latest.current[sessionId]?.list && !requests.current.has(sessionId)) {
      load(sessionId);
    }
  }, [enabled, sessionId, load]);

  useEffect(() => () => {
    requests.current.forEach((controller) => controller.abort());
    requests.current.clear();
  }, []);

  const forget = useCallback((sid) => {
    requests.current.get(sid)?.abort();
    requests.current.delete(sid);
    setSnapshots(({ [sid]: ignored, ...remaining }) => remaining);
  }, []);
  const refresh = useCallback((sid, { onlyLoaded = false } = {}) => {
    const { list, failedPath, failedStep } = latest.current[sid] || {};
    if (!requests.current.has(sid) && (list || !onlyLoaded)) {
      load(sid, onlyLoaded ? list?.path : failedPath ?? list?.path, onlyLoaded ? 0 : failedStep);
    }
  }, [load]);

  const current = snapshots[sessionId];
  return { ...current, busy: current ? !!current.busy : enabled && !!sessionId, load, refresh, forget };
}
