import React, { useEffect, useState } from 'react';
import { Button, Input, InputNumber, Modal, Select, Space, Tag, message } from 'antd';
import { CheckOutlined, CloseCircleOutlined, ForwardOutlined } from '@ant-design/icons';
import { api } from '../../lib/api.js';

export default function BreakpointModal({ open, onClose, breakpoints, onResolved }) {
  const [selectedId, setSelectedId] = useState(null);
  const [method, setMethod] = useState('GET');
  const [url, setUrl] = useState('');
  const [statusCode, setStatusCode] = useState(200);
  const [headersText, setHeadersText] = useState('');
  const [bodyText, setBodyText] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const current = (breakpoints || []).find((b) => b.id === selectedId) || (breakpoints || [])[0] || null;

  useEffect(() => {
    if (!current) {
      setSelectedId(null);
      return;
    }
    setSelectedId(current.id);
    setMethod(current.method || 'GET');
    setUrl(current.url || '');
    setStatusCode(current.status_code || 200);
    setHeadersText((current.headers || []).map(([k, v]) => `${k}: ${v}`).join('\n'));
    setBodyText(current.body_text || '');
  }, [current?.id]);

  const resolve = async (action) => {
    if (!current) return;
    setSubmitting(true);
    try {
      const headers = [];
      for (const line of headersText.split('\n')) {
        const idx = line.indexOf(':');
        if (idx > 0) {
          const k = line.slice(0, idx).trim();
          const v = line.slice(idx + 1).trim();
          if (k) headers.push([k, v]);
        }
      }
      const patch = current.phase === 'request'
        ? { method, url, headers, body_text: bodyText }
        : { status_code: statusCode, headers, body_text: bodyText };
      const res = await api('POST', `/api/proxy/breakpoints/${current.id}/resolve`, {
        action,
        patch: action === 'resume' ? patch : {},
      });
      onResolved?.(res.items || []);
      message.success(action === 'abort' ? '已中断请求' : '已放行');
      if (!(res.items || []).length) onClose?.();
    } catch (e) {
      message.error(e.message || '处理断点失败');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={open}
      onCancel={onClose}
      title={`断点拦截队列（当前挂起 ${(breakpoints || []).length} 条）`}
      width={880}
      footer={null}
    >
      {!current ? (
        <div style={{ padding: 28, textAlign: 'center', color: 'var(--text3)' }}>当前没有挂起中的断点。</div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          {(breakpoints || []).length > 1 && (
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {breakpoints.map((bp, i) => (
                <Button
                  key={bp.id}
                  size="small"
                  type={bp.id === current.id ? 'primary' : 'default'}
                  onClick={() => setSelectedId(bp.id)}
                >
                  #{i + 1} [{bp.phase === 'request' ? '请求' : '响应'}] {bp.method}
                </Button>
              ))}
            </div>
          )}

          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Tag color={current.phase === 'request' ? 'blue' : 'orange'}>
              {current.phase === 'request' ? '请求前拦截' : '响应后拦截'}
            </Tag>
            <span style={{ fontSize: 12, color: 'var(--text3)' }}>命中规则：{current.rule_name}</span>
          </div>

          {current.phase === 'request' ? (
            <div style={{ display: 'flex', gap: 8 }}>
              <Select
                value={method}
                onChange={setMethod}
                style={{ width: 110 }}
                options={['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'].map((m) => ({ value: m, label: m }))}
              />
              <Input value={url} onChange={(e) => setUrl(e.target.value)} />
            </div>
          ) : (
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <InputNumber
                addonBefore="状态码"
                min={100}
                max={599}
                value={statusCode}
                onChange={(v) => setStatusCode(v || 200)}
              />
              <span style={{ fontSize: 12, fontFamily: 'monospace', color: 'var(--text3)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {current.method} {current.url}
              </span>
            </div>
          )}

          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
            <div>
              <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 4 }}>Headers</div>
              <Input.TextArea
                rows={8}
                value={headersText}
                onChange={(e) => setHeadersText(e.target.value)}
                style={{ fontFamily: 'monospace', fontSize: 12 }}
              />
            </div>
            <div>
              <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 4 }}>
                Body {current.is_binary ? '（二进制内容不支持直接编辑）' : ''}
              </div>
              <Input.TextArea
                rows={8}
                disabled={!!current.is_binary}
                value={bodyText}
                onChange={(e) => setBodyText(e.target.value)}
                style={{ fontFamily: 'monospace', fontSize: 12 }}
              />
            </div>
          </div>

          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', paddingTop: 6 }}>
            <Button danger icon={<CloseCircleOutlined />} loading={submitting} onClick={() => resolve('abort')}>
              中断连接 (Abort)
            </Button>
            <Space>
              <Button icon={<ForwardOutlined />} loading={submitting} onClick={() => resolve('passthrough')}>
                原样放行
              </Button>
              <Button type="primary" icon={<CheckOutlined />} loading={submitting} onClick={() => resolve('resume')}>
                应用修改并放行
              </Button>
            </Space>
          </div>
        </div>
      )}
    </Modal>
  );
}
