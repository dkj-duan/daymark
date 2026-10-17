/* JSON Schema 校验：上半 Schema 编辑、下半校验结果，整块填满右栏。
 * 没点校验时下半区展示 Schema 概要与用法，不让面板空着。
 */
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { App as AntApp, Button, Input, Tooltip } from 'antd';
import {
  AimOutlined, CheckCircleOutlined, FileProtectOutlined, ThunderboltOutlined, WarningOutlined,
} from '@ant-design/icons';
import { toJsonSchema } from './core/convert.js';
import { validateJsonSchema } from './core/schema.js';
import { parseJsonText } from './core/parse.js';

const MAX_RENDER_ERRORS = 200;
const MAX_PROP_CHIPS = 24;

function schemaType(schema) {
  const t = schema?.type;
  if (Array.isArray(t)) return t.join(' | ');
  return t || '—';
}

export default function JsonSchemaPanel({ data, onReveal }) {
  const { message } = AntApp.useApp();
  const [schemaText, setSchemaText] = useState('');
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [autoFilled, setAutoFilled] = useState(false);

  const schemaDoc = useMemo(
    () => (schemaText.trim() ? parseJsonText(schemaText, { jsonl: false }) : null),
    [schemaText],
  );

  const summary = useMemo(() => {
    if (!schemaDoc) return null;
    if (!schemaDoc.ok) return { error: schemaDoc.error };
    const schema = schemaDoc.data;
    if (!schema || typeof schema !== 'object' || Array.isArray(schema)) {
      return { error: { line: 1, column: 1, message: 'Schema 顶层必须是一个对象' } };
    }
    const props = schema.properties && typeof schema.properties === 'object'
      ? Object.entries(schema.properties) : [];
    const required = Array.isArray(schema.required) ? new Set(schema.required) : new Set();
    return {
      title: String(schema.title || '未命名'),
      type: schemaType(schema),
      draft: schema.$schema ? '已声明 $schema' : '按 draft-07',
      props: props.map(([key, value]) => ({
        key, type: schemaType(value), required: required.has(key),
      })),
      requiredCount: required.size,
      definitions: schema.definitions && typeof schema.definitions === 'object'
        ? Object.keys(schema.definitions).length : 0,
    };
  }, [schemaDoc]);

  const generate = useCallback(() => {
    if (data === undefined) return;
    try {
      setSchemaText(toJsonSchema(data, { title: 'Root' }));
      setResult(null);
    } catch (e) {
      message.error(e.message || '生成 Schema 失败');
    }
  }, [data, message]);

  useEffect(() => {
    if (data !== undefined && !autoFilled) {
      setAutoFilled(true);
      generate();
    }
  }, [data, autoFilled, generate]);

  // 文档改了，上一次校验结果就过期；保留 Schema 文本，结果等用户重新校验。
  useEffect(() => { setResult(null); }, [data]);

  const validate = async () => {
    if (!schemaText.trim()) {
      message.warning('请先粘贴 Schema 或点「从当前文档生成」');
      return;
    }
    setBusy(true);
    try {
      setResult(await validateJsonSchema(data, schemaText));
    } finally {
      setBusy(false);
    }
  };

  if (data === undefined) {
    return <div className="js-empty">当前没有可校验的 JSON。</div>;
  }

  const errors = result?.errors || [];
  const schemaError = result?.schemaError || summary?.error || null;

  const overview = summary && !summary.error ? (
    <div className="js-overview">
      <div className="js-overview-top">
        <div><span>标题</span><b>{summary.title}</b></div>
        <div><span>顶层类型</span><b>{summary.type}</b></div>
        <div><span>属性 / 必填</span><b>{summary.props.length} / {summary.requiredCount}</b></div>
        {summary.definitions ? <div><span>定义</span><b>{summary.definitions}</b></div> : null}
      </div>
      {summary.props.length ? (
        <div className="js-prop-chips">
          {summary.props.slice(0, MAX_PROP_CHIPS).map((p) => (
            <span key={p.key} className={p.required ? 'req' : ''} title={`${p.key}: ${p.type}${p.required ? '（必填）' : ''}`}>
              <b>{p.key}</b><em>{p.type}</em>
            </span>
          ))}
          {summary.props.length > MAX_PROP_CHIPS ? (
            <span className="more">还有 {summary.props.length - MAX_PROP_CHIPS} 个属性</span>
          ) : null}
        </div>
      ) : null}
    </div>
  ) : null;

  return (
    <div className="js">
      <div className="js-bar">
        <Button size="small" icon={<ThunderboltOutlined />} onClick={generate}>从当前文档生成</Button>
        <Button size="small" type="primary" loading={busy} onClick={validate}>校验</Button>
        <span className="js-hint">支持 draft-07</span>
      </div>

      <div className="js-split">
        <section className="js-pane">
          <div className="js-pane-head">
            <b>Schema</b>
            <span>{summary && !summary.error ? `${summary.props.length} 个属性 · ${summary.draft}` : '粘贴或生成一份 Schema'}</span>
          </div>
          <Input.TextArea
            className="js-input"
            value={schemaText}
            onChange={(e) => { setSchemaText(e.target.value); setResult(null); }}
            placeholder="粘贴 JSON Schema…"
            spellCheck={false}
          />
        </section>

        <section className="js-pane">
          <div className="js-pane-head">
            <b>校验结果</b>
            {result && !result.schemaError ? (
              <span className={result.valid ? 'js-pass-label' : 'js-fail-label'}>
                {result.valid ? '通过' : `${errors.length} 个问题`}
              </span>
            ) : <span>点「校验」检查当前文档</span>}
          </div>
          <div className="js-result-body">
            {schemaError ? (
              <div className="js-error">
                <WarningOutlined /> Schema 不是合法结构：第 {schemaError.line} 行第 {schemaError.column} 列
                {schemaError.lineText ? ` · ${schemaError.lineText}` : ''}
                <span>{schemaError.message}</span>
              </div>
            ) : null}

            {result && result.valid ? (
              <div className="js-pass">
                <CheckCircleOutlined />
                <div>
                  <b>文档通过验证</b>
                  <span>当前 JSON 符合这份 Schema 的全部约束。</span>
                </div>
              </div>
            ) : null}

            {result && !result.valid && !result.schemaError ? (
              <>
                <div className="js-bad">未通过验证 · {errors.length} 个问题</div>
                <div className="js-errors">
                  {errors.slice(0, MAX_RENDER_ERRORS).map((err, idx) => (
                    <div className="js-err" key={`${err.path}-${err.keyword}-${idx}`}>
                      <Tooltip title="在树中定位">
                        <button type="button" className="js-path" onClick={() => onReveal?.(err.path)}>
                          <AimOutlined /> {err.path}
                        </button>
                      </Tooltip>
                      <span>{err.message}</span>
                    </div>
                  ))}
                  {errors.length > MAX_RENDER_ERRORS ? (
                    <div className="js-more">只显示前 {MAX_RENDER_ERRORS} 条，请先修掉前面的问题再校验。</div>
                  ) : null}
                </div>
              </>
            ) : null}

            {!result && !schemaError ? (
              <div className="js-intro">
                <div className="js-intro-hero">
                  <FileProtectOutlined />
                  <div>
                    <b>Schema 已就绪</b>
                    <span>点上方「校验」检查当前文档；错误会按路径列出，点路径可在树中定位。</span>
                  </div>
                </div>
                {overview}
                <ul className="js-steps">
                  <li>Schema 描述字段类型、必填项与取值范围。</li>
                  <li>校验只读当前文档，不会修改 JSON。</li>
                  <li>可以随时点「从当前文档生成」重建一份 draft-07 Schema。</li>
                </ul>
              </div>
            ) : null}

            {result && (result.valid || result.schemaError) ? overview : null}
          </div>
        </section>
      </div>
    </div>
  );
}
