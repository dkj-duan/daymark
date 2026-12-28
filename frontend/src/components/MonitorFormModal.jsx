import React, { useEffect, useRef, useState } from 'react';
import { Modal, Form, Input, InputNumber, Select, AutoComplete, Switch, Segmented, Row, Col, Alert, Space, Button, App as AntApp } from 'antd';
import { DownOutlined, GlobalOutlined, SettingOutlined, ThunderboltOutlined, BellOutlined } from '@ant-design/icons';
import { api } from '../lib/api.js';
import { headersText, parseHeadersText } from '../lib/util.js';
import ProjectTagPicker, { fetchEntityProjectIds, saveEntityProjects } from './ProjectTagPicker.jsx';

const TARGET_HINT = {
  http: '请填写完整网址，例如 https://example.com。HTTPS 会自动检查证书并跟踪到期日。',
  api: '填写返回 JSON 的健康检查地址。建议使用只读接口，避免定时请求修改业务数据。',
  tcp: '主机:端口，如 db.local:5432',
  ping: '主机或 IP，如 1.1.1.1',
  domain: '域名，如 example.com（查 WHOIS 到期时间，不要带 http://）',
};
const TARGET_PLACEHOLDER = {
  api: 'https://example.com/health', http: 'https://example.com', tcp: '127.0.0.1:3306', ping: '1.1.1.1', domain: 'example.com',
};
const INTERVAL_OPTIONS = [
  { value: 30, label: '30 秒' },
  { value: 60, label: '1 分钟' },
  { value: 300, label: '5 分钟' },
  { value: 600, label: '10 分钟' },
  { value: 1800, label: '30 分钟' },
  { value: 3600, label: '1 小时' },
  { value: 21600, label: '6 小时' },
];
/* WHOIS 注册局会限流，域名默认 6 小时检查一次。 */
const DEFAULT_INTERVAL = { http: 60, api: 60, tcp: 60, ping: 60, domain: 21600 };

export default function MonitorFormModal({ open, editing, groups: groupsProp, onClose, onSaved }) {
  const { message } = AntApp.useApp();
  const [form] = Form.useForm();
  const [type, setType] = useState('http');
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState(null);
  const [saving, setSaving] = useState(false);
  const [fetchedGroups, setFetchedGroups] = useState([]);
  const [projectIds, setProjectIds] = useState([]);
  const isHttp = type === 'http' || type === 'api';
  const tls = Form.useWatch('tls', form);
  const groupOptions = (Array.isArray(groupsProp) ? groupsProp : fetchedGroups).map((g) => ({ value: g, label: g }));

  useEffect(() => {
    if (!open || Array.isArray(groupsProp)) return;
    let alive = true;
    api('GET', '/api/monitors')
      .then((d) => {
        if (!alive) return;
        const set = new Set();
        (d.monitors || []).forEach((m) => {
          const g = String(m?.config?.group || '').trim();
          if (g) set.add(g);
        });
        setFetchedGroups(Array.from(set).sort());
      })
      .catch(() => { if (alive) setFetchedGroups([]); });
    return () => { alive = false; };
  }, [open, groupsProp]);
  const testVersion = useRef(0);
  const resetTest = () => {
    testVersion.current++;
    setTestResult(null);
    setTesting(false);
  };
  const intervalValue = Form.useWatch('interval', form);
  const intervals = INTERVAL_OPTIONS.filter(o => type !== 'domain' || o.value >= 300);
  const intervalOptions = intervalValue && !intervals.some(o => o.value === intervalValue)
    ? [{ value: intervalValue, label: `${intervalValue} 秒` }, ...intervals] : intervals;

  /* HTTP 高级选项默认折叠；编辑时若已有非默认配置则自动展开 */
  const hasAdvanced = (c) => !!(c.keyword || c.headersText || c.body || c.renew_cmd
    || c.invert_keyword || c.ignore_tls || c.follow_redirects === false
    || (c.warn_days && c.warn_days !== 30)
    || (c.method && c.method !== 'GET') || (c.expected && c.expected !== '200-299'));
  const [advanced, setAdvanced] = useState(false);

  /* 只在「打开弹窗」或「换了一个监控」时初始化一次表单。
     详情页每 5 秒轮询会把 editing 换成新对象，若直接依赖 editing 初始化，
     用户展开的高级选项会被 hasAdvanced() 折叠回去，正在输入的内容也会被
     setFieldsValue 用旧值覆盖——这是"填到一半忽然弹回"的根因。 */
  const initKey = useRef(null);
  useEffect(() => {
    if (!open) {
      initKey.current = null;
      return;
    }
    const key = editing?.id == null ? 'new' : `id:${editing.id}`;
    if (initKey.current === key) return;
    initKey.current = key;
    const c = editing?.config ?? {};
    const initType = c.json_check ? 'api' : (editing?.type ?? 'http');
    form.setFieldsValue({
      name: editing?.name,
      group: c.group || '',
      target: editing?.target,
      interval: c.interval ?? DEFAULT_INTERVAL[initType] ?? 60,
      retries: c.retries ?? 2,
      retry_interval: c.retry_interval ?? 0,
      json_path: c.json_path,
      json_expected: c.json_expected,
      tls: c.tls ?? false,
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
      warn_days: c.warn_days ?? 30,
      renew_cmd: c.renew_cmd,
      notify: editing ? editing.notify : true,
    });
    setType(initType);
    resetTest();
    setAdvanced(hasAdvanced({ ...c, headersText: headersText(c.headers) }));
    if (editing?.id) {
      fetchEntityProjectIds('monitor', editing.id).then(setProjectIds).catch(() => setProjectIds([]));
    } else {
      setProjectIds([]);
    }
  }, [open, editing, form]);

  /* 新建时切类型顺手换默认频率：域名 6 小时一次，别的 1 分钟 */
  const changeType = (t) => {
    setType(t);
    if (t === 'domain' || type === 'domain') form.setFieldsValue({ interval: DEFAULT_INTERVAL[t] });
    if (t === 'api' && form.getFieldValue('method') === 'HEAD') form.setFieldValue('method', 'GET');
    resetTest();
  };

  const buildPayload = (v) => ({
    name: v.name?.trim(),
    type: isHttp ? 'http' : type,
    target: v.target?.trim(),
    notify: v.notify,
    config: {
      interval: v.interval, retries: v.retries, timeout: v.timeout,
      retry_interval: v.retry_interval, degraded_ms: v.degraded_ms, warn_days: v.warn_days,
      group: v.group?.trim() || '',
      ...(type === 'tcp' ? { tls: v.tls } : {}),
      ...(type === 'api' ? {
        json_check: true, json_path: v.json_path?.trim(), json_expected: v.json_expected?.trim(),
      } : {}),
      ...(isHttp ? {
        method: v.method, expected: v.expected?.trim(),
        keyword: v.keyword?.trim(), invert_keyword: v.invert,
        follow_redirects: v.follow, ignore_tls: v.ignore_tls,
        headers: parseHeadersText(v.headersText), body: v.body,
        renew_cmd: v.renew_cmd?.trim() || '',
      } : {}),
    },
  });

  const doTest = async () => {
    let v;
    try { await form.validateFields(); v = form.getFieldsValue(true); } catch { return; }
    const version = ++testVersion.current;
    setTesting(true);
    setTestResult(null);
    try {
      const r = await api('POST', '/api/test', buildPayload(v));
      if (version === testVersion.current) setTestResult(r);
    } catch (e) {
      if (version === testVersion.current) message.error(e.message);
    } finally {
      if (version === testVersion.current) setTesting(false);
    }
  };

  const doSave = async () => {
    let v;
    try { await form.validateFields(); v = form.getFieldsValue(true); } catch { return; }
    setSaving(true);
    try {
      const payload = buildPayload(v);
      let savedId = editing?.id;
      if (editing) {
        await api('PUT', `/api/monitors/${editing.id}`, payload);
      } else {
        const created = await api('POST', '/api/monitors', payload);
        savedId = created?.monitor?.id;
      }
      if (savedId) {
        await saveEntityProjects('monitor', savedId, projectIds).catch(() => {});
      }
      message.success(editing ? '已保存' : '监控已添加');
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
          {editing ? '编辑监控' : '添加监控'}
        </span>
      }
      onCancel={onClose}
      width={680}
      /* 表单体限高内部滚动：高级选项全展开也不超出视口（之前展开后续期命令被顶出屏幕） */
      styles={{ body: { maxHeight: 'calc(100vh - 240px)', overflowY: 'auto', paddingRight: 6 } }}
      footer={<>
        {testResult && <Alert showIcon style={{ marginBottom: 10, textAlign: 'left' }}
          type={testResult.ok ? testResult.status === 'degraded' ? 'warning' : 'success' : 'error'}
          message={testResult.message} />}
        <Space style={{ justifyContent: 'space-between', width: '100%' }}>
          <Button icon={<ThunderboltOutlined />} onClick={doTest} loading={testing}>测试一下</Button>
          <Space>
            <Button onClick={onClose}>取消</Button>
            <Button type="primary" onClick={doSave} loading={saving}>{editing ? '保存' : '添加'}</Button>
          </Space>
        </Space>
      </>}
    >
      <Form form={form} onValuesChange={resetTest} layout="vertical" className="site-form" style={{ marginTop: 10 }}>
        {section(<GlobalOutlined />, '基本信息')}
        <Row gutter={12}>
          <Col span={10}>
            <Form.Item name="name" label="监控名称" rules={[{ required: true, message: '请输入监控名称' }]}>
              <Input placeholder="请输入监控名称" />
            </Form.Item>
          </Col>
          <Col span={14}>
            <Form.Item label="监控类型">
              <Segmented
                block
                value={type}
                onChange={changeType}
                options={[
                  { label: '网页', value: 'http' },
                  { label: '接口', value: 'api' },
                  { label: '端口', value: 'tcp' },
                  { label: 'Ping', value: 'ping' },
                  { label: '域名', value: 'domain' },
                ]}
              />
            </Form.Item>
          </Col>
        </Row>
        <Row gutter={12}>
          <Col span={24}>
            <Form.Item
              name="target" label={isHttp ? '请求地址' : type === 'tcp' ? '主机与端口' : '监控目标'}
              extra={TARGET_HINT[type]}
              rules={[{ required: true, message: '请输入监控目标' }]}
            >
              <Input placeholder={TARGET_PLACEHOLDER[type]} />
            </Form.Item>
          </Col>
        </Row>
        <Row gutter={12}>
          <Col span={12}>
            <Form.Item name="group" label="分组（可选）" extra="下拉选择或直接新建分组">
              <AutoComplete
                allowClear
                placeholder="选择或输入分组"
                suffixIcon={<DownOutlined style={{ fontSize: 11, color: 'var(--text3)' }} />}
                options={groupOptions}
                filterOption={(input, option) => {
                  const q = String(input || '').trim().toLowerCase();
                  if (!q || groupOptions.some((o) => o.value.toLowerCase() === q)) return true;
                  return String(option?.value || '').toLowerCase().includes(q);
                }}
                style={{ width: '100%' }}
              />
            </Form.Item>
          </Col>
          <Col span={12}>
            <Form.Item label="所属项目（可选）" extra="关联后可在「项目视图」一站查看状态">
              <ProjectTagPicker kind="monitor" mode="select" size="middle" value={projectIds} onChange={setProjectIds} />
            </Form.Item>
          </Col>
        </Row>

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
            <Form.Item
              name="timeout" label="超时" rules={[{ required: true }]}
              extra={type === 'domain' ? 'WHOIS 查询较慢，建议 8 秒以上' : undefined}
            >
              <InputNumber min={1} max={300} style={{ width: '100%' }} addonAfter="秒" />
            </Form.Item>
          </Col>
        </Row>

        {type !== 'domain' && (
          <Row gutter={12}>
            <Col span={12}>
              <Form.Item name="degraded_ms" label="缓慢阈值" extra="设为 0 关闭缓慢判定">
                <InputNumber min={0} max={600000} style={{ width: '100%' }} addonAfter="ms" />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="retry_interval" label="失败复查" extra="仅在判定故障前加快检查">
                <Select options={[
                  { value: 0, label: '按正常频率' },
                  ...[5, 10, 15, 30].filter(v => v < intervalValue || v === editing?.config?.retry_interval)
                    .map(value => ({ value, label: value + ' 秒后' })),
                ]} />
              </Form.Item>
            </Col>
          </Row>
        )}
        {type === 'tcp' && (
          <Form.Item name="tls" label="端口检查方式"
            getValueProps={value => ({ value: value ? 'tls' : 'tcp' })} normalize={value => value === 'tls'}
            extra={tls ? '检查 TLS 握手、证书信任链、主机名及有效期。适用于直接提供 TLS 的端口，请使用证书对应的主机名。' : '只验证能否建立 TCP 连接，不验证应用层响应。'}>
            <Segmented block options={[{ value: 'tcp', label: 'TCP 连接' }, { value: 'tls', label: 'TCP + TLS 证书' }]} />
          </Form.Item>
        )}
        {(type === 'domain' || (type === 'tcp' && tls)) && (
          <Form.Item
            name="warn_days" label="到期提醒"
            extra="距离到期还剩这么多天时开始提醒（桌面通知 / Webhook / 邮件）"
          >
            <InputNumber min={1} max={365} style={{ width: '100%' }} addonAfter="天前" />
          </Form.Item>
        )}

        {isHttp && (
          <>
            <Row gutter={12}>
              <Col span={12}>
                <Form.Item name="method" label="请求方法">
                  <Select options={['GET', 'HEAD', 'POST', 'PUT', 'DELETE', 'OPTIONS']
                    .filter(m => type !== 'api' || m !== 'HEAD').map(value => ({ value, label: value }))} />
                </Form.Item>
              </Col>
              <Col span={12}>
                <Form.Item name="expected" label="期望状态码">
                  <Input placeholder="200-299,301" />
                </Form.Item>
              </Col>
            </Row>
            {type === 'api' && (
              <Row gutter={12}>
                <Col span={12}>
                  <Form.Item name="json_path" label="JSON 字段路径" extra="两项留空时仅校验 JSON 格式">
                    <Input placeholder="data.status 或 items.0.ready" maxLength={256} />
                  </Form.Item>
                </Col>
                <Col span={12}>
                  <Form.Item name="json_expected" label="字段应等于" extra="字符串需带双引号，严格区分类型">
                    <Input placeholder='例如 "ok"、true 或 0' />
                  </Form.Item>
                </Col>
              </Row>
            )}
            <div
              className="adv-toggle"
              onClick={() => setAdvanced((v) => !v)}
            >
              <DownOutlined style={{ fontSize: 10, transform: advanced ? 'rotate(180deg)' : 'none', transition: 'transform .15s' }} />
              高级选项（请求头、请求体、关键词与证书）
            </div>
            {advanced && (
              <>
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
                  <Col span={8}>
                    <Form.Item name="follow" label="跟随重定向" valuePropName="checked">
                      <Switch defaultChecked />
                    </Form.Item>
                  </Col>
                  <Col span={8}>
                    <Form.Item name="ignore_tls" label="忽略证书错误" valuePropName="checked"
                      extra="开启后停用证书监测">
                      <Switch />
                    </Form.Item>
                  </Col>
                  <Col span={8}>
                    <Form.Item name="warn_days" label="证书到期提醒">
                      <InputNumber min={1} max={365} style={{ width: '100%' }} addonAfter="天前" />
                    </Form.Item>
                  </Col>
                </Row>
                <Form.Item name="headersText" label="自定义请求头" extra='每行一个 Key: Value'>
                  <Input.TextArea rows={2} placeholder="Authorization: Bearer xxx" />
                </Form.Item>
                <Form.Item name="body" label="请求体（POST / PUT 时发送）">
                  <Input.TextArea rows={2} placeholder='{"key": "value"}' />
                </Form.Item>
                <Form.Item
                  name="renew_cmd" label="本机手动续期命令（可选）"
                  extra='仅在运行日迹的机器手动执行，请勿填写密码。远程 Linux 请使用「证书与域名」中的自动续签指引。'
                >
                  <Input placeholder="远程服务器请留空" />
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

      </Form>
    </Modal>
  );
}
