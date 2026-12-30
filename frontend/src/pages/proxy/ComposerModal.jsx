import React, { useEffect, useMemo, useState } from 'react';
import {
  Button, Checkbox, Collapse, Input, Modal, Select, Space, Tag, Tooltip, message,
} from 'antd';
import {
  CheckCircleOutlined, CloseCircleOutlined, CodeOutlined, CopyOutlined,
  DeleteOutlined, GlobalOutlined, PlusOutlined, SendOutlined, SettingOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { fmtBytes, fmtDuration, tryPrettyJson } from './utils.js';
import {
  DEFAULT_ENVS, ENV_STORAGE_KEY, buildCurlCommand, evaluateAssertions,
  findUnresolvedVars, formatVarsText, parseCurlCommand, parseVarsText, substituteVars,
} from './proxyUtils.js';

function loadSavedEnvs() {
  try {
    const raw = localStorage.getItem(ENV_STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === 'object') return { ...DEFAULT_ENVS, ...parsed };
    }
  } catch { /* ignore */ }
  return DEFAULT_ENVS;
}

export default function ComposerModal({ open, onClose, initialFlow, onSent, go }) {
  const [method, setMethod] = useState('GET');
  const [url, setUrl] = useState('https://httpbin.org/get');
  const [headersText, setHeadersText] = useState('User-Agent: Daymark-Proxy/1.0\nAccept: application/json');
  const [body, setBody] = useState('');
  const [viaProxy, setViaProxy] = useState(true);
  const [sending, setSending] = useState(false);
  const [result, setResult] = useState(null);

  // 环境管理
  const [envs, setEnvs] = useState(loadSavedEnvs);
  const [envKey, setEnvKey] = useState('');
  const [envEditOpen, setEnvEditOpen] = useState(false);
  const [envDraftKey, setEnvDraftKey] = useState('dev');
  const [envDraftText, setEnvDraftText] = useState('');

  // cURL 导入
  const [curlOpen, setCurlOpen] = useState(false);
  const [curlText, setCurlText] = useState('');

  // 响应断言
  const [assertions, setAssertions] = useState([
    { id: 'a1', type: 'status', target: '', expected: '200', enabled: true },
  ]);

  useEffect(() => {
    if (!open) return;
    setResult(null);
    if (initialFlow) {
      setMethod(initialFlow.method || 'GET');
      setUrl(initialFlow.url || '');
      const hs = (initialFlow.request?.headers || [])
        .filter(([k]) => !['host', 'content-length', 'connection', 'proxy-connection'].includes(String(k).toLowerCase()))
        .map(([k, v]) => `${k}: ${v}`)
        .join('\n');
      setHeadersText(hs);
      setBody(initialFlow.request?.body_text || '');
    }
  }, [open, initialFlow]);

  const activeVars = useMemo(
    () => (envKey && envs[envKey] ? (envs[envKey].vars || {}) : {}),
    [envKey, envs],
  );

  const resolvedPreview = useMemo(() => {
    const rUrl = substituteVars(url.trim(), activeVars);
    const rHeadersText = substituteVars(headersText, activeVars);
    const rBody = substituteVars(body, activeVars);
    const unresolved = findUnresolvedVars(`${url}\n${headersText}\n${body}`, activeVars);
    return { url: rUrl, headersText: rHeadersText, body: rBody, unresolved };
  }, [url, headersText, body, activeVars]);

  const parseHeadersList = (raw) => {
    const headers = [];
    for (const line of String(raw || '').split('\n')) {
      const idx = line.indexOf(':');
      if (idx > 0) {
        const k = line.slice(0, idx).trim();
        const v = line.slice(idx + 1).trim();
        if (k) headers.push([k, v]);
      }
    }
    return headers;
  };

  const formatBodyJson = () => {
    const info = tryPrettyJson(body);
    if (!info.ok) {
      message.warning('当前内容不是合法 JSON');
      return;
    }
    setBody(info.formatted);
  };

  const handleSend = async () => {
    const finalUrl = resolvedPreview.url;
    if (!finalUrl) {
      message.warning('请输入请求 URL');
      return;
    }
    const headers = parseHeadersList(resolvedPreview.headersText);
    setSending(true);
    try {
      const res = await api('POST', '/api/proxy/compose', {
        method,
        url: finalUrl,
        headers,
        body: resolvedPreview.body,
        via_proxy: viaProxy,
      });
      setResult(res.result);
      onSent?.();
    } catch (e) {
      message.error(e.message || '发包失败');
    } finally {
      setSending(false);
    }
  };

  const handleImportCurl = () => {
    const parsed = parseCurlCommand(curlText);
    if (!parsed.ok) {
      message.warning(parsed.error || '解析 cURL 失败');
      return;
    }
    setMethod(parsed.method);
    setUrl(parsed.url);
    setHeadersText(parsed.headers.map(([k, v]) => `${k}: ${v}`).join('\n'));
    setBody(parsed.body);
    setCurlOpen(false);
    setCurlText('');
    message.success('已从 cURL 导入请求');
  };

  const handleCopyCurl = async () => {
    const cmd = buildCurlCommand({
      method,
      url: resolvedPreview.url || url.trim(),
      headers: parseHeadersList(resolvedPreview.headersText),
      body: resolvedPreview.body,
    });
    try {
      await navigator.clipboard.writeText(cmd);
      message.success('已复制 cURL 命令');
    } catch {
      message.error('复制失败');
    }
  };

  const openEnvEditor = () => {
    const k = envKey || 'dev';
    setEnvDraftKey(k);
    setEnvDraftText(formatVarsText(envs[k]?.vars || {}));
    setEnvEditOpen(true);
  };

  const saveEnvVars = () => {
    const next = {
      ...envs,
      [envDraftKey]: {
        label: envs[envDraftKey]?.label || envDraftKey,
        vars: parseVarsText(envDraftText),
      },
    };
    setEnvs(next);
    try { localStorage.setItem(ENV_STORAGE_KEY, JSON.stringify(next)); } catch { /* ignore */ }
    setEnvKey(envDraftKey);
    setEnvEditOpen(false);
    message.success(`已保存 ${next[envDraftKey].label} 变量`);
  };

  const createMonitorFromRequest = async () => {
    const target = resolvedPreview.url;
    if (!/^https?:\/\//i.test(target)) {
      message.warning('请先填写有效的 http(s):// URL');
      return;
    }
    let hostLabel = target;
    try {
      const u = new URL(target);
      hostLabel = `${u.host}${u.pathname === '/' ? '' : u.pathname}`.slice(0, 48);
    } catch { /* ignore */ }
    try {
      const hdrMap = {};
      for (const [k, v] of parseHeadersList(resolvedPreview.headersText)) {
        hdrMap[k] = v;
      }
      await api('POST', '/api/monitors', {
        name: `接口监控 ${hostLabel}`,
        type: 'http',
        target,
        config: {
          method: ['GET', 'POST', 'HEAD', 'PUT', 'DELETE'].includes(method) ? method : 'GET',
          interval: 60,
          timeout: 10,
          headers: hdrMap,
          body: resolvedPreview.body || '',
        },
      });
      message.success('已添加到站点监控');
    } catch (e) {
      message.error(e.message || '创建站点监控失败');
    }
  };

  const jumpToAuto = () => {
    const target = resolvedPreview.url || url.trim();
    const summary = `定时请求 ${method} ${target}，检查接口状态与响应内容`;
    try {
      navigator.clipboard?.writeText(summary).catch(() => {});
    } catch { /* ignore */ }
    message.info('已复制接口描述，跳转到自动化任务页即可用 AI 一键生成任务');
    onClose?.();
    if (go) go('#/auto');
    else location.hash = '#/auto';
  };

  const assertResults = useMemo(
    () => evaluateAssertions(assertions, result),
    [assertions, result],
  );

  const resPretty = result?.body_text ? tryPrettyJson(result.body_text) : { ok: false };

  return (
    <>
      <Modal
        open={open}
        onCancel={onClose}
        title="请求构造器 / 编辑重发（Composer）"
        width={900}
        footer={null}
        destroyOnClose={false}
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          {/* 环境与快捷操作栏 */}
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
            <Space size={6} wrap>
              <Select
                size="small"
                value={envKey}
                onChange={setEnvKey}
                style={{ width: 170 }}
                options={[
                  { value: '', label: '不使用环境变量' },
                  ...Object.entries(envs).map(([k, v]) => ({ value: k, label: v.label || k })),
                ]}
              />
              <Button size="small" icon={<SettingOutlined />} onClick={openEnvEditor}>
                环境变量
              </Button>
              {resolvedPreview.unresolved.length > 0 && (
                <Tooltip title={`未定义变量：${resolvedPreview.unresolved.join(', ')}`}>
                  <Tag color="orange">未解析变量: {resolvedPreview.unresolved.join(', ')}</Tag>
                </Tooltip>
              )}
            </Space>
            <Space size={6} wrap>
              <Button size="small" icon={<CodeOutlined />} onClick={() => setCurlOpen(true)}>导入 cURL</Button>
              <Button size="small" icon={<CopyOutlined />} onClick={handleCopyCurl}>复制 cURL</Button>
              <Button size="small" icon={<GlobalOutlined />} onClick={createMonitorFromRequest}>转为站点监控</Button>
              <Button size="small" icon={<ThunderboltOutlined />} onClick={jumpToAuto}>建自动化任务</Button>
            </Space>
          </div>

          {/* 主请求栏 */}
          <div style={{ display: 'flex', gap: 8 }}>
            <Select
              value={method}
              onChange={setMethod}
              style={{ width: 112 }}
              options={['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS'].map((m) => ({ value: m, label: m }))}
            />
            <Input
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="{{baseUrl}}/v1/health 或 https://api.example.com/v1/..."
              onPressEnter={handleSend}
            />
            <Button type="primary" icon={<SendOutlined />} loading={sending} onClick={handleSend}>
              发送
            </Button>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <Checkbox checked={viaProxy} onChange={(e) => setViaProxy(e.target.checked)}>
              经过本机抓包代理发送（触发 Mock / 改写 / 断点并记录到主列表）
            </Checkbox>
            <Button size="small" onClick={formatBodyJson}>格式化 JSON Body</Button>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
            <div>
              <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 4 }}>
                请求头（每行 Key: Value，支持 {'{{var}}'}）
              </div>
              <Input.TextArea
                rows={6}
                value={headersText}
                onChange={(e) => setHeadersText(e.target.value)}
                style={{ fontFamily: 'monospace', fontSize: 12 }}
              />
            </div>
            <div>
              <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 4 }}>
                请求体（Body，支持 {'{{var}}'}）
              </div>
              <Input.TextArea
                rows={6}
                value={body}
                onChange={(e) => setBody(e.target.value)}
                style={{ fontFamily: 'monospace', fontSize: 12 }}
                placeholder="JSON / Form / 原始文本"
              />
            </div>
          </div>

          {/* 响应断言配置 */}
          <Collapse
            size="small"
            items={[{
              key: 'assertions',
              label: `响应断言规则（${assertions.filter((a) => a.enabled !== false).length} 条生效）`,
              children: (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  {assertions.map((a, idx) => (
                    <div key={a.id} style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                      <Checkbox
                        checked={a.enabled !== false}
                        onChange={(e) => setAssertions((prev) => prev.map((x, i) => (i === idx ? { ...x, enabled: e.target.checked } : x)))}
                      />
                      <Select
                        size="small"
                        value={a.type}
                        style={{ width: 132 }}
                        onChange={(v) => setAssertions((prev) => prev.map((x, i) => (i === idx ? { ...x, type: v } : x)))}
                        options={[
                          { value: 'status', label: '状态码等于' },
                          { value: 'latency_lt', label: '耗时小于(ms)' },
                          { value: 'body_contains', label: '响应体包含' },
                          { value: 'json_path', label: 'JSON 路径等于' },
                        ]}
                      />
                      {a.type === 'json_path' && (
                        <Input
                          size="small"
                          style={{ width: 160 }}
                          placeholder="如 data.code"
                          value={a.target || ''}
                          onChange={(e) => setAssertions((prev) => prev.map((x, i) => (i === idx ? { ...x, target: e.target.value } : x)))}
                        />
                      )}
                      <Input
                        size="small"
                        style={{ flex: 1 }}
                        placeholder={a.type === 'status' ? '200' : a.type === 'latency_lt' ? '500' : '期望值'}
                        value={a.expected || ''}
                        onChange={(e) => setAssertions((prev) => prev.map((x, i) => (i === idx ? { ...x, expected: e.target.value } : x)))}
                      />
                      <Button
                        size="small"
                        type="text"
                        danger
                        icon={<DeleteOutlined />}
                        onClick={() => setAssertions((prev) => prev.filter((_, i) => i !== idx))}
                      />
                    </div>
                  ))}
                  <div>
                    <Button
                      size="small"
                      icon={<PlusOutlined />}
                      onClick={() => setAssertions((prev) => [
                        ...prev,
                        { id: `a${Date.now()}`, type: 'body_contains', target: '', expected: '', enabled: true },
                      ])}
                    >
                      添加断言
                    </Button>
                  </div>
                </div>
              ),
            }]}
          />

          {result && (
            <div style={{ border: '1px solid var(--border)', borderRadius: 8, padding: 10, background: 'var(--surface-2)' }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 8, flexWrap: 'wrap', gap: 6 }}>
                <Space size={8} wrap>
                  <Tag color={result.ok && result.status_code < 400 ? 'green' : 'red'}>
                    {result.status_code ? `${result.status_code} ${result.reason || ''}` : '请求失败'}
                  </Tag>
                  <span style={{ fontSize: 12, color: 'var(--text3)' }}>
                    耗时 {fmtDuration(result.duration_ms)} · 大小 {fmtBytes(result.size)}
                  </span>
                  {assertResults.map((ar) => (
                    <Tooltip key={ar.id} title={`实际值：${ar.actual}`}>
                      <Tag
                        icon={ar.pass ? <CheckCircleOutlined /> : <CloseCircleOutlined />}
                        color={ar.pass ? 'success' : 'error'}
                      >
                        {ar.label}
                      </Tag>
                    </Tooltip>
                  ))}
                </Space>
                {result.error && <span style={{ fontSize: 12, color: '#dc2626' }}>{result.error}</span>}
              </div>
              <pre className="px-code-box" style={{ maxHeight: 220, background: 'var(--surface)' }}>
                {resPretty.ok ? resPretty.formatted : (result.body_text || '(无文本响应体)')}
              </pre>
            </div>
          )}
        </div>
      </Modal>

      {/* 导入 cURL 弹窗 */}
      <Modal
        open={curlOpen}
        title="从 cURL 命令导入"
        width={620}
        okText="解析并填充"
        cancelText="取消"
        onOk={handleImportCurl}
        onCancel={() => setCurlOpen(false)}
      >
        <Input.TextArea
          rows={7}
          value={curlText}
          onChange={(e) => setCurlText(e.target.value)}
          placeholder={'粘贴浏览器 DevTools / Postman 复制的 cURL 命令，例如：\ncurl -X POST "https://api.example.com/v1/login" -H "Content-Type: application/json" -d \'{"user":"demo"}\''}
          style={{ fontFamily: 'monospace', fontSize: 12 }}
        />
      </Modal>

      {/* 管理环境变量弹窗 */}
      <Modal
        open={envEditOpen}
        title="管理发包环境变量"
        width={520}
        okText="保存并应用"
        cancelText="取消"
        onOk={saveEnvVars}
        onCancel={() => setEnvEditOpen(false)}
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <Select
            value={envDraftKey}
            onChange={(k) => {
              setEnvDraftKey(k);
              setEnvDraftText(formatVarsText(envs[k]?.vars || {}));
            }}
            options={Object.entries(envs).map(([k, v]) => ({ value: k, label: v.label || k }))}
          />
          <div style={{ fontSize: 12, color: 'var(--text3)' }}>
            每行一个键值对（key=value），请求 URL / 请求头 / Body 中可用 {'{{key}}'} 引用：
          </div>
          <Input.TextArea
            rows={7}
            value={envDraftText}
            onChange={(e) => setEnvDraftText(e.target.value)}
            placeholder={'baseUrl=http://127.0.0.1:8080\ntoken=your-dev-token'}
            style={{ fontFamily: 'monospace', fontSize: 12 }}
          />
        </div>
      </Modal>
    </>
  );
}
