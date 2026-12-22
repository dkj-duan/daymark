import React, { useEffect, useState } from 'react';
import { Button, Checkbox, Input, Modal, Select, Space, Tag, message } from 'antd';
import { SendOutlined } from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { fmtBytes, fmtDuration, tryPrettyJson } from './utils.js';

export default function ComposerModal({ open, onClose, initialFlow, onSent }) {
  const [method, setMethod] = useState('GET');
  const [url, setUrl] = useState('https://httpbin.org/get');
  const [headersText, setHeadersText] = useState('User-Agent: Daymark-Proxy/1.0\nAccept: application/json');
  const [body, setBody] = useState('');
  const [viaProxy, setViaProxy] = useState(true);
  const [sending, setSending] = useState(false);
  const [result, setResult] = useState(null);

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

  const formatBodyJson = () => {
    const info = tryPrettyJson(body);
    if (!info.ok) {
      message.warning('当前内容不是合法 JSON');
      return;
    }
    setBody(info.formatted);
  };

  const handleSend = async () => {
    if (!url.trim()) {
      message.warning('请输入请求 URL');
      return;
    }
    const headers = [];
    for (const line of headersText.split('\n')) {
      const idx = line.indexOf(':');
      if (idx > 0) {
        const k = line.slice(0, idx).trim();
        const v = line.slice(idx + 1).trim();
        if (k) headers.push([k, v]);
      }
    }
    setSending(true);
    try {
      const res = await api('POST', '/api/proxy/compose', {
        method,
        url: url.trim(),
        headers,
        body,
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

  const resPretty = result?.body_text ? tryPrettyJson(result.body_text) : { ok: false };

  return (
    <Modal
      open={open}
      onCancel={onClose}
      title="请求构造器 / 编辑重发（Composer）"
      width={840}
      footer={null}
      destroyOnClose={false}
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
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
            placeholder="https://api.example.com/v1/..."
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
            <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 4 }}>请求头（每行 Key: Value）</div>
            <Input.TextArea
              rows={7}
              value={headersText}
              onChange={(e) => setHeadersText(e.target.value)}
              style={{ fontFamily: 'monospace', fontSize: 12 }}
            />
          </div>
          <div>
            <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 4 }}>请求体（Body）</div>
            <Input.TextArea
              rows={7}
              value={body}
              onChange={(e) => setBody(e.target.value)}
              style={{ fontFamily: 'monospace', fontSize: 12 }}
              placeholder="JSON / Form / 原始文本"
            />
          </div>
        </div>

        {result && (
          <div style={{ border: '1px solid var(--border)', borderRadius: 8, padding: 10, background: 'var(--surface-2)' }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 8 }}>
              <Space size={8}>
                <Tag color={result.ok && result.status_code < 400 ? 'green' : 'red'}>
                  {result.status_code ? `${result.status_code} ${result.reason || ''}` : '请求失败'}
                </Tag>
                <span style={{ fontSize: 12, color: 'var(--text3)' }}>
                  耗时 {fmtDuration(result.duration_ms)} · 大小 {fmtBytes(result.size)}
                </span>
              </Space>
              {result.error && <span style={{ fontSize: 12, color: '#dc2626' }}>{result.error}</span>}
            </div>
            <pre className="px-code-box" style={{ maxHeight: 240, background: 'var(--surface)' }}>
              {resPretty.ok ? resPretty.formatted : (result.body_text || '(无文本响应体)')}
            </pre>
          </div>
        )}
      </div>
    </Modal>
  );
}
