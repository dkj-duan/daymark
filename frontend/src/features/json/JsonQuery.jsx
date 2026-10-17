/* JSONPath 查询面板：表达式 + 命中列表 + 结果预览。
 * 结果可以「替换左侧文档」——这是用户显式动作，页面侧会给撤销入口。
 */
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { App as AntApp, Button, Input, Tooltip } from 'antd';
import {
  AimOutlined, CopyOutlined, PlayCircleOutlined, SwapOutlined,
} from '@ant-design/icons';
import { JSONPATH_HELP, queryJsonPath } from './core/jsonpath.js';
import { previewValue } from './core/parse.js';

const RESULT_PREVIEW_LIMIT = 200000;

export default function JsonQuery({ data, onReveal, onApply }) {
  const { message } = AntApp.useApp();
  const [expression, setExpression] = useState('$');
  const [ran, setRan] = useState('');
  const [result, setResult] = useState(null);

  const execute = useCallback((expr) => {
    const query = String(expr ?? '').trim();
    if (!query) {
      setResult({ ok: false, results: [], error: '请输入 JSONPath 表达式', truncated: false });
      setRan('');
      return;
    }
    if (data === undefined) {
      setResult({ ok: false, results: [], error: '当前没有可查询的 JSON', truncated: false });
      setRan('');
      return;
    }
    setResult(queryJsonPath(data, query));
    setRan(query);
  }, [data]);

  useEffect(() => {
    if (data === undefined) return;
    if (ran) {
      setResult(queryJsonPath(data, ran));
    } else {
      execute('$');
    }
  }, [data, ran, execute]);

  const values = useMemo(
    () => (result?.ok ? result.results.map((x) => x.value) : []),
    [result],
  );
  const pretty = useMemo(() => {
    if (!result?.ok) return '';
    const text = JSON.stringify(values, null, 2);
    if (text == null) return '';
    return text.length > RESULT_PREVIEW_LIMIT
      ? `${text.slice(0, RESULT_PREVIEW_LIMIT)}\n…（预览截断，复制与替换仍是完整内容）`
      : text;
  }, [result, values]);

  const copy = async (text, label) => {
    try {
      await navigator.clipboard.writeText(text);
      message.success(label);
    } catch {
      message.warning('复制失败，请手动选择内容复制');
    }
  };

  const apply = () => {
    if (!result?.ok || !result.results.length) return;
    onApply?.(result.results.length === 1 ? result.results[0].value : values);
  };

  return (
    <div className="jq">
      <div className="jq-bar">
        <Input
          className="jq-input"
          placeholder="$.data.items[*].name"
          value={expression}
          onChange={(e) => setExpression(e.target.value)}
          onPressEnter={() => execute(expression)}
          allowClear
        />
        <Button type="primary" icon={<PlayCircleOutlined />} onClick={() => execute(expression)}>
          查询
        </Button>
      </div>
      <div className="jq-help">
        {JSONPATH_HELP.map((item) => (
          <button
            key={item.expr}
            type="button"
            className="jq-chip"
            title={item.text}
            onClick={() => { setExpression(item.expr); execute(item.expr); }}
          >
            {item.expr}
          </button>
        ))}
      </div>
      {result?.error ? <div className="jq-error">{result.error}</div> : null}
      {result?.ok ? (
        <>
          <div className="jq-summary">
            <span>命中 <b>{result.results.length.toLocaleString()}</b> 项</span>
            {result.truncated ? <span className="jq-warn">超过上限，只显示前 5000 项</span> : null}
            <span className="jq-spacer" />
            <Tooltip title="用结果替换左侧文档">
              <Button size="small" icon={<SwapOutlined />} disabled={!result.results.length} onClick={apply}>
                替换左侧
              </Button>
            </Tooltip>
            <Button size="small" icon={<CopyOutlined />} disabled={!result.results.length}
              onClick={() => copy(JSON.stringify(values, null, 2), '已复制结果 JSON')}>
              复制结果
            </Button>
          </div>
          <div className="jq-results">
            {!result.results.length ? <div className="jq-empty">没有命中的节点</div> : null}
            {result.results.map((hit) => (
              <div className="jq-hit" key={hit.path}>
                <button type="button" className="jq-path" onClick={() => onReveal?.(hit.path)} title="在树中定位">
                  <AimOutlined /> {hit.path}
                </button>
                <span className="jq-val">{previewValue(hit.value, 100)}</span>
                <Button type="text" size="small" icon={<CopyOutlined />}
                  onClick={() => copy(JSON.stringify(hit.value, null, 2), '已复制这一项')} />
              </div>
            ))}
          </div>
          {pretty ? (
            <details className="jq-preview">
              <summary>结果预览（JSON）</summary>
              <pre>{pretty}</pre>
            </details>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
