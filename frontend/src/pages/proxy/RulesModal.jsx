import React, { useEffect, useState } from 'react';
import {
  Button, Checkbox, Input, InputNumber, Modal, Popconfirm, Segmented,
  Select, Space, Switch, Tag, message,
} from 'antd';
import { DeleteOutlined, EditOutlined, PlusOutlined } from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { RULE_TYPE_META } from './utils.js';

const EMPTY_FORM = {
  id: null,
  name: '',
  rule_type: 'map_local',
  enabled: true,
  match_mode: 'wildcard',
  pattern: '',
  methods: [],
  priority: 0,
  // map_local
  status_code: 200,
  delay_ms: 0,
  source: 'inline',
  file_path: '',
  content_type: 'application/json; charset=utf-8',
  body: '{\n  "ok": true,\n  "mock": true\n}',
  headers_text: '',
  // map_remote
  target_url: 'http://127.0.0.1:3000/*',
  // rewrite
  inject_cors: false,
  res_status: '',
  req_headers_text: '',
  res_headers_text: '',
  res_body_find: '',
  res_body_replace: '',
  res_body_regex: false,
  // breakpoint
  phase: 'both',
};

function parseHeaderLines(text) {
  const out = {};
  for (const line of String(text || '').split('\n')) {
    const idx = line.indexOf(':');
    if (idx > 0) {
      const k = line.slice(0, idx).trim();
      const v = line.slice(idx + 1).trim();
      if (k) out[k] = v;
    }
  }
  return out;
}

function parseHeaderActions(text) {
  // 支持 "Key: Value" (set) 或 "-Key" (remove)
  const actions = [];
  for (const raw of String(text || '').split('\n')) {
    const line = raw.trim();
    if (!line) continue;
    if (line.startsWith('-') && !line.includes(':')) {
      const k = line.slice(1).trim();
      if (k) actions.push({ op: 'remove', key: k, value: '' });
      continue;
    }
    const idx = line.indexOf(':');
    if (idx > 0) {
      const k = line.slice(0, idx).trim();
      const v = line.slice(idx + 1).trim();
      if (k) actions.push({ op: 'set', key: k, value: v });
    }
  }
  return actions;
}

function formatHeaderActions(actions) {
  return (actions || []).map((a) => (
    a.op === 'remove' ? `-${a.key}` : `${a.key}: ${a.value || ''}`
  )).join('\n');
}

function ruleToForm(r) {
  const cfg = r.config || {};
  const headersText = Object.entries(cfg.headers || {}).map(([k, v]) => `${k}: ${v}`).join('\n');
  const firstBodyRule = (cfg.res_body || [])[0] || {};
  return {
    ...EMPTY_FORM,
    id: r.id || null,
    name: r.name || '',
    rule_type: r.rule_type || 'map_local',
    enabled: r.enabled !== false,
    match_mode: r.match_mode || 'wildcard',
    pattern: r.pattern || '',
    methods: r.methods || [],
    priority: r.priority || 0,
    status_code: cfg.status_code ?? 200,
    delay_ms: cfg.delay_ms ?? 0,
    source: cfg.source || 'inline',
    file_path: cfg.file_path || '',
    content_type: cfg.content_type || 'application/json; charset=utf-8',
    body: cfg.body ?? '',
    headers_text: headersText,
    target_url: cfg.target_url || '',
    inject_cors: !!cfg.inject_cors,
    res_status: cfg.res_status ? String(cfg.res_status) : '',
    req_headers_text: formatHeaderActions(cfg.req_headers),
    res_headers_text: formatHeaderActions(cfg.res_headers),
    res_body_find: firstBodyRule.find || '',
    res_body_replace: firstBodyRule.replace || '',
    res_body_regex: !!firstBodyRule.regex,
    phase: cfg.phase || 'both',
  };
}

function formToPayload(f) {
  let config = {};
  if (f.rule_type === 'map_local') {
    config = {
      status_code: Number(f.status_code || 200),
      delay_ms: Number(f.delay_ms || 0),
      source: f.source,
      file_path: f.file_path,
      content_type: f.content_type,
      body: f.body,
      headers: parseHeaderLines(f.headers_text),
    };
  } else if (f.rule_type === 'map_remote') {
    config = { target_url: f.target_url };
  } else if (f.rule_type === 'rewrite') {
    config = {
      inject_cors: !!f.inject_cors,
      res_status: f.res_status ? Number(f.res_status) : 0,
      req_headers: parseHeaderActions(f.req_headers_text),
      res_headers: parseHeaderActions(f.res_headers_text),
      res_body: f.res_body_find ? [{
        find: f.res_body_find,
        replace: f.res_body_replace || '',
        regex: !!f.res_body_regex,
      }] : [],
    };
  } else if (f.rule_type === 'breakpoint') {
    config = { phase: f.phase || 'both' };
  }
  return {
    name: f.name.trim() || `${RULE_TYPE_META[f.rule_type]?.label || '规则'}`,
    rule_type: f.rule_type,
    enabled: !!f.enabled,
    match_mode: f.match_mode,
    pattern: f.pattern.trim(),
    methods: f.methods,
    priority: Number(f.priority || 0),
    config,
  };
}

export default function RulesModal({ open, onClose, initialDraft, onRulesChanged }) {
  const [rules, setRules] = useState([]);
  const [filterType, setFilterType] = useState('all');
  const [editing, setEditing] = useState(null);
  const [saving, setSaving] = useState(false);

  const loadRules = async () => {
    try {
      const res = await api('GET', '/api/proxy/rules');
      setRules(res.rules || []);
    } catch (e) {
      message.error(e.message || '加载规则失败');
    }
  };

  useEffect(() => {
    if (!open) return;
    loadRules();
    if (initialDraft) {
      setEditing({ ...EMPTY_FORM, ...initialDraft });
      setFilterType(initialDraft.rule_type || 'all');
    } else {
      setEditing(null);
    }
  }, [open, initialDraft]);

  const handleSave = async () => {
    if (!editing) return;
    if (!editing.pattern.trim()) {
      message.warning('请填写 URL 匹配模式');
      return;
    }
    setSaving(true);
    try {
      const payload = formToPayload(editing);
      const res = editing.id
        ? await api('PUT', `/api/proxy/rules/${editing.id}`, payload)
        : await api('POST', '/api/proxy/rules', payload);
      setRules(res.rules || []);
      setEditing(null);
      onRulesChanged?.(res.rules || []);
      message.success('规则已保存并即时生效');
    } catch (e) {
      message.error(e.message || '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const toggleRule = async (r, enabled) => {
    try {
      const res = await api('POST', `/api/proxy/rules/${r.id}/toggle`, { enabled });
      setRules((prev) => prev.map((x) => (x.id === r.id ? res.rule : x)));
      onRulesChanged?.();
    } catch (e) {
      message.error(e.message || '切换失败');
    }
  };

  const deleteRule = async (r) => {
    try {
      const res = await api('DELETE', `/api/proxy/rules/${r.id}`);
      setRules(res.rules || []);
      if (editing?.id === r.id) setEditing(null);
      onRulesChanged?.(res.rules || []);
      message.success('规则已删除');
    } catch (e) {
      message.error(e.message || '删除失败');
    }
  };

  const shown = filterType === 'all' ? rules : rules.filter((r) => r.rule_type === filterType);

  return (
    <Modal
      open={open}
      onCancel={onClose}
      title="抓包调试规则引擎（Mock / 远程转发 / 改写 / 断点 / SSL 透传）"
      width={940}
      footer={null}
      destroyOnClose={false}
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12, gap: 8, flexWrap: 'wrap' }}>
        <Segmented
          size="small"
          value={filterType}
          onChange={setFilterType}
          options={[
            { value: 'all', label: `全部 (${rules.length})` },
            { value: 'map_local', label: 'Mock' },
            { value: 'map_remote', label: '远程转发' },
            { value: 'rewrite', label: '改写' },
            { value: 'breakpoint', label: '断点' },
            { value: 'bypass', label: 'SSL 透传' },
          ]}
        />
        <Button
          size="small"
          type="primary"
          icon={<PlusOutlined />}
          onClick={() => setEditing({ ...EMPTY_FORM, rule_type: filterType === 'all' ? 'map_local' : filterType })}
        >
          新建规则
        </Button>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: editing ? '340px 1fr' : '1fr', gap: 14, minHeight: 400 }}>
        <div style={{ border: '1px solid var(--border)', borderRadius: 8, overflowY: 'auto', maxHeight: 460 }}>
          {!shown.length ? (
            <div style={{ padding: 28, textAlign: 'center', color: 'var(--text3)', fontSize: 12 }}>
              暂无规则，点击右上角「新建规则」或在抓包列表右键某条请求快速创建。
            </div>
          ) : shown.map((r) => (
            <div
              key={r.id}
              style={{
                padding: '9px 11px',
                borderBottom: '1px solid var(--border)',
                background: editing?.id === r.id ? 'var(--surface-2)' : 'transparent',
                display: 'flex',
                flexDirection: 'column',
                gap: 4,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, minWidth: 0 }}>
                  <Switch size="small" checked={!!r.enabled} onChange={(v) => toggleRule(r, v)} />
                  <Tag style={{ margin: 0 }}>{RULE_TYPE_META[r.rule_type]?.label || r.rule_type}</Tag>
                  <span style={{ fontWeight: 500, fontSize: 13, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {r.name}
                  </span>
                </div>
                <Space size={4}>
                  <Button size="small" type="text" icon={<EditOutlined />} onClick={() => setEditing(ruleToForm(r))} />
                  <Popconfirm title="删除这条规则？" onConfirm={() => deleteRule(r)}>
                    <Button size="small" type="text" danger icon={<DeleteOutlined />} />
                  </Popconfirm>
                </Space>
              </div>
              <div style={{ fontSize: 11, color: 'var(--text3)', fontFamily: 'monospace', wordBreak: 'break-all' }}>
                [{r.match_mode}] {r.pattern}
              </div>
            </div>
          ))}
        </div>

        {editing && (
          <div style={{ border: '1px solid var(--border)', borderRadius: 8, padding: 14, display: 'flex', flexDirection: 'column', gap: 10, maxHeight: 460, overflowY: 'auto' }}>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 150px', gap: 8 }}>
              <Input
                size="small"
                addonBefore="规则名"
                value={editing.name}
                onChange={(e) => setEditing({ ...editing, name: e.target.value })}
                placeholder="例如：Mock 登录接口"
              />
              <Select
                size="small"
                value={editing.rule_type}
                onChange={(v) => setEditing({ ...editing, rule_type: v })}
                options={Object.entries(RULE_TYPE_META).map(([k, v]) => ({ value: k, label: v.label }))}
              />
            </div>
            <div style={{ fontSize: 11, color: 'var(--text3)' }}>
              {RULE_TYPE_META[editing.rule_type]?.desc}
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: '110px 1fr', gap: 8 }}>
              <Select
                size="small"
                value={editing.match_mode}
                onChange={(v) => setEditing({ ...editing, match_mode: v })}
                options={[
                  { value: 'wildcard', label: '通配符 *' },
                  { value: 'contains', label: '包含子串' },
                  { value: 'regex', label: '正则表达式' },
                  { value: 'exact', label: '精确匹配' },
                ]}
              />
              <Input
                size="small"
                value={editing.pattern}
                onChange={(e) => setEditing({ ...editing, pattern: e.target.value })}
                placeholder={editing.rule_type === 'bypass' ? '例如：*.bank.com 或 api.apple.com' : '例如：*://api.example.com/v1/user*'}
              />
            </div>

            {editing.rule_type !== 'bypass' && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                <Select
                  size="small"
                  mode="multiple"
                  placeholder="限制请求方法（留空=全部）"
                  value={editing.methods}
                  onChange={(v) => setEditing({ ...editing, methods: v })}
                  style={{ flex: 1, minWidth: 180 }}
                  options={['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'].map((m) => ({ value: m, label: m }))}
                />
                <InputNumber
                  size="small"
                  addonBefore="优先级"
                  value={editing.priority}
                  onChange={(v) => setEditing({ ...editing, priority: v || 0 })}
                  style={{ width: 120 }}
                />
              </div>
            )}

            {editing.rule_type === 'map_local' && (
              <>
                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                  <InputNumber
                    size="small"
                    addonBefore="状态码"
                    min={100}
                    max={599}
                    value={editing.status_code}
                    onChange={(v) => setEditing({ ...editing, status_code: v || 200 })}
                  />
                  <InputNumber
                    size="small"
                    addonBefore="延迟 ms"
                    min={0}
                    max={30000}
                    value={editing.delay_ms}
                    onChange={(v) => setEditing({ ...editing, delay_ms: v || 0 })}
                  />
                  <Segmented
                    size="small"
                    value={editing.source}
                    onChange={(v) => setEditing({ ...editing, source: v })}
                    options={[{ value: 'inline', label: '直接填写响应' }, { value: 'file', label: '读取本地文件' }]}
                  />
                </div>
                <Input
                  size="small"
                  addonBefore="Content-Type"
                  value={editing.content_type}
                  onChange={(e) => setEditing({ ...editing, content_type: e.target.value })}
                />
                {editing.source === 'file' ? (
                  <Input
                    size="small"
                    addonBefore="本地文件路径"
                    value={editing.file_path}
                    onChange={(e) => setEditing({ ...editing, file_path: e.target.value })}
                    placeholder="例如：D:\mock\user.json"
                  />
                ) : (
                  <Input.TextArea
                    rows={6}
                    value={editing.body}
                    onChange={(e) => setEditing({ ...editing, body: e.target.value })}
                    style={{ fontFamily: 'monospace', fontSize: 12 }}
                    placeholder="响应体内容（JSON / HTML / 文本）"
                  />
                )}
                <Input.TextArea
                  rows={2}
                  value={editing.headers_text}
                  onChange={(e) => setEditing({ ...editing, headers_text: e.target.value })}
                  style={{ fontFamily: 'monospace', fontSize: 12 }}
                  placeholder="额外响应头（每行 Key: Value）"
                />
              </>
            )}

            {editing.rule_type === 'map_remote' && (
              <>
                <Input
                  size="small"
                  addonBefore="目标地址"
                  value={editing.target_url}
                  onChange={(e) => setEditing({ ...editing, target_url: e.target.value })}
                  placeholder="例如：http://127.0.0.1:8080/v1/* 或 http://localhost:3000"
                />
                <div style={{ fontSize: 11, color: 'var(--text3)' }}>
                  提示：通配符模式可用 * 保留剩余路径和查询参数；只填协议+主机端口时会自动保留原始路径。
                </div>
              </>
            )}

            {editing.rule_type === 'rewrite' && (
              <>
                <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
                  <Checkbox
                    checked={editing.inject_cors}
                    onChange={(e) => setEditing({ ...editing, inject_cors: e.target.checked })}
                  >
                    自动注入 CORS 跨域头（Access-Control-Allow-Origin: *）
                  </Checkbox>
                  <Input
                    size="small"
                    addonBefore="强制状态码"
                    value={editing.res_status}
                    onChange={(e) => setEditing({ ...editing, res_status: e.target.value })}
                    placeholder="留空不改"
                    style={{ width: 150 }}
                  />
                </div>
                <Input.TextArea
                  rows={2}
                  value={editing.req_headers_text}
                  onChange={(e) => setEditing({ ...editing, req_headers_text: e.target.value })}
                  style={{ fontFamily: 'monospace', fontSize: 12 }}
                  placeholder="改写请求头（每行 Key: Value 设置，或 -Key 删除）"
                />
                <Input.TextArea
                  rows={2}
                  value={editing.res_headers_text}
                  onChange={(e) => setEditing({ ...editing, res_headers_text: e.target.value })}
                  style={{ fontFamily: 'monospace', fontSize: 12 }}
                  placeholder="改写响应头（每行 Key: Value 设置，或 -Key 删除）"
                />
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr auto', gap: 6, alignItems: 'center' }}>
                  <Input
                    size="small"
                    placeholder="响应体查找文本/正则"
                    value={editing.res_body_find}
                    onChange={(e) => setEditing({ ...editing, res_body_find: e.target.value })}
                  />
                  <Input
                    size="small"
                    placeholder="替换为..."
                    value={editing.res_body_replace}
                    onChange={(e) => setEditing({ ...editing, res_body_replace: e.target.value })}
                  />
                  <Checkbox
                    checked={editing.res_body_regex}
                    onChange={(e) => setEditing({ ...editing, res_body_regex: e.target.checked })}
                  >
                    正则
                  </Checkbox>
                </div>
              </>
            )}

            {editing.rule_type === 'breakpoint' && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                <span style={{ fontSize: 12 }}>拦截阶段：</span>
                <Segmented
                  size="small"
                  value={editing.phase}
                  onChange={(v) => setEditing({ ...editing, phase: v })}
                  options={[
                    { value: 'request', label: '仅请求前' },
                    { value: 'response', label: '仅响应后' },
                    { value: 'both', label: '请求与响应' },
                  ]}
                />
              </div>
            )}

            {editing.rule_type === 'bypass' && (
              <div style={{ fontSize: 12, color: 'var(--text3)' }}>
                注意：新增或修改 SSL 透传规则后，重启一次抓包代理即可对新的 TLS 握手生效。
              </div>
            )}

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 'auto', paddingTop: 8 }}>
              <Button size="small" onClick={() => setEditing(null)}>取消</Button>
              <Button size="small" type="primary" loading={saving} onClick={handleSave}>保存规则</Button>
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
}
