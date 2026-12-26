import React, { useRef, useState } from 'react';
import { Alert, DatePicker, Form, Input, Modal, Select } from 'antd';
import { api } from '../../lib/api.js';
import { workspaceApi } from './projectWorkspace.js';

const priorities = [
  { value: 0, label: '低' },
  { value: 1, label: '中' },
  { value: 2, label: '高' },
];

export default function ProjectEntryDialog({ project, kind, onClose, onCreated }) {
  const [form] = Form.useForm();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const submitting = useRef(false);
  const isTodo = kind === 'todo';
  const label = isTodo ? '待办' : '笔记';

  const submit = async ({ title, content, due, priority }) => {
    if (submitting.current) return;
    submitting.current = true;
    setSaving(true);
    setError('');
    try {
      const fields = isTodo ? { notes: content || '', due_at: due?.valueOf() ?? null, priority }
        : { body: content || '' };
      const result = await api('POST', `${workspaceApi(project.id)}/items`, { kind, title: title.trim(), ...fields });
      onCreated(result.item);
    } catch (e) {
      setError(e.message || '新建失败');
    } finally {
      submitting.current = false;
      setSaving(false);
    }
  };

  return <Modal open centered width={480} title={`新建${label}`} okText="新建并关联" cancelText="取消"
    onOk={() => form.submit()} onCancel={saving ? undefined : onClose} confirmLoading={saving}
    maskClosable={false} keyboard={!saving} closable={!saving} cancelButtonProps={{ disabled: saving }}>
    <p className="pw-entry-project">关联到 <strong>{project.name}</strong></p>
    {error && <Alert type="error" showIcon message={error} />}
    <Form form={form} layout="vertical" disabled={saving} initialValues={{ priority: 1 }} onFinish={submit}>
      <Form.Item label="标题" name="title" rules={[{ required: true, whitespace: true, message: '请输入标题' }]}>
        <Input maxLength={200} autoFocus />
      </Form.Item>
      {isTodo && <div className="pw-entry-fields">
        <Form.Item label="截止日期" name="due">
          <DatePicker showTime={{ format: 'HH:mm' }} format="YYYY-MM-DD HH:mm" />
        </Form.Item>
        <Form.Item label="优先级" name="priority"><Select options={priorities} /></Form.Item>
      </div>}
      <Form.Item label={isTodo ? '备注' : '正文（Markdown）'} name="content">
        <Input.TextArea rows={isTodo ? 3 : 6} maxLength={isTodo ? 2000 : 64000} />
      </Form.Item>
    </Form>
  </Modal>;
}
