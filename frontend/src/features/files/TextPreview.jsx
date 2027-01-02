import React, { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp } from 'antd';
import { EditOutlined, LeftOutlined, RightOutlined, SaveOutlined, SearchOutlined } from '@ant-design/icons';
import { api } from '../../lib/api.js';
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

function DiffView({ text }) {
  const lines = useMemo(() => text.split(/\r?\n/), [text]);
  return (
    <div className="pv-diff fm-scroll">
      {lines.map((line, i) => {
        let cls = 'ctx';
        if (line.startsWith('diff ') || line.startsWith('index ') || line.startsWith('--- ') || line.startsWith('+++ ')) cls = 'hdr';
        else if (line.startsWith('@@')) cls = 'hunk';
        else if (line.startsWith('+')) cls = 'add';
        else if (line.startsWith('-')) cls = 'del';
        return (
          <div className={`pv-diff-line ${cls}`} key={i}>
            <span className="pv-diff-no">{i + 1}</span>
            <span className="pv-diff-txt">{line || ' '}</span>
          </div>
        );
      })}
    </div>
  );
}

function Reader({ file, data, tail, setTail }) {
  const { message } = AntApp.useApp();
  const [query, setQuery] = useState('');
  const [index, setIndex] = useState(0);
  const [manualPage, setManualPage] = useState(tail ? Infinity : 0);
  const [raw, setRaw] = useState(false);
  const [wrap, setWrap] = useState(() => !/\.(py|js|jsx|ts|tsx|java|c|cpp|h|hpp|cs|go|rs|sh|ps1|sql|css|html|htm|xml|yml|yaml|toml|ini|json|har|diff|patch)$/i.test(file.name));
  const [editing, setEditing] = useState(false);
  const [savedText, setSavedText] = useState(null);
  const [savedMtime, setSavedMtime] = useState(file.mtime ?? null);
  const [draft, setDraft] = useState('');
  const [saving, setSaving] = useState(false);
  const search = useRef(null);
  const body = useRef(null);
  const source = savedText !== null ? savedText : (data.text || '');
  const canEdit = !data.truncated && file.kind !== 'office' && !file.entry
    && (file.size == null || file.size <= 512 * 1024);

  useEffect(() => {
    setEditing(false);
    setSavedText(null);
    setSavedMtime(file.mtime ?? null);
    setDraft('');
  }, [file.path, file.mtime]);

  const beginEdit = () => {
    setDraft(source);
    setEditing(true);
  };

  const saveEdit = async () => {
    if (saving) return;
    setSaving(true);
    try {
      const res = await api('POST', '/api/files/write', {
        path: file.path,
        content: draft,
        expected_mtime: savedMtime,
      });
      setSavedText(draft);
      setSavedMtime(res.mtime ?? savedMtime);
      setEditing(false);
      message.success(`已保存 ${file.name}`);
    } catch (e) {
      message.error(e.message || '保存失败');
    } finally {
      setSaving(false);
    }
  };
  const isHtml = /\.(html?|xhtml)$/i.test(file.name) && !data.truncated && source.length <= 400000;
  const isDiff = /\.(diff|patch)$/i.test(file.name) && !data.truncated && source.length <= 160000;
  const formatted = useMemo(() => /\.(json|har)$/i.test(file.name) && !data.truncated
    ? formattedJson(source) : '', [file.name, source, data.truncated]);
  const text = (!raw && formatted) || source;
  const pages = useMemo(() => textPages(text, !query && (data.kind === 'markdown' || isHtml || isDiff) ? 160000 : 24000), [text, query, data.kind, isHtml, isDiff]);
  const matches = useMemo(() => textMatches(text, query), [text, query]);
  const match = matches[index] ?? -1;
  const page = match < 0 ? Math.min(manualPage, pages.length - 1) : pages.findLastIndex(offset => offset <= match);
  const start = pages[page];
  const end = pages[page + 1] || text.length;
  const markdown = data.kind === 'markdown' && !data.truncated && source.length <= 48000;
  const hasRichMode = markdown || isHtml || isDiff || Boolean(formatted);
  const rich = !raw && !query && pages.length === 1;
  const richToggleLabel = isHtml ? (raw ? '网页预览' : '源码')
    : isDiff ? (raw ? '差异视图' : '原文')
    : (raw ? '查看排版' : '原文');
  const move = direction => {
    if (matches.length) setIndex(i => (i + direction + matches.length) % matches.length);
  };
  useEffect(() => {
    const key = e => {
      if (editing && (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        e.preventDefault();
        void saveEdit();
        return;
      }
      if (!editing && (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'f') {
        e.preventDefault(); search.current?.select();
      }
    };
    document.addEventListener('keydown', key);
    return () => document.removeEventListener('keydown', key);
  }, [editing, draft, savedMtime, saving]); // eslint-disable-line react-hooks/exhaustive-deps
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
      {editing ? (
        <>
          {draft !== source && <small className="pv-edit-dirty">未保存</small>}
          <button type="button" disabled={saving} onClick={saveEdit}><SaveOutlined /> {saving ? '保存中…' : '保存'}</button>
          <button type="button" disabled={saving} onClick={() => setEditing(false)}>取消</button>
        </>
      ) : (
        <>
          {canEdit && <button type="button" title="快速编辑文本并保存" onClick={beginEdit}><EditOutlined /> 编辑</button>}
          {!(rich && (markdown || isHtml || isDiff)) && <button aria-pressed={wrap} title="切换自动换行" onClick={() => setWrap(v => !v)}>换行</button>}
          {hasRichMode && <button aria-pressed={raw} onClick={() => {
            setRaw(!raw); setIndex(0); setManualPage(0);
          }}>{richToggleLabel}</button>}
          {data.truncated && file.kind !== 'office' && <button onClick={() => setTail(!tail)}>{tail ? '读开头' : '读末尾'}</button>}
        </>
      )}
    </div>
    {data.note && !editing && <div className="fm-prev-note">{data.note}</div>}
    {editing ? (
      <textarea
        className="fm-text-editor fm-scroll"
        aria-label={`编辑 ${file.name}`}
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Escape') {
            e.preventDefault();
            e.stopPropagation();
            setEditing(false);
          }
        }}
        spellCheck={false}
        autoFocus
      />
    ) : !text ? <div className="pv-empty">文件内容为空</div>
      : rich && markdown ? <div className="fm-md fm-scroll"><Markdown text={text} /></div>
      : rich && isHtml ? <iframe className="pv-html-frame" sandbox="" title={file.name} srcDoc={source} />
      : rich && isDiff ? <DiffView text={source} />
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
