import React from 'react';
import { Button, Input, Select } from 'antd';
import { ExportOutlined } from '@ant-design/icons';
import { openExternalUrl, TRANSLATE_PROVIDERS } from './aiModelMeta.js';

export default function TranslateEngineFields({ engine, draft, onEngineChange, onProviderFieldChange }) {
  const providerMeta = engine !== 'ai' ? TRANSLATE_PROVIDERS[engine] : null;
  return (
    <>
      <div className="ai-model-control-heading">翻译引擎（机翻比 AI 快 5~20 倍）</div>
      <Select
        className="w-full"
        value={engine}
        onChange={onEngineChange}
        options={[
          { value: 'ai', label: 'AI 大模型（语境最好 · 约 3~10s）' },
          ...Object.entries(TRANSLATE_PROVIDERS).map(([k, v]) => ({
            value: k, label: `${v.label}（${v.speed}）`,
          })),
        ]}
      />
      {providerMeta && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 4 }}>
          {providerMeta.fields.map((f) => {
            const pdata = draft.providers?.[engine] || {};
            const hasSaved = Boolean(pdata[`has_${f.key}`]);
            const curVal = pdata[f.key] || '';
            const ph = (f.secret && hasSaved && !curVal)
              ? '已加密保存（留空保持不变）'
              : f.placeholder;
            return (
              <div className="ai-model-control-prompt" key={f.key} style={{ marginTop: 0 }}>
                <span style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <span>{f.label}</span>
                  {f.secret && hasSaved && (
                    <Button
                      type="link"
                      size="small"
                      danger
                      style={{ padding: 0, height: 'auto', fontSize: 11 }}
                      onClick={() => {
                        onProviderFieldChange(engine, f.key, null);
                        onProviderFieldChange(engine, `has_${f.key}`, false);
                      }}
                    >
                      清除已存密钥
                    </Button>
                  )}
                </span>
                {f.secret ? (
                  <Input.Password
                    size="small"
                    value={curVal}
                    placeholder={ph}
                    onChange={(e) => onProviderFieldChange(engine, f.key, e.target.value)}
                  />
                ) : (
                  <Input
                    size="small"
                    value={curVal}
                    placeholder={ph}
                    onChange={(e) => onProviderFieldChange(engine, f.key, e.target.value)}
                  />
                )}
              </div>
            );
          })}
          <Button
            type="link"
            size="small"
            icon={<ExportOutlined />}
            style={{ padding: 0, alignSelf: 'flex-start', height: 'auto' }}
            onClick={() => openExternalUrl(providerMeta.signup)}
            title={providerMeta.signupTip}
          >
            没有 Key？点此去 {providerMeta.label} 免费申请
          </Button>
          <span className="ai-model-control-hint">{providerMeta.signupTip}</span>
        </div>
      )}
    </>
  );
}
