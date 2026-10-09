import React from 'react';
import { Button, Input, InputNumber, Select, Space, Switch } from 'antd';
import { RobotOutlined } from '@ant-design/icons';
import {
  FieldSwitch, GroupHead, PanelHead, PresetChips, SettingRow, SettingRows, TemplateBlock,
} from '../fields.jsx';
import { PERSONA_PRESETS, EXAMPLE_PRESETS } from '../reportPresets.js';

/** AI 设置：共用连接 / 报告文风 / SSH·笔记场景设置。周报、日志、SSH 助手与笔记 AI 共用模型连接。 */
export default function LlmPanel({
  llm, setLlm, ai, setAi, llmKey, setLlmKey, setLlmKeyDirty,
  providers, testing, testLlm, applyPreset,
}) {
  const setAiScene = (scene, patch) => setAi({ [scene]: { ...(ai?.[scene] ?? {}), ...patch } });
  return (
    <div className="set-panel card">
      <PanelHead
        icon={<RobotOutlined />}
        color="ico-purple"
        title="AI 设置"
        desc="共用模型：周报润色 · 精修 · 开发日志 · SSH 助手 · 笔记 AI；日报不走 AI"
      />

      <GroupHead title="连接" desc="OpenAI 兼容协议；失败自动回落模板" />
      <SettingRows>
        <SettingRow label="启用" hint="只管周报润色；SSH / 笔记 AI 认「API Key 是否已填」">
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

      <GroupHead title="调用参数" desc="全局 Max Tokens 是所有 AI 调用的输出上限（小说/笔记/SSH 都跟随）" />
      <SettingRows>
        <SettingRow label="温度">
          <InputNumber min={0} max={1.5} step={0.1} value={llm.temperature ?? 0.3} onChange={(v) => setLlm({ temperature: v ?? 0.3 })} />
        </SettingRow>
        <SettingRow label="Max Tokens" hint="全局输出上限；各场景区只抬高、不压低">
          <InputNumber min={256} step={256} value={llm.max_tokens ?? 4096} onChange={(v) => setLlm({ max_tokens: v ?? 4096 })} />
        </SettingRow>
        <SettingRow label="超时（秒）" hint="超时自动回落">
          <InputNumber min={5} max={120} value={llm.timeout_sec ?? 30} onChange={(v) => setLlm({ timeout_sec: v ?? 30 })} />
        </SettingRow>
        <SettingRow label="分段润色" hint="周报按 ## 分块，单段失败保留原文">
          <FieldSwitch checked={!!llm.segmented} onChange={(v) => setLlm({ segmented: v })} />
        </SettingRow>
      </SettingRows>

      <GroupHead title="SSH AI 助手" desc="SSH 终端里的运维问答；共用上方模型连接" />
      <SettingRows>
        <SettingRow label="人设追加" hint="追加在内置运维专家人设之后；留空只用内置">
          <Input.TextArea
            style={{ maxWidth: 560 }}
            rows={2}
            className="tpl-textarea"
            maxLength={4000}
            value={ai?.ssh?.system_extra ?? ''}
            onChange={(e) => setAiScene('ssh', { system_extra: e.target.value })}
            placeholder="例：生产环境全是 Ubuntu 22.04；不得建议直接改 /etc/hosts"
          />
        </SettingRow>
        <SettingRow label="温度" hint="-1 = 跟随内置值（0.4）；0 更稳定，越高越发散">
          <InputNumber min={-1} max={1.5} step={0.1}
                       value={ai?.ssh?.temperature ?? -1}
                       onChange={(v) => setAiScene('ssh', { temperature: v ?? -1 })} />
        </SettingRow>
        <SettingRow label="输出上限 (Max Tokens)" hint="跟随全局；填更高则以更高者为准">
          <InputNumber min={256} step={256}
                       value={ai?.ssh?.max_tokens ?? 4000}
                       onChange={(v) => setAiScene('ssh', { max_tokens: v ?? 4000 })} />
        </SettingRow>
      </SettingRows>

      <GroupHead title="笔记 AI 助手" desc="笔记编辑器里的写作助手：续写 / 总结 / 改写等" />
      <SettingRows>
        <SettingRow label="人设追加" hint="追加在内置写作助手人设之后；留空只用内置">
          <Input.TextArea
            style={{ maxWidth: 560 }}
            rows={2}
            className="tpl-textarea"
            maxLength={4000}
            value={ai?.notes?.system_extra ?? ''}
            onChange={(e) => setAiScene('notes', { system_extra: e.target.value })}
            placeholder="例：语气轻松些，多用列表；技术名词保留英文"
          />
        </SettingRow>
        <SettingRow label="温度" hint="-1 = 跟随各动作内置值（续写 0.6、翻译 0.2 等）">
          <InputNumber min={-1} max={1.5} step={0.1}
                       value={ai?.notes?.temperature ?? -1}
                       onChange={(v) => setAiScene('notes', { temperature: v ?? -1 })} />
        </SettingRow>
        <SettingRow label="输出上限 (Max Tokens)" hint="跟随全局；填更高则以更高者为准">
          <InputNumber min={256} step={256}
                       value={ai?.notes?.max_tokens ?? 4000}
                       onChange={(v) => setAiScene('notes', { max_tokens: v ?? 4000 })} />
        </SettingRow>
      </SettingRows>

      <GroupHead title="小说 AI 助手" desc="长篇小说工作台：整章生成 / 存档 / 一致性审查" />
      <SettingRows>
        <SettingRow label="人设追加" hint="追加在内置小说家人设之后；留空只用内置">
          <Input.TextArea
            style={{ maxWidth: 560 }}
            rows={2}
            className="tpl-textarea"
            maxLength={4000}
            value={ai?.novel?.system_extra ?? ''}
            onChange={(e) => setAiScene('novel', { system_extra: e.target.value })}
            placeholder="例：文风偏严肃文学，少用网文套路；每章 4000 字左右"
          />
        </SettingRow>
        <SettingRow label="温度" hint="-1 = 跟随各动作内置值（正文 0.65、审查 0.2 等）">
          <InputNumber min={-1} max={1.5} step={0.1}
                       value={ai?.novel?.temperature ?? -1}
                       onChange={(v) => setAiScene('novel', { temperature: v ?? -1 })} />
        </SettingRow>
        <SettingRow label="输出上限 (Max Tokens)" hint="跟随全局；整章生成建议 ≥8000，填更高以更高者为准">
          <InputNumber min={256} step={256}
                       value={ai?.novel?.max_tokens ?? 16000}
                       onChange={(v) => setAiScene('novel', { max_tokens: v ?? 16000 })} />
        </SettingRow>
        <SettingRow label="写手模型" hint="章节生成用；留空 = 跟随全局模型">
          <Input allowClear style={{ width: 260 }}
                 placeholder="跟随全局模型"
                 value={ai?.novel?.model ?? ''}
                 onChange={(e) => setAiScene('novel', { model: e.target.value })} />
        </SettingRow>
        <SettingRow label="评审模型" hint="自检/评审用；留空 = 同写手。填异源模型可避免自评盲区">
          <Input allowClear style={{ width: 260 }}
                 placeholder="跟随写手模型"
                 value={ai?.novel?.review_model ?? ''}
                 onChange={(e) => setAiScene('novel', { review_model: e.target.value })} />
        </SettingRow>
        <SettingRow label="评审轮次" hint="写手→评审→定向修稿的上限（含首轮评审），用尽放行">
          <InputNumber min={1} max={10}
                       value={ai?.novel?.loop_rounds ?? 3}
                       onChange={(v) => setAiScene('novel', { loop_rounds: v ?? 3 })} />
        </SettingRow>
        <SettingRow label="评审附加要求" hint="追加在评审提示之后；不改代码即可调评审严格度">
          <Input.TextArea
            style={{ maxWidth: 560 }}
            rows={2}
            className="tpl-textarea"
            maxLength={4000}
            value={ai?.novel?.review_extra ?? ''}
            onChange={(e) => setAiScene('novel', { review_extra: e.target.value })}
            placeholder="例：字数不足 80% 一律报缺口；对话比例低于 30% 报节奏问题"
          />
        </SettingRow>
        <SettingRow label="过检自动润色" hint="评审通过后整章去 AI 味润色（每章约 +1 次调用）">
          <FieldSwitch checked={ai?.novel?.auto_polish !== false}
                       onChange={(v) => setAiScene('novel', { auto_polish: v })} />
        </SettingRow>
        <SettingRow label="工具调用" hint="写作/评审时按需查人物卡·伏笔账本·全文检索（推荐开启）">
          <FieldSwitch checked={ai?.novel?.tools_enabled !== false}
                       onChange={(v) => setAiScene('novel', { tools_enabled: v })} />
        </SettingRow>
      </SettingRows>
    </div>
  );
}
