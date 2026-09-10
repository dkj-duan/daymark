import React, { useEffect, useState } from 'react';
import { Modal, Form, Input, InputNumber, Select, Switch, Segmented, Row, Col, Alert, Space, Button, App as AntApp } from 'antd';
import { api } from './api.js';
import { headersText, parseHeadersText } from './util.js';

const TARGET_HINT = {
  http: 'URL，如 https://example.com/health',
  tcp: '主机:端口，如 db.local:5432',
  ping: '主机或 IP，如 1.1.1.1',
};
const TARGET_PLACEHOLDER = { http: 'https://example.com/health', tcp: '127.0.0.1:3306', ping: '1.1.1.1' };

export default function MonitorFormModal({ open, editing, onClose, onSaved }) {
  const { message } = AntApp.useApp();
  const [form] = Form.useForm();
  const [type, setType] = useState('http');
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open) return;
    const c = editing?.config ?? {};
    form.setFieldsValue({
      name: editing?.name,
      target: editing?.target,
      interval: c.interval ?? 60,
      retries: c.retries ?? 2,
      timeout: c.timeout ?? 10,
      method: c.method ?? 'GET',
      expected: c.expected ?? '200-299',
      degraded_ms: c.degraded_ms ?? 1500,
      keyword: c.keyword,
      invert: c.invert_keyword ?? false,
      follow: c.follow_redirects ?? true,
      ignore_tls: c.ignore_tls ?? false,
      headersText: headersText(c.headers),
      body: c.body,
      notify: editing ? editing.notify : true,
    });
    setType(editing?.type ?? 'http');
    setTestResult(null);
  }, [open, editing, form]);

  const buildPayload = (v) => ({
    name: v.name?.trim(),
    type,
    target: v.target?.trim(),
    notify: v.notify,
    config: {
      interval: v.interval, retries: v.retries, timeout: v.timeout,
      ...(type === 'http' ? {
        method: v.method, expected: v.expected?.trim(), degraded_ms: v.degraded_ms,
        keyword: v.keyword?.trim(), invert_keyword: v.invert,
        follow_redirects: v.follow, ignore_tls: v.ignore_tls,
        headers: parseHeadersText(v.headersText), body: v.body,
      } : {}),
    },
  });

  const doTest = async () => {
    let v;
    try { v = await form.validateFields(); } catch { return; }
    setTesting(true);
    setTestResult(null);
    try {
      const r = await api('POST', '/api/test', buildPayload(v));
      setTestResult(r);
    } catch (e) { message.error(e.message); }
    setTesting(false);
  };

  const doSave = async () => {
    let v;
    try { v = await form.validateFields(); } catch { return; }
    setSaving(true);
    try {
      const payload = buildPayload(v);
      if (editing) await api('PUT', `/api/monitors/${editing.id}`, payload);
      else await api('POST', '/api/monitors', payload);
      message.success(editing ? '已保存' : '已添加');
      onSaved();
    } catch (e) { message.error(e.message); }
    setSaving(false);
  };

  return (
    <Modal
      open={open}
      title={editing ? '编辑监控' : '添加监控'}
      onCancel={onClose}
      width={640}
      footer={
        <Space style={{ justifyContent: 'space-between', width: '100%' }}>
          <Button onClick={doTest} loading={testing}>测试</Button>
          <Space>
            <Button onClick={onClose}>取消</Button>
            <Button type="primary" onClick={doSave} loading={saving}>保存</Button>
          </Space>
        </Space>
      }
    >
      <Form form={form} layout="vertical" style={{ marginTop: 8 }}>
        <Form.Item name="name" label="名称" rules={[{ required: true, message: '请输入名称' }]}>
          <Input placeholder="我的服务" />
        </Form.Item>
        <Form.Item label="类型">
          <Segmented
            value={type}
            onChange={(t) => setType(t)}
            options={[{ label: 'HTTP(S)', value: 'http' }, { label: 'TCP 端口', value: 'tcp' }, { label: 'Ping', value: 'ping' }]}
          />
        </Form.Item>
        <Form.Item
          name="target" label="目标"
          extra={TARGET_HINT[type]}
          rules={[{ required: true, message: '请输入监控目标' }]}
        >
          <Input placeholder={TARGET_PLACEHOLDER[type]} />
        </Form.Item>
        <Row gutter={12}>
          <Col span={8}>
            <Form.Item name="interval" label="检查间隔（秒）" rules={[{ required: true }]}>
              <InputNumber min={5} max={86400} style={{ width: '100%' }} />
            </Form.Item>
          </Col>
          <Col span={8}>
            <Form.Item name="retries" label="连续失败几次判故障" rules={[{ required: true }]}>
              <InputNumber min={1} max={10} style={{ width: '100%' }} />
            </Form.Item>
          </Col>
          <Col span={8}>
            <Form.Item name="timeout" label="超时（秒）" rules={[{ required: true }]}>
              <InputNumber min={1} max={300} style={{ width: '100%' }} />
            </Form.Item>
          </Col>
        </Row>

        {type === 'http' && (
          <>
            <Row gutter={12}>
              <Col span={8}>
                <Form.Item name="method" label="请求方法">
                  <Select options={['GET', 'HEAD', 'POST', 'PUT', 'DELETE', 'OPTIONS'].map((m) => ({ value: m }))} />
                </Form.Item>
              </Col>
              <Col span={8}>
                <Form.Item name="expected" label="期望状态码">
                  <Input placeholder="200-299,301" />
                </Form.Item>
              </Col>
              <Col span={8}>
                <Form.Item name="degraded_ms" label="降级阈值（ms）">
                  <InputNumber min={0} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
            </Row>
            <Row gutter={12}>
              <Col span={12}>
                <Form.Item name="keyword" label="响应关键词" extra="留空则不检查">
                  <Input placeholder='"code":0' />
                </Form.Item>
              </Col>
              <Col span={12}>
                <Form.Item name="invert" label="关键词反转" valuePropName="checked">
                  <Switch checkedChildren="出现即故障" unCheckedChildren="包含即正常" />
                </Form.Item>
              </Col>
            </Row>
            <Form.Item name="headersText" label="自定义请求头" extra='每行一个 Key: Value'>
              <Input.TextArea rows={2} placeholder="Authorization: Bearer xxx" />
            </Form.Item>
            <Form.Item name="body" label="请求体（POST / PUT 时发送）">
              <Input.TextArea rows={2} placeholder='{"key": "value"}' />
            </Form.Item>
            <Row gutter={12}>
              <Col span={12}>
                <Form.Item name="follow" label="跟随重定向" valuePropName="checked">
                  <Switch defaultChecked />
                </Form.Item>
              </Col>
              <Col span={12}>
                <Form.Item name="ignore_tls" label="忽略 HTTPS 证书错误（自签）" valuePropName="checked">
                  <Switch />
                </Form.Item>
              </Col>
            </Row>
          </>
        )}

        <Form.Item name="notify" label="状态变化时发送通知" valuePropName="checked">
          <Switch defaultChecked />
        </Form.Item>

        {testResult && (
          <Alert
            showIcon
            type={testResult.ok ? 'success' : 'error'}
            message={testResult.ok
              ? `检查通过 · ${testResult.status === 'degraded' ? '缓慢（可用）' : '正常'}`
              : '检查失败'}
            description={testResult.message}
          />
        )}
      </Form>
    </Modal>
  );
}
