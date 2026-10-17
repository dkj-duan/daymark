/* 文档解析状态：小文本同步解析，大文本交给 worker；超过 32M 字符只算
 * 统计与错误，不再把 data 拉回主线程（树/查询在页面侧关闭）。
 */
import { useEffect, useRef, useState } from 'react';
import { parseJsonText, stringifyJson } from './core/parse.js';
import { workerRequest } from './core/workerClient.js';

export const WORKER_THRESHOLD = 1.5 * 1024 * 1024;
export const DATA_LIMIT = 32 * 1024 * 1024;

const EMPTY_STATE = {
  status: 'empty', result: null, elapsed: 0, fromWorker: false, note: '',
};

function isReady(result) {
  return !!result?.ok;
}

export function useJsonDoc(text, {
  lenient = false, jsonl = 'auto', enabled = true,
} = {}) {
  const [state, setState] = useState(EMPTY_STATE);
  const requestRef = useRef(0);

  useEffect(() => {
    const raw = String(text ?? '');
    if (!enabled) {
      setState(EMPTY_STATE);
      return undefined;
    }
    if (!raw.trim()) {
      setState(EMPTY_STATE);
      return undefined;
    }
    const request = requestRef.current + 1;
    requestRef.current = request;
    let alive = true;
    const options = { lenient: !!lenient, jsonl };
    const wantsData = raw.length <= DATA_LIMIT;
    setState((prev) => ({ ...prev, status: 'parsing' }));
    const delay = raw.length >= WORKER_THRESHOLD ? 420 : 160;
    const timer = setTimeout(async () => {
      const started = performance.now();
      let result;
      let fromWorker = false;
      let note = '';
      try {
        if (raw.length >= WORKER_THRESHOLD) {
          try {
            const got = await workerRequest('parse', { text: raw, options, wantData: wantsData });
            result = got.result;
            fromWorker = true;
          } catch (e) {
            if (raw.length >= 4 * 1024 * 1024) throw e;
            result = parseJsonText(raw, options);
            note = `后台线程不可用，已同步解析：${e.message}`;
          }
        } else {
          result = parseJsonText(raw, options);
        }
        if (!alive || request !== requestRef.current) return;
        setState({
          status: isReady(result) ? (wantsData ? 'ready' : 'large') : 'error',
          result,
          elapsed: performance.now() - started,
          fromWorker,
          note,
        });
      } catch (e) {
        if (!alive || request !== requestRef.current) return;
        setState({
          status: 'error',
          result: null,
          elapsed: performance.now() - started,
          fromWorker,
          note: note || e.message || '解析失败',
        });
      }
    }, delay);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [text, lenient, jsonl, enabled]);

  return state;
}

/** 格式化/压缩后的文本（保留 JSONL 的行结构）。 */
export async function formatJsonText(text, {
  indent = 2, sortKeys = false, lenient = false, jsonl = 'auto', minify = false,
} = {}) {
  if (text.length >= WORKER_THRESHOLD) {
    try {
      const got = await workerRequest('format', {
        text,
        options: { lenient, jsonl, indent, sortKeys, minify },
      });
      return got.text;
    } catch {
      /* 后台失败时走下面的同步链；大文档可能慢，但至少能出结果 */
    }
  }
  const parsed = parseJsonText(text, { lenient, jsonl });
  if (!parsed.ok) throw new Error(parsed.error?.message || 'JSON 不合法');
  if (parsed.mode === 'jsonl') {
    return parsed.jsonl.items.map((x) => JSON.stringify(x.value)).join('\n');
  }
  return minify
    ? JSON.stringify(parsed.data)
    : stringifyJson(parsed.data, { indent, sortKeys });
}
