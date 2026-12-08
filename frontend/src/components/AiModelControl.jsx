import React, { useEffect, useMemo, useState } from 'react';
import { App as AntApp, Button, Input, InputNumber, Popover, Select, Space, Switch } from 'antd';
import { RobotOutlined, SettingOutlined } from '@ant-design/icons';
import { api } from '../lib/api.js';

const EFFORTS = ['low', 'medium', 'high', 'xhigh', 'max'];

function sceneConfig(settings, scene, kind) {
  if (scene === 'report') return {
    ...(settings?.report?.llm_by_kind?.[kind] || {}),
    compress_at: settings?.llm?.compress_at || 0,
  };
  if (scene === 'devlog') return {
    ...(settings?.devlog?.llm || {}),
    prompt: settings?.devlog?.prompt || '',
    examples: settings?.devlog?.examples || '',
    compress_at: settings?.llm?.compress_at || 0,
  };
  const value = settings?.ai?.[scene] || {};
  return ['ssh', 'auto'].includes(scene)
    ? { ...value, compress_at: settings?.llm?.compress_at || 0 } : value;
}

function updateBody(scene, kind, patch) {
  if (scene === 'report') {
    const { compress_at, ...report } = patch;
    return { report: { llm_by_kind: { [kind]: report } },
      ...(compress_at !== undefined ? { llm: { compress_at } } : {}) };
  }
  if (scene === 'devlog') {
    const { prompt, examples, compress_at, ...llm } = patch;
    return { devlog: { llm, ...(prompt !== undefined ? { prompt } : {}),
      ...(examples !== undefined ? { examples } : {}) },
    ...(compress_at !== undefined ? { llm: { compress_at } } : {}) };
  }
  const { compress_at, ...ai } = patch;
  return { ai: { [scene]: ai },
    ...(compress_at !== undefined ? { llm: { compress_at } } : {}) };
}

/**
 * Feature-page model selector. Reads the same connection catalog as Settings and saves
 * only the active scene's patch so unrelated settings cannot be overwritten.
 */
export default function AiModelControl({ scene, kind = '' }) {
  const { message } = AntApp.useApp();
  const [settings, setSettings] = useState(null);
  const [saving, setSaving] = useState(false);
  const [open, setOpen] = useState(false);
  const config = sceneConfig(settings, scene, kind);
  const [draft, setDraft] = useState(config);
  const connections = settings?.llm?.connections || [];
  const selectedConnection = connections.find((item) => item.id === draft.connection_id)
    || connections.find((item) => item.id === settings?.llm?.default_id)
    || connections[0];
  const selectedModel = draft.model || selectedConnection?.model || '';

  useEffect(() => {
    let alive = true;
    api('GET', '/api/settings').then((result) => {
      if (alive) {
        setSettings(result);
        setDraft(sceneConfig(result, scene, kind));
      }
    }).catch((error) => {
      if (alive) message.error(`加载 AI 模型设置失败：${error.message}`);
    });
    return () => { alive = false; };
  }, [kind, message, scene]);

  const modelChoices = useMemo(() => {
    const groups = connections.filter((conn) => conn.enabled !== false).map((conn) => {
      const models = Array.isArray(conn.models) ? conn.models : [];
      const catalog = [...models];
      if (conn.model && !catalog.some((item) => item.id === conn.model)) {
        catalog.unshift({ id: conn.model, name: conn.model, reasoning_levels: [] });
      }
      return {
        label: `${conn.name || conn.provider}${conn.has_key ? '' : ' · 未配置 Key'}`,
        options: catalog.map((item) => ({
          value: `${conn.id}\n${item.id}`,
          label: item.name && item.name !== item.id ? `${item.name} · ${item.id}` : item.id,
        })),
      };
    }).filter((group) => group.options.length);
    return groups;
  }, [connections]);

  const currentValue = selectedConnection && selectedModel
    ? `${selectedConnection.id}\n${selectedModel}` : undefined;
  const currentMeta = selectedConnection?.models?.find((item) => item.id === selectedModel);
  const contextWindow = Number(settings?.llm?.max_context)
    || Number(currentMeta?.context_tokens) || 0;
  const declaredLevels = currentMeta?.reasoning_levels || [];
  const baseUrl = String(selectedConnection?.base_url || '').toLowerCase();
  const isDeepSeek = selectedConnection?.provider === 'deepseek' || baseUrl.includes('api.deepseek.com');
  const isMiMo = selectedConnection?.provider === 'mimo' || baseUrl.includes('xiaomimimo.com');
  const levels = isDeepSeek
    ? (declaredLevels.length ? declaredLevels.filter((value) => ['low', 'high', 'max'].includes(value))
      : ['low', 'high', 'max'])
    : isMiMo ? [] : declaredLevels;
  const thinking = draft.thinking || 'auto';
  const effortOptions = [...new Set(levels)]
    .filter((value) => EFFORTS.includes(value))
    .map((value) => ({ value, label: value }));

  const savePatch = async (patch) => {
    setSaving(true);
    try {
      await api('POST', '/api/settings', updateBody(scene, kind, patch));
      setSettings((old) => {
        if (!old) return old;
        const { compress_at, ...scenePatch } = patch;
        const next = compress_at !== undefined
          ? { ...old, llm: { ...old.llm, compress_at } } : old;
        if (scene === 'report') return {
          ...next,
          report: { ...next.report, llm_by_kind: {
            ...(next.report?.llm_by_kind || {}), [kind]: { ...config, ...scenePatch },
          } },
        };
        if (scene === 'devlog') return {
          ...next,
          devlog: {
            ...next.devlog,
            ...(patch.prompt !== undefined ? { prompt: patch.prompt } : {}),
            ...(patch.examples !== undefined ? { examples: patch.examples } : {}),
            llm: { ...old.devlog?.llm, ...Object.fromEntries(
              Object.entries(scenePatch).filter(([key]) => !['prompt', 'examples'].includes(key)),
            ) },
          },
        };
        return { ...next, ai: { ...next.ai, [scene]: { ...config, ...scenePatch } } };
      });
      message.success('模型设置已保存');
    } catch (error) {
      message.error(`保存模型设置失败：${error.message}`);
    } finally {
      setSaving(false);
    }
  };

  const selectModel = (value) => {
    const [connectionId, model] = value.split('\n');
    const connection = connections.find((item) => item.id === connectionId);
    const isDefaultModel = model === connection?.model;
    setDraft((old) => ({ ...old, connection_id: connectionId, model: isDefaultModel ? '' : model }));
  };

  const label = selectedModel || (connections.length ? '选择模型' : '未配置模型');
  const content = (
    <div className="ai-model-control-popover">
      <div className="ai-model-control-heading">当前功能使用的模型</div>
      <Select
        className="w-full"
        showSearch
        optionFilterProp="label"
        value={currentValue}
        options={modelChoices}
        placeholder="先在设置中添加厂商与模型"
        onChange={selectModel}
        disabled={saving || !modelChoices.length}
      />
      <div className="ai-model-control-row">
        <span>思考模式</span>
        <Select
          value={thinking}
          disabled={saving || !selectedConnection}
          options={[
            { value: 'auto', label: '跟随模型' },
            { value: 'on', label: '开启' },
            { value: 'off', label: '关闭' },
          ]}
          onChange={(value) => setDraft((old) => ({ ...old, thinking: value }))}
        />
      </div>
      {effortOptions.length > 0 && (
        <div className="ai-model-control-row">
          <span>思考强度</span>
          <Select
            value={draft.reasoning_effort || 'high'}
            disabled={saving || thinking === 'off'}
            options={effortOptions}
            onChange={(value) => setDraft((old) => ({ ...old, reasoning_effort: value }))}
          />
        </div>
      )}
      <div className="ai-model-control-row">
        <span>温度</span>
        <InputNumber min={scene === 'report' || scene === 'devlog' ? 0 : -1}
          max={1.5} step={0.1}
          value={draft.temperature ?? (scene === 'report' || scene === 'devlog' ? 0.3 : -1)}
          onChange={(value) => setDraft((old) => ({ ...old, temperature: value ?? -1 }))} />
      </div>
      <div className="ai-model-control-row">
        <span>输出上限</span>
        <InputNumber min={256} max={1000000000} step={256}
          value={draft.max_tokens ?? (scene === 'report' || scene === 'devlog' ? 4096 : 4000)}
          onChange={(value) => setDraft((old) => ({ ...old, max_tokens: value ?? 4096 }))} />
      </div>
      {scene === 'ssh' && (
        <div className="ai-model-control-row">
          <span>终端上下文</span>
          <InputNumber min={4} max={256} step={4} value={draft.screen_kb ?? 32}
            addonAfter="KB" onChange={(value) => setDraft((old) => ({ ...old, screen_kb: value ?? 32 }))} />
        </div>
      )}
      {scene === 'translate' && (
        <>
          <div className="ai-model-control-row"><span>目标语种</span>
            <Select value={draft.target_lang || 'auto'} options={[
              { value: 'auto', label: '自动中英互译' }, { value: 'zh', label: '中文' },
              { value: 'en', label: '英文' },
            ]} onChange={(value) => setDraft((old) => ({ ...old, target_lang: value }))} />
          </div>
          <label className="ai-model-control-switch">
            <span>OCR 结果自动断句</span>
            <Switch checked={draft.ocr_format === true}
              onChange={(value) => setDraft((old) => ({ ...old, ocr_format: value }))} />
          </label>
        </>
      )}
      {scene === 'auto' && (
        <div className="ai-model-control-limits">
          {[['timeout_sec', '请求超时（秒）', 600, 30],
            ['flow_turns', '编排轮次', 20, 1], ['tool_calls', '查证工具次数', 100, 1],
            ['tool_turns', '查证轮次', 30, 1], ['max_repairs', '自愈次数', 10, 1],
            ['max_nodes', '节点上限', 200, 1], ['max_edges', '连线上限', 400, 1]]
            .map(([key, label, max, step]) => (
              <div className="ai-model-control-row" key={key}>
                <span>{label}</span>
                <InputNumber min={0} max={max} step={step} value={draft[key] ?? 0}
                  onChange={(value) => setDraft((old) => ({ ...old, [key]: value ?? 0 }))} />
              </div>
            ))}
          <span className="ai-model-control-hint">填 0 使用自动化引擎内置值。</span>
        </div>
      )}
      {['ssh', 'auto', 'report'].includes(scene) && (
        <>
          {currentMeta?.context_tokens > 0 && (
            <div className="ai-model-control-row">
              <span>模型上下文窗口</span>
              <b>{contextWindow.toLocaleString()} tokens</b>
            </div>
          )}
          <div className="ai-model-control-row">
            <span>自动压缩临界</span>
            <InputNumber min={0} max={1000000000} step={10000}
              value={draft.compress_at || 0}
              onChange={(value) => setDraft((old) => ({ ...old, compress_at: value ?? 0 }))} />
          </div>
          <span className="ai-model-control-hint">0 表示按已登记的模型上下文窗口 80% 自动压缩；未登记窗口时不压缩。</span>
        </>
      )}
      {(scene === 'report' || scene === 'devlog') && (
        <>
          <label className="ai-model-control-prompt">
            <span>角色</span>
            <Input value={draft.persona_role || ''} maxLength={80}
              onChange={(event) => setDraft((old) => ({ ...old, persona_role: event.target.value }))}
              placeholder="例如：软件工程师" />
          </label>
          <label className="ai-model-control-prompt">
            <span>汇报对象</span>
            <Input value={draft.persona_audience || ''} maxLength={80}
              onChange={(event) => setDraft((old) => ({ ...old, persona_audience: event.target.value }))}
              placeholder="例如：项目团队" />
          </label>
          <label className="ai-model-control-prompt">
            <span>文风</span>
            <Input value={draft.persona_style || ''} maxLength={200}
              onChange={(event) => setDraft((old) => ({ ...old, persona_style: event.target.value }))}
              placeholder="结论先行、少形容词" />
          </label>
          <label className="ai-model-control-prompt">
            <span>{scene === 'devlog' ? 'AI 成文指令' : '参考样例'}</span>
            <Input.TextArea rows={4} maxLength={8000}
              value={scene === 'devlog' ? draft.prompt || '' : draft.examples || ''}
              onChange={(event) => setDraft((old) => ({ ...old,
                [scene === 'devlog' ? 'prompt' : 'examples']: event.target.value,
              }))}
              placeholder="留空则使用内置要求" />
          </label>
          {scene === 'devlog' && (
            <label className="ai-model-control-prompt">
              <span>参考样例</span>
              <Input.TextArea rows={4} maxLength={8000} value={draft.examples || ''}
                onChange={(event) => setDraft((old) => ({ ...old, examples: event.target.value }))}
                placeholder="留空则不使用样例" />
            </label>
          )}
          {scene === 'report' && (
            <label className="ai-model-control-switch">
              <span>分段润色</span>
              <Switch checked={!!draft.segmented}
                onChange={(value) => setDraft((old) => ({ ...old, segmented: value }))} />
            </label>
          )}
        </>
      )}
      {scene !== 'report' && scene !== 'devlog' && (
        <label className="ai-model-control-prompt">
          <span>本功能附加要求</span>
          <Input.TextArea rows={3} maxLength={4000} value={draft.system_extra || ''}
            onChange={(event) => setDraft((old) => ({ ...old, system_extra: event.target.value }))}
            placeholder="留空时使用内置提示词" />
        </label>
      )}
      <Button type="primary" block loading={saving} disabled={!settings}
        onClick={() => savePatch(draft)}>
        保存本功能的 AI 设置
      </Button>
      {!connections.length && (
        <p className="ai-model-control-empty">请先到设置 → AI 设置添加厂商连接和模型。</p>
      )}
    </div>
  );

  return (
    <Popover content={content} trigger="click" open={open} onOpenChange={setOpen}
      placement="bottomRight" overlayClassName="ai-model-control-overlay">
      <Button size="small" icon={<SettingOutlined />} loading={saving}>
        <Space size={4}><RobotOutlined />{label}</Space>
      </Button>
    </Popover>
  );
}
