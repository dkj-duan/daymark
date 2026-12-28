import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../lib/api.js';

/* 统一异步流式 AI 任务轮询 Hook：
 * 收敛 /api/ai/chat/result 轮询、/api/ai/chat/stop 取消、计时器与卸载清理。
 */
export function useAiChatJob({ pollMs = 240 } = {}) {
  const [text, setText] = useState('');
  const [reasoning, setReasoning] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [elapsedMs, setElapsedMs] = useState(0);
  const [model, setModel] = useState('');

  const jobIdRef = useRef('');
  const pollTimerRef = useRef(null);
  const tickTimerRef = useRef(null);
  const inFlightRef = useRef(false);
  const startAtRef = useRef(0);
  const mountedRef = useRef(true);

  const clearTimers = useCallback(() => {
    clearInterval(pollTimerRef.current);
    clearInterval(tickTimerRef.current);
    pollTimerRef.current = null;
    tickTimerRef.current = null;
    inFlightRef.current = false;
  }, []);

  const stop = useCallback(async () => {
    const id = jobIdRef.current;
    clearTimers();
    if (mountedRef.current) setBusy(false);
    if (id) {
      jobIdRef.current = '';
      try {
        await api('POST', '/api/ai/chat/stop', { job_id: id });
      } catch { /* 停止请求失败不阻塞 */ }
    }
  }, [clearTimers]);

  const start = useCallback(async (endpoint, payload, { onDone } = {}) => {
    await stop();
    setText('');
    setReasoning('');
    setError('');
    setElapsedMs(0);
    setBusy(true);
    startAtRef.current = Date.now();

    try {
      const res = await api('POST', endpoint, payload);
      if (!mountedRef.current) return null;
      const jobId = res?.job_id || '';
      if (!jobId) {
        setBusy(false);
        setError(res?.error || '未能启动 AI 任务');
        return null;
      }
      jobIdRef.current = jobId;
      if (res.model) setModel(res.model);

      tickTimerRef.current = setInterval(() => {
        if (mountedRef.current) setElapsedMs(Date.now() - startAtRef.current);
      }, 200);

      pollTimerRef.current = setInterval(async () => {
        if (inFlightRef.current || !jobIdRef.current) return;
        inFlightRef.current = true;
        try {
          const r = await api('GET', `/api/ai/chat/result?job_id=${encodeURIComponent(jobIdRef.current)}`);
          if (!mountedRef.current) return;
          if (typeof r.text === 'string') setText(r.text);
          if (typeof r.reasoning === 'string') setReasoning(r.reasoning);
          if (r.error) setError(r.error);
          if (r.done) {
            clearTimers();
            jobIdRef.current = '';
            setBusy(false);
            setElapsedMs(Date.now() - startAtRef.current);
            onDone?.(r);
          }
        } catch (err) {
          if (mountedRef.current) {
            clearTimers();
            jobIdRef.current = '';
            setBusy(false);
            setError(err.message || '读取 AI 结果失败');
          }
        } finally {
          inFlightRef.current = false;
        }
      }, pollMs);

      return jobId;
    } catch (err) {
      if (mountedRef.current) {
        clearTimers();
        setBusy(false);
        setError(err.message || '启动 AI 任务失败');
      }
      return null;
    }
  }, [clearTimers, pollMs, stop]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      clearTimers();
    };
  }, [clearTimers]);

  return {
    text,
    reasoning,
    busy,
    error,
    elapsedMs,
    model,
    start,
    stop,
    setText,
    setReasoning,
    setError,
  };
}
