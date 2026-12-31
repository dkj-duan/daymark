/* 收件箱多格式智能内容渲染器：
 * 自动识别并美化 Markdown / JSON / 报错日志 / CSV·TSV 表格 / KV 键值 / 代码片段 / 纯文本（含自动超链接），
 * 同时支持一键切换「原文」或手动指定任意视图格式，兼顾可读性与精确核对。 */
import React, { useEffect, useMemo, useState } from 'react';
import { Button, Select, Tooltip } from 'antd';
import { CopyOutlined } from '@ant-design/icons';
import { Markdown } from '../../lib/markdown.jsx';

export const FORMAT_META = {
  markdown: { label: 'Markdown', tone: 'blue' },
  json: { label: 'JSON', tone: 'purple' },
  log: { label: '日志 / 报错', tone: 'orange' },
  csv: { label: '表格', tone: 'cyan' },
  kv: { label: '键值', tone: 'green' },
  code: { label: '代码', tone: 'indigo' },
  plain: { label: '正文', tone: 'neutral' },
};

const FORMAT_OPTIONS = [
  { value: 'auto', label: '智能排版' },
  { value: 'markdown', label: 'Markdown' },
  { value: 'json', label: 'JSON' },
  { value: 'log', label: '日志高亮' },
  { value: 'code', label: '代码' },
  { value: 'csv', label: '表格 (CSV/TSV)' },
  { value: 'kv', label: '键值表' },
  { value: 'raw', label: '原文' },
];

const URL_SPLIT_RE = /(https?:\/\/[^\s<>"'()（）\u4e00-\u9fa5]+)/gi;

function tryParseJson(text) {
  const s = String(text || '').trim();
  if (!s || (s[0] !== '{' && s[0] !== '[')) return null;
  try {
    const val = JSON.parse(s);
    if (val !== null && typeof val === 'object') return val;
  } catch {
    /* not valid json */
  }
  return null;
}

function parseCsvLine(line, sep) {
  if (sep === '\t') return line.split('\t').map((c) => c.trim());
  const out = [];
  let cur = '';
  let inQ = false;
  for (let i = 0; i < line.length; i += 1) {
    const ch = line[i];
    if (ch === '"') {
      if (inQ && line[i + 1] === '"') { cur += '"'; i += 1; }
      else inQ = !inQ;
    } else if (ch === sep && !inQ) {
      out.push(cur.trim());
      cur = '';
    } else {
      cur += ch;
    }
  }
  out.push(cur.trim());
  return out;
}

function tryParseCsv(text) {
  const lines = String(text || '').split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  if (lines.length < 2 || lines.length > 300) return null;
  const sep = lines[0].includes('\t') ? '\t' : (lines[0].includes(',') ? ',' : '');
  if (!sep) return null;
  // 含明显 Markdown 语法时不误判为 CSV
  if (/^\s*(?:#{1,4}\s|\d+\.\s+\*\*|[-*]\s+\*\*|```)/.test(lines[0])) return null;
  const rows = lines.map((l) => parseCsvLine(l, sep));
  const colCount = rows[0].length;
  if (colCount < 2 || colCount > 20) return null;
  const consistent = rows.filter((r) => r.length === colCount).length;
  if (consistent / rows.length < 0.85) return null;
  return { headers: rows[0], rows: rows.slice(1), colCount };
}

function tryParseKv(text) {
  const lines = String(text || '').split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  if (lines.length < 2 || lines.length > 200) return null;
  // 排除带序号的列表（如 1. **repo**: 描述）
  if (lines.some((l) => /^\d+[.)]\s/.test(l) || l.includes('**'))) return null;
  const pairs = [];
  for (const line of lines) {
    if (line.startsWith('#') || line.startsWith('//')) continue;
    const eq = line.match(/^([A-Za-z_][A-Za-z0-9_.\-/]{0,48})\s*=\s*(.*)$/);
    if (eq) { pairs.push([eq[1], eq[2]]); continue; }
    const col = line.match(/^([A-Za-z0-9_\u4e00-\u9fa5.\-/]{1,36})\s*[:：]\s+(.+)$/);
    if (col && !/^https?$/i.test(col[1])) { pairs.push([col[1], col[2]]); continue; }
    return null;
  }
  return pairs.length >= 2 ? pairs : null;
}

function looksLikeLog(text) {
  const lines = String(text || '').split(/\r?\n/).filter((l) => l.trim());
  if (lines.length < 2) return false;
  let hits = 0;
  for (const l of lines.slice(0, 60)) {
    if (/\b(?:ERROR|WARN(?:ING)?|INFO|DEBUG|FATAL|CRITICAL|TRACE)\b/.test(l)
      || /(?:Traceback \(most recent call last\)|^\s+File ".*", line \d+|^\s+at\s+[\w.$<>]+\(.*:\d+|Exception:|Error:|\b50[0234]\b|\bOOM\b)/i.test(l)
      || /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}/.test(l)) {
      hits += 1;
    }
  }
  return hits >= 2 || (hits >= 1 && /Traceback|Exception:|^\s+at\s+/m.test(text));
}

function looksLikeCode(text) {
  const s = String(text || '').trim();
  if (!s) return false;
  if (/^\s*(?:SELECT|INSERT|UPDATE|DELETE|CREATE|ALTER|WITH)\b[\s\S]+\b(?:FROM|TABLE|INTO|SET)\b/i.test(s)) return true;
  if (/^\s*(?:<!DOCTYPE|<html|<svg|<xml|<\?xml)/i.test(s)) return true;
  if (/^\s*(?:curl\s+-|#!\/bin\/|docker\s+|kubectl\s+|systemctl\s+|nginx\s+)/m.test(s)) return true;
  const codeSignals = [
    /^\s*(?:import|from|export|const|let|var|function|class|def|async\s+def|package|func)\s+\w+/m,
    /=>\s*\{|\bfunction\s*\(|\breturn\s+[^;]+;/m,
    /^\s*(?:if|for|while|try|except|catch)\s*[({:]/m,
  ];
  const score = codeSignals.reduce((acc, re) => acc + (re.test(s) ? 1 : 0), 0);
  return score >= 2;
}

function looksLikeMarkdown(text) {
  const s = String(text || '');
  if (/(?:^|\n)\s*```/.test(s)) return true;
  if (/(?:^|\n)\s*#{1,4}\s+\S/.test(s)) return true;
  if (/\*\*[^*\n]{1,120}\*\*/.test(s)) return true;
  if (/\[[^\]]+\]\(https?:\/\/[^)\s]+\)/.test(s)) return true;
  if (/(?:^|\n)\s*\|.+\|\s*(?:\n\s*\|[\s:|-]+\|)/.test(s)) return true;
  if (/(?:^|\n)\s*[-*]\s+\[(?: |x|X)\]\s+/.test(s)) return true;
  const listLines = (s.match(/(?:^|\n)\s*(?:\d+[.)]|[-*])\s+\S/g) || []).length;
  if (listLines >= 2) return true;
  const quotes = (s.match(/(?:^|\n)\s*>\s+\S/g) || []).length;
  if (quotes >= 1 && s.includes('\n')) return true;
  return false;
}

export function detectInboxFormat(text) {
  const raw = String(text || '').trim();
  if (!raw) return 'plain';
  if (tryParseJson(raw) !== null) return 'json';
  if (looksLikeMarkdown(raw)) return 'markdown';
  if (looksLikeLog(raw)) return 'log';
  if (tryParseKv(raw) !== null) return 'kv';
  if (tryParseCsv(raw) !== null) return 'csv';
  if (looksLikeCode(raw)) return 'code';
  return 'plain';
}

/** 语法着色 JSON 渲染（纯轻量正则，无外部依赖、支持大文本不卡顿）。 */
function JsonView({ text, onCopy }) {
  const pretty = useMemo(() => {
    const parsed = tryParseJson(text);
    return parsed !== null ? JSON.stringify(parsed, null, 2) : String(text || '');
  }, [text]);

  const html = useMemo(() => {
    const esc = pretty.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    return esc.replace(
      /("(\\u[a-zA-Z0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(?:true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)/g,
      (match) => {
        let cls = 'tok-num';
        if (/^"/.test(match)) cls = /:$/.test(match) ? 'tok-key' : 'tok-str';
        else if (/true|false/.test(match)) cls = 'tok-bool';
        else if (/null/.test(match)) cls = 'tok-null';
        return `<span class="${cls}">${match}</span>`;
      },
    );
  }, [pretty]);

  return (
    <div className="ib-fmt-json">
      <div className="ib-fmt-subbar">
        <span>已自动格式化 · {pretty.split('\n').length} 行</span>
        <Button size="small" type="text" icon={<CopyOutlined />} onClick={() => onCopy(pretty, '已复制格式化 JSON')}>
          复制美化 JSON
        </Button>
      </div>
      <pre className="ib-code-pre" dangerouslySetInnerHTML={{ __html: html }} />
    </div>
  );
}

/** 报错与服务器日志高亮视图。 */
function LogView({ text }) {
  const lines = useMemo(() => String(text || '').split(/\r?\n/), [text]);
  return (
    <div className="ib-log-view">
      {lines.map((line, idx) => {
        const isErr = /\b(?:ERROR|FATAL|CRITICAL|Exception|Traceback|OOM|50[0234]|panic)\b/i.test(line);
        const isWarn = !isErr && /\b(?:WARN|WARNING|DEPRECATED|TIMEOUT)\b/i.test(line);
        const isOk = !isErr && !isWarn && /\b(?:SUCCESS|OK|READY|STARTED|200)\b/.test(line);
        const cls = isErr ? ' is-err' : isWarn ? ' is-warn' : isOk ? ' is-ok' : '';
        return (
          <div className={`ib-log-line${cls}`} key={idx}>
            <span className="ib-log-ln">{idx + 1}</span>
            <span className="ib-log-txt">{line || ' '}</span>
          </div>
        );
      })}
    </div>
  );
}

/** CSV / TSV 结构化表格视图。 */
function CsvView({ text }) {
  const parsed = useMemo(() => tryParseCsv(text), [text]);
  if (!parsed) return <div className="ib-copy-body">{text}</div>;
  return (
    <div className="ib-csv-wrap">
      <div className="ib-fmt-subbar">
        <span>共 {parsed.rows.length} 行 × {parsed.colCount} 列</span>
      </div>
      <div className="ib-csv-scroll">
        <table className="ib-csv-table">
          <thead>
            <tr>
              {parsed.headers.map((h, i) => <th key={i}>{h || `列 ${i + 1}`}</th>)}
            </tr>
          </thead>
          <tbody>
            {parsed.rows.map((row, ri) => (
              <tr key={ri}>
                {parsed.headers.map((_, ci) => <td key={ci}>{row[ci] ?? ''}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/** KV 键值表格视图。 */
function KvView({ text, onCopy }) {
  const pairs = useMemo(() => tryParseKv(text), [text]);
  if (!pairs) return <div className="ib-copy-body">{text}</div>;
  return (
    <div className="ib-kv-wrap">
      <div className="ib-kv-grid">
        {pairs.map(([k, v], i) => {
          const vl = v.toLowerCase();
          const toneCls = /^(true|ok|yes|enabled|active|running|up)$/.test(vl)
            ? ' is-yes'
            : /^(false|error|failed|down|disabled|no)$/.test(vl) ? ' is-no' : '';
          return (
            <div className="ib-kv-row" key={`${k}-${i}`}>
              <span className="ib-kv-k">{k}</span>
              <span className={`ib-kv-v${toneCls}`}>
                <span>{v || '—'}</span>
                {v && (
                  <Tooltip title="复制该值" mouseEnterDelay={0.15}>
                    <button type="button" className="ib-kv-copy" onClick={() => onCopy(v, '已复制值')}>
                      <CopyOutlined />
                    </button>
                  </Tooltip>
                )}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

/** 代码块高亮视图（懒加载项目已内置的 highlight.js）。 */
function CodeView({ text }) {
  const [hlHtml, setHlHtml] = useState(null);
  const [lang, setLang] = useState('');

  useEffect(() => {
    let alive = true;
    setHlHtml(null);
    setLang('');
    import('highlight.js/lib/common')
      .then((mod) => {
        if (!alive) return;
        const hljs = mod.default || mod;
        const res = hljs.highlightAuto(String(text || '').slice(0, 30000));
        setHlHtml(res.value);
        setLang(res.language || '');
      })
      .catch(() => { /* 无高亮时优雅回退等宽代码展示 */ });
    return () => { alive = false; };
  }, [text]);

  return (
    <div className="ib-fmt-code">
      {lang && (
        <div className="ib-fmt-subbar">
          <span>识别语言：{lang.toUpperCase()}</span>
        </div>
      )}
      {hlHtml ? (
        <pre className="ib-code-pre hljs" dangerouslySetInnerHTML={{ __html: hlHtml }} />
      ) : (
        <pre className="ib-code-pre">{text}</pre>
      )}
    </div>
  );
}

/** 普通文本：自动把裸链接变成可点击超链接，保持清晰阅读行高。 */
function PlainView({ text }) {
  const parts = useMemo(() => String(text || '').split(URL_SPLIT_RE), [text]);
  return (
    <div className="ib-copy-body">
      {parts.map((part, idx) => (
        /^https?:\/\//i.test(part) ? (
          <a
            key={idx}
            className="ib-inline-link"
            href={part.replace(/[.,;:!?，。；：！？]+$/, '')}
            target="_blank"
            rel="noopener noreferrer"
          >
            {part}
          </a>
        ) : (
          <React.Fragment key={idx}>{part}</React.Fragment>
        )
      ))}
    </div>
  );
}

export default function InboxContentView({ text, itemId, onCopy }) {
  const [mode, setMode] = useState('auto');

  useEffect(() => {
    setMode('auto');
  }, [itemId]);

  const detected = useMemo(() => detectInboxFormat(text), [text]);
  const activeFormat = mode === 'auto' ? detected : mode;
  const badge = activeFormat === 'raw'
    ? { label: '原文', tone: 'neutral' }
    : (FORMAT_META[activeFormat] || FORMAT_META.plain);
  const lineCount = text ? text.split(/\r?\n/).length : 0;
  const charCount = text ? text.length : 0;

  const renderContent = () => {
    if (activeFormat === 'raw') return <div className="ib-copy-body is-raw">{text}</div>;
    if (activeFormat === 'markdown') {
      return (
        <div className="ib-md-body">
          <Markdown text={text} />
        </div>
      );
    }
    if (activeFormat === 'json') return <JsonView text={text} onCopy={onCopy} />;
    if (activeFormat === 'log') return <LogView text={text} />;
    if (activeFormat === 'csv') return <CsvView text={text} />;
    if (activeFormat === 'kv') return <KvView text={text} onCopy={onCopy} />;
    if (activeFormat === 'code') return <CodeView text={text} />;
    return <PlainView text={text} />;
  };

  return (
    <>
      <div className="ib-copy-head">
        <span className="ib-copy-label">
          <span className="ib-fmt-pill" data-tone={badge.tone}>{badge.label}</span>
          <em>{charCount} 字{lineCount > 1 ? ` · ${lineCount} 行` : ''}</em>
        </span>
        <div className="ib-copy-tools">
          <Select
            size="small"
            variant="filled"
            className="ib-fmt-select"
            value={mode}
            options={FORMAT_OPTIONS}
            onChange={setMode}
            popupMatchSelectWidth={false}
          />
          <Button size="small" type="text" icon={<CopyOutlined />} onClick={() => onCopy(text)}>
            复制
          </Button>
        </div>
      </div>
      {renderContent()}
    </>
  );
}
