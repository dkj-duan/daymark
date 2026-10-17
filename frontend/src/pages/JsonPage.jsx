/** JSON 工作台（#/json）：左编辑右洞察，一屏完成 看 / 查 / 转 / 比。
 *
 *  处理全部在前端完成（本地、不上传）：解析、树、JSONPath、转换、结构 diff。
 *  超过 32MB 的本地文件切到「大文件模式」，由 vigil/tools/json_tools.py
 *  逐块读写；页面只收统计与输出路径。
 *
 *  项目约定：工具页满幅（page-tool），根节点带 .page 才能吃到 base.css 的
 *  max-width:none；矮窗/窄窗内部分栏各自滚动，不让整页横滚。
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, Dropdown, Select, Spin, Switch,
} from 'antd';
import {
  CodeOutlined, CompressOutlined, CopyOutlined, DeleteOutlined, DownloadOutlined,
  FileTextOutlined, FolderOpenOutlined, FormatPainterOutlined, MoreOutlined,
  SortAscendingOutlined, WarningOutlined,
} from '@ant-design/icons';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import { useSkeleton } from '../lib/ui.jsx';
import { api } from '../lib/api.js';
import { allowUserPath } from '../lib/util.js';
import { stripInParam } from '../features/files/fmShared.jsx';
import JsonEditor from '../features/json/JsonEditor.jsx';
import JsonTree from '../features/json/JsonTree.jsx';
import JsonQuery from '../features/json/JsonQuery.jsx';
import JsonConvert from '../features/json/JsonConvert.jsx';
import JsonSchemaPanel from '../features/json/JsonSchemaPanel.jsx';
import JsonStats from '../features/json/JsonStats.jsx';
import JsonDiff from '../features/json/JsonDiff.jsx';
import JsonBatch from '../features/json/JsonBatch.jsx';
import LargeFilePanel from '../features/json/LargeFilePanel.jsx';
import { useJsonDoc, formatJsonText } from '../features/json/useJsonDoc.js';
import { useDarkTheme } from '../features/json/useDarkTheme.js';
import {
  DATA_LIMIT, INSPECT_TABS, MODE_TABS, OPT_KEY, SAMPLES,
  docStatusText, docTone, jsonlOption, loadOpts,
} from '../features/json/options.js';
import {
  base64Decode, base64Encode, formatBytes, sortKeysDeep, stringifyJson,
} from '../features/json/core/parse.js';
import { setAtPath } from '../features/json/core/path.js';
import {
  decodeTextBuffer, downloadText, pickNativeJsonFile, readFileText,
} from '../features/json/fileIo.js';
import '../styles/json.css';
import '../styles/json-panels.css';

export default function JsonPage({ initialIn = null, initialIns = [] }) {
  const { message, modal } = AntApp.useApp();
  const dark = useDarkTheme();
  const [opts, setOpts] = useState(loadOpts);
  const [mode, setMode] = useState('edit');
  const [source, setSource] = useState('');
  const [sourceName, setSourceName] = useState('untitled.json');
  const [sourceSize, setSourceSize] = useState(null);
  const [largeFile, setLargeFile] = useState(null);
  const [importing, setImporting] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState('');
  const [diffA, setDiffA] = useState('');
  const [diffB, setDiffB] = useState('');
  const [batchItems, setBatchItems] = useState([]);
  const [revealRequest, setRevealRequest] = useState(null);
  const [docEpoch, setDocEpoch] = useState(0);
  const lastGoodRef = useRef(undefined);
  const fileInputRef = useRef(null);
  const editorViewRef = useRef(null);
  const bodyRef = useRef(null);
  const lastInRef = useRef('');

  const jsonlMode = jsonlOption(opts.jsonl);
  const doc = useJsonDoc(source, {
    lenient: opts.lenient,
    jsonl: jsonlMode,
    enabled: mode === 'edit' && !largeFile,
  });
  const data = doc.result?.ok ? doc.result.data : undefined;
  const isJsonl = doc.result?.mode === 'jsonl';
  const editable = doc.status === 'ready' && data !== undefined && !isJsonl;
  const warnings = (doc.result?.duplicates?.length || 0) + (doc.result?.bigInts?.length || 0);
  const hasSource = !!source.trim();
  const isParsing = doc.status === 'parsing';
  // 解析通常一两百毫秒：延迟出现，避免每个键都闪一下进度条
  const showBusy = useSkeleton(isParsing, { delay: 220, minShow: 260 });
  const stableStatus = docStatusText({ ...doc, status: 'ready' });
  const keepOldStatus = isParsing && !showBusy && lastGoodRef.current !== undefined;
  const statusText = largeFile ? '大文件 · 流式处理'
    : (keepOldStatus ? stableStatus : docStatusText(doc));
  const tone = largeFile ? 'warn' : (keepOldStatus ? 'ok' : docTone(doc));
  const showInspector = hasSource && doc.status !== 'large';
  const showBar = hasSource && !largeFile;
  const panelData = doc.status === 'ready' ? data : lastGoodRef.current;
  const stats = doc.result?.stats || null;
  const bytesLabel = sourceSize != null ? formatBytes(sourceSize) : `${source.length.toLocaleString()} 字符`;

  const setOptsPatch = useCallback((patch) => {
    setOpts((prev) => ({ ...prev, ...patch }));
  }, []);

  useEffect(() => {
    const timer = setTimeout(() => {
      try { localStorage.setItem(OPT_KEY, JSON.stringify(opts)); } catch { /* ignore */ }
    }, 300);
    return () => clearTimeout(timer);
  }, [opts]);

  const notifyUndo = useCallback((text, prevSource) => {
    message.open({
      type: 'success',
      duration: 5,
      content: (
        <span>
          {text}
          <Button
            type="link"
            size="small"
            onClick={() => { setSource(prevSource); setSourceSize(null); }}
          >
            撤销
          </Button>
        </span>
      ),
    });
  }, [message]);

  const applySource = useCallback((text, { name, size } = {}) => {
    lastGoodRef.current = undefined;
    setDocEpoch((n) => n + 1);
    setSource(text ?? '');
    if (name) setSourceName(name);
    setSourceSize(size == null ? null : size);
    setLargeFile(null);
  }, []);

  useEffect(() => {
    if (doc.status === 'ready' && data !== undefined) lastGoodRef.current = data;
  }, [doc.status, data]);

  useEffect(() => {
    if (!hasSource) lastGoodRef.current = undefined;
  }, [hasSource]);

  const replaceWithUndo = useCallback((next, note) => {
    const prev = source;
    setSource(next);
    setSourceSize(null);
    notifyUndo(note, prev);
  }, [source, notifyUndo]);

  const jumpToError = useCallback(() => {
    const view = editorViewRef.current;
    const err = doc.result?.error;
    if (!view || !err) return;
    const lineNo = Math.max(1, Math.min(err.line || 1, view.state.doc.lines));
    const line = view.state.doc.line(lineNo);
    const pos = Math.min(line.to, line.from + Math.max(0, (err.column || 1) - 1));
    view.dispatch({ selection: { anchor: pos }, scrollIntoView: true });
    view.focus();
  }, [doc.result]);

  const formatNow = useCallback(async (minify) => {
    if (!source.trim()) return;
    setBusy(minify ? 'minify' : 'format');
    try {
      const out = await formatJsonText(source, {
        indent: opts.indent, lenient: opts.lenient, jsonl: jsonlMode, minify,
      });
      const next = minify || out.endsWith('\n') ? out : `${out}\n`;
      replaceWithUndo(next, minify ? '已压缩' : '已格式化');
    } catch (e) {
      message.error(e.message || '处理失败');
    } finally {
      setBusy('');
    }
  }, [source, opts.indent, opts.lenient, jsonlMode, replaceWithUndo, message]);

  const sortKeysNow = useCallback(() => {
    if (data === undefined) {
      message.warning('先输入一段合法 JSON');
      return;
    }
    try {
      if (isJsonl) {
        const next = doc.result.jsonl.items
          .map((x) => JSON.stringify(sortKeysDeep(x.value))).join('\n');
        replaceWithUndo(next, '已按键排序');
        return;
      }
      replaceWithUndo(`${stringifyJson(sortKeysDeep(data), { indent: opts.indent })}\n`, '已按键排序');
    } catch (e) {
      message.error(e.message || '排序失败');
    }
  }, [data, isJsonl, doc.result, opts.indent, replaceWithUndo, message]);

  const transformText = useCallback((kind) => {
    try {
      if (kind === 'escape') {
        replaceWithUndo(JSON.stringify(source), '已转义为 JSON 字符串');
        return;
      }
      if (kind === 'unescape') {
        if (typeof data !== 'string') throw new Error('当前文档不是 JSON 字符串');
        replaceWithUndo(data, '已还原字符串');
        return;
      }
      if (kind === 'base64') {
        replaceWithUndo(JSON.stringify(base64Encode(source)), '已 Base64 编码');
        return;
      }
      if (kind === 'decode64') {
        if (typeof data !== 'string') throw new Error('当前文档不是 Base64 字符串');
        replaceWithUndo(base64Decode(data), '已 Base64 解码');
        return;
      }
      if (kind === 'to-jsonl') {
        if (!Array.isArray(data)) throw new Error('只有顶层数组可以拆成 JSONL');
        replaceWithUndo(data.map((x) => JSON.stringify(x)).join('\n'), '已拆成 JSONL');
        setOptsPatch({ jsonl: 'auto' });
        return;
      }
      if (kind === 'from-jsonl') {
        if (!isJsonl) throw new Error('当前文档不是 JSONL');
        replaceWithUndo(`${stringifyJson(data, { indent: opts.indent })}\n`, '已合并为 JSON 数组');
        setOptsPatch({ jsonl: 'auto' });
      }
    } catch (e) {
      message.error(e.message || '转换失败');
    }
  }, [source, data, isJsonl, opts.indent, replaceWithUndo, setOptsPatch, message]);

  const handleTreeEdit = useCallback((path, value) => {
    if (data === undefined || isJsonl) {
      message.info('JSONL 请在左侧编辑器里修改');
      return;
    }
    try {
      const nextData = setAtPath(data, path, value);
      replaceWithUndo(`${stringifyJson(nextData, { indent: opts.indent })}\n`, `已修改 ${path}`);
    } catch (e) {
      message.error(e.message || '修改失败');
    }
  }, [data, isJsonl, opts.indent, replaceWithUndo, message]);

  const applyValue = useCallback((value) => {
    try {
      replaceWithUndo(`${stringifyJson(value, { indent: opts.indent })}\n`, '已用结果替换文档');
    } catch (e) {
      message.error(e.message || '替换失败');
    }
  }, [opts.indent, replaceWithUndo, message]);

  const applyText = useCallback((text) => {
    const next = text.endsWith('\n') ? text : `${text}\n`;
    replaceWithUndo(next, '已用转换结果替换文档');
  }, [replaceWithUndo]);

  const copySource = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(source);
      message.success('已复制当前文档');
    } catch {
      message.warning('复制失败，请手动选择内容复制');
    }
  }, [source, message]);

  const downloadSource = useCallback(() => {
    const name = /\.(json|jsonl|ndjson)$/i.test(sourceName) ? sourceName : 'data.json';
    downloadText(source, name);
  }, [source, sourceName]);

  const loadPath = useCallback(async (path) => {
    setImporting(true);
    try {
      await allowUserPath(path);
      const info = await api('GET', `/api/files/info?path=${encodeURIComponent(path)}`);
      if (info.kind === 'dir') throw new Error('这是一个目录，请选择 JSON 文件');
      if (info.size > DATA_LIMIT) {
        setLargeFile({ path: info.path, name: info.name, size: info.size });
        setSource('');
        setSourceName(info.name);
        setSourceSize(info.size);
        setMode('edit');
        return;
      }
      const res = await fetch(`/api/files/raw?path=${encodeURIComponent(path)}`);
      if (!res.ok) throw new Error(`读取文件失败（HTTP ${res.status}）`);
      const text = decodeTextBuffer(await res.arrayBuffer());
      applySource(text, { name: info.name, size: info.size });
      setOptsPatch({ jsonl: 'auto', lenient: /\.jsonc$/i.test(info.name) });
      setMode('edit');
    } catch (e) {
      message.error(e.message || '打开文件失败');
    } finally {
      setImporting(false);
    }
  }, [applySource, message]);

  const loadBrowserFile = useCallback(async (file) => {
    if (!file) return;
    if (file.size > DATA_LIMIT) {
      message.warning('浏览器选择的文件超过 32MB，请用桌面端「打开文件」走本地流式处理');
      return;
    }
    setImporting(true);
    try {
      const text = await readFileText(file);
      applySource(text, { name: file.name, size: file.size });
      setMode('edit');
      setOptsPatch({ jsonl: 'auto', lenient: /\.jsonc$/i.test(file.name) });
    } catch (e) {
      message.error(e.message || '读取文件失败');
    } finally {
      setImporting(false);
    }
  }, [applySource, message, setOptsPatch]);

  const openFile = useCallback(async () => {
    if (window.pywebview?.api?.pick_compare_file) {
      const path = await pickNativeJsonFile();
      if (path) await loadPath(path);
      return;
    }
    fileInputRef.current?.click();
  }, [loadPath]);

  const loadSample = useCallback((key) => {
    const sample = SAMPLES.find((x) => x.key === key);
    if (!sample) return;
    applySource(sample.text, { name: sample.name, size: null });
    setOptsPatch({ lenient: sample.key === 'config', jsonl: 'auto' });
    setMode('edit');
  }, [applySource, setOptsPatch]);

  const handleDrop = useCallback((e) => {
    e.preventDefault();
    const files = Array.from(e.dataTransfer?.files || []);
    if (!files.length) return;
    if (files.length > 1) {
      message.info('多个文件请切到「批量处理」标签再拖入');
      return;
    }
    loadBrowserFile(files[0]);
  }, [loadBrowserFile, message]);

  const clearAll = useCallback(() => {
    if (!source && !largeFile) return;
    modal.confirm({
      title: '清空当前文档？',
      content: '未保存的内容会丢失，结构对比与批量队列不受影响。',
      okText: '清空',
      okButtonProps: { danger: true },
      onOk: () => {
        lastGoodRef.current = undefined;
        setDocEpoch((n) => n + 1);
        setSource('');
        setSourceSize(null);
        setSourceName('untitled.json');
        setLargeFile(null);
        setMode('edit');
        setTimeout(() => editorViewRef.current?.focus(), 0);
      },
    });
  }, [source, largeFile, modal]);

  const switchMode = useCallback((next) => {
    if (next === 'diff' && !diffA && source.trim()) setDiffA(source);
    setMode(next);
  }, [diffA, source]);

  const onReveal = useCallback((path) => {
    setOptsPatch({ tab: 'tree' });
    setRevealRequest({ path, nonce: Date.now() });
  }, [setOptsPatch]);

  const onEditorReady = useCallback((view) => {
    editorViewRef.current = view;
    // 进来就能直接 Ctrl+V：空态不再盖一层浮层
    setTimeout(() => view.focus(), 0);
  }, []);

  /* 焦点不在任何输入框时，页面级接收粘贴：点过按钮/空白后 Ctrl+V 也不会落空。 */
  useEffect(() => {
    const onPaste = (e) => {
      const target = e.target instanceof Element ? e.target : null;
      if (target?.closest('.cm-editor, .ant-modal, .ant-dropdown, .ant-select-dropdown, input, textarea, [contenteditable="true"]')) {
        return;
      }
      const text = e.clipboardData?.getData('text/plain');
      if (!text) return;
      e.preventDefault();
      applySource(text, { name: 'pasted.json', size: null });
      setTimeout(() => editorViewRef.current?.focus(), 0);
    };
    window.addEventListener('paste', onPaste);
    return () => window.removeEventListener('paste', onPaste);
  }, [applySource]);

  /* 文件页「发去 JSON 处理」：单文件直接载入，多文件进批量队列。 */
  const inKey = (initialIns?.length ? initialIns : (initialIn ? [initialIn] : [])).join('|');
  useEffect(() => {
    if (!inKey || lastInRef.current === inKey) return;
    lastInRef.current = inKey;
    const paths = inKey.split('|');
    const run = async () => {
      setImporting(true);
      try {
        const rows = await Promise.all(paths.map(async (path) => {
          await allowUserPath(path);
          const info = await api('GET', `/api/files/info?path=${encodeURIComponent(path)}`);
          if (info.size > DATA_LIMIT) {
            return { kind: 'large', path: info.path, name: info.name, size: info.size };
          }
          const res = await fetch(`/api/files/raw?path=${encodeURIComponent(path)}`);
          if (!res.ok) throw new Error(`${info.name}：读取失败（HTTP ${res.status}）`);
          return {
            kind: 'text', path: info.path, name: info.name, size: info.size,
            text: decodeTextBuffer(await res.arrayBuffer()),
          };
        }));
        setOptsPatch({
          jsonl: 'auto',
          lenient: rows.length === 1 && /\.jsonc$/i.test(rows[0].name || ''),
        });
        if (rows.length === 1 && rows[0].kind === 'text') {
          applySource(rows[0].text, { name: rows[0].name, size: rows[0].size });
          setMode('edit');
        } else if (rows.length === 1) {
          setLargeFile({ path: rows[0].path, name: rows[0].name, size: rows[0].size });
          setSource('');
          setSourceName(rows[0].name);
          setSourceSize(rows[0].size);
          setMode('edit');
        } else {
          setBatchItems(rows.map((row, i) => ({
            id: `in-${i}-${row.path}`, name: row.name, size: row.size, path: row.path,
            text: row.kind === 'text' ? row.text : undefined,
            large: row.kind === 'large', status: 'idle',
          })));
          setMode('batch');
          message.success(`已载入 ${rows.length} 个文件`);
        }
        stripInParam();
      } catch (e) {
        message.error(e.message || '载入文件失败');
      } finally {
        setImporting(false);
      }
    };
    run();
  }, [inKey, applySource, message]);

  const startSplit = useCallback((e) => {
    e.preventDefault();
    const box = bodyRef.current;
    if (!box) return;
    const rect = box.getBoundingClientRect();
    const move = (ev) => {
      const pct = ((ev.clientX - rect.left) / rect.width) * 100;
      setOptsPatch({ split: Math.max(32, Math.min(72, pct)) });
    };
    const up = () => {
      window.removeEventListener('mousemove', move);
      window.removeEventListener('mouseup', up);
      document.body.classList.remove('json-resizing');
    };
    document.body.classList.add('json-resizing');
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', up);
  }, [setOptsPatch]);

  const moreItems = useMemo(() => ([
    { key: 'sort', label: '按键排序', icon: <SortAscendingOutlined />, disabled: data === undefined },
    { type: 'divider' },
    { key: 'escape', label: '转义为 JSON 字符串', disabled: !source },
    { key: 'unescape', label: '还原字符串', disabled: typeof data !== 'string' },
    { key: 'base64', label: 'Base64 编码', disabled: !source },
    { key: 'decode64', label: 'Base64 解码', disabled: typeof data !== 'string' },
    { type: 'divider' },
    { key: 'to-jsonl', label: '数组拆成 JSONL', disabled: !Array.isArray(data) },
    { key: 'from-jsonl', label: 'JSONL 合并为数组', disabled: !isJsonl },
    { type: 'divider' },
    { key: 'copy', label: '复制全文', icon: <CopyOutlined />, disabled: !source },
    { key: 'download', label: '下载当前文档', icon: <DownloadOutlined />, disabled: !source },
  ]), [data, source, isJsonl]);

  const moreClick = useCallback(({ key }) => {
    if (key === 'sort') sortKeysNow();
    else if (key === 'copy') copySource();
    else if (key === 'download') downloadSource();
    else transformText(key);
  }, [sortKeysNow, copySource, downloadSource, transformText]);

  return (
    <div className="page json-screen">
      <PageHead
        icon={<CodeOutlined />}
        title="JSON 处理"
        sub="格式化 · 查询 · 转换 · 结构对比 · 全程本地"
        stats={<span className="json-head-hint">本地处理，不上传 · 支持 JSON / JSONL / JSONC</span>}
        tools={<SegTabs items={MODE_TABS} value={mode} onChange={switchMode} size="sm" ariaLabel="JSON 模式" />}
        acts={(
          <>
            <Button danger icon={<DeleteOutlined />} disabled={!source && !largeFile} onClick={clearAll}>清空</Button>
            <Button type="primary" icon={<FolderOpenOutlined />} onClick={openFile}>打开文件</Button>
          </>
        )}
      />

      {mode === 'edit' ? (
        <div className="json-work">
          {showBar ? (
            <div className="json-topbar">
              <div className="json-file">
                <span className="json-file-ico"><FileTextOutlined /></span>
                <b title={sourceName}>{sourceName}</b>
                <span className={`json-badge ${tone}`}>{statusText}</span>
                {isJsonl ? <span className="json-badge jsonl">JSONL</span> : null}
                {warnings ? <span className="json-badge warn" title="重复键 / 大整数警告">{warnings} 个提醒</span> : null}
                <span className="json-file-size">{bytesLabel}</span>
              </div>
              <div className="json-actions">
                <label className="json-opt">
                  缩进
                  <Select
                    size="small" value={opts.indent} style={{ width: 88 }}
                    onChange={(v) => setOptsPatch({ indent: v })}
                    options={[{ value: 2, label: '2 空格' }, { value: 4, label: '4 空格' }, { value: '\t', label: 'Tab' }]}
                  />
                </label>
                <label className="json-opt json-switch">
                  <Switch size="small" checked={opts.lenient} onChange={(v) => setOptsPatch({ lenient: v })} />
                  宽松
                </label>
                <Button
                  type="primary" icon={<FormatPainterOutlined />}
                  loading={busy === 'format'} disabled={!!busy}
                  onClick={() => formatNow(false)}
                >
                  格式化
                </Button>
                <Button
                  icon={<CompressOutlined />} loading={busy === 'minify'}
                  disabled={!!busy} onClick={() => formatNow(true)}
                >
                  压缩
                </Button>
                <Dropdown menu={{ items: moreItems, onClick: moreClick }} trigger={['click']}>
                  <Button icon={<MoreOutlined />}>更多</Button>
                </Dropdown>
              </div>
            </div>
          ) : null}

          {largeFile ? (
            <>
              <LargeFilePanel
                file={largeFile}
                onClose={() => {
                  setLargeFile(null);
                  setSource('');
                  setSourceName('untitled.json');
                  setSourceSize(null);
                  setTimeout(() => editorViewRef.current?.focus(), 0);
                }}
              />
              <div className="json-status">
                <span className="json-status-dot warn" />
                <b>大文件模式</b>
                <span className="json-status-note" title={largeFile.path}>{largeFile.path}</span>
                <span className="json-status-spacer" />
                <span>{formatBytes(largeFile.size)}</span>
                <span>本地流式 · 文件不上传</span>
              </div>
            </>
          ) : (
            <>
              {!hasSource ? (
                <div
                  className="json-emptybar"
                  onClick={() => editorViewRef.current?.focus()}
                >
                  <span>直接 <kbd>Ctrl</kbd> + <kbd>V</kbd> 粘贴 JSON / JSONL，或把文件拖进编辑区</span>
                  <span className="json-emptybar-samples">
                    示例
                    {SAMPLES.map((sample) => (
                      <button
                        key={sample.key}
                        type="button"
                        onClick={(e) => { e.stopPropagation(); loadSample(sample.key); }}
                      >
                        {sample.label.replace('示例', '').replace(' 配置', '')}
                      </button>
                    ))}
                  </span>
                </div>
              ) : null}

              <div
                className={`json-body${showInspector ? ' has-insp' : ''}`}
                ref={bodyRef}
                style={{ '--json-split': `${opts.split}%` }}
              >
                <section
                  className={`json-editor-pane${dragging ? ' is-drop' : ''}`}
                  onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
                  onDragLeave={() => setDragging(false)}
                  onDrop={(e) => { setDragging(false); handleDrop(e); }}
                >
                  <JsonEditor
                    value={source}
                    onChange={(next) => { setSource(next); setSourceSize(null); }}
                    dark={dark}
                    lenient={opts.lenient}
                    onReady={onEditorReady}
                    placeholder="直接 Ctrl+V 粘贴 JSON / JSONL…"
                  />
                  {dragging ? <div className="json-drop">松开以载入 JSON 文件</div> : null}
                  {showBusy ? <span className="json-parsing">解析中…</span> : null}
                  {importing ? <div className="json-loading"><Spin size="small" /> 正在读取文件…</div> : null}
                </section>
                {showInspector ? (
                  <>
                    <button
                      type="button"
                      className="json-splitter"
                      aria-label="调整编辑区宽度"
                      onMouseDown={startSplit}
                    />
                    <aside className="json-inspector">
                      <div className="json-insp-tabs">
                        <SegTabs
                          items={INSPECT_TABS.map((x) => (
                            x.value === 'stats' && warnings
                              ? { ...x, badge: warnings, warn: true }
                              : x
                          ))}
                          value={opts.tab}
                          onChange={(tab) => setOptsPatch({ tab })}
                          size="sm"
                          ariaLabel="右侧面板"
                        />
                        {showBusy ? (
                          <span className="json-insp-busy"><i />更新中</span>
                        ) : null}
                        {showBusy ? <i className="json-insp-progress" /> : null}
                      </div>
                      <div className="json-insp-body">
                        <div className={`json-panel-wrap${opts.tab === 'tree' ? ' on' : ''}`}>
                          <JsonTree
                            data={panelData}
                            stats={stats}
                            editable={editable}
                            revealRequest={revealRequest}
                            resetKey={docEpoch}
                            onEdit={handleTreeEdit}
                          />
                        </div>
                        <div className={`json-panel-wrap${opts.tab === 'query' ? ' on' : ''}`}>
                          <JsonQuery data={panelData} onReveal={onReveal} onApply={applyValue} />
                        </div>
                        <div className={`json-panel-wrap${opts.tab === 'convert' ? ' on' : ''}`}>
                          <JsonConvert data={panelData} stats={stats} sourceName={sourceName} onApply={applyText} />
                        </div>
                        <div className={`json-panel-wrap${opts.tab === 'schema' ? ' on' : ''}`}>
                          <JsonSchemaPanel data={panelData} onReveal={onReveal} />
                        </div>
                        <div className={`json-panel-wrap${opts.tab === 'stats' ? ' on' : ''}`}>
                          <JsonStats
                            result={doc.result}
                            elapsed={doc.elapsed}
                            sourceSize={sourceSize}
                            data={panelData}
                            onReveal={onReveal}
                          />
                        </div>
                        {showBusy && panelData === undefined ? (
                          <div className="json-insp-skel" aria-hidden="true">
                            <i /><i /><i /><i /><i />
                          </div>
                        ) : null}
                        {doc.status === 'error' && doc.result?.error ? (
                          <div className="json-insp-error">
                            <div className="json-insp-error-card">
                              <WarningOutlined />
                              <b>第 {doc.result.error.line} 行第 {doc.result.error.column} 列</b>
                              <span>{doc.result.error.message}</span>
                              {doc.result.error.lineText ? <code>{doc.result.error.lineText}</code> : null}
                              <Button size="small" onClick={jumpToError}>在编辑器中定位</Button>
                            </div>
                          </div>
                        ) : null}
                      </div>
                    </aside>
                  </>
                ) : null}
              </div>

              <div className="json-status">
                <span className={`json-status-dot ${tone}`} />
                <b>{statusText}</b>
                {doc.fromWorker ? <span className="json-status-tag">后台线程</span> : null}
                {doc.note ? <span className="json-status-note" title={doc.note}>{doc.note}</span> : null}
                {doc.status === 'large' ? <span className="json-status-note">树 / 查询已关闭，格式化仍可用</span> : null}
                <span className="json-status-spacer" />
                {doc.status !== 'error' && stats ? (
                  <>
                    <span>{stats.nodes.toLocaleString()} 节点</span>
                    <span>深度 {stats.maxDepth}</span>
                    <span>{(doc.result?.lines || 0).toLocaleString()} 行</span>
                  </>
                ) : null}
                <span>{bytesLabel}</span>
                {doc.elapsed ? <span>{doc.elapsed < 1 ? '<1' : Math.round(doc.elapsed)} ms</span> : null}
              </div>
            </>
          )}
        </div>
      ) : null}

      {mode === 'diff' ? (
        <div className="json-work json-work-diff">
          <JsonDiff
            aText={diffA}
            bText={diffB}
            onAChange={setDiffA}
            onBChange={setDiffB}
            dark={dark}
            currentSource={source}
          />
        </div>
      ) : null}

      {mode === 'batch' ? (
        <div className="json-work json-work-batch">
          <JsonBatch
            items={batchItems}
            setItems={setBatchItems}
            onOpenLarge={(path, name, size) => {
              setLargeFile({ path, name, size });
              setSource('');
              setSourceName(name);
              setSourceSize(size);
              setMode('edit');
            }}
          />
        </div>
      ) : null}

      <input
        ref={fileInputRef}
        type="file"
        hidden
        accept=".json,.jsonl,.ndjson,.jsonc,.txt,application/json"
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = '';
          loadBrowserFile(file);
        }}
      />
    </div>
  );
}
