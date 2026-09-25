import React from 'react';
import { Button, Input, InputNumber, Select, Space, Switch } from 'antd';
import { RobotOutlined } from '@ant-design/icons';
import { Field, FieldSwitch, PanelHead } from '../fields.jsx';

export default function LlmPanel({ llm, setLlm, llmKey, setLlmKey, setLlmKeyDirty, providers, testing, testLlm, applyPreset }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<RobotOutlined />} color="ico-purple" title="AI 润色" desc="OpenAI 兼容协议；调用失败自动回落模板" />
      <div className="set-grid">
        <Field label="启用润色" hint="生成日报/周报时用大模型改写措辞">
          <Space size={12} wrap>
            <Switch checked={!!llm.enabled} onChange={(v) => setLlm({ enabled: v })} />
            <Button onClick={testLlm} loading={testing} disabled={!llm.enabled}>测试连接</Button>
          </Space>
        </Field>
        <Field label="模型厂商" hint="切换厂商会自动填入接口地址与模型名">
          <Select
            style={{ width: 220, maxWidth: '100%' }} value={llm.provider || 'custom'}
            options={providers.map((p) => ({ value: p.id, label: p.label }))}
            onChange={applyPreset}
          />
        </Field>
        <Field label="接口地址" hint="填写该厂商的 API Key 后点「保存设置」生效" wide>
          <Input placeholder="https://api.example.com/v1" value={llm.base_url ?? ''} onChange={(e) => setLlm({ base_url: e.target.value })} />
        </Field>
        <Field label="模型名">
          <Input placeholder="模型 ID" value={llm.model ?? ''} onChange={(e) => setLlm({ model: e.target.value })} />
        </Field>
        <Field label="API Key" hint={llm.has_key ? '已保存密钥，留空表示不修改' : '密钥仅保存在本机 SQLite'}>
          <Input.Password
            placeholder={llm.has_key ? '已设置，留空不改' : 'sk-...'}
            value={llmKey}
            onChange={(e) => { setLlmKey(e.target.value); setLlmKeyDirty(!!e.target.value); }}
          />
        </Field>
        <Field label="作者角色" hint="写进 system，例如：后端工程师 / 产品经理">
          <Input placeholder="后端工程师" maxLength={80} value={llm.persona_role ?? ''} onChange={(e) => setLlm({ persona_role: e.target.value })} />
        </Field>
        <Field label="汇报对象" hint="写进 system，例如：技术负责人 / 部门主管">
          <Input placeholder="技术负责人" maxLength={80} value={llm.persona_audience ?? ''} onChange={(e) => setLlm({ persona_audience: e.target.value })} />
        </Field>
        <Field label="文风要求" hint="例如：简报体、少形容词、每条带结果" wide>
          <Input placeholder="简报体：结论先行，少形容词，每条带结果" maxLength={200} value={llm.persona_style ?? ''} onChange={(e) => setLlm({ persona_style: e.target.value })} />
        </Field>
        <Field label="自定义附加要求" hint="追加到 system 末尾（在硬约束之前）" wide>
          <Input.TextArea rows={3} className="tpl-textarea" maxLength={2000} value={llm.system_extra ?? ''} onChange={(e) => setLlm({ system_extra: e.target.value })} placeholder="例如：风险单独成节；不要 emoji" />
        </Field>
        <Field label="Few-shot 参考样例" hint="粘贴 1 篇你觉得好的周报，模型会对照结构与语气学（不照抄事实）" wide>
          <Input.TextArea rows={5} className="tpl-textarea" maxLength={8000} value={llm.examples ?? ''} onChange={(e) => setLlm({ examples: e.target.value })} placeholder={'# 工作周报 · 2026-01-05 ~ 2026-01-11\n\n**概览**：…\n\n## 2026-01-06 周二\n- **项目**：…'} />
        </Field>
        <Field label="温度" hint="0 更稳、1 更活；报告建议 0.2～0.4">
          <Space size={8} wrap>
            <InputNumber min={0} max={1.5} step={0.1} value={llm.temperature ?? 0.3} onChange={(v) => setLlm({ temperature: v ?? 0.3 })} />
            <span style={{ fontSize: 12, color: 'var(--text3)' }}>0 ~ 1.5</span>
          </Space>
        </Field>
        <Field label="Max Tokens" hint="单次回复上限">
          <InputNumber min={256} max={16000} step={256} value={llm.max_tokens ?? 4096} onChange={(v) => setLlm({ max_tokens: v ?? 4096 })} />
        </Field>
        <Field label="超时（秒）" hint="超时自动回落模板">
          <InputNumber min={5} max={120} value={llm.timeout_sec ?? 30} onChange={(v) => setLlm({ timeout_sec: v ?? 30 })} />
        </Field>
        <Field label="周报分段润色" hint="按 ## 章节分块润色，单段失败保留原文，更稳">
          <FieldSwitch checked={!!llm.segmented} onChange={(v) => setLlm({ segmented: v })} />
        </Field>
      </div>
    </div>
  );
}
