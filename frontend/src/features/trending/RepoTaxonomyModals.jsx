import React, { useEffect, useState } from 'react';
import {
  Alert, App as AntApp, Button, DatePicker, Empty, Form, Input, Modal, Progress, Select, Space, Tabs, Tag,
} from 'antd';
import { DeleteOutlined, EditOutlined, PlusOutlined, CheckSquareOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';
import { useRepo, useRepoData } from './repoWorkspace.js';

const PRESET_COLORS = ['0969da', '1a7f37', 'cf222e', 'bf8700', '8250df', 'bf3989', '0e8a16', '57606a'];

function LabelsTab() {
  const { action, writable } = useRepo();
  const { message, modal } = AntApp.useApp();
  const labels = useRepoData('labels', { detail: 1 });
  const [form] = Form.useForm();
  const [editing, setEditing] = useState(null); // null | 'new' | labelObj
  const [busy, setBusy] = useState(false);

  const openNew = () => {
    setEditing('new');
    form.setFieldsValue({ label_name: '', color: '0969da', description: '' });
  };
  const openEdit = (lb) => {
    setEditing(lb);
    form.setFieldsValue({ label_name: lb.name, color: lb.color, description: lb.description || '' });
  };

  const submit = async (values) => {
    setBusy(true);
    try {
      const color = String(values.color || '0969da').replace(/^#/, '');
      if (editing === 'new') {
        await action('label-create', { label_name: values.label_name, color, description: values.description || '' });
        message.success('标签已创建');
      } else {
        await action('label-update', {
          current_name: editing.name, label_name: values.label_name, color, description: values.description || '',
        });
        message.success('标签已更新');
      }
      setEditing(null);
      labels.reload();
    } catch (e) {
      message.error(e.message || '保存标签失败');
    } finally {
      setBusy(false);
    }
  };

  const remove = (lb) => modal.confirm({
    title: `删除标签「${lb.name}」？`,
    okText: '删除', okButtonProps: { danger: true }, cancelText: '取消',
    onOk: async () => {
      try {
        await action('label-delete', { current_name: lb.name });
        message.success('标签已删除');
        labels.reload();
      } catch (e) {
        message.error(e.message || '删除失败');
        throw e;
      }
    },
  });

  const list = labels.data?.items || [];
  return (
    <div className="repo-work-stack">
      {writable && !editing && (
        <Button size="small" type="primary" icon={<PlusOutlined />} className="repo-work-align-start" onClick={openNew}>
          新建标签
        </Button>
      )}
      {editing && (
        <Form form={form} layout="vertical" onFinish={submit} className="repo-work-box">
          <div className="repo-work-form-grid">
            <Form.Item name="label_name" label="标签名" rules={[{ required: true, whitespace: true, message: '请输入标签名' }]}>
              <Input maxLength={50} />
            </Form.Item>
            <Form.Item name="color" label="颜色 (6 位 HEX)" rules={[{ required: true, pattern: /^#?[0-9a-fA-F]{6}$/, message: '如 0969da' }]}>
              <Input maxLength={7} />
            </Form.Item>
          </div>
          <div className="repo-work-color-dots">
            {PRESET_COLORS.map((c) => (
              <button type="button" key={c} className="repo-work-color-dot" style={{ background: `#${c}` }}
                aria-label={`选择颜色 #${c}`} onClick={() => form.setFieldValue('color', c)} />
            ))}
          </div>
          <Form.Item name="description" label="说明"><Input maxLength={100} /></Form.Item>
          <Space>
            <Button size="small" type="primary" htmlType="submit" loading={busy}>保存</Button>
            <Button size="small" onClick={() => setEditing(null)}>取消</Button>
          </Space>
        </Form>
      )}
      <div className="repo-work-list">
        {list.length ? list.map((lb) => (
          <div className="repo-work-link-row is-static" key={lb.name}>
            <span className="repo-work-record-main">
              <Space size={6}>
                <Tag color={`#${lb.color}`} style={{ margin: 0 }}>{lb.name}</Tag>
                {lb.description && <span className="repo-work-muted">{lb.description}</span>}
              </Space>
            </span>
            {writable && (
              <Space size={2}>
                <Button size="small" type="text" icon={<EditOutlined />} onClick={() => openEdit(lb)} />
                <Button size="small" type="text" danger icon={<DeleteOutlined />} onClick={() => remove(lb)} />
              </Space>
            )}
          </div>
        )) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无标签" />}
      </div>
    </div>
  );
}

function MilestonesTab() {
  const { action, writable } = useRepo();
  const { message, modal } = AntApp.useApp();
  const milestones = useRepoData('milestones', { state: 'all' });
  const [form] = Form.useForm();
  const [editing, setEditing] = useState(null);
  const [busy, setBusy] = useState(false);

  const openNew = () => {
    setEditing('new');
    form.setFieldsValue({ title: '', description: '', due_on: null });
  };
  const openEdit = (m) => {
    setEditing(m);
    form.setFieldsValue({
      title: m.title, description: m.description || '',
      due_on: m.due_on ? dayjs(m.due_on) : null,
    });
  };

  const submit = async (values) => {
    setBusy(true);
    try {
      const due = values.due_on ? values.due_on.format('YYYY-MM-DD') : '';
      if (editing === 'new') {
        await action('milestone-create', { title: values.title, description: values.description || '', due_on: due });
        message.success('里程碑已创建');
      } else {
        await action('milestone-update', {
          number: editing.number, title: values.title, description: values.description || '', due_on: due,
        });
        message.success('里程碑已更新');
      }
      setEditing(null);
      milestones.reload();
    } catch (e) {
      message.error(e.message || '保存里程碑失败');
    } finally {
      setBusy(false);
    }
  };

  const toggleState = async (m) => {
    try {
      await action('milestone-update', { number: m.number, state: m.state === 'open' ? 'closed' : 'open' });
      milestones.reload();
    } catch (e) {
      message.error(e.message || '状态修改失败');
    }
  };

  const remove = (m) => modal.confirm({
    title: `删除里程碑「${m.title}」？`,
    okText: '删除', okButtonProps: { danger: true }, cancelText: '取消',
    onOk: async () => {
      try {
        await action('milestone-delete', { number: m.number });
        message.success('里程碑已删除');
        milestones.reload();
      } catch (e) {
        message.error(e.message || '删除失败');
        throw e;
      }
    },
  });

  const list = milestones.data?.items || [];
  return (
    <div className="repo-work-stack">
      {writable && !editing && (
        <Button size="small" type="primary" icon={<PlusOutlined />} className="repo-work-align-start" onClick={openNew}>
          新建里程碑
        </Button>
      )}
      {editing && (
        <Form form={form} layout="vertical" onFinish={submit} className="repo-work-box">
          <div className="repo-work-form-grid">
            <Form.Item name="title" label="标题" rules={[{ required: true, whitespace: true, message: '请输入标题' }]}>
              <Input maxLength={200} />
            </Form.Item>
            <Form.Item name="due_on" label="截止日期">
              <DatePicker style={{ width: '100%' }} />
            </Form.Item>
          </div>
          <Form.Item name="description" label="说明"><Input.TextArea rows={2} maxLength={2000} /></Form.Item>
          <Space>
            <Button size="small" type="primary" htmlType="submit" loading={busy}>保存</Button>
            <Button size="small" onClick={() => setEditing(null)}>取消</Button>
          </Space>
        </Form>
      )}
      <div className="repo-work-list">
        {list.length ? list.map((m) => {
          const total = m.open_issues + m.closed_issues;
          const pct = total > 0 ? Math.round((m.closed_issues / total) * 100) : 0;
          return (
            <div className="repo-work-box" key={m.number} style={{ border: 0, borderRadius: 0 }}>
              <div className="repo-work-box-head">
                <Space size={6}>
                  <strong>{m.title}</strong>
                  <Tag color={m.state === 'open' ? 'green' : undefined}>{m.state === 'open' ? '进行中' : '已关闭'}</Tag>
                  {m.due_on && <span className="repo-work-muted">截止 {dayjs(m.due_on).format('YYYY-MM-DD')}</span>}
                </Space>
                {writable && (
                  <Space size={2}>
                    <Button size="small" type="text" onClick={() => toggleState(m)}>{m.state === 'open' ? '关闭' : '重开'}</Button>
                    <Button size="small" type="text" icon={<EditOutlined />} onClick={() => openEdit(m)} />
                    <Button size="small" type="text" danger icon={<DeleteOutlined />} onClick={() => remove(m)} />
                  </Space>
                )}
              </div>
              {m.description && <p className="repo-work-muted" style={{ margin: '4px 0 6px' }}>{m.description}</p>}
              <Progress percent={pct} size="small" format={() => `${m.closed_issues}/${total}`} />
            </div>
          );
        }) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无里程碑" />}
      </div>
    </div>
  );
}

export function TaxonomyModal({ open, initialTab = 'labels', onClose }) {
  return (
    <Modal open={open} title="标签与里程碑管理" footer={null} width={640} onCancel={onClose} destroyOnClose>
      <Tabs defaultActiveKey={initialTab} items={[
        { key: 'labels', label: '标签 (Labels)', children: <LabelsTab /> },
        { key: 'milestones', label: '里程碑 (Milestones)', children: <MilestonesTab /> },
      ]} />
    </Modal>
  );
}

export function TodoToIssueModal({ open, onClose, onCreated }) {
  const { action } = useRepo();
  const { message } = AntApp.useApp();
  const [todos, setTodos] = useState([]);
  const [loading, setLoading] = useState(false);
  const [todoId, setTodoId] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');

  useEffect(() => {
    if (!open) return;
    setLoading(true);
    setErr('');
    setTodoId(null);
    api('GET', '/api/todos?view=all&page=1&page_size=50').then(
      (res) => setTodos((res.items || []).filter((t) => !t.done)),
      (e) => setErr(e.message || '读取待办失败'),
    ).finally(() => setLoading(false));
  }, [open]);

  const submit = async () => {
    if (!todoId || busy) return;
    setBusy(true);
    setErr('');
    try {
      const issue = await action('todo-to-issue', { todo_id: todoId });
      message.success(`已推送为 Issue #${issue.number}，并已把链接写回待办`);
      onCreated(issue);
    } catch (e) {
      setErr(e.message || '推送失败');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open={open} title={<span><CheckSquareOutlined style={{ marginRight: 6 }} />从日迹待办推送为 Issue</span>}
      okText="创建 Issue" cancelText="取消" confirmLoading={busy}
      okButtonProps={{ disabled: !todoId }} onCancel={onClose} onOk={submit}>
      <div className="repo-work-stack">
        {err && <Alert type="error" showIcon message={err} />}
        <Select
          showSearch
          optionFilterProp="label"
          loading={loading}
          placeholder="搜索并选择未完成的待办"
          value={todoId || undefined}
          onChange={setTodoId}
          options={todos.map((t) => ({ value: t.id, label: t.title }))}
        />
        <span className="repo-work-muted">创建后会自动将 GitHub Issue 链接追加到原待办备注中。</span>
      </div>
    </Modal>
  );
}
