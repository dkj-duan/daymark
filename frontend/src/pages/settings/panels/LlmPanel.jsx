import React from 'react';
import { Button, Input, InputNumber, Select, Space, Switch } from 'antd';
import { RobotOutlined } from '@ant-design/icons';
import {
  FieldSwitch, GroupHead, PanelHead, PresetChips, SettingRow, SettingRows, TemplateBlock,
} from '../fields.jsx';
import { PERSONA_PRESETS, EXAMPLE_PRESETS } from '../reportPresets.js';

/** AI 润色：连接 / 画像 / few-shot / 参数。周报润色与开发日志成文共用模型。 */
export default function LlmPanel({
  llm, setLlm, llmKey, setLlmKey, setLlmKeyDirty,
  providers, testing, testLlm, applyPreset,
}) {
  return (
    <div className="set-panel card">
      <PanelHead
        icon={<RobotOutlined />}
        color="ico-purple"
        title="AI 润色"
        desc="共用模型：周报润色 · 周报精修 · 开发日志成文；日报不走 AI"
      />

      <GroupHead title="连接" desc="OpenAI 兼容协议；失败自动回落模板" />
      <SettingRows>
        <SettingRow label="启用">
          <Space size={12} wrap>
            <Switch checked={!!llm.enabled} onChange={(v) => setLlm({ enabled: v })} />
            <Button size="small" onClick={testLlm} loading={testing} disabled={!llm.enabled}>
              测试连接
            </Button>
          </Space>
        </SettingRow>
        <SettingRow label="厂商" hint="切换后自动填接口与模型名">
          <Select
            style={{ width: 240, maxWidth: '100%' }}
            value={llm.provider || 'custom'}
            options={providers.map((p) => ({ value: p.id, label: p.label }))}
            onChange={applyPreset}
          />
        </SettingRow>
        <SettingRow label="接口地址" hint="保存设置后生效">
          <Input
            style={{ maxWidth: 480 }}
            placeholder="https://api.example.com/v1"
            value={llm.base_url ?? ''}
            onChange={(e) => setLlm({ base_url: e.target.value })}
          />
        </SettingRow>
        <SettingRow label="模型名">
          <Input
            style={{ maxWidth: 320 }}
            placeholder="模型 ID"
            value={llm.model ?? ''}
            onChange={(e) => setLlm({ model: e.target.value })}
          />
        </SettingRow>
        <SettingRow label="API Key" hint={llm.has_key ? '已保存，留空不修改' : '仅保存在本机 SQLite'}>
          <Input.Password
            style={{ maxWidth: 320 }}
            placeholder={llm.has_key ? '已设置，留空不改' : 'sk-...'}
            value={llmKey}
            onChange={(e) => { setLlmKey(e.target.value); setLlmKeyDirty(!!e.target.value); }}
          />
        </SettingRow>
      </SettingRows>

      <GroupHead title="文风画像" desc="写进 system；先选模板再微调更有效" />
      <SettingRows>
        <SettingRow label="快速套用" hint="点选会覆盖下面三项">
          <PresetChips items={PERSONA_PRESETS} onPick={(p) => setLlm({ ...p.patch })} />
        </SettingRow>
        <SettingRow label="角色">
          <Input
            style={{ maxWidth: 320 }}
            placeholder="后端工程师"
            maxLength={80}
            value={llm.persona_role ?? ''}
            onChange={(e) => setLlm({ persona_role: e.target.value })}
          />
        </SettingRow>
        <SettingRow label="汇报对象">
          <Input
            style={{ maxWidth: 320 }}
            placeholder="技术负责人"
            maxLength={80}
            value={llm.persona_audience ?? ''}
            onChange={(e) => setLlm({ persona_audience: e.target.value })}
          />
        </SettingRow>
        <SettingRow label="文风">
          <Input
            style={{ maxWidth: 480 }}
            placeholder="简报体：结论先行，少形容词，每条带结果"
            maxLength={200}
            value={llm.persona_style ?? ''}
            onChange={(e) => setLlm({ persona_style: e.target.value })}
          />
        </SettingRow>
        <SettingRow label="附加要求" hint="追加到 system，硬约束之前">
          <Input.TextArea
            style={{ maxWidth: 560 }}
            rows={2}
            className="tpl-textarea"
            maxLength={2000}
            value={llm.system_extra ?? ''}
            onChange={(e) => setLlm({ system_extra: e.target.value })}
            placeholder="例如：风险单独成节；不要 emoji"
          />
        </SettingRow>
      </SettingRows>

      <GroupHead title="周报 few-shot" desc="只对周报润色；开发日志样例在「开发日志」" />
      <div className="set-grid set-grid-stack">
        <TemplateBlock
          title="参考样例"
          hint="留空则用内置「周总结」范例"
          items={EXAMPLE_PRESETS}
          onPick={(p) => setLlm({ examples: p.body })}
          value={llm.examples ?? ''}
          onChange={(v) => setLlm({ examples: v })}
          rows={7}
          maxLength={8000}
          placeholder={EXAMPLE_PRESETS[0].body}
          actions={(
            <button type="button" className="set-mini-btn" onClick={() => setLlm({ examples: '' })}>
              清空
            </button>
          )}
        />
      </div>

      <GroupHead title="调用参数" desc="报告建议温度 0.2～0.4；分段润色更稳" />
      <SettingRows>
        <SettingRow label="温度">
          <InputNumber min={0} max={1.5} step={0.1} value={llm.temperature ?? 0.3} onChange={(v) => setLlm({ temperature: v ?? 0.3 })} />
        </SettingRow>
        <SettingRow label="Max Tokens">
          <InputNumber min={256} max={16000} step={256} value={llm.max_tokens ?? 4096} onChange={(v) => setLlm({ max_tokens: v ?? 4096 })} />
        </SettingRow>
        <SettingRow label="超时（秒）" hint="超时自动回落">
          <InputNumber min={5} max={120} value={llm.timeout_sec ?? 30} onChange={(v) => setLlm({ timeout_sec: v ?? 30 })} />
        </SettingRow>
        <SettingRow label="分段润色" hint="周报按 ## 分块，单段失败保留原文">
          <FieldSwitch checked={!!llm.segmented} onChange={(v) => setLlm({ segmented: v })} />
        </SettingRow>
      </SettingRows>
    </div>
  );
}
