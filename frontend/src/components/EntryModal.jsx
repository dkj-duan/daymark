import React, { useEffect, useState } from 'react';
import { App as AntApp, Button, Checkbox, DatePicker, Input, Modal, Select, Space } from 'antd';
import dayjs from 'dayjs';
import { api } from '../lib/api.js';

const PRESET_TAGS = ['开发', '需求', 'bug', '优化', '其他'];
const MAX = 2000;

/* 新增 / 编辑日报弹窗。state: null | {entry?} （entry 存在为编辑） */
export default function EntryModal({ state, onClose, onSaved }) {
  const { message } = AntApp.useApp();
  const editing = !!state?.entry;
  const [day, setDay] = useState(dayjs());
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [tags, setTags] = useState([]);
  const [alsoGen, setAlsoGen] = useState(false);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!state) return;
    const e = state.entry;
    setDay(e ? dayjs(e.day) : dayjs());
    setTitle(e ? (e.title || '') : '');
    setContent(e ? (e.content || '') : '');
    setTags(e ? (e.tags ? e.tags.split(',').filter(Boolean) : []) : []);
    setAlsoGen(false);
  }, [state]);

  if (!state) return null;

  const save = async () => {
    if (!content.trim()) { message.warning('请填写工作内容'); return; }
    setSaving(true);
    try {
      const body = {
        day: day.format('YYYY-MM-DD'), title: title.trim(),
        content: content.trim(), tags,
      };
      if (editing) {
        await api('PUT', `/api/report/entries/${state.entry.id}`, body);
        message.success('日报已更新');
      } else {
        await api('POST', '/api/report/entries', body);
        message.success('日报已保存');
        if (alsoGen) {
          await api('POST', '/api/report/generate', { kind: 'daily', period: body.day });
          message.success('已同时生成今日日报总结');
        }
      }
      onSaved?.();
      onClose();
    } catch (e) { message.error(e.message); }
    setSaving(false);
  };

  return (
    <Modal
      open={!!state} onCancel={onClose} width={620}
      title={editing ? '编辑日报' : '新增日报'}
      footer={
        <Space>
          <Button onClick={onClose}>取消</Button>
          <Button type="primary" onClick={save} loading={saving}>保存</Button>
        </Space>
      }
    >
      <Space direction="vertical" size={14} style={{ width: '100%', marginTop: 8 }}>
        <Space size={14} style={{ width: '100%' }}>
          <Space size={8}>
            <span style={{ color: 'var(--red)' }}>*</span>
            <span style={{ fontSize: 13 }}>日期</span>
          </Space>
          <DatePicker allowClear={false} value={day} onChange={setDay} format="YYYY年MM月DD日 dddd" />
        </Space>
        <Space size={8} style={{ width: '100%' }}>
          <span style={{ color: 'var(--red)' }}>*</span>
          <span style={{ fontSize: 13 }}>主题</span>
          <Input
            style={{ flex: 1 }} placeholder="今天的工作主题：例如：功能开发、问题修复等"
            value={title} onChange={(e) => setTitle(e.target.value)} maxLength={100}
          />
        </Space>
        <div>
          <Space size={8} style={{ marginBottom: 8 }}>
            <span style={{ color: 'var(--red)' }}>*</span>
            <span style={{ fontSize: 13 }}>工作内容</span>
          </Space>
          <Input.TextArea
            rows={6} showCount={{ show: ({ count }) => `${count}/${MAX}` }} maxLength={MAX}
            placeholder="请详细描述今日的工作内容、任务进展、遇到的问题等..."
            value={content} onChange={(e) => setContent(e.target.value)}
          />
        </div>
        <Space size={8} style={{ width: '100%' }} wrap>
          <span style={{ fontSize: 13, marginLeft: 12 }}>相关标签</span>
          <Select
            mode="tags" style={{ flex: 1, minWidth: 300 }} placeholder="选择或输入标签"
            value={tags} onChange={setTags}
            options={PRESET_TAGS.map((t) => ({ value: t, label: `#${t}` }))}
            tokenSeparators={[',']}
          />
        </Space>
        {!editing && (
          <Checkbox checked={alsoGen} onChange={(e) => setAlsoGen(e.target.checked)}>
            同时生成日报总结
          </Checkbox>
        )}
      </Space>
    </Modal>
  );
}
