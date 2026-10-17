/* 转换面板：把当前 JSON 转成 YAML / CSV / TSV / TypeScript / JSON Schema / JSONL。
 * 超过 5 万节点不自动转换，改为手动点「生成」——生成 TS 接口和 Schema 要
 * 遍历整棵树，自动跑会让大文档的输入卡顿。
 */
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { App as AntApp, Button, Input, Select, Switch, Tooltip } from 'antd';
import {
  CopyOutlined, DownloadOutlined, SwapOutlined,
} from '@ant-design/icons';
import { CONVERT_TARGETS, convertJson } from './core/convert.js';
import { stripExt, downloadText } from './fileIo.js';

const AUTO_NODE_LIMIT = 50000;
const PREVIEW_LIMIT = 200000;

export default function JsonConvert({ data, stats, sourceName, onApply }) {
  const { message } = AntApp.useApp();
  const [target, setTarget] = useState('yaml');
  const [name, setName] = useState('Root');
  const [header, setHeader] = useState(true);
  const [flatten, setFlatten] = useState(true);
  const [output, setOutput] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const meta = useMemo(
    () => CONVERT_TARGETS.find((x) => x.value === target) || CONVERT_TARGETS[0],
    [target],
  );

  const generate = useCallback(() => {
    if (data === undefined) return;
    setBusy(true);
    setError('');
    try {
      const got = convertJson(data, target, { name, header, flatten });
      setOutput(got);
    } catch (e) {
      setOutput(null);
      setError(e.message || '转换失败');
    } finally {
      setBusy(false);
    }
  }, [data, target, name, header, flatten]);

  useEffect(() => {
    if (data === undefined) {
      setOutput(null);
      setError('');
      return;
    }
    if ((stats?.nodes || 0) <= AUTO_NODE_LIMIT) generate();
    else setOutput(null);
  }, [data, stats?.nodes, generate]);

  const copy = async () => {
    if (!output?.text) return;
    try {
      await navigator.clipboard.writeText(output.text);
      message.success('已复制转换结果');
    } catch {
      message.warning('复制失败，请手动选择内容复制');
    }
  };

  const download = () => {
    if (!output?.text) return;
    downloadText(output.text, `${stripExt(sourceName) || 'data'}.${output.ext}`);
  };

  const preview = output?.text
    ? (output.text.length > PREVIEW_LIMIT
      ? `${output.text.slice(0, PREVIEW_LIMIT)}\n…（预览截断，复制/下载/替换仍是完整内容）`
      : output.text)
    : '';

  if (data === undefined) {
    return <div className="jc-empty">当前没有可转换的 JSON。</div>;
  }

  return (
    <div className="jc">
      <div className="jc-bar">
        <Select
          value={target}
          onChange={setTarget}
          options={CONVERT_TARGETS.map((x) => ({ value: x.value, label: x.label }))}
          style={{ width: 150 }}
        />
        {(target === 'ts' || target === 'schema') ? (
          <Input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="类型名"
            style={{ width: 140 }}
          />
        ) : null}
        {target === 'csv' || target === 'tsv' ? (
          <>
            <label className="jc-inline">
              <Switch size="small" checked={header} onChange={setHeader} /> 表头
            </label>
            <label className="jc-inline">
              <Switch size="small" checked={flatten} onChange={setFlatten} /> 扁平化嵌套
            </label>
          </>
        ) : null}
        <span className="jc-spacer" />
        {(stats?.nodes || 0) > AUTO_NODE_LIMIT ? (
          <Button size="small" loading={busy} onClick={generate}>生成</Button>
        ) : null}
      </div>
      {error ? <div className="jc-error">{error}</div> : null}
      {output ? (
        <>
          <div className="jc-summary">
            <span>{output.label}</span>
            <span>{output.text.length.toLocaleString()} 字符</span>
            {output.columns ? <span>{output.columns.length} 列 · {output.rows} 行</span> : null}
            <span className="jc-spacer" />
            <Tooltip title="复制完整结果">
              <Button size="small" icon={<CopyOutlined />} onClick={copy}>复制</Button>
            </Tooltip>
            <Button size="small" icon={<DownloadOutlined />} onClick={download}>下载</Button>
            <Tooltip title="用转换结果替换左侧文档">
              <Button size="small" type="primary" icon={<SwapOutlined />} onClick={() => onApply?.(output.text)}>
                替换左侧
              </Button>
            </Tooltip>
          </div>
          <pre className="jc-out">{preview}</pre>
        </>
      ) : (
        <div className="jc-empty">
          {(stats?.nodes || 0) > AUTO_NODE_LIMIT
            ? '文档较大，点上方「生成」查看转换结果。'
            : '选择目标格式后自动生成。'}
        </div>
      )}
    </div>
  );
}
