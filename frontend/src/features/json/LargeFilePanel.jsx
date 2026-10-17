/* 超大文件（>32MB）入口：不在浏览器里 JSON.parse，而是调后端逐块处理。
 * 结果写到源文件旁边（自动避让同名）或用户另选的位置，页面只展示统计与路径。
 */
import React, { useMemo, useState } from 'react';
import { App as AntApp, Button, Select, Spin, Tooltip } from 'antd';
import {
  CheckCircleOutlined, CloseOutlined, FolderOpenOutlined, SaveOutlined,
  ThunderboltOutlined, CompressOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { formatBytes } from './core/parse.js';
import { fileNameOf, pickNativeSavePath } from './fileIo.js';

function dirOf(path) {
  const text = String(path || '');
  const idx = Math.max(text.lastIndexOf('\\'), text.lastIndexOf('/'));
  return idx > 0 ? text.slice(0, idx) : '';
}

export default function LargeFilePanel({ file, onClose }) {
  const { message } = AntApp.useApp();
  const [busy, setBusy] = useState(false);
  const [action, setAction] = useState('');
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [savePath, setSavePath] = useState('');
  const [indent, setIndent] = useState(2);
  const jsonl = /\.(jsonl|ndjson)$/i.test(file?.name || '');
  const name = fileNameOf(file?.path) || file?.name || '大文件';

  const defaultHint = useMemo(() => (
    jsonl ? '源文件旁边的 *.formatted.jsonl / *.min.jsonl'
      : '源文件旁边的 *.formatted.json / *.min.json'
  ), [jsonl]);

  const run = async (kind) => {
    if (!file?.path) {
      message.warning('大文件模式需要桌面端打开本地文件');
      return;
    }
    setBusy(true);
    setAction(kind);
    setError('');
    setResult(null);
    try {
      const got = await api('POST', '/api/json/large', {
        path: file.path,
        action: kind,
        indent,
        output_path: kind === 'validate' ? '' : savePath,
        overwrite: !!(kind !== 'validate' && savePath),
        jsonl,
      });
      setResult(got);
      if (got.output) message.success(`已生成 ${fileNameOf(got.output)}`);
      else message.success('校验通过');
    } catch (e) {
      setError(e.message || '处理失败');
    } finally {
      setBusy(false);
    }
  };

  const chooseOutput = async () => {
    const start = dirOf(file?.path);
    const defaultName = jsonl
      ? `${name.replace(/\.(jsonl|ndjson)$/i, '')}.formatted.jsonl`
      : `${name.replace(/\.json$/i, '')}.formatted.json`;
    const picked = await pickNativeSavePath(start, defaultName);
    if (picked) setSavePath(picked);
  };

  return (
    <div className="jlf">
      <div className="jlf-card">
        <div className="jlf-head">
          <span className="jlf-ico"><ThunderboltOutlined /></span>
          <div className="jlf-meta">
            <b>{name}</b>
            <span>{formatBytes(file?.size)} · 本地流式处理，文件不会上传</span>
          </div>
          <Tooltip title="关闭大文件">
            <Button type="text" icon={<CloseOutlined />} onClick={onClose} />
          </Tooltip>
        </div>

        <div className="jlf-note">
          <b>为什么不用编辑器打开</b>
          <span>超过 32MB 的文档在浏览器里解析会长时间卡住界面。这里逐块读取、逐字符校验，内存占用与文件大小无关；格式化结果直接写成新文件，源文件不会被改动。</span>
        </div>

        <div className="jlf-output">
          <span>输出位置</span>
          <code title={savePath || defaultHint}>{savePath || defaultHint}</code>
          <Button size="small" icon={<SaveOutlined />} onClick={chooseOutput}>另存为…</Button>
        </div>

        <div className="jlf-actions">
          {!jsonl ? (
            <Select
              size="small" value={indent} onChange={setIndent} style={{ width: 92 }}
              disabled={busy}
              options={[{ value: 2, label: '2 空格' }, { value: 4, label: '4 空格' }]}
            />
          ) : null}
          <Button type="primary" icon={<CheckCircleOutlined />} loading={busy && action === 'validate'}
            disabled={busy} onClick={() => run('validate')}>校验</Button>
          <Button icon={<ThunderboltOutlined />} loading={busy && action === 'format'}
            disabled={busy} onClick={() => run('format')}>格式化</Button>
          <Button icon={<CompressOutlined />} loading={busy && action === 'minify'}
            disabled={busy} onClick={() => run('minify')}>压缩</Button>
          {busy ? <span className="jlf-busy"><Spin size="small" /> 正在逐块处理…</span> : null}
        </div>

        {error ? <div className="jlf-error">{error}</div> : null}
        {result ? (
          <div className="jlf-result">
            <div className="jlf-resulthead">
              <b>{result.action === 'validate' ? '校验通过' : '处理完成'}</b>
              <span>{result.elapsed_ms} ms</span>
              {result.output ? <span>输出 {formatBytes(result.output_size)}</span> : null}
            </div>
            <div className="jlf-stats">
              <div><span>节点</span><b>{(result.stats?.values || 0).toLocaleString()}</b></div>
              <div><span>对象 / 数组</span><b>{(result.stats?.objects || 0).toLocaleString()} / {(result.stats?.arrays || 0).toLocaleString()}</b></div>
              <div><span>最大深度</span><b>{result.stats?.max_depth ?? 0}</b></div>
              <div><span>输入</span><b>{formatBytes(result.input_size)}</b></div>
              <div title={result.duplicates_checked === false ? '文件超过 20MB，未建立键集合' : ''}>
                <span>重复键</span>
                <b>{result.duplicates_checked === false ? '未检测' : (result.duplicates?.length || 0)}</b>
              </div>
              <div><span>大整数</span><b>{result.big_ints?.length || 0}</b></div>
            </div>
            {result.output ? (
              <div className="jlf-output done">
                <span>已写入</span>
                <code title={result.output}>{result.output}</code>
                <Button size="small" icon={<FolderOpenOutlined />}
                  onClick={() => api('POST', '/api/files/reveal', { path: result.output })
                    .catch((e) => message.error(e.message || '定位失败'))}>
                  打开所在目录
                </Button>
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}
