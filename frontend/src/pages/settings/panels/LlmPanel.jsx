import React, { useState } from 'react';
import {
  App as AntApp, AutoComplete, Button, Dropdown, Empty, Input, InputNumber,
  Radio, Select, Space, Tag,
} from 'antd';
import {
  CloudDownloadOutlined, PlusOutlined, RobotOutlined,
} from '@ant-design/icons';
import { GroupHead, PanelHead, SettingRow, SettingRows } from '../fields.jsx';
import { api } from '../../../lib/api.js';

/** 新连接的客户端 id：保存前就能被场景选中；后端保留传入 id。 */
const newId = () => `c${Math.random().toString(16).slice(2, 10)}`;

/** 思考模式那一行的说明（按厂商口径，官方文档）：
    MiMo 与 DeepSeek 在思考开启时都会忽略温度一类采样参数——不说清，用户会
    以为 0.2 / 0.65 的温度还在起作用。 */
function thinkingHint(conn) {
  const prov = conn?.provider || '';
  const base = String(conn?.base_url || '').toLowerCase();
  const on = (conn?.thinking || 'auto') !== 'off';
  const isMimo = prov === 'mimo' || base.includes('xiaomimimo.com');
  const isDeepseek = prov === 'deepseek' || base.includes('api.deepseek.com');
  if (isMimo && on) {
    return 'MiMo：思考开启时会忽略温度与 top_p（强制 1.0 / 0.95）'
      + '——评审这类靠低温稳定的动作建议关掉思考';
  }
  if (isDeepseek && on) {
    return 'DeepSeek：思考开启时会忽略 temperature（top_p 只在思考下生效，'
      + '低于 0.95 按 0.95 算）；强度默认 high';
  }
  return '关闭＝禁用思考，推理模型提速省额度';
}

/** 思考模式（连接级默认值）：off 按接口约定发 thinking.type=disabled。 */
const THINKING_OPTIONS = [
  { value: 'auto', label: '自动（跟随模型）' },
  { value: 'on', label: '开启' },
  { value: 'off', label: '关闭' },
];

/**
 * AI 设置：多厂商多 key 的模型连接注册表 + 全局调用参数。
 *
 * 布局对齐主流 AI 客户端（Cherry Studio / Chatbox 一类）：左侧厂商连接
 * 列表（已配 Key 带标记），右侧只编辑选中那条——厂商 / Key / 接口 /
 * 模型（预设 + 拉取的模型列表）/ 思考模式。api_key 走掩码约定：
 * 留空不改、「清除」删除、填了覆盖。
 */
export default function LlmPanel({ llm, setLlm, providers, onConnRemoved }) {
  const { message, modal } = AntApp.useApp();
  const [selId, setSelId] = useState(null);
  const [testing, setTesting] = useState(false);
  const [fetching, setFetching] = useState(false);
  const [modelOpts, setModelOpts] = useState({});   // {连接id: [拉取到的模型名]}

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
    patchConn(conn.id, { provider: p.id, base_url: p.base_url, model: p.model });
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
    return [...new Set([...(c.model ? [c.model] : []), ...fetched, ...preset])]
      .map((m) => ({ value: m }));
  };

  return (
    <div className="set-panel card ai-panel">
      <PanelHead
        icon={<RobotOutlined />}
        color="ico-purple"
        title="AI 设置"
        desc="模型连接与密钥（多厂商多 key）· 周报/开发日志 · SSH · 笔记 · 小说各场景任选一条连接"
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
                {/* 模型名/思考模式各占一整行：模型 ID 很长（mimo-v2.6-pro-ultraspeed），
                    挤在两列里会被压到只剩几个字母 */}
                <SettingRow label="模型名" hint="可手填，或「拉取模型」读接口列表">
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
                <SettingRow label="思考模式" hint={thinkingHint(sel)}>
                  <Select
                    value={sel.thinking || 'auto'}
                    options={THINKING_OPTIONS}
                    onChange={(v) => patchConn(sel.id, { thinking: v })} />
                </SettingRow>
              </SettingRows>
            </>
          )}
        </div>
      </div>

      <GroupHead title="全局调用参数" desc="所有 AI 调用的默认值；各场景可覆盖温度/输出上限（只抬高不压低）" />
      <SettingRows>
        <SettingRow label="默认温度" hint="0 更稳定，越高越发散">
          <InputNumber min={0} max={1.5} step={0.1}
                       value={llm.temperature ?? 0.3}
                       onChange={(v) => setLlm({ temperature: v ?? 0.3 })} />
        </SettingRow>
        <SettingRow label="输出上限" hint="全局输出上限（Max Tokens）；场景填更高则以更高者为准">
          <InputNumber min={256} step={256}
                       value={llm.max_tokens ?? 4096}
                       onChange={(v) => setLlm({ max_tokens: v ?? 4096 })} />
        </SettingRow>
        <SettingRow label="超时" hint="超时自动重试/回落；大输出会自动抬高">
          <InputNumber min={5}
                       value={llm.timeout_sec ?? 60}
                       onChange={(v) => setLlm({ timeout_sec: v ?? 60 })} />
          <span className="sf-unit">秒</span>
        </SettingRow>
        <SettingRow
          label="会话上下文"
          hint="模型上下文窗口（token），例如 10000000；填 0 则长会话不压缩，可能撞上限报错"
        >
          <InputNumber min={0} step={100000} className="w-md"
                       value={llm.max_context ?? 0}
                       onChange={(v) => setLlm({ max_context: v ?? 0 })} />
          <span className="sf-unit">token</span>
        </SettingRow>
        <SettingRow
          label="压缩临界"
          hint="会话历史累计到多少 token 就把最早几轮压成摘要（摘要继续带着走）；填 0 = 按上面的窗口取八成"
        >
          <InputNumber min={0} step={100000} className="w-md"
                       value={llm.compress_at ?? 0}
                       onChange={(v) => setLlm({ compress_at: v ?? 0 })} />
          <span className="sf-unit">token</span>
        </SettingRow>
      </SettingRows>
    </div>
  );
}
