import React, { useMemo, useState } from 'react';
import {
  App as AntApp, AutoComplete, Button, Checkbox, Empty, Input,
  Modal, Select, Space, Tag,
} from 'antd';
import {
  CheckCircleFilled, CloseCircleFilled, CloudDownloadOutlined, DownOutlined,
  ExportOutlined, PlusOutlined, RobotOutlined, SearchOutlined, SettingOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { PanelHead, SettingRow, SettingRows, SettingsSection } from '../fields.jsx';
import { api } from '../../../lib/api.js';
import { formatTokenCount, parseTokenCount } from '../../../lib/aiModelTokens.js';

const CONTEXT_PRESETS = [['256K', 256000], ['512K', 512000], ['1M', 1000000]];
const OUTPUT_PRESETS = [['32K', 32000], ['64K', 64000], ['128K', 128000]];

const GROUP_META = [
  { key: 'all', label: '全部' },
  { key: 'cn', label: '国内主流' },
  { key: 'agg', label: '聚合网关' },
  { key: 'intl', label: '海外主流' },
  { key: 'local', label: '本地部署' },
  { key: 'custom', label: '自定义' },
];

const GROUP_BADGE = {
  cn: { bg: '#eff6ff', color: '#2563eb', text: '国内' },
  agg: { bg: '#f5f3ff', color: '#7c3aed', text: '聚合' },
  intl: { bg: '#ecfdf5', color: '#059669', text: '海外' },
  local: { bg: '#fff7ed', color: '#ea580c', text: '本地' },
  custom: { bg: '#f1f5f9', color: '#475569', text: '自定义' },
};

const newId = () => `c${Math.random().toString(16).slice(2, 10)}`;

function hostOf(url) {
  try {
    return new URL(url).host;
  } catch {
    return url || '自定义地址';
  }
}

function monogramOf(p) {
  const s = String(p.id || p.label || '?');
  if (/^deepseek/i.test(s)) return 'DS';
  if (/^qwen/i.test(s)) return 'QW';
  if (/^zhipu/i.test(s)) return 'ZP';
  if (/^moonshot/i.test(s)) return 'KM';
  if (/^doubao/i.test(s)) return 'DB';
  if (/^mimo/i.test(s)) return 'MM';
  if (/^minimax/i.test(s)) return 'MX';
  if (/^stepfun/i.test(s)) return 'SF';
  if (/^hunyuan/i.test(s)) return 'HY';
  if (/^qianfan/i.test(s)) return 'QF';
  if (/^yi$/i.test(s)) return 'YI';
  if (/^baichuan/i.test(s)) return 'BC';
  if (/^siliconflow/i.test(s)) return 'SF';
  if (/^openrouter/i.test(s)) return 'OR';
  if (/^modelscope/i.test(s)) return 'MS';
  if (/^openai/i.test(s)) return 'OA';
  if (/^gemini/i.test(s)) return 'GM';
  if (/^xai/i.test(s)) return 'X';
  if (/^groq/i.test(s)) return 'GQ';
  if (/^mistral/i.test(s)) return 'MI';
  if (/^together/i.test(s)) return 'TG';
  if (/^fireworks/i.test(s)) return 'FW';
  if (/^cohere/i.test(s)) return 'CO';
  if (/^ollama/i.test(s)) return 'OL';
  if (/^lmstudio/i.test(s)) return 'LM';
  return 'AI';
}

/**
 * AI 设置：参考 Cherry Studio / LobeChat 的简化配置流。
 * · 宫格检索式「添加连接」，预填 26 个官方核实 OpenAI 兼容厂商 + 申请 Key 直达链接；
 * · 预设厂商主视图只露「API Key + 默认模型」（本地 Ollama / LM Studio 免填 Key），
 *   接口地址 / 备注名 / 切换厂商收进「高级选项」（自定义厂商默认展开）；
 * · 拉取模型后支持批量勾选导入到「模型目录」，测试连接显示真实响应延迟。
 */
export default function LlmPanel({ llm, setLlm, providers, onConnRemoved }) {
  const { message, modal } = AntApp.useApp();
  const [selId, setSelId] = useState(null);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState({}); // { [id]: { ok, ms, error } }
  const [fetching, setFetching] = useState(false);
  const [modelOpts, setModelOpts] = useState({});
  const [modelDraft, setModelDraft] = useState(null);
  const [customTokenKey, setCustomTokenKey] = useState(null);
  const [advOpenMap, setAdvOpenMap] = useState({});

  // 添加厂商宫格弹窗
  const [pickerOpen, setPickerOpen] = useState(false);
  const [pickerGroup, setPickerGroup] = useState('all');
  const [pickerQ, setPickerQ] = useState('');

  // 从已拉取模型批量勾选导入
  const [importOpen, setImportOpen] = useState(false);
  const [importQ, setImportQ] = useState('');
  const [importPicked, setImportPicked] = useState([]);

  const conns = llm.connections ?? [];
  const sel = conns.find((c) => c.id === selId) || conns[0] || null;
  const configured = useMemo(
    () => new Set(conns.filter((c) => c.has_key || (c.api_key || '').trim() || c.provider === 'ollama' || c.provider === 'lmstudio').map((c) => c.provider)),
    [conns],
  );
  const providerLabel = (id) => (providers.find((p) => p.id === id) || {}).label || id;
  const providerOf = (id) => providers.find((p) => p.id === id)
    || { id: 'custom', group: 'custom', label: '自定义（OpenAI 兼容）', base_url: '', model: '', models: [] };

  const patchConn = (id, patch) => setLlm({
    connections: conns.map((c) => (c.id === id ? { ...c, ...patch } : c)),
  });

  const addConn = (providerId) => {
    const p = providerOf(providerId);
    const id = newId();
    setLlm({
      connections: [...conns, {
        id,
        name: '',
        provider: p.id,
        base_url: p.base_url || '',
        model: p.model || '',
        api_key: '',
        has_key: false,
        thinking: 'auto',
        enabled: true,
      }],
    });
    setSelId(id);
    if (p.id === 'custom') setAdvOpenMap((m) => ({ ...m, [id]: true }));
    setPickerOpen(false);
    setPickerQ('');
  };

  const removeConn = (conn) => modal.confirm({
    title: `删除连接「${conn.name || providerLabel(conn.provider)}」？`,
    content: '选用它的场景会自动清空引用、回落到默认连接。此操作保存后生效。',
    okText: '删除',
    okButtonProps: { danger: true },
    cancelText: '取消',
    onOk: () => {
      const rest = conns.filter((c) => c.id !== conn.id);
      setLlm({
        connections: rest,
        ...(llm.default_id === conn.id ? { default_id: rest[0]?.id || '' } : {}),
      });
      onConnRemoved?.(conn.id);
      setSelId(rest[0]?.id || null);
    },
  });

  const pickProvider = (conn, id) => {
    const p = providerOf(id);
    patchConn(conn.id, { provider: p.id, base_url: p.base_url, model: p.model, models: [] });
    setTestResult((prev) => ({ ...prev, [conn.id]: undefined }));
  };

  const testConn = async () => {
    if (!sel) return;
    setTesting(true);
    setTestResult((prev) => ({ ...prev, [sel.id]: undefined }));
    const t0 = performance.now();
    try {
      const r = await api('POST', '/api/report/llm/test', {
        connection_id: sel.id,
        base_url: sel.base_url || '',
        model: sel.model || '',
        ...(sel.api_key ? { api_key: sel.api_key } : {}),
      });
      const ms = Number.isFinite(r.elapsed_ms) ? r.elapsed_ms : Math.round(performance.now() - t0);
      if (r.ok) {
        setTestResult((prev) => ({ ...prev, [sel.id]: { ok: true, ms } }));
        message.success(`连接成功（${ms} ms）：${r.reply || '模型正常响应'}`);
      } else {
        setTestResult((prev) => ({ ...prev, [sel.id]: { ok: false, ms, error: r.error } }));
        message.error(`连接失败：${r.error}`);
      }
    } catch (e) {
      setTestResult((prev) => ({ ...prev, [sel.id]: { ok: false, error: e.message } }));
      message.error(e.message);
    }
    setTesting(false);
  };

  const fetchModels = async () => {
    if (!sel) return;
    setFetching(true);
    try {
      const r = await api('POST', '/api/report/llm/models', {
        connection_id: sel.id,
        base_url: sel.base_url || '',
        ...(sel.api_key ? { api_key: sel.api_key } : {}),
      });
      if ((r.models || []).length) {
        const liveList = r.models;
        const liveSet = new Set(liveList);
        setModelOpts((o) => ({ ...o, [sel.id]: liveList }));
        // 同步更新本地状态：缓存列表、移除已下线模型及修正失效默认模型
        const prunedLocal = (sel.models || []).filter((m) => liveSet.has(m.id));
        const nextDefault = (sel.model && !liveSet.has(sel.model))
          ? liveList[0]
          : (sel.model || liveList[0]);
        patchConn(sel.id, {
          fetched_models: liveList,
          fetched_at: r.fetched_at || Date.now(),
          models: Array.isArray(r.models_catalog) ? r.models_catalog : prunedLocal,
          model: nextDefault,
        });
        const parts = [`已同步 ${liveList.length} 个模型`];
        if (r.added?.length) parts.push(`新增 ${r.added.length}`);
        if (r.removed?.length) parts.push(`移除已下线 ${r.removed.length}`);
        if (r.pruned_catalog?.length) parts.push(`清理目录 ${r.pruned_catalog.length}`);
        if (r.default_changed) parts.push(`默认模型已切换为 ${nextDefault}`);
        message.success(parts.join(' · '));
      } else {
        message.error(`拉取失败：${r.error || '接口没有返回模型列表'}`);
      }
    } catch (e) {
      message.error(e.message);
    }
    setFetching(false);
  };

  const pulledOf = (c) => (c ? (modelOpts[c.id] ?? c.fetched_models ?? []) : []);

  const modelOptions = (c) => {
    const preset = providerOf(c.provider).models || [];
    const fetched = pulledOf(c);
    return [...new Set([...(c.models || []).map((m) => m.id), ...(c.model ? [c.model] : []), ...fetched, ...preset])]
      .map((m) => ({ value: m }));
  };

  const saveModel = () => {
    if (!modelDraft?.id?.trim()) {
      message.warning('请填写模型 ID');
      return;
    }
    const contextTokens = parseTokenCount(
      modelDraft.context_tokens_text ?? modelDraft.context_tokens,
    );
    const outputTokens = parseTokenCount(
      modelDraft.max_output_tokens_text ?? modelDraft.max_output_tokens,
    );
    if (contextTokens === null || outputTokens === null) {
      message.warning('Token 数量请填写数字，可用 K 或 M 缩写');
      return;
    }
    const model = {
      id: modelDraft.id.trim(),
      name: modelDraft.name?.trim() || modelDraft.id.trim(),
      context_tokens: contextTokens,
      max_output_tokens: outputTokens,
      input_types: [...new Set(['text', ...(modelDraft.input_types || [])])],
      reasoning_levels: modelDraft.reasoning_mode === 'low_high'
        ? ['low', 'medium', 'high']
        : modelDraft.reasoning_mode === 'low_max'
          ? ['low', 'medium', 'high', 'xhigh', 'max'] : [],
    };
    const models = [...(sel.models || []).filter((item) => item.id !== model.id), model];
    patchConn(sel.id, { models, ...(!sel.model ? { model: model.id } : {}) });
    setModelDraft(null);
    setCustomTokenKey(null);
  };

  const openBatchImport = () => {
    const pulled = pulledOf(sel);
    const existing = new Set((sel.models || []).map((m) => m.id));
    setImportQ('');
    setImportPicked(pulled.filter((id) => existing.has(id)));
    setImportOpen(true);
  };

  const applyBatchImport = () => {
    if (!sel) return;
    const byId = new Map((sel.models || []).map((m) => [m.id, m]));
    const nextModels = [];
    for (const id of importPicked) {
      nextModels.push(byId.get(id) || {
        id,
        name: id,
        context_tokens: 0,
        max_output_tokens: 0,
        input_types: ['text'],
        reasoning_levels: [],
      });
    }
    // 保留未出现在已拉取列表里的手动登记模型
    const pulledSet = new Set(pulledOf(sel));
    for (const m of (sel.models || [])) {
      if (!pulledSet.has(m.id) && !nextModels.some((x) => x.id === m.id)) {
        nextModels.push(m);
      }
    }
    patchConn(sel.id, {
      models: nextModels,
      ...(!sel.model && nextModels[0] ? { model: nextModels[0].id } : {}),
    });
    setImportOpen(false);
    message.success(`已更新模型目录（共 ${nextModels.length} 个）`);
  };

  const filteredProviders = useMemo(() => {
    const q = pickerQ.trim().toLowerCase();
    return providers.filter((p) => {
      if (pickerGroup !== 'all' && (p.group || 'custom') !== pickerGroup) return false;
      if (q) {
        const hay = `${p.id} ${p.label} ${p.base_url || ''} ${p.note || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [providers, pickerGroup, pickerQ]);

  const selPreset = sel ? providerOf(sel.provider) : null;
  const selIsLocal = Boolean(selPreset?.no_key) || /^https?:\/\/(localhost|127\.0\.0\.1|\[::1\])/i.test(sel?.base_url || '');
  const selHasKey = Boolean(sel && (sel.has_key || (sel.api_key || '').trim()));
  const selAdvOpen = sel ? Boolean(advOpenMap[sel.id] ?? (sel.provider === 'custom')) : false;
  const selTest = sel ? testResult[sel.id] : null;
  const selPulled = sel ? pulledOf(sel) : [];
  const quickModels = sel
    ? [...new Set([...(selPreset?.models || []), ...selPulled.slice(0, 8)])].slice(0, 8)
    : [];

  const filteredPulled = useMemo(() => {
    const q = importQ.trim().toLowerCase();
    return q ? selPulled.filter((id) => id.toLowerCase().includes(q)) : selPulled;
  }, [selPulled, importQ]);

  return (
    <div className="set-panel card ai-panel">
      <PanelHead
        icon={<RobotOutlined />}
        color="ico-purple"
        title="AI 设置"
        desc="内置 26 个官方核实厂商预设（含国内 / 聚合 / 海外 / 本地），填 Key 选模型即可使用"
      />

      {/* 连接切换 chips */}
      <div className="llm-provider-chips" role="tablist" aria-label="模型厂商连接">
        {conns.map((conn) => {
          const isActive = sel?.id === conn.id;
          const pMeta = providerOf(conn.provider);
          const ready = Boolean(conn.has_key || (conn.api_key || '').trim() || pMeta.no_key);
          return (
            <button
              key={conn.id}
              type="button"
              role="tab"
              aria-selected={isActive}
              className={`llm-chip${isActive ? ' on' : ''}`}
              onClick={() => setSelId(conn.id)}
            >
              <span className="llm-chip-dot" data-key={ready ? 'on' : 'off'} aria-hidden />
              {conn.name || providerLabel(conn.provider)}
              {llm.default_id === conn.id && <em>默认</em>}
            </button>
          );
        })}
        <button type="button" className="llm-chip add" onClick={() => setPickerOpen(true)}>
          <PlusOutlined /> 添加连接
        </button>
      </div>

      {!sel ? (
        <div className="llm-empty-card">
          <Empty description="尚未配置任何模型连接">
            <Button type="primary" icon={<PlusOutlined />} onClick={() => setPickerOpen(true)}>
              选择厂商开始配置
            </Button>
          </Empty>
        </div>
      ) : (
        <>
          {/* 连接头与快捷操作 */}
          <div className="llm-actions-row">
            <Space size={8} wrap>
              <span className="llm-monogram" style={{
                background: (GROUP_BADGE[selPreset?.group] || GROUP_BADGE.custom).bg,
                color: (GROUP_BADGE[selPreset?.group] || GROUP_BADGE.custom).color,
              }}>
                {monogramOf(selPreset)}
              </span>
              <b className="llm-conn-name">{sel.name || providerLabel(sel.provider)}</b>
              {selIsLocal ? (
                <Tag color="orange" style={{ margin: 0 }}>本地免密</Tag>
              ) : (
                <Tag color={selHasKey ? 'green' : 'default'} style={{ margin: 0 }}>
                  {selHasKey ? 'Key 已配置' : 'Key 未填'}
                </Tag>
              )}
              {llm.default_id === sel.id && <Tag color="blue" style={{ margin: 0 }}>默认</Tag>}
              {selTest?.ok && (
                <span className="llm-test-pill is-ok">
                  <CheckCircleFilled /> {selTest.ms} ms
                </span>
              )}
              {selTest && !selTest.ok && (
                <span className="llm-test-pill is-err" title={selTest.error}>
                  <CloseCircleFilled /> 连接失败
                </span>
              )}
            </Space>
            <Space size={6} wrap>
              {llm.default_id !== sel.id && (
                <Button size="small" onClick={() => setLlm({ default_id: sel.id })}>
                  设为默认
                </Button>
              )}
              <Button size="small" type="primary" ghost loading={testing} onClick={testConn}>
                测试连接
              </Button>
              <Button size="small" danger onClick={() => removeConn(sel)}>删除</Button>
            </Space>
          </div>

          {/* 极简连接配置：默认只需填 API Key 与默认模型 */}
          <SettingsSection
            title="快速配置"
            description="选择预设厂商后已自动填好官方接口地址，修改随「保存设置」生效"
          >
            {selPreset?.note && (
              <div className="llm-provider-note">{selPreset.note}</div>
            )}
            <SettingRows>
              <SettingRow
                label="API Key"
                hint={selIsLocal
                  ? '本地服务通常无需 Key，留空即可直接连接'
                  : sel.has_key && !(sel.api_key || '').trim()
                    ? '已加密保存，留空保持不变'
                    : '仅存本机，视图层一律脱敏'}
              >
                <div className="llm-key-line">
                  <Input.Password
                    className="llm-key-input"
                    placeholder={selIsLocal
                      ? '本地服务可留空'
                      : (sel.has_key ? '留空保持已存 Key' : '粘贴你的 API Key')}
                    value={sel.api_key ?? ''}
                    onChange={(e) => patchConn(sel.id, {
                      api_key: e.target.value,
                      has_key: e.target.value ? false : sel.has_key,
                    })}
                  />
                  {sel.has_key && (
                    <Button
                      danger
                      onClick={() => patchConn(sel.id, { api_key: null, has_key: false })}
                    >
                      清除
                    </Button>
                  )}
                  {selPreset?.key_url && (
                    <Button
                      icon={<ExportOutlined />}
                      href={selPreset.key_url}
                      target="_blank"
                      rel="noreferrer"
                    >
                      获取 Key
                    </Button>
                  )}
                </div>
              </SettingRow>

              <SettingRow
                label="默认模型"
                hint={sel.fetched_at && selPulled.length
                  ? `已缓存 ${selPulled.length} 个模型（${dayjs(sel.fetched_at).format('MM-DD HH:mm')}）· 重拉自动清理失效项`
                  : '未在具体功能页单独选择模型时使用'}
              >
                <div className="llm-model-pick-col">
                  <div className="llm-key-line">
                    <AutoComplete
                      className="llm-key-input"
                      allowClear
                      placeholder={selPreset?.model ? `如 ${selPreset.model}` : '输入或点右侧拉取模型'}
                      value={sel.model ?? ''}
                      options={modelOptions(sel)}
                      onChange={(v) => patchConn(sel.id, { model: v })}
                    />
                    <Button
                      icon={<CloudDownloadOutlined />}
                      loading={fetching}
                      onClick={fetchModels}
                    >
                      拉取模型
                    </Button>
                  </div>
                  {quickModels.length > 0 && (
                    <div className="llm-quick-models">
                      {quickModels.map((m) => (
                        <button
                          key={m}
                          type="button"
                          className={`llm-qmodel${sel.model === m ? ' on' : ''}`}
                          onClick={() => patchConn(sel.id, { model: m })}
                        >
                          {m}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </SettingRow>
            </SettingRows>

            {/* 高级选项：预设厂商默认折叠，自定义厂商默认展开 */}
            <div className={`llm-adv${selAdvOpen ? ' is-open' : ''}`}>
              <button
                type="button"
                className="llm-adv-head"
                onClick={() => setAdvOpenMap((m) => ({ ...m, [sel.id]: !selAdvOpen }))}
              >
                <span className="llm-adv-title">
                  <SettingOutlined /> 高级选项
                </span>
                <span className="llm-adv-summary">
                  {providerLabel(sel.provider)} · {sel.base_url || '未填接口地址'}
                </span>
                <DownOutlined className="llm-adv-arrow" />
              </button>
              {selAdvOpen && (
                <div className="llm-adv-body">
                  <SettingRows>
                    <div className="llm-grid">
                      <SettingRow label="厂商" hint="切换自动填官方接口">
                        <Select
                          showSearch
                          optionFilterProp="label"
                          value={sel.provider || 'custom'}
                          options={providers.map((p) => ({
                            value: p.id,
                            label: configured.has(p.id) && p.id !== sel.provider
                              ? `${p.label}（已配置）` : p.label,
                          }))}
                          onChange={(v) => pickProvider(sel, v)}
                        />
                      </SettingRow>
                      <SettingRow label="备注名" hint="留空则使用厂商名">
                        <Input
                          maxLength={60}
                          allowClear
                          placeholder="给自己看的名称"
                          value={sel.name ?? ''}
                          onChange={(e) => patchConn(sel.id, { name: e.target.value })}
                        />
                      </SettingRow>
                    </div>
                    <SettingRow label="接口地址" hint="OpenAI 兼容协议 Base URL">
                      <Input
                        placeholder="例如 https://api.example.com/v1"
                        value={sel.base_url ?? ''}
                        onChange={(e) => patchConn(sel.id, { base_url: e.target.value })}
                      />
                    </SettingRow>
                  </SettingRows>
                </div>
              )}
            </div>
          </SettingsSection>

          {/* 模型目录 */}
          <SettingsSection
            title="模型目录"
            description="登记常用模型与上下文能力，各功能页的模型选择器会直接读取"
          >
            <div className="llm-model-list">
              {(sel.models || []).map((model) => (
                <div className="llm-model-row" key={model.id}>
                  <div className="llm-model-info">
                    <div className="llm-model-title-line">
                      <b>{model.name || model.id}</b>
                      {sel.model === model.id && <Tag color="blue" style={{ margin: 0 }}>默认</Tag>}
                    </div>
                    <code>{model.id}</code>
                    <span>
                      {model.context_tokens ? `${formatTokenCount(model.context_tokens)} 上下文` : '上下文未设'}
                      {' · '}{model.max_output_tokens ? `${formatTokenCount(model.max_output_tokens)} 输出` : '输出未设'}
                      {' · '}{(model.input_types || ['text']).join(' / ')}
                    </span>
                  </div>
                  <Space size={6}>
                    {sel.model !== model.id && (
                      <Button size="small" type="text" onClick={() => patchConn(sel.id, { model: model.id })}>
                        设为默认
                      </Button>
                    )}
                    <Button size="small" onClick={() => setModelDraft({
                      ...model,
                      context_tokens_text: formatTokenCount(model.context_tokens),
                      max_output_tokens_text: formatTokenCount(model.max_output_tokens),
                      reasoning_mode: model.reasoning_levels?.includes('max') ? 'low_max'
                        : model.reasoning_levels?.length ? 'low_high' : 'none',
                    })}>编辑</Button>
                    <Button size="small" danger onClick={() => patchConn(sel.id, {
                      models: (sel.models || []).filter((item) => item.id !== model.id),
                    })}>删除</Button>
                  </Space>
                </div>
              ))}
              {!sel.models?.length && (
                <Empty
                  image={Empty.PRESENTED_IMAGE_SIMPLE}
                  description="还没有登记模型，可手动添加或拉取后批量导入"
                />
              )}
              <Space wrap>
                <Button icon={<PlusOutlined />} onClick={() => setModelDraft({
                  id: '', name: '', context_tokens: 0, max_output_tokens: 0,
                  context_tokens_text: '', max_output_tokens_text: '',
                  input_types: ['text'], reasoning_mode: 'none',
                })}>手动添加模型</Button>
                {selPulled.length > 0 && (
                  <Button type="primary" ghost icon={<CloudDownloadOutlined />} onClick={openBatchImport}>
                    批量勾选导入（{selPulled.length}）
                  </Button>
                )}
              </Space>
            </div>
          </SettingsSection>
        </>
      )}

      {/* 添加连接 · 厂商选择宫格弹窗 */}
      <Modal
        open={pickerOpen}
        title="选择模型厂商"
        width={720}
        footer={null}
        onCancel={() => { setPickerOpen(false); setPickerQ(''); }}
      >
        <div className="llm-picker">
          <Input
            allowClear
            prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
            placeholder="搜索厂商名称、ID 或接口域名（如 DeepSeek、Gemini、Ollama…）"
            value={pickerQ}
            onChange={(e) => setPickerQ(e.target.value)}
          />
          <div className="llm-picker-cats">
            {GROUP_META.map((g) => (
              <button
                key={g.key}
                type="button"
                className={`llm-picker-cat${pickerGroup === g.key ? ' on' : ''}`}
                onClick={() => setPickerGroup(g.key)}
              >
                {g.label}
              </button>
            ))}
          </div>
          <div className="llm-picker-grid">
            {filteredProviders.map((p) => {
              const badge = GROUP_BADGE[p.group] || GROUP_BADGE.custom;
              const isDone = configured.has(p.id);
              return (
                <button
                  key={p.id}
                  type="button"
                  className="llm-picker-card"
                  onClick={() => addConn(p.id)}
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
            {!filteredProviders.length && (
              <div style={{ gridColumn: '1 / -1', padding: '24px 0', textAlign: 'center', color: 'var(--text3)' }}>
                没有匹配的厂商，可选择「自定义（OpenAI 兼容）」
              </div>
            )}
          </div>
        </div>
      </Modal>

      {/* 从已拉取模型批量勾选导入 */}
      <Modal
        open={importOpen}
        title="从已拉取列表批量导入模型"
        width={540}
        okText={`保存目录（${importPicked.length}）`}
        onOk={applyBatchImport}
        onCancel={() => setImportOpen(false)}
      >
        <div className="llm-import">
          <Input
            allowClear
            prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
            placeholder="过滤模型 ID…"
            value={importQ}
            onChange={(e) => setImportQ(e.target.value)}
          />
          <div className="llm-import-list">
            <Checkbox.Group
              value={importPicked}
              onChange={setImportPicked}
              style={{ display: 'flex', flexDirection: 'column', gap: 6, width: '100%' }}
            >
              {filteredPulled.map((id) => (
                <Checkbox key={id} value={id} style={{ marginInlineStart: 0 }}>
                  <code style={{ fontSize: 12.5 }}>{id}</code>
                </Checkbox>
              ))}
            </Checkbox.Group>
            {!filteredPulled.length && (
              <div style={{ textAlign: 'center', color: 'var(--text3)', padding: '20px 0' }}>无匹配模型</div>
            )}
          </div>
        </div>
      </Modal>

      {/* 单模型精细编辑弹窗 */}
      <Modal
        className="llm-model-modal"
        width={640}
        title={modelDraft?.id && (sel?.models || []).some((item) => item.id === modelDraft.id)
          ? '编辑模型' : '添加模型'}
        open={!!modelDraft}
        onCancel={() => { setModelDraft(null); setCustomTokenKey(null); }}
        onOk={saveModel}
        okText="保存模型"
        destroyOnClose
      >
        {modelDraft && (
          <SettingRows>
            <SettingRow label="模型 ID" hint="与厂商 API 中的模型 ID 保持一致">
              <div className="llm-key-line llm-model-id-picker">
                <AutoComplete
                  className="llm-key-input"
                  allowClear
                  value={modelDraft.id}
                  options={selPulled.map((value) => ({ value }))}
                  onChange={(id) => setModelDraft((old) => ({ ...old, id }))}
                  onSelect={(id) => setModelDraft((old) => ({ ...old, id }))}
                  placeholder="例如 deepseek-chat"
                />
                <Button icon={<CloudDownloadOutlined />} loading={fetching} onClick={fetchModels}>
                  拉取模型列表
                </Button>
              </div>
            </SettingRow>
            <SettingRow label="显示名称">
              <Input maxLength={100} value={modelDraft.name}
                onChange={(e) => setModelDraft((old) => ({ ...old, name: e.target.value }))} />
            </SettingRow>
            <div className="llm-token-grid">
              {[
                { key: 'context_tokens', textKey: 'context_tokens_text', label: '上下文窗口', presets: CONTEXT_PRESETS,
                  hint: '未填写时不启用模型窗口预算' },
                { key: 'max_output_tokens', textKey: 'max_output_tokens_text', label: '最大输出', presets: OUTPUT_PRESETS,
                  hint: '未填写时沿用功能页的输出设置' },
              ].map(({ key, textKey, label, presets, hint }) => {
                const current = parseTokenCount(modelDraft[textKey] ?? modelDraft[key]);
                const hasPreset = presets.some(([, presetValue]) => presetValue === current);
                const isCustom = customTokenKey === key || (current !== null && current > 0 && !hasPreset);
                return (
                  <div className="llm-token-field" key={key}>
                    <span>{label}</span>
                    <div className="llm-token-presets">
                      {presets.map(([presetLabel, value]) => (
                        <Button key={value} size="small" type={current === value ? 'primary' : 'default'}
                          onClick={() => {
                            setModelDraft((old) => ({ ...old, [key]: value, [textKey]: presetLabel }));
                            setCustomTokenKey(null);
                          }}>
                          {presetLabel}
                        </Button>
                      ))}
                      <Button size="small" type={current === 0 ? 'primary' : 'default'}
                        onClick={() => {
                          setModelDraft((old) => ({ ...old, [key]: 0, [textKey]: '' }));
                          setCustomTokenKey(null);
                        }}>不设置</Button>
                      {hasPreset && customTokenKey !== key && (
                        <Button size="small" onClick={() => setCustomTokenKey(key)}>自定义</Button>
                      )}
                    </div>
                    {isCustom && (
                      <div className="llm-custom-token">
                        <Input value={modelDraft[textKey] ?? formatTokenCount(modelDraft[key])}
                          aria-label={`${label}自定义值`} suffix="tokens"
                          placeholder="例如 200K 或 200000"
                          onChange={(event) => setModelDraft((old) => ({
                            ...old, [textKey]: event.target.value,
                          }))} />
                        <Button size="small" type="text" onClick={() => setCustomTokenKey(null)}>完成</Button>
                      </div>
                    )}
                    <small>{hint}</small>
                  </div>
                );
              })}
            </div>
            <SettingRow label="输入类型">
              <Checkbox.Group value={modelDraft.input_types || ['text']} options={[
                { label: '文本（必需）', value: 'text', disabled: true },
                { label: '图片', value: 'image' }, { label: '音频', value: 'audio' },
                { label: '视频', value: 'video' }, { label: 'PDF', value: 'pdf' },
              ]} onChange={(values) => setModelDraft((old) => ({ ...old, input_types: values }))} />
            </SettingRow>
            <SettingRow label="思考强度">
              <Select value={modelDraft.reasoning_mode || 'none'} options={[
                { value: 'none', label: '不支持思考强度' },
                { value: 'low_high', label: 'low – high' },
                { value: 'low_max', label: 'low – max' },
              ]} onChange={(value) => setModelDraft((old) => ({ ...old, reasoning_mode: value }))} />
            </SettingRow>
          </SettingRows>
        )}
      </Modal>
    </div>
  );
}
