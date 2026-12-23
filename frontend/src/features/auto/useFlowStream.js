import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../../lib/api.js';

const IDLE_MS = 120000;
const MAX_MS = 15 * 60000;
const initial = { busy: false, paused: false, ready: false, controlling: false, progress: '', draft: '' };
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const control = (id, action) => api('POST', '/api/auto/flow-chat/control', { job_id: id, action });
const stop = id => { if (id) control(id, 'stop').catch(() => {}); };

function describe(st) {
  const stages = {
    thinking: '分析需求',
    probing: st.tool ? `探测环境（${st.tool}）` : '探测环境',
    drafting: st.draft ? '正在回复' : '分析上下文',
    building: '生成节点',
    nudge: '组织流程',
    checking: '校验流程',
    submitted: '汇总校验结果',
  };
  const size = st.state === 'building' ? ' · ' + st.argument_chars + ' 字' : '';
  return (stages[st.state] || '等待模型') + size + ' · 第 ' + (st.turn || 1) + ' 轮 · ' + Math.floor((st.elapsed_ms || 0) / 1000) + 's';
}

export default function useFlowStream(message) {
  const active = useRef(null);
  const [state, setState] = useState(initial);
  const detach = useCallback(() => {
    const current = active.current;
    active.current = null;
    current?.abort.abort();
    stop(current?.id);
  }, []);
  useEffect(() => detach, [detach]);
  const resetStream = useCallback(() => { detach(); setState(initial); }, [detach]);

  const onControl = useCallback(async action => {
    const job = active.current;
    if (!job?.id || job.pending) return;
    job.pending = true;
    setState(prev => ({ ...prev, controlling: true }));
    try {
      const result = await control(job.id, action);
      if (job !== active.current) return;
      job.minRevision = result.revision || 0;
      setState(prev => ({ ...prev, paused: !!result.paused }));
    } catch (err) {
      if (job === active.current) message.error(err.message || '操作失败，请重试');
    } finally {
      job.pending = false;
      if (job === active.current) setState(prev => ({ ...prev, controlling: false }));
    }
  }, [message]);

  const stream = useCallback(async (request, onStart) => {
    if (active.current) return null;
    const job = { abort: new AbortController(), minRevision: 0 };
    active.current = job;
    setState({ ...initial, busy: true, progress: '准备上下文' });
    try {
      const start = await api('POST', '/api/auto/flow-chat', request);
      job.id = start.job_id;
      if (job !== active.current) { stop(job.id); return null; }
      onStart(start);
      setState(prev => ({ ...prev, ready: true }));
      let revision = -1;
      let misses = 0;
      let lastBeat = Date.now();
      let started = lastBeat;
      let pauseStart = 0;
      // 后端在新片段到达时唤醒请求，短暂合并高频增量，避免逐字重排画布。
      while (job === active.current) {
        let st;
        try {
          st = await api('GET', '/api/auto/compile/status?job_id=' + encodeURIComponent(job.id) + '&since=' + revision,
            undefined, { signal: job.abort.signal });
          misses = 0;
        } catch (err) {
          if (job !== active.current) return null;
          if (++misses >= 3 || err.status === 404) throw err;
          await sleep(400 * misses);
          continue;
        }
        if (job !== active.current) return null;
        if (st.status !== 'running') return st;
        const now = Date.now();
        if (st.revision !== revision) lastBeat = now;
        revision = st.revision ?? -1;
        if (revision >= job.minRevision || revision < 0) {
          setState(prev => ({ ...prev, draft: st.draft || '', paused: !!st.paused, progress: describe(st) }));
        }
        if (st.paused) {
          if (!pauseStart) pauseStart = now;
        } else {
          if (pauseStart) { started += now - pauseStart; lastBeat = now; pauseStart = 0; }
          if (now - lastBeat > IDLE_MS || now - started > MAX_MS) throw new Error('编排等待超时，请检查模型连接后重试');
        }
        await sleep(70);
      }
      return null;
    } catch (err) {
      if (job !== active.current) return null;
      stop(job.id);
      throw err;
    } finally {
      if (job === active.current) { active.current = null; setState(initial); }
    }
  }, []);
  return { stream, resetStream, controls: { ...state, onControl } };
}
