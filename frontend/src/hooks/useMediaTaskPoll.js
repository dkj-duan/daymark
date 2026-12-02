import { useCallback, useEffect, useRef } from 'react';
import { api } from '../lib/api.js';

const ACTIVE = new Set(['queued', 'running']);

function delay(ms, signal) {
  return new Promise((resolve) => {
    if (signal.aborted) { resolve(); return; }
    const stop = () => {
      window.clearTimeout(timer);
      signal.removeEventListener('abort', stop);
      resolve();
    };
    const timer = window.setTimeout(stop, ms);
    signal.addEventListener('abort', stop, { once: true });
  });
}

export function useMediaTaskPoll() {
  const current = useRef(null);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; current.current?.abort(); };
  }, []);

  return useCallback(async (endpoint, id, onUpdate) => {
    if (!mounted.current) throw new DOMException('已离开任务页面', 'AbortError');
    current.current?.abort();
    const controller = new AbortController();
    current.current = controller;
    let failures = 0;
    while (!controller.signal.aborted) {
      let task;
      try {
        task = await api('GET', `${endpoint}?job_id=${encodeURIComponent(id)}`, undefined, { signal: controller.signal });
      } catch (error) {
        if (controller.signal.aborted) break;
        failures += 1;
        if (error.status === 404 || failures >= 3) throw new Error(`无法读取任务进度，可在后台任务中心查看。${error.message || ''}`);
        await delay(800 * failures, controller.signal);
        continue;
      }
      if (controller.signal.aborted) break;
      failures = 0;
      onUpdate(task);
      if (!ACTIVE.has(task.status)) return task;
      await delay(800, controller.signal);
    }
    throw new DOMException('已离开任务页面', 'AbortError');
  }, []);
}

export function mediaTaskError(task) {
  if (task.error) return task.error;
  if (task.status === 'cancelled') return '任务已取消';
  return '处理失败';
}
