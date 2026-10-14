import React, { useEffect, useState } from 'react';
import { Modal, Form, Input, InputNumber, Select, Switch, Segmented, Row, Col, Alert, Space, Button, App as AntApp } from 'antd';
import { DownOutlined, GlobalOutlined, SettingOutlined, ThunderboltOutlined, BellOutlined } from '@ant-design/icons';
import { api } from '../lib/api.js';
import { headersText, parseHeadersText } from '../lib/util.js';

const TARGET_HINT = {
  http: '请输入网址，例如：https://www.baidu.com',
  tcp: '主机:端口，如 db.local:5432',
  ping: '主机或 IP，如 1.1.1.1',
};
const TARGET_PLACEHOLDER = { http: 'https://www.baidu.com', tcp: '127.0.0.1:3306', ping: '1.1.1.1' };
const INTERVAL_OPTIONS = [
  { value: 30, label: '30 秒' },
  { value: 60, label: '1 分钟' },
  { value: 300, label: '5 分钟' },
  { value: 600, label: '10 分钟' },
  { value: 1800, label: '30 分钟' },
  { value: 3600, label: '1 小时' },
];

export default function MonitorFormModal({ open, editing, onClose, onSaved }) {
  const { message } = AntApp.useApp();
  const [form] = Form.useForm();
  const [type, setType] = useState('http');
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState(null);
  const [saving, setSaving] = useState(false);
  const intervalValue = Form.useWatch('interval', form);
  const intervalOptions = INTERVAL_OPTIONS.some((o) => o.value === intervalValue)
    ? INTERVAL_OPTIONS
    : (intervalValue ? [{ value: intervalValue, label: `${intervalValue} 秒` }, ...INTERVAL_OPTIONS] : INTERVAL_OPTIONS);

  /* HTTP 高级选项默认折叠；编辑时若已有非默认配置则自动展开 */
  const hasAdvanced = (c) => !!(c.keyword || c.headersText || c.body
    || c.invert_keyword || c.ignore_tls || !c.follow_redirects
    || (c.method && c.method !== 'GET') || (c.expected && c.expected !== '200-299'));
  const [advanced, setAdvanced] = useState(false);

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
    setAdvanced(hasAdvanced({ ...c, headersText: headersText(c.headers) }));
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
      message.success(editing ? '已保存' : '网站已添加');
      onSaved();
    } catch (e) { message.error(e.message); }
    setSaving(false);
  };

  const section = (icon, text) => <div className="form-sec">{icon}{text}</div>;

  return (
    <Modal
      open={open}
      title={
        <span className="card-title" style={{ fontSize: 15 }}>
          <span className="ico ico-blue"><GlobalOutlined /></span>
          {editing ? '编辑网站' : '添加网站'}
        </span>
      }
      onCancel={onClose}
      width={640}
      footer={
        <Space style={{ justifyContent: 'space-between', width: '100%' }}>
          <Button icon={<ThunderboltOutlined />} onClick={doTest} loading={testing}>测试一下</Button>
          <Space>
            <Button onClick={onClose}>取消</Button>
            <Button type="primary" onClick={doSave} loading={saving}>{editing ? '保存' : '添加'}</Button>
          </Space>
        </Space>
      }
    >
      <Form form={form} layout="vertical" className="site-form" style={{ marginTop: 10 }}>
        {section(<GlobalOutlined />, '基本信息')}
        <Row gutter={12}>
          <Col span={14}>
            <Form.Item name="name" label="网站名称" rules={[{ required: true, message: '请输入网站名称' }]}>
              <Input placeholder="请输入网站名称" />
            </Form.Item>
          </Col>
          <Col span={10}>
            <Form.Item label="监控类型">
              <Segmented
                block
                value={type}
                onChange={(t) => setType(t)}
                options={[{ label: '网站', value: 'http' }, { label: '端口', value: 'tcp' }, { label: 'Ping', value: 'ping' }]}
              />
            </Form.Item>
          </Col>
        </Row>
        <Form.Item
          name="target" label="网址 / 地址"
          extra={TARGET_HINT[type]}
          rules={[{ required: true, message: '请输入监控目标' }]}
        >
          <Input placeholder={TARGET_PLACEHOLDER[type]} />
        </Form.Item>

        {section(<SettingOutlined />, '检测设置')}
        <Row gutter={12}>
          <Col span={8}>
            <Form.Item name="interval" label="监控频率" rules={[{ required: true }]}>
              <Select showSearch optionFilterProp="label" options={intervalOptions} />
            </Form.Item>
          </Col>
          <Col span={8}>
            <Form.Item name="retries" label="判故障" rules={[{ required: true }]}>
              <InputNumber min={1} max={10} style={{ width: '100%' }} addonAfter="次失败" />
            </Form.Item>
          </Col>
          <Col span={8}>
            <Form.Item name="timeout" label="超时" rules={[{ required: true }]}>
              <InputNumber min={1} max={300} style={{ width: '100%' }} addonAfter="秒" />
            </Form.Item>
          </Col>
        </Row>

        {type === 'http' && (
          <>
            <div
              className="adv-toggle"
              onClick={() => setAdvanced((v) => !v)}
            >
              <DownOutlined style={{ fontSize: 10, transform: advanced ? 'rotate(180deg)' : 'none', transition: 'transform .15s' }} />
              高级选项（请求方法、状态码、关键词等）
            </div>
            {advanced && (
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
                    <Form.Item name="degraded_ms" label="缓慢阈值">
                      <InputNumber min={0} style={{ width: '100%' }} addonAfter="ms" />
                    </Form.Item>
                  </Col>
                </Row>
                <Row gutter={12}>
                  <Col span={14}>
                    <Form.Item name="keyword" label="响应关键词" extra="留空则不检查内容">
                      <Input placeholder='"code":0' />
                    </Form.Item>
                  </Col>
                  <Col span={10}>
                    <Form.Item name="invert" label="关键词含义" valuePropName="checked">
                      <Switch checkedChildren="出现即故障" unCheckedChildren="包含即正常" />
                    </Form.Item>
                  </Col>
                </Row>
                <Row gutter={12}>
                  <Col span={12}>
                    <Form.Item name="follow" label="跟随重定向" valuePropName="checked">
                      <Switch defaultChecked />
                    </Form.Item>
                  </Col>
                  <Col span={12}>
                    <Form.Item name="ignore_tls" label="忽略证书错误（自签）" valuePropName="checked">
                      <Switch />
                    </Form.Item>
                  </Col>
                </Row>
                <Form.Item name="headersText" label="自定义请求头" extra='每行一个 Key: Value'>
                  <Input.TextArea rows={2} placeholder="Authorization: Bearer xxx" />
                </Form.Item>
                <Form.Item name="body" label="请求体（POST / PUT 时发送）">
                  <Input.TextArea rows={2} placeholder='{"key": "value"}' />
                </Form.Item>
              </>
            )}
          </>
        )}

        {section(<BellOutlined />, '通知')}
        <Row gutter={12} align="middle">
          <Col span={10}>
            <Form.Item name="notify" label="异常提醒" valuePropName="checked" style={{ marginBottom: 4 }}>
              <Switch defaultChecked />
            </Form.Item>
          </Col>
          <Col span={14}>
            <span style={{ fontSize: 12, color: 'var(--text3)' }}>状态变化时弹桌面提醒、发 Webhook / 邮件</span>
          </Col>
        </Row>

        {testResult && (
          <Alert
            showIcon
            style={{ marginTop: 6 }}
            type={testResult.ok ? 'success' : 'error'}
            message={testResult.ok
              ? `检查通过 · ${testResult.status === 'degraded' ? '缓慢（可用）' : '正常'} · ${Math.round(testResult.latency_ms)}ms`
              : '检查失败'}
            description={testResult.message}
          />
        )}
      </Form>
    </Modal>
  );
}
