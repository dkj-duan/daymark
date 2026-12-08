import React, { useState } from 'react';
import {
  App as AntApp, AutoComplete, Button, Checkbox, Dropdown, Empty, Input, InputNumber,
  Modal, Radio, Select, Space, Tag,
} from 'antd';
import {
  CloudDownloadOutlined, PlusOutlined, RobotOutlined,
} from '@ant-design/icons';
import { GroupHead, PanelHead, SettingRow, SettingRows } from '../fields.jsx';
import { api } from '../../../lib/api.js';

/** 新连接的客户端 id：保存前就能被场景选中；后端保留传入 id。 */
const newId = () => `c${Math.random().toString(16).slice(2, 10)}`;

/**
 * AI 设置：多厂商连接注册表与可复用模型目录；各功能自己的生成参数在对应页面配置。
 *
 * 布局对齐主流 AI 客户端（Cherry Studio / Chatbox 一类）：左侧厂商连接
 * 列表（已配 Key 带标记），右侧只编辑选中那条——厂商 / Key / 接口 /
 * 模型（预设 + 拉取的模型列表）。api_key 走掩码约定：
 * 留空不改、「清除」删除、填了覆盖。
 */
export default function LlmPanel({ llm, setLlm, providers, onConnRemoved }) {
  const { message, modal } = AntApp.useApp();
  const [selId, setSelId] = useState(null);
  const [testing, setTesting] = useState(false);
  const [fetching, setFetching] = useState(false);
  const [modelOpts, setModelOpts] = useState({});   // {连接id: [拉取到的模型名]}
  const [modelDraft, setModelDraft] = useState(null);

  const conns = llm.connections ?? [];
  const sel = conns.find((c) => c.id === selId) || conns[0] || null;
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
        message.success(`已拉取 ${r.models.length} 个模型，点「模型名」即可下拉选择`);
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
    const model = {
      id: modelDraft.id.trim(),
      name: modelDraft.name?.trim() || modelDraft.id.trim(),
      context_tokens: Number(modelDraft.context_tokens) || 0,
      max_output_tokens: Number(modelDraft.max_output_tokens) || 0,
      input_types: [...new Set(['text', ...(modelDraft.input_types || [])])],
      reasoning_levels: modelDraft.reasoning_mode === 'low_high'
        ? ['low', 'medium', 'high']
        : modelDraft.reasoning_mode === 'low_max'
          ? ['low', 'medium', 'high', 'xhigh', 'max'] : [],
    };
    const models = [...(sel.models || []).filter((item) => item.id !== model.id), model];
    patchConn(sel.id, { models, ...(!sel.model ? { model: model.id } : {}) });
    setModelDraft(null);
  };

  return (
    <div className="set-panel card ai-panel">
      <PanelHead
        icon={<RobotOutlined />}
        color="ico-purple"
        title="AI 设置"
        desc="添加模型厂商连接，登记可用模型与能力；各功能页自行选择模型和推理参数"
      />

      <GroupHead
        title="模型连接"
        desc={configured.size
          ? `已配置厂商：${[...configured].map(providerLabel).join('、')}`
          : '还没有配置任何厂商的 Key；点下方「添加厂商连接」开始'}
      />

      <div className="llm-wrap">
        <div className="llm-side">
          <Radio.Group
            className="llm-vlist"
            value={sel?.id}
            onChange={(e) => setSelId(e.target.value)}
            options={conns.map((c) => ({
              value: c.id,
              label: (
                <span className="llm-vlabel">
                  <b>
                    <span className="nm">{c.name || providerLabel(c.provider)}</span>
                    {llm.default_id === c.id && <em className="dft">默认</em>}
                  </b>
                  <i>{c.model || '未填模型'}</i>
                  <em className={c.has_key || (c.api_key || '').trim() ? 'ok' : ''}>
                    {c.has_key || (c.api_key || '').trim() ? 'Key 已配置' : 'Key 未填'}
                  </em>
                </span>
              ),
            }))}
          />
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
        </div>

        <div className="llm-form">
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
                  <Button size="small" danger onClick={() => removeConn(sel)}>删除</Button>
                </Space>
              </div>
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
                {/* 模型 ID 很长，独占一行可避免两列布局把输入框挤窄。 */}
                <SettingRow label="默认模型" hint="此连接未在场景页单独选择模型时使用">
                  {/* 不用 Space：它的子项 flex:none，配 width:100% 会把输入框压成 0 宽 */}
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
              <GroupHead title="模型目录" desc="模型能力和上下文信息会显示在各功能页的模型选择器中" />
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
                    input_types: ['text'], reasoning_mode: 'none',
                  })}>添加模型</Button>
                  {(modelOpts[sel.id] || []).length > 0 && (
                    <Button icon={<PlusOutlined />} onClick={() => setModelDraft({
                      id: modelOpts[sel.id][0], name: '', context_tokens: 0, max_output_tokens: 0,
                      input_types: ['text'], reasoning_mode: 'none',
                    })}>从已拉取模型添加</Button>
                  )}
                </Space>
              </div>
            </>
          )}
        </div>
      </div>

      <Modal
        title={modelDraft?.id && (sel.models || []).some((item) => item.id === modelDraft.id)
          ? '编辑模型' : '添加模型'}
        open={!!modelDraft}
        onCancel={() => setModelDraft(null)}
        onOk={saveModel}
        okText="保存模型"
        destroyOnClose
      >
        {modelDraft && <SettingRows>
          <SettingRow label="模型 ID" hint="与厂商 API 中的模型 ID 保持一致">
            <AutoComplete
              className="w-full" allowClear
              value={modelDraft.id}
              options={(modelOpts[sel?.id] || []).map((value) => ({ value }))}
              onChange={(id) => setModelDraft((old) => ({ ...old, id }))}
              onSelect={(id) => setModelDraft((old) => ({ ...old, id }))}
              placeholder="例如 deepseek-chat"
            />
          </SettingRow>
          <SettingRow label="显示名称"><Input maxLength={100} value={modelDraft.name}
            onChange={(e) => setModelDraft((old) => ({ ...old, name: e.target.value }))} /></SettingRow>
          <SettingRow label="上下文窗口" hint="token；未填写时使用 AI 的默认预算">
            <InputNumber min={0} max={1000000000} step={1000} className="w-full"
              value={modelDraft.context_tokens}
              onChange={(value) => setModelDraft((old) => ({ ...old, context_tokens: value || 0 }))} />
          </SettingRow>
          <SettingRow label="最大输出" hint="token；未填写时沿用场景设置">
            <InputNumber min={0} max={1000000000} step={256} className="w-full"
              value={modelDraft.max_output_tokens}
              onChange={(value) => setModelDraft((old) => ({ ...old, max_output_tokens: value || 0 }))} />
          </SettingRow>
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
