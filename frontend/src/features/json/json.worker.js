/* JSON 工作台后台线程：大文本解析与格式化。结构化克隆只回传一次，
 * 超过 32M 字符的文档不再回传 data（树/查询在页面侧已关闭）。
 */
import { parseJsonText, stringifyJson } from './core/parse.js';

function formatResult(parsed, options) {
  if (parsed.mode === 'jsonl') {
    const items = (parsed.jsonl?.items || []).map((x) => x.value);
    return items.map((v) => JSON.stringify(v)).join('\n');
  }
  if (options.minify) return JSON.stringify(parsed.data);
  return stringifyJson(parsed.data, {
    indent: options.indent ?? 2,
    sortKeys: !!options.sortKeys,
  });
}

self.onmessage = (event) => {
  const { id, kind, text, options = {} } = event.data || {};
  const started = performance.now();
  try {
    const parsed = parseJsonText(text, options);
    if (kind === 'format') {
      if (!parsed.ok) throw new Error(parsed.error?.message || 'JSON 不合法');
      postMessage({
        id,
        ok: true,
        text: formatResult(parsed, options),
        mode: parsed.mode,
        elapsedMs: performance.now() - started,
      });
      return;
    }
    const result = {
      ...parsed,
      data: options.wantData ? parsed.data : undefined,
    };
    // JSONL 的逐行明细与 data 一样是整份文档；只统计时不要克隆回主线程
    if (!options.wantData && result.jsonl) {
      result.jsonl = { ...result.jsonl, items: undefined };
    }
    postMessage({
      id,
      ok: true,
      result,
      elapsedMs: performance.now() - started,
    });
  } catch (e) {
    postMessage({ id, ok: false, error: e?.message || '解析失败' });
  }
};
