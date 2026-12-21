import React, { useEffect, useMemo, useState } from 'react';
import { App as AntApp, AutoComplete, Button, Input, Modal, Popover, Select, Space, Switch } from 'antd';
import { ExportOutlined, RobotOutlined, ThunderboltOutlined } from '@ant-design/icons';
import { api } from '../lib/api.js';
import { formatTokenCount } from '../lib/aiModelTokens.js';

const EFFORTS = ['low', 'medium', 'high', 'xhigh', 'max'];
const TOKEN_CHOICES = [2000, 4000, 8000, 16000, 32000, 64000, 128000];
const TOKEN_LABEL = (value) => value >= 1000000 ? `${value / 1000000}M`
  : value >= 1000 ? `${value / 1000}K` : String(value);
const TEMPERATURE_OPTIONS = [-1, 0, 0.2, 0.3, 0.5, 0.7, 1, 1.5].map((value) => ({
  value, label: value < 0 ? '功能默认' : value.toFixed(1),
}));
const AUTO_LIMIT_OPTIONS = {
  timeout_sec: [0, 30, 60, 120, 300, 600],
  flow_turns: [0, 3, 5, 8, 10, 20],
  tool_calls: [0, 4, 8, 12, 20, 50, 100],
  tool_turns: [0, 3, 6, 10, 20, 30],
  max_repairs: [0, 1, 2, 3, 5, 10],
  max_nodes: [0, 10, 30, 50, 100, 200],
  max_edges: [0, 20, 60, 100, 200, 400],
};
const PROFILE_PRESETS = {
  persona_role: ['软件工程师', '全栈工程师', '产品经理', '项目负责人', '测试工程师', '运维工程师'],
  persona_audience: ['项目经理 / 团队', '管理层', '开发团队', '客户', '自己留档'],
  persona_style: ['结论先行、简洁清晰', '正式书面、客观准确', '技术细节充分', '轻松口语、易读易懂'],
};

const TRANSLATE_PROVIDERS = {
  youdao: {
    label: '有道智云',
    short: '有道翻译',
    speed: '~0.2s',
    signup: 'https://ai.youdao.com/',
    signupTip: '打开有道智云控制台申请应用 Key（新用户赠体验包）',
    fields: [
      { key: 'app_key', label: 'AppKey', placeholder: '输入有道应用 ID / AppKey' },
      { key: 'app_secret', label: 'AppSecret', placeholder: '输入有道应用密钥', secret: true },
    ],
  },
  baidu: {
    label: '百度翻译',
    short: '百度翻译',
    speed: '~0.25s',
    signup: 'https://fanyi-api.baidu.com/',
    signupTip: '打开百度翻译开放平台申请免费 Key（个人版每月 100 万字符免费）',
    fields: [
      { key: 'app_id', label: 'AppID', placeholder: '输入百度翻译 AppID' },
      { key: 'secret_key', label: '密钥', placeholder: '输入百度翻译密钥', secret: true },
    ],
  },
  tencent: {
    label: '腾讯机器翻译',
    short: '腾讯翻译',
    speed: '~0.2s',
    signup: 'https://console.cloud.tencent.com/tmt',
    signupTip: '打开腾讯云 TMT 控制台开通（每月 500 万字符免费）',
    fields: [
      { key: 'secret_id', label: 'SecretId', placeholder: '输入腾讯云 SecretId' },
      { key: 'secret_key', label: 'SecretKey', placeholder: '输入腾讯云 SecretKey', secret: true },
    ],
  },
  google: {
    label: 'Google 翻译',
    short: 'Google 翻译',
    speed: '~0.3s',
    signup: 'https://console.cloud.google.com/apis/library/translate.googleapis.com',
    signupTip: '打开 Google Cloud 启用 Translation API（需代理，每月 50 万字符免费）',
    fields: [
      { key: 'api_key', label: 'API Key', placeholder: '输入 Google Cloud API Key', secret: true },
    ],
  },
};

function openExternalUrl(url) {
  window.open(url, '_blank', 'noopener,noreferrer');
}

function selectOptions(values, unit = '', current) {
  const choices = current > 0 && !values.includes(current)
    ? [...values, current].sort((a, b) => a - b) : values;
  return choices.map((value) => ({
    value, label: value === 0 ? '使用默认' : `${value.toLocaleString()}${unit}`,
  }));
}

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
export default function AiModelControl({ scene, kind = '', buttonLabel, size = 'middle' }) {
  const { message } = AntApp.useApp();
  const [settings, setSettings] = useState(null);
  const [saving, setSaving] = useState(false);
  const [open, setOpen] = useState(false);
  const isAutomation = scene === 'auto';
  const useDialog = isAutomation || scene === 'report' || scene === 'devlog';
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
  const defaultTemperature = scene === 'report' || scene === 'devlog' ? 0.3 : -1;
  const temperature = draft.temperature ?? defaultTemperature;
  const temperatureOptions = TEMPERATURE_OPTIONS.filter((option) =>
    !(scene === 'report' || scene === 'devlog') || option.value >= 0);
  if (!temperatureOptions.some((option) => option.value === temperature)) {
    temperatureOptions.push({ value: temperature, label: `${temperature}（当前）` });
  }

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
      setOpen(false);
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

  const trEngine = scene === 'translate' ? (draft.engine || 'ai') : 'ai';
  const trProviderMeta = trEngine !== 'ai' ? TRANSLATE_PROVIDERS[trEngine] : null;
  const savedTrEngine = scene === 'translate' ? (config.engine || 'ai') : 'ai';
  const label = (scene === 'translate' && savedTrEngine !== 'ai' && TRANSLATE_PROVIDERS[savedTrEngine])
    ? TRANSLATE_PROVIDERS[savedTrEngine].short
    : (selectedModel || (connections.length ? '选择模型' : '未配置模型'));
  const updateProviderField = (provider, field, val) => {
    setDraft((old) => ({
      ...old,
      providers: {
        ...(old.providers || {}),
        [provider]: { ...(old.providers?.[provider] || {}), [field]: val },
      },
    }));
  };
  const translateEngineHeader = scene === 'translate' && (
    <>
      <div className="ai-model-control-heading">翻译引擎（机翻比 AI 快 5~20 倍）</div>
      <Select
        className="w-full"
        value={trEngine}
        onChange={(value) => setDraft((old) => ({ ...old, engine: value }))}
        options={[
          { value: 'ai', label: 'AI 大模型（语境最好 · 约 3~10s）' },
          ...Object.entries(TRANSLATE_PROVIDERS).map(([k, v]) => ({
            value: k, label: `${v.label}（${v.speed}）`,
          })),
        ]}
      />
      {trProviderMeta && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 4 }}>
          {trProviderMeta.fields.map((f) => (
            <div className="ai-model-control-prompt" key={f.key} style={{ marginTop: 0 }}>
              <span>{f.label}</span>
              {f.secret ? (
                <Input.Password
                  size="small"
                  value={draft.providers?.[trEngine]?.[f.key] || ''}
                  placeholder={f.placeholder}
                  onChange={(e) => updateProviderField(trEngine, f.key, e.target.value)}
                />
              ) : (
                <Input
                  size="small"
                  value={draft.providers?.[trEngine]?.[f.key] || ''}
                  placeholder={f.placeholder}
                  onChange={(e) => updateProviderField(trEngine, f.key, e.target.value)}
                />
              )}
            </div>
          ))}
          <Button
            type="link"
            size="small"
            icon={<ExportOutlined />}
            style={{ padding: 0, alignSelf: 'flex-start', height: 'auto' }}
            onClick={() => openExternalUrl(trProviderMeta.signup)}
            title={trProviderMeta.signupTip}
          >
            没有 Key？点此去 {trProviderMeta.label} 免费申请
          </Button>
          <span className="ai-model-control-hint">{trProviderMeta.signupTip}</span>
        </div>
      )}
    </>
  );
  const modelFields = (
    <>
      {translateEngineHeader}
      {!(scene === 'translate' && trEngine !== 'ai') && (
        <>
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
        <Select value={temperature}
          options={temperatureOptions}
          onChange={(value) => setDraft((old) => ({ ...old, temperature: value }))} />
      </div>
      <div className="ai-model-control-row">
        <span>输出上限</span>
        <Select value={draft.max_tokens ?? (scene === 'report' || scene === 'devlog' ? 4096 : 4000)}
          options={[...new Set([draft.max_tokens, scene === 'report' || scene === 'devlog'
            ? 4096 : 4000, ...TOKEN_CHOICES].filter((value) => value > 0))]
            .sort((a, b) => a - b).map((value) => ({
              value, label: value === 4000 || value === 4096
                ? `${value.toLocaleString()}（默认）` : TOKEN_LABEL(value),
            }))}
          onChange={(value) => setDraft((old) => ({ ...old, max_tokens: value }))} />
      </div>
      {scene === 'ssh' && (
        <div className="ai-model-control-row">
          <span>终端上下文</span>
          <Select value={draft.screen_kb ?? 32}
            options={[8, 16, 32, 64, 128, 256].map((value) => ({
              value, label: `${value} KB`,
            }))}
            onChange={(value) => setDraft((old) => ({ ...old, screen_kb: value }))} />
        </div>
      )}
        </>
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
      {['ssh', 'auto', 'report'].includes(scene) && (
        <>
          {contextWindow > 0 && (
            <div className="ai-model-control-row">
              <span>模型上下文窗口</span>
              <b>{contextWindow.toLocaleString()} tokens</b>
            </div>
          )}
          <div className="ai-model-control-row">
            <span>自动压缩临界</span>
            <Select value={draft.compress_at || 0}
              options={[
                { value: 0, label: '按窗口自动（80%）' },
                ...selectOptions([16000, 32000, 64000, 128000, 256000, 512000, 1000000], ' tokens', draft.compress_at),
              ]}
              onChange={(value) => setDraft((old) => ({ ...old, compress_at: value }))} />
          </div>
          <span className="ai-model-control-hint">默认在模型上下文达到 80% 时压缩，未登记窗口时不自动压缩。</span>
        </>
      )}
    </>
  );

  const content = (
    <div className={`ai-model-control-popover${useDialog ? ' ai-model-control-modal-content' : ''}`}>
      {isAutomation ? (
        <div className="ai-auto-columns">
          <div className="ai-auto-model">{modelFields}</div>
          <div className="ai-model-control-limits">
            <div className="ai-model-control-heading">编排与执行上限</div>
            {[
              ['timeout_sec', '请求超时', ' 秒'],
              ['flow_turns', '编排轮次'], ['tool_calls', '查证工具次数'],
              ['tool_turns', '查证轮次'], ['max_repairs', '自愈次数'],
              ['max_nodes', '节点上限', ' 个'], ['max_edges', '连线上限', ' 个'],
            ].map(([key, label, unit = ' 次']) => (
                <div className="ai-model-control-row" key={key}>
                  <span>{label}</span>
                  <Select value={draft[key] ?? 0}
                    options={selectOptions(AUTO_LIMIT_OPTIONS[key], unit, draft[key])}
                    onChange={(value) => setDraft((old) => ({ ...old, [key]: value }))} />
                </div>
              ))}
            <span className="ai-model-control-hint">选择「使用默认」可恢复自动化引擎的内置限制。</span>
          </div>
        </div>
      ) : modelFields}
      {(scene === 'report' || scene === 'devlog') && (
        <>
          {[
            { key: 'persona_role', label: '角色', placeholder: '例如：软件工程师' },
            { key: 'persona_audience', label: '汇报对象', placeholder: '例如：项目团队' },
            { key: 'persona_style', label: '文风', placeholder: '结论先行、少形容词' },
          ].map(({ key, label, placeholder }) => (
            <label className="ai-model-control-prompt" key={key}>
              <span>{label}</span>
              <AutoComplete
                className="w-full" allowClear maxLength={key === 'persona_style' ? 200 : 80}
                value={draft[key] || ''}
                options={PROFILE_PRESETS[key].map((value) => ({ value }))}
                onChange={(value) => setDraft((old) => ({ ...old, [key]: value }))}
                placeholder={placeholder}
              />
              <small>可选常用预设，也可以直接输入自定义内容。</small>
            </label>
          ))}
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
      {scene !== 'report' && scene !== 'devlog' && !(scene === 'translate' && trEngine !== 'ai') && (
        <label className="ai-model-control-prompt">
          <span>本功能附加要求</span>
          <Input.TextArea rows={3} maxLength={4000} value={draft.system_extra || ''}
            onChange={(event) => setDraft((old) => ({ ...old, system_extra: event.target.value }))}
            placeholder="留空时使用内置提示词" />
        </label>
      )}
      {!isAutomation && (
        <Button type="primary" block loading={saving} disabled={!settings}
          onClick={() => savePatch(draft)}>
          {scene === 'translate' ? '保存翻译设置' : '保存本功能的 AI 设置'}
        </Button>
      )}
      {!connections.length && !(scene === 'translate' && trEngine !== 'ai') && (
        <p className="ai-model-control-empty">请先到设置 → AI 设置添加厂商连接和模型。</p>
      )}
    </div>
  );

  const trigger = (
    <Button size={size} className="ai-model-trigger" loading={saving}
      onClick={useDialog ? () => setOpen(true) : undefined}>
      <Space size={4}>
        {scene === 'translate' && savedTrEngine !== 'ai' ? <ThunderboltOutlined /> : <RobotOutlined />}
        {buttonLabel || label}
      </Space>
    </Button>
  );

  if (useDialog) {
    return (
      <>
        {trigger}
        <Modal
          className={`ai-model-control-dialog${isAutomation ? ' ai-auto-dialog' : ''}`}
          title={isAutomation ? '自动化 AI 设置' : scene === 'devlog' ? '记录 AI 设置' : '报告 AI 设置'}
          open={open}
          centered
          onCancel={() => {
            if (isAutomation) setDraft(config);
            setOpen(false);
          }}
          footer={isAutomation ? undefined : null}
          okText="保存设置"
          cancelText="取消"
          confirmLoading={saving}
          okButtonProps={{ disabled: !settings }}
          onOk={() => savePatch(draft)}
          width={isAutomation ? 780 : 720}
          destroyOnClose
        >
          {content}
        </Modal>
      </>
    );
  }

  return (
    <Popover content={content} trigger="click" open={open} onOpenChange={setOpen}
      placement="bottomRight" overlayClassName="ai-model-control-overlay">
      {trigger}
    </Popover>
  );
}
