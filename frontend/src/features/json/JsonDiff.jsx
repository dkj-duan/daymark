/* 结构对比：A/B 两份 JSON，按对象键与数组元素递归比对。
 * 和「内容对比」的区别是看数据形状（哪些键增删改、哪个数组项变了），
 * 不是逐行字符 diff。两边都解析成功才计算，解析失败只显示错误。
 */
import React, { useCallback, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, Tooltip } from 'antd';
import {
  ArrowLeftOutlined, FolderOpenOutlined, SwapOutlined, DeleteOutlined,
} from '@ant-design/icons';
import JsonEditor from './JsonEditor.jsx';
import { useJsonDoc } from './useJsonDoc.js';
import { diffJson } from './core/diff.js';
import { previewValue } from './core/parse.js';
import { readFileText } from './fileIo.js';

const DIFF_FILE_LIMIT = 20 * 1024 * 1024;

function SideHead({ label, doc, onPick, onClear, extra }) {
  const error = doc.result?.ok === false ? doc.result.error : null;
  return (
    <div className="jd-sidehead">
      <b className={`jd-badge ${label.toLowerCase()}`}>{label}</b>
      <span className={`jd-state ${doc.status}`}>
        {doc.status === 'parsing' ? '解析中…'
          : doc.status === 'empty' ? '等待内容'
            : doc.status === 'ready' ? (doc.result.mode === 'jsonl' ? 'JSONL' : 'JSON 有效')
              : '解析失败'}
      </span>
      {error ? <span className="jd-err" title={error.lineText}>第 {error.line} 行第 {error.column} 列</span> : null}
      <span className="jd-spacer" />
      {extra}
      <Button size="small" icon={<FolderOpenOutlined />} onClick={onPick}>打开</Button>
      <Tooltip title="清空这一侧">
        <Button size="small" icon={<DeleteOutlined />} onClick={onClear} />
      </Tooltip>
    </div>
  );
}

function ValueCell({ value, side }) {
  if (value === undefined) return <span className="jd-novalue">—</span>;
  const text = previewValue(value, 140);
  const complex = value !== null && typeof value === 'object';
  if (!complex) return <code className={`jd-val ${side}`}>{text}</code>;
  const pretty = JSON.stringify(value, null, 2);
  return (
    <details className="jd-detail">
      <summary><code className={`jd-val ${side}`}>{text}</code></summary>
      <pre>{pretty.length > 20000 ? `${pretty.slice(0, 20000)}\n…` : pretty}</pre>
    </details>
  );
}

export default function JsonDiff({
  aText, bText, onAChange, onBChange, dark, currentSource,
}) {
  const { message } = AntApp.useApp();
  const [topPct, setTopPct] = useState(48);
  const aDoc = useJsonDoc(aText, { jsonl: 'auto' });
  const bDoc = useJsonDoc(bText, { jsonl: 'auto' });
  const inputA = useRef(null);
  const inputB = useRef(null);
  const gridRef = useRef(null);

  const aReady = aDoc.status === 'ready' && aDoc.result?.ok;
  const bReady = bDoc.status === 'ready' && bDoc.result?.ok;
  const diff = useMemo(() => {
    if (!aReady || !bReady) return null;
    return diffJson(aDoc.result.data, bDoc.result.data);
  }, [aReady, bReady, aDoc.result, bDoc.result]);

  const pick = async (side, file) => {
    if (!file) return;
    if (file.size > DIFF_FILE_LIMIT) {
      message.warning('结构对比单个文件上限 20MB，再大的请先拆分或用编辑器处理');
      return;
    }
    try {
      const text = await readFileText(file);
      (side === 'A' ? onAChange : onBChange)(text);
    } catch (e) {
      message.error(e.message || '读取文件失败');
    }
  };

  const startResize = useCallback((e) => {
    e.preventDefault();
    const box = gridRef.current;
    if (!box) return undefined;
    const rect = box.getBoundingClientRect();
    const move = (ev) => {
      const pct = ((ev.clientY - rect.top) / rect.height) * 100;
      setTopPct(Math.max(28, Math.min(72, pct)));
    };
    const up = () => {
      window.removeEventListener('mousemove', move);
      window.removeEventListener('mouseup', up);
    };
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', up);
    return undefined;
  }, []);

  const copyPath = async (path) => {
    try {
      await navigator.clipboard.writeText(path);
      message.success('已复制路径');
    } catch {
      message.warning('复制失败，请手动选择路径');
    }
  };

  const swap = () => {
    const a = aText;
    onAChange(bText);
    onBChange(a);
  };

  return (
    <div className="jd">
      <div
        className="jd-grid"
        ref={gridRef}
        style={{ gridTemplateRows: `minmax(180px, ${topPct}%) 7px minmax(180px, 1fr)` }}
      >
        <div className="jd-editors">
          <section className="jd-editor">
            <SideHead
              label="A" doc={aDoc} onPick={() => inputA.current?.click()}
              onClear={() => onAChange('')}
              extra={currentSource ? (
                <Tooltip title="把编辑模式的当前文档载入 A">
                  <Button size="small" icon={<ArrowLeftOutlined />} onClick={() => onAChange(currentSource)}>
                    用编辑区
                  </Button>
                </Tooltip>
              ) : null}
            />
            <div className="jd-cm">
              <JsonEditor value={aText} onChange={onAChange} dark={dark} />
            </div>
          </section>
          <section className="jd-editor">
            <SideHead label="B" doc={bDoc} onPick={() => inputB.current?.click()} onClear={() => onBChange('')} />
            <div className="jd-cm">
              <JsonEditor value={bText} onChange={onBChange} dark={dark} />
            </div>
          </section>
        </div>
        <div className="jd-split" onMouseDown={startResize} role="separator" aria-label="调整对比区高度" />
        <section className="jd-result">
          <div className="jd-resulthead">
            <b>结构差异</b>
            {diff ? (
              <>
                <span className="jd-chip add">+{diff.stats.added}</span>
                <span className="jd-chip del">−{diff.stats.removed}</span>
                <span className="jd-chip mod">~{diff.stats.changed}</span>
                {diff.stats.typeChanged ? <span className="jd-chip type">类型 {diff.stats.typeChanged}</span> : null}
                {diff.stats.reordered ? <span className="jd-chip order">按 id 对齐 · 顺序有变化</span> : null}
                {!diff.entries.length ? <span className="jd-chip ok">两份结构完全相同</span> : null}
                {diff.truncated ? <span className="jd-chip warn">只显示前 2000 条差异</span> : null}
              </>
            ) : <span className="jd-hint">两边都解析成功后自动比对</span>}
            <span className="jd-spacer" />
            <Button size="small" icon={<SwapOutlined />} onClick={swap}>交换 A/B</Button>
            {!aText && currentSource ? (
              <Button size="small" onClick={() => onAChange(currentSource)}>把编辑区内容放到 A</Button>
            ) : null}
          </div>
          <div className="jd-list">
            {!diff ? (
              <div className="jd-empty">
                {aDoc.status === 'error' ? 'A 侧 JSON 不合法，先修好再对比。'
                  : bDoc.status === 'error' ? 'B 侧 JSON 不合法，先修好再对比。'
                    : '在两侧各放一份 JSON，差异会按路径列在这里。'}
              </div>
            ) : null}
            {diff && !diff.entries.length ? <div className="jd-empty ok">没有新增、删除或修改。</div> : null}
            {diff?.entries.map((entry, idx) => (
              <div className={`jd-row ${entry.kind}`} key={`${entry.path}-${entry.kind}-${idx}`}>
                <span className={`jd-kind ${entry.kind}`}>
                  {entry.kind === 'add' ? '+' : entry.kind === 'remove' ? '−' : entry.kind === 'type' ? 'T' : '~'}
                </span>
                <Tooltip title="复制路径">
                  <button type="button" className="jd-path" onClick={() => copyPath(entry.path)}>
                    {entry.path}{entry.id != null ? `  (id=${entry.id})` : ''}
                  </button>
                </Tooltip>
                <div className="jd-vals">
                  {entry.kind !== 'add' ? <ValueCell value={entry.oldValue} side="old" /> : null}
                  {entry.kind !== 'remove' ? <ValueCell value={entry.newValue} side="new" /> : null}
                </div>
              </div>
            ))}
          </div>
        </section>
      </div>
      <input ref={inputA} type="file" accept=".json,.jsonl,.ndjson,.txt,application/json" hidden
        onChange={(e) => { pick('A', e.target.files?.[0]); e.target.value = ''; }} />
      <input ref={inputB} type="file" accept=".json,.jsonl,.ndjson,.txt,application/json" hidden
        onChange={(e) => { pick('B', e.target.files?.[0]); e.target.value = ''; }} />
    </div>
  );
}
