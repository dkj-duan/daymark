import React, { useState } from 'react';
import {
  App as AntApp, AutoComplete, Button, Checkbox, Dropdown, Empty, Input,
  Modal, Select, Space, Tag,
} from 'antd';
import {
  CloudDownloadOutlined, PlusOutlined, RobotOutlined,
} from '@ant-design/icons';
import { PanelHead, SettingRow, SettingRows, SettingsSection } from '../fields.jsx';
import { api } from '../../../lib/api.js';
import { formatTokenCount, parseTokenCount } from '../../../lib/aiModelTokens.js';

const CONTEXT_PRESETS = [['256K', 256000], ['512K', 512000], ['1M', 1000000]];
const OUTPUT_PRESETS = [['32K', 32000], ['64K', 64000], ['128K', 128000]];

/** 新连接的客户端 id：保存前就能被场景选中；后端保留传入 id。 */
const newId = () => `c${Math.random().toString(16).slice(2, 10)}`;

/**
 * AI 设置：多厂商连接注册表与可复用模型目录；各功能自己的生成参数在对应页面配置。
 *
 * 使用连接列表 + 详情的两栏管理布局；右侧默认展示摘要，点击编辑后才展开表单。
 * api_key 走掩码约定：
 * 留空不改、「清除」删除、填了覆盖。
 */
export default function LlmPanel({ llm, setLlm, providers, onConnRemoved }) {
  const { message, modal } = AntApp.useApp();
  const [selId, setSelId] = useState(null);
  const [editingConnectionId, setEditingConnectionId] = useState(null);
  const [testing, setTesting] = useState(false);
  const [fetching, setFetching] = useState(false);
  const [modelOpts, setModelOpts] = useState({});   // {连接id: [拉取到的模型名]}
  const [modelDraft, setModelDraft] = useState(null);
  const [customTokenKey, setCustomTokenKey] = useState(null);

  const conns = llm.connections ?? [];
  const sel = conns.find((c) => c.id === selId) || conns[0] || null;
  const isEditingConnection = !!sel && editingConnectionId === sel.id;
  const configured = new Set(conns.filter((c) => c.has_key || (c.api_key || '').trim())
    .map((c) => c.provider));
  const providerLabel = (id) => (providers.find((p) => p.id === id) || {}).label || id;
  const providerOf = (id) => providers.find((p) => p.id === id)
    || { id: 'custom', label: '自定义（OpenAI 兼容）', base_url: '', model: '', models: [] };

  const patchConn = (id, patch) => setLlm({
    connections: conns.map((c) => (c.id === id ? { ...c, ...patch } : c)),
  });

  const addConn = (providerId) => {
    const p = providerOf(providerId);
    const id = newId();
    setLlm({ connections: [...conns, {
      id, name: '', provider: p.id, base_url: p.base_url || '',
      model: p.model || '', api_key: '', has_key: false, thinking: 'auto', enabled: true,
    }] });
    setSelId(id);
    setEditingConnectionId(id);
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
      // 联动清空各场景对这条连接的引用：留着旧引用，保存时会整单报
      // 「所选的模型连接不存在」回滚（删除后设置再也保存不了）
      onConnRemoved?.(conn.id);
      setSelId(rest[0]?.id || null);
      if (editingConnectionId === conn.id) setEditingConnectionId(null);
    },
  });

  const pickProvider = (conn, id) => {
    const p = providerOf(id);
    // 切厂商按预设填接口与模型名（同旧「厂商」下拉行为）
    patchConn(conn.id, { provider: p.id, base_url: p.base_url, model: p.model, models: [] });
  };

  const testConn = async () => {
    if (!sel) return;
    setTesting(true);
    try {
      const r = await api('POST', '/api/report/llm/test', {
        connection_id: sel.id,
        base_url: sel.base_url || '',
        model: sel.model || '',
        ...(sel.api_key ? { api_key: sel.api_key } : {}),
      });
      if (r.ok) message.success(`连接成功：${r.reply || '模型正常响应'}`);
      else message.error(`连接失败：${r.error}`);
    } catch (e) {
      message.error(e.message);
    }
    setTesting(false);
  };

  /** 从接口拉取该 Key 可用的模型列表（GET /models）；拿不到回落厂商预设。 */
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
        setModelOpts((o) => ({ ...o, [sel.id]: r.models }));
        message.success(`已拉取 ${r.models.length} 个模型，可在模型 ID 下拉列表中选择`);
      } else {
        message.error(`拉取失败：${r.error || '接口没有返回模型列表'}`);
      }
    } catch (e) {
      message.error(e.message);
    }
    setFetching(false);
  };

  /** 模型下拉候选：已填值 + 拉取到的 + 厂商预设（去重）。 */
  const modelOptions = (c) => {
    const preset = providerOf(c.provider).models || [];
    const fetched = modelOpts[c.id] || [];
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

  return (
    <div className="set-panel card ai-panel">
      <PanelHead
        icon={<RobotOutlined />}
        color="ico-purple"
        title="AI 设置"
        desc="添加模型厂商连接，登记可用模型与能力；各功能页自行选择模型和推理参数"
      />

      <SettingsSection className="llm-settings-section" title="模型连接" description={configured.size
        ? `已配置厂商：${[...configured].map(providerLabel).join('、')}`
        : '还没有配置任何厂商的 Key；添加厂商连接后可登记模型能力'}>
      <div className="llm-connections-layout">
        <aside className="llm-connection-list" aria-label="模型厂商连接列表">
          {conns.map((conn) => {
            const isSelected = sel?.id === conn.id;
            const hasKey = conn.has_key || (conn.api_key || '').trim();
            return (
              <button type="button" key={conn.id}
                className={`llm-connection-option${isSelected ? ' selected' : ''}`}
                aria-pressed={isSelected}
                onClick={() => setSelId(conn.id)}>
                <span className="llm-connection-radio" aria-hidden="true" />
                <span className="llm-connection-option-copy">
                  <b>
                    <span>{conn.name || providerLabel(conn.provider)}</span>
                    {llm.default_id === conn.id && <em className="llm-default-badge">默认</em>}
                  </b>
                  <span className="llm-connection-model">{conn.model || '未填模型'}</span>
                  <span className={`llm-key-status${hasKey ? ' configured' : ''}`}>
                    Key {hasKey ? '已配置' : '未配置'}
                  </span>
                </span>
              </button>
            );
          })}
          {conns.length === 0 && (
            <div className="llm-empty">还没有模型连接</div>
          )}
          <Dropdown menu={{
            items: providers.map((p) => ({
              key: p.id,
              label: `${p.label}${configured.has(p.id) ? '（已配置）' : ''}`,
            })),
            onClick: ({ key }) => addConn(key),
          }}>
            <Button type="primary" block icon={<PlusOutlined />}>
              添加厂商连接
            </Button>
          </Dropdown>
        </aside>

        <section className="llm-form" aria-label="连接详情">
          {!sel ? (
            <Empty description="左侧选择一条连接，或点「添加厂商连接」" />
          ) : (
            <>
              <div className="llm-form-head">
                <Space size={6} wrap>
                  <b>{providerLabel(sel.provider)}</b>
                  <Tag color={sel.has_key || (sel.api_key || '').trim() ? 'green' : 'default'}>
                    {sel.has_key || (sel.api_key || '').trim() ? 'Key 已配置' : 'Key 未填'}
                  </Tag>
                  {llm.default_id === sel.id && <Tag color="blue">默认</Tag>}
                </Space>
                <Space size={2}>
                  {llm.default_id !== sel.id && (
                    <Button size="small" onClick={() => setLlm({ default_id: sel.id })}>
                      设为默认
                    </Button>
                  )}
                  <Button size="small" loading={testing} onClick={testConn}>测试连接</Button>
                  <Button size="small" onClick={() => setEditingConnectionId(
                    isEditingConnection ? null : sel.id,
                  )}>{isEditingConnection ? '完成' : '编辑连接'}</Button>
                  <Button size="small" danger onClick={() => removeConn(sel)}>删除</Button>
                </Space>
              </div>
              {isEditingConnection ? (
                <div className="llm-connection-editor">
                  <div className="llm-editing-caption"><b>连接参数</b><span>修改后自动保存到当前设置草稿</span></div>
                  <SettingRows>
                    <div className="llm-grid">
                      <SettingRow label="厂商" hint="切换自动填接口与模型">
                        <Select
                          value={sel.provider || 'custom'}
                          options={providers.map((p) => ({
                            value: p.id,
                            label: configured.has(p.id) && p.id !== sel.provider
                              ? `${p.label}（已配置）` : p.label,
                          }))}
                          onChange={(v) => pickProvider(sel, v)}
                        />
                      </SettingRow>
                      <SettingRow label="备注名" hint="给自己看的名字；留空则用厂商名">
                        <Input
                          maxLength={60} allowClear
                          placeholder="请输入备注名"
                          value={sel.name ?? ''}
                          onChange={(e) => patchConn(sel.id, { name: e.target.value })} />
                      </SettingRow>
                    </div>
                    <SettingRow
                      label="API Key"
                      hint={sel.has_key && !(sel.api_key || '').trim()
                        ? '已保存，留空不修改；「清除」删除已存 Key'
                        : '仅保存在本机 SQLite，接口输出一律脱敏'}
                    >
                      <div className="llm-inline">
                        <Input.Password
                          className="llm-inline-main"
                          placeholder={sel.has_key ? '留空则保持已存 Key' : '请输入 API Key'}
                          value={sel.api_key ?? ''}
                          onChange={(e) => patchConn(sel.id, {
                            api_key: e.target.value,
                            has_key: e.target.value ? false : sel.has_key,
                          })}
                        />
                        {sel.has_key && (
                          <Button size="small" danger onClick={() => patchConn(sel.id, {
                            api_key: null, has_key: false,
                          })}>
                            清除
                          </Button>
                        )}
                      </div>
                    </SettingRow>
                    <SettingRow label="接口地址" hint="OpenAI 兼容协议">
                      <Input
                        placeholder="例如 https://api.example.com/v1"
                        value={sel.base_url ?? ''}
                        onChange={(e) => patchConn(sel.id, { base_url: e.target.value })} />
                    </SettingRow>
                    <SettingRow label="默认模型" hint="此连接未在场景页单独选择模型时使用">
                      <div className="llm-inline">
                        <AutoComplete
                          className="llm-inline-main"
                          allowClear
                          placeholder="请输入模型 ID"
                          value={sel.model ?? ''}
                          options={modelOptions(sel)}
                          onChange={(v) => patchConn(sel.id, { model: v })}
                        />
                        <Button size="small" icon={<CloudDownloadOutlined />}
                                loading={fetching} onClick={fetchModels}>
                          拉取模型
                        </Button>
                      </div>
                    </SettingRow>
                  </SettingRows>
                </div>
              ) : (
                <div className="llm-connection-summary">
                  <div><span>服务商</span><b>{providerLabel(sel.provider)}</b></div>
                  <div><span>备注名</span><b>{sel.name || '未设置'}</b></div>
                  <div><span>默认模型</span><b>{sel.model || '未设置'}</b></div>
                  <div><span>接口地址</span><b title={sel.base_url || ''}>{sel.base_url || '厂商默认地址'}</b></div>
                  <div><span>API Key</span><b>{sel.has_key || (sel.api_key || '').trim() ? '已配置 · 已脱敏' : '未配置'}</b></div>
                </div>
              )}
              <div className="llm-catalog-head"><b>模型目录</b><span>模型能力和上下文信息会显示在各功能页的模型选择器中</span></div>
              <div className="llm-model-list">
                {(sel.models || []).map((model) => (
                  <div className="llm-model-row" key={model.id}>
                    <div className="llm-model-info">
                      <b>{model.name || model.id}</b><code>{model.id}</code>
                      <span>{model.context_tokens ? `${model.context_tokens.toLocaleString()} 上下文` : '上下文未填写'}
                        {' · '}{model.max_output_tokens ? `${model.max_output_tokens.toLocaleString()} 输出` : '输出上限未填写'}
                        {' · '}{(model.input_types || ['text']).join(' / ')}
                      </span>
                    </div>
                    <Space>
                      {sel.model === model.id && <Tag color="blue">默认</Tag>}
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
                {!sel.models?.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="还没有登记模型，可手动添加或从接口拉取模型 ID" />}
                <Space wrap>
                  <Button icon={<PlusOutlined />} onClick={() => setModelDraft({
                    id: '', name: '', context_tokens: 0, max_output_tokens: 0,
                    context_tokens_text: '', max_output_tokens_text: '',
                    input_types: ['text'], reasoning_mode: 'none',
                  })}>添加模型</Button>
                  {(modelOpts[sel.id] || []).length > 0 && (
                    <Button icon={<PlusOutlined />} onClick={() => setModelDraft({
                      id: modelOpts[sel.id][0], name: '', context_tokens: 0, max_output_tokens: 0,
                      context_tokens_text: '', max_output_tokens_text: '',
                      input_types: ['text'], reasoning_mode: 'none',
                    })}>从已拉取模型添加</Button>
                  )}
                </Space>
              </div>
            </>
          )}
        </section>
      </div>
      </SettingsSection>

      <Modal
        className="llm-model-modal"
        width={640}
        title={modelDraft?.id && (sel.models || []).some((item) => item.id === modelDraft.id)
          ? '编辑模型' : '添加模型'}
        open={!!modelDraft}
          onCancel={() => { setModelDraft(null); setCustomTokenKey(null); }}
          onOk={saveModel}
        okText="保存模型"
        destroyOnClose
      >
        {modelDraft && <SettingRows>
          <SettingRow label="模型 ID" hint="与厂商 API 中的模型 ID 保持一致">
            <div className="llm-inline llm-model-id-picker">
              <AutoComplete
                className="llm-inline-main" allowClear
                value={modelDraft.id}
                options={(modelOpts[sel?.id] || []).map((value) => ({ value }))}
                onChange={(id) => setModelDraft((old) => ({ ...old, id }))}
                onSelect={(id) => setModelDraft((old) => ({ ...old, id }))}
                placeholder="例如 deepseek-chat"
              />
              <Button icon={<CloudDownloadOutlined />} loading={fetching} onClick={fetchModels}>
                拉取模型列表
              </Button>
            </div>
          </SettingRow>
          <SettingRow label="显示名称"><Input maxLength={100} value={modelDraft.name}
            onChange={(e) => setModelDraft((old) => ({ ...old, name: e.target.value }))} /></SettingRow>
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
                  {isCustom && <div className="llm-custom-token">
                    <Input value={modelDraft[textKey] ?? formatTokenCount(modelDraft[key])}
                      aria-label={`${label}自定义值`} suffix="tokens" placeholder="例如 200K 或 200000"
                      onChange={(event) => setModelDraft((old) => ({
                        ...old, [textKey]: event.target.value,
                      }))} />
                    <Button size="small" type="text" onClick={() => setCustomTokenKey(null)}>完成</Button>
                  </div>}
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
        </SettingRows>}
      </Modal>
    </div>
  );
}
