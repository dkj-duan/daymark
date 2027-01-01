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
    return pollMediaTask(endpoint, id, onUpdate, controller.signal);
  }, []);
}

export async function pollMediaTask(endpoint, id, onUpdate, signal = new AbortController().signal) {
  let failures = 0;
  while (!signal.aborted) {
    let task;
    try {
      task = await api('GET', `${endpoint}?job_id=${encodeURIComponent(id)}`, undefined, { signal: signal });
    } catch (error) {
      if (signal.aborted) break;
      failures += 1;
      if (error.status === 404 || failures >= 3) throw new Error(`无法读取任务进度，可在后台任务中心查看。${error.message || ''}`);
      await delay(800 * failures, signal);
      continue;
    }
    if (signal.aborted) break;
    failures = 0;
    onUpdate(task);
    if (!ACTIVE.has(task.status)) return task;
    await delay(800, signal);
  }
  throw new DOMException('已离开任务页面', 'AbortError');
}

export async function submitMediaTask(endpoint, payload) {
  const task = await api('POST', endpoint, payload);
  if (!task.job_id) throw new Error('任务启动失败');
  return task;
}

export function controlMediaTask(id, action, payload = {}) {
  return api('POST', `/api/media-tasks/${encodeURIComponent(id)}/${action}`, payload);
}

export async function waitForMediaTask(endpoint, id, onUpdate) {
  const task = await pollMediaTask(endpoint, id, onUpdate);
  if (task.status !== 'done' && !task.result) {
    if (task.status === 'cancelled') throw new DOMException(mediaTaskError(task), 'AbortError');
    throw new Error(mediaTaskError(task));
  }
  return task;
}

export function mediaTaskError(task) {
  if (task.error) return task.error;
  if (task.status === 'cancelled') return '任务已取消';
  return '处理失败';
}
