import React from 'react';
import { Input, Modal } from 'antd';
import { SearchOutlined } from '@ant-design/icons';
import { GROUP_BADGE, GROUP_META, hostOf, monogramOf } from './llmMeta.js';

export default function LlmVendorPickerModal({
  open, onCancel, query, onQueryChange, group, onGroupChange,
  providers, configured, onSelect,
}) {
  return (
    <Modal
      open={open}
      title="选择模型厂商"
      width={720}
      footer={null}
      onCancel={onCancel}
    >
      <div className="llm-picker">
        <Input
          allowClear
          prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
          placeholder="搜索厂商名称、ID 或接口域名（如 DeepSeek、Gemini、Ollama…）"
          value={query}
          onChange={(e) => onQueryChange(e.target.value)}
        />
        <div className="llm-picker-cats">
          {GROUP_META.map((g) => (
            <button
              key={g.key}
              type="button"
              className={`llm-picker-cat${group === g.key ? ' on' : ''}`}
              onClick={() => onGroupChange(g.key)}
            >
              {g.label}
            </button>
          ))}
        </div>
        <div className="llm-picker-grid">
          {providers.map((p) => {
            const badge = GROUP_BADGE[p.group] || GROUP_BADGE.custom;
            const isDone = configured.has(p.id);
            return (
              <button
                key={p.id}
                type="button"
                className="llm-picker-card"
                onClick={() => onSelect(p.id)}
              >
                <span className="llm-monogram is-lg" style={{ background: badge.bg, color: badge.color }}>
                  {monogramOf(p)}
                </span>
                <div className="llm-picker-info">
                  <div className="llm-picker-name">
                    <span>{p.label}</span>
                    {isDone && <i className="llm-picker-dot" title="已配置" />}
                  </div>
                  <div className="llm-picker-host">
                    {p.no_key ? '本地免 Key · ' : ''}{hostOf(p.base_url)}
                  </div>
                </div>
              </button>
            );
          })}
          {!providers.length && (
            <div style={{ gridColumn: '1 / -1', padding: '24px 0', textAlign: 'center', color: 'var(--text3)' }}>
              没有匹配的厂商，可选择「自定义（OpenAI 兼容）」
            </div>
          )}
        </div>
      </div>
    </Modal>
  );
}
