import React, { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react';
import { LeftOutlined, RightOutlined, SearchOutlined } from '@ant-design/icons';
import { useLanguageExtension } from '../../lib/codeLang.js';
import { Markdown } from '../../lib/markdown.jsx';
import { usePreviewRequest } from './usePreviewRequest.js';
import { formattedJson, textMatches, textPages } from './previewText.js';

const CodeMirror = lazy(() => import('@uiw/react-codemirror'));
const setup = { lineNumbers: true, foldGutter: false, highlightActiveLine: false,
  autocompletion: false, bracketMatching: false, closeBrackets: false, searchKeymap: false };

function RichCode({ file, text, wrap }) {
  const lang = useLanguageExtension(file.name);
  const theme = () => document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
  const [mode, setMode] = useState(theme);
  const [wrapExt, setWrapExt] = useState(null);
  useEffect(() => {
    const observer = new MutationObserver(() => setMode(theme()));
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    if (!wrap || wrapExt) return;
    let alive = true;
    import('@uiw/react-codemirror').then((mod) => {
      if (alive && mod.EditorView?.lineWrapping) setWrapExt(mod.EditorView.lineWrapping);
    }).catch(() => {});
    return () => { alive = false; };
  }, [wrap, wrapExt]);
  const plain = <pre className={`fm-text fm-scroll${wrap ? '' : ' pv-text-nowrap'}`}>{text}</pre>;
  if (!lang) return plain;
  const extensions = wrap && wrapExt ? [lang, wrapExt] : [lang];
  return <div className="fm-code"><Suspense fallback={plain}>
    <CodeMirror value={text} height="100%" theme={mode} extensions={extensions} editable={false} basicSetup={setup} />
  </Suspense></div>;
}

function Reader({ file, data, tail, setTail }) {
  const [query, setQuery] = useState('');
  const [index, setIndex] = useState(0);
  const [manualPage, setManualPage] = useState(tail ? Infinity : 0);
  const [raw, setRaw] = useState(false);
  const [wrap, setWrap] = useState(() => !/\.(py|js|jsx|ts|tsx|java|c|cpp|h|hpp|cs|go|rs|sh|ps1|sql|css|html|xml|yml|yaml|toml|ini|json|har)$/i.test(file.name));
  const search = useRef(null);
  const body = useRef(null);
  const source = data.text || '';
  const formatted = useMemo(() => /\.(json|har)$/i.test(file.name) && !data.truncated
    ? formattedJson(source) : '', [file.name, source, data.truncated]);
  const text = (!raw && formatted) || source;
  const pages = useMemo(() => textPages(text, !query && data.kind === 'markdown' ? 48000 : 24000), [text, query, data.kind]);
  const matches = useMemo(() => textMatches(text, query), [text, query]);
  const match = matches[index] ?? -1;
  const page = match < 0 ? Math.min(manualPage, pages.length - 1) : pages.findLastIndex(offset => offset <= match);
  const start = pages[page];
  const end = pages[page + 1] || text.length;
  const markdown = data.kind === 'markdown' && !data.truncated && source.length <= 48000;
  const rich = !raw && !query && pages.length === 1;
  const move = direction => {
    if (matches.length) setIndex(i => (i + direction + matches.length) % matches.length);
  };
  useEffect(() => {
    const key = e => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'f') {
        e.preventDefault(); search.current?.select();
      }
    };
    document.addEventListener('keydown', key);
    return () => document.removeEventListener('keydown', key);
  }, []);
  useEffect(() => {
    if (!body.current) return;
    const mark = body.current.querySelector('mark');
    if (mark) mark.scrollIntoView({ block: 'center', inline: 'nearest' });
    else body.current.scrollTop = tail && manualPage === Infinity ? body.current.scrollHeight : 0;
  }, [page, match, query, tail, manualPage]);
  return <div className="fm-text-wrap">
    <div className="pv-tools">
      <label className="pv-find"><SearchOutlined />
        <input ref={search} placeholder="查找预览内容" aria-label="查找预览内容" maxLength={160} value={query}
          onChange={e => { setQuery(e.target.value); setIndex(0); }}
          onKeyDown={e => {
            if (e.key === 'Enter') { e.preventDefault(); move(e.shiftKey ? -1 : 1); }
            if (e.key === 'Escape' && query) { e.preventDefault(); setQuery(''); }
          }} />
        {query && <small>{matches.length ? (index + 1) + '/' + matches.length + (matches.length === 5000 ? '+' : '') : '无结果'}</small>}
      </label>
      {query && <><button title="上一处" onClick={() => move(-1)}><LeftOutlined /></button>
        <button title="下一处" onClick={() => move(1)}><RightOutlined /></button></>}
      <span className="fm-spacer" />
      {data.encoding && <small>{data.encoding.replace('utf-8-sig', 'UTF-8').toUpperCase()}</small>}
      {!(rich && markdown) && <button aria-pressed={wrap} title="切换自动换行" onClick={() => setWrap(v => !v)}>换行</button>}
      {(markdown || formatted) && <button aria-pressed={raw} onClick={() => {
        setRaw(!raw); setIndex(0); setManualPage(0);
      }}>{raw ? '查看排版' : '原文'}</button>}
      {data.truncated && file.kind !== 'office' && <button onClick={() => setTail(!tail)}>{tail ? '读开头' : '读末尾'}</button>}
    </div>
    {data.note && <div className="fm-prev-note">{data.note}</div>}
    {!text ? <div className="pv-empty">文件内容为空</div>
      : rich && markdown ? <div className="fm-md fm-scroll"><Markdown text={text} /></div>
      : rich ? <RichCode file={file} text={text} wrap={wrap} />
      : <pre className={`fm-text fm-scroll${wrap ? '' : ' pv-text-nowrap'}`} ref={body}>{match < 0 ? text.slice(start, end) : <>
        {text.slice(start, match)}<mark>{text.slice(match, match + query.length)}</mark>
        {text.slice(match + query.length, end)}</>}</pre>}
    {(data.truncated || pages.length > 1) && <div className="pv-tools pv-text-status">
      <small>{data.truncated ? (tail ? '文件末尾摘录' : '文件开头摘录') : '分段阅读'} · {text.length.toLocaleString()} 字</small>
      {pages.length > 1 && <>
        <span className="fm-spacer" />
        <button title="上一段" disabled={!page} onClick={() => { setManualPage(page - 1); setQuery(''); }}><LeftOutlined /></button>
        <small>{page + 1} / {pages.length}</small>
        <button title="下一段" disabled={page === pages.length - 1} onClick={() => { setManualPage(page + 1); setQuery(''); }}><RightOutlined /></button>
      </>}
    </div>}
  </div>;
}

export default function TextPreview({ file }) {
  const [tail, setTail] = useState(false);
  const state = usePreviewRequest('text', file.path, tail ? '&tail=1' : '');
  if (!state.data) return <div className="pv-empty">{state.error || '正在读取…'}</div>;
  return <Reader file={file} data={state.data} tail={tail} setTail={setTail} />;
}
