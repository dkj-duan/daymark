/* 批量处理：一次拖入/选择多个 JSON / JSONL，格式化、压缩或校验，
 * 结果可逐个下载，也可打成一个 ZIP。单文件超过 32MB 的条目只接受
 * 从文件页「发去」带进来的本地路径，走后端流式处理。
 */
import React, { useCallback, useRef, useState } from 'react';
import { App as AntApp, Button, Select, Switch, Tooltip } from 'antd';
import {
  DeleteOutlined, DownloadOutlined, FolderOpenOutlined, InboxOutlined,
  PlayCircleOutlined, SwapOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { formatJsonText } from './useJsonDoc.js';
import { parseJsonText, formatBytes } from './core/parse.js';
import { downloadBlob, downloadText, readFileText, stripExt } from './fileIo.js';

const FILE_LIMIT = 100;
const TOTAL_LIMIT = 256 * 1024 * 1024;
const FRONT_LIMIT = 32 * 1024 * 1024;

let seq = 0;
function nextId() {
  seq += 1;
  return `f${Date.now()}-${seq}`;
}

function outName(name, action) {
  const base = stripExt(name) || 'data';
  const isJsonl = /\.(jsonl|ndjson)$/i.test(name);
  if (action === 'minify') return `${base}.min${isJsonl ? '.jsonl' : '.json'}`;
  return `${base}.formatted${isJsonl ? '.jsonl' : '.json'}`;
}

function statusText(item) {
  if (item.status === 'running') return '处理中…';
  if (item.status === 'ok') return item.action === 'validate' ? '校验通过' : '已完成';
  if (item.status === 'error') return '失败';
  return '待处理';
}

export default function JsonBatch({ items, setItems, onOpenLarge }) {
  const { message } = AntApp.useApp();
  const [action, setAction] = useState('format');
  const [indent, setIndent] = useState(2);
  const [lenient, setLenient] = useState(false);
  const [running, setRunning] = useState(false);
  const [zipping, setZipping] = useState(false);
  const [drag, setDrag] = useState(false);
  const inputRef = useRef(null);
  const runningRef = useRef(false);

  const patch = useCallback((id, next) => {
    setItems((prev) => prev.map((it) => (it.id === id ? { ...it, ...next } : it)));
  }, [setItems]);

  const addFiles = useCallback((files) => {
    const list = Array.from(files || []);
    if (!list.length) return;
    const room = Math.max(0, FILE_LIMIT - items.length);
    const accepted = list.slice(0, room);
    if (list.length > room) message.warning(`一次最多 ${FILE_LIMIT} 个文件，已忽略多出的 ${list.length - room} 个`);
    const total = items.reduce((n, x) => n + (x.size || 0), 0)
      + accepted.reduce((n, x) => n + (x.size || 0), 0);
    if (total > TOTAL_LIMIT) {
      message.warning('批量文件总大小超过 256MB，请分批处理');
      return;
    }
    setItems((prev) => [...prev, ...accepted.map((file) => ({
      id: nextId(), name: file.name, size: file.size, file, status: 'idle',
    }))]);
  }, [items, message, setItems]);

  const processOne = async (item) => {
    const started = performance.now();
    patch(item.id, { status: 'running', error: '', output: null, outputPath: '', stats: null });
    try {
      const jsonl = /\.(jsonl|ndjson)$/i.test(item.name);
      if (item.path && (item.size || 0) > FRONT_LIMIT) {
        const got = await api('POST', '/api/json/large', {
          path: item.path, action, indent: indent === '\t' ? 2 : indent, jsonl,
        });
        patch(item.id, {
          status: 'ok', action, stats: got.stats, outputPath: got.output,
          elapsed: performance.now() - started, mode: got.jsonl ? 'jsonl' : 'json',
          lines: got.lines,
        });
        return true;
      }
      if ((item.size || 0) > FRONT_LIMIT) {
        throw new Error('单文件超过 32MB，请在文件页「发去 JSON 处理」后用大文件模式');
      }
      const text = item.text ?? await readFileText(item.file);
      if (action === 'validate') {
        const doc = parseJsonText(text, { jsonl: 'auto', lenient });
        if (!doc.ok) throw new Error(doc.error?.message || 'JSON 不合法');
        patch(item.id, {
          status: 'ok', action, stats: doc.stats, mode: doc.mode,
          elapsed: performance.now() - started,
          note: doc.mode === 'jsonl' ? `${doc.jsonl.total} 行` : '',
        });
        return true;
      }
      const output = await formatJsonText(text, {
        indent, minify: action === 'minify', jsonl: 'auto', lenient,
      });
      const doc = parseJsonText(text, { jsonl: 'auto', lenient });
      patch(item.id, {
        status: 'ok', action, output, stats: doc.stats || null, mode: doc.mode,
        outputSize: new Blob([output]).size,
        elapsed: performance.now() - started,
      });
      return true;
    } catch (e) {
      patch(item.id, {
        status: 'error', action, error: e.message || '处理失败',
        elapsed: performance.now() - started,
      });
      return false;
    }
  };

  const start = async () => {
    if (runningRef.current || !items.length) return;
    runningRef.current = true;
    setRunning(true);
    try {
      let failed = 0;
      for (const item of items) {
        const ok = await processOne(item);
        if (ok === false) failed += 1;
      }
      if (failed) message.warning(`批量处理完成，${failed} 个文件失败`);
      else message.success('批量处理完成');
    } finally {
      runningRef.current = false;
      setRunning(false);
    }
  };

  const downloadOne = (item) => {
    if (item.output) {
      downloadText(item.output, outName(item.name, item.action));
      return;
    }
    if (item.outputPath) {
      api('POST', '/api/files/reveal', { path: item.outputPath })
        .catch((e) => message.error(e.message || '定位失败'));
      return;
    }
    message.info('这一项还没有可下载的结果');
  };

  const downloadZip = async () => {
    const ready = items.filter((x) => x.status === 'ok' && x.output);
    if (!ready.length) {
      message.info('没有可打包的前端处理结果');
      return;
    }
    setZipping(true);
    try {
      const { default: JSZip } = await import('jszip');
      const zip = new JSZip();
      for (const item of ready) zip.file(outName(item.name, item.action), item.output);
      const blob = await zip.generateAsync({ type: 'blob' });
      downloadBlob(blob, 'json-batch.zip');
    } catch (e) {
      message.error(e.message || '打包失败');
    } finally {
      setZipping(false);
    }
  };

  const clear = () => {
    if (running) return;
    setItems([]);
  };

  return (
    <div className="jb">
      <div className="jb-bar">
        <Select
          value={action}
          onChange={setAction}
          disabled={running}
          options={[
            { value: 'format', label: '格式化' },
            { value: 'minify', label: '压缩' },
            { value: 'validate', label: '只校验' },
          ]}
          style={{ width: 110 }}
        />
        <Select
          value={indent}
          onChange={setIndent}
          disabled={running || action !== 'format'}
          options={[{ value: 2, label: '2 空格' }, { value: 4, label: '4 空格' }, { value: '\t', label: 'Tab' }]}
          style={{ width: 100 }}
        />
        <Button type="primary" icon={<PlayCircleOutlined />} loading={running}
          disabled={!items.length} onClick={start}>
          开始处理
        </Button>
        <Button icon={<DownloadOutlined />} loading={zipping}
          disabled={running || !items.some((x) => x.status === 'ok' && x.output)}
          onClick={downloadZip}>
          打包下载
        </Button>
        <label className="jb-inline">
          <Switch size="small" checked={lenient} disabled={running} onChange={setLenient} />
          宽松（注释 / 尾逗号）
        </label>
        <span className="jb-spacer" />
        <span className="jb-count">{items.length} 个文件</span>
        <Button icon={<DeleteOutlined />} disabled={running || !items.length} onClick={clear}>清空</Button>
      </div>
      <div
        className={`jb-drop${drag ? ' is-drag' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDrag(false);
          addFiles(e.dataTransfer.files);
        }}
      >
        <InboxOutlined />
        <div>
          <b>把 JSON / JSONL 拖进来</b>
          <span>单文件 ≤ 32MB，一次最多 100 个</span>
        </div>
        <Button size="small" icon={<FolderOpenOutlined />} onClick={() => inputRef.current?.click()}>选择文件</Button>
        <input
          ref={inputRef}
          type="file"
          multiple
          hidden
          accept=".json,.jsonl,.ndjson,.jsonc,.txt,application/json"
          onChange={(e) => { addFiles(e.target.files); e.target.value = ''; }}
        />
      </div>
      <div className="jb-list">
        {!items.length ? (
          <div className="jb-empty">拖入文件后点「开始处理」；结果可以逐个下载，也能打包成 ZIP。</div>
        ) : null}
        {items.map((item) => (
          <div className={`jb-row s-${item.status}`} key={item.id}>
            <span className="jb-name" title={item.name}>{item.name}</span>
            <span className="jb-size">{formatBytes(item.size)}</span>
            <span className={`jb-status s-${item.status}`}>{statusText(item)}</span>
            <span className="jb-note">
              {item.error || item.note || (item.stats
                ? `${(item.stats.nodes ?? item.stats.values ?? 0).toLocaleString()} 节点 · ${item.elapsed ? `${Math.round(item.elapsed)} ms` : ''}`
                : '')}
              {item.outputPath ? ` · 已写入 ${item.outputPath}` : ''}
            </span>
            <span className="jb-acts">
              {item.status === 'ok' && (item.output || item.outputPath) ? (
                <Tooltip title={item.outputPath ? '在资源管理器中显示' : '下载结果'}>
                  <Button type="text" size="small"
                    icon={item.outputPath ? <FolderOpenOutlined /> : <DownloadOutlined />}
                    onClick={() => downloadOne(item)} />
                </Tooltip>
              ) : null}
              {item.large && item.path ? (
                <Tooltip title="用大文件模式打开">
                  <Button type="text" size="small" icon={<SwapOutlined />}
                    onClick={() => onOpenLarge?.(item.path, item.name, item.size)} />
                </Tooltip>
              ) : null}
              <Tooltip title="移除">
                <Button type="text" size="small" danger icon={<DeleteOutlined />}
                  disabled={running} onClick={() => setItems((prev) => prev.filter((x) => x.id !== item.id))} />
              </Tooltip>
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
