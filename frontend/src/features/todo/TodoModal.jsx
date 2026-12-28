/* 新建 / 完整编辑待办弹窗 */
import React, { useEffect, useState } from 'react';
import { Button, Checkbox, DatePicker, Input, Modal, Segmented, Select } from 'antd';
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { defaultDue, duePresets, parseSubtasks } from './todoHelpers.js';
import ProjectTagPicker, { fetchEntityProjectIds } from '../../components/ProjectTagPicker.jsx';

export default function TodoModal({ open, editing, tags, onOk, onCancel }) {
  const [title, setTitle] = useState('');
  const [notes, setNotes] = useState('');
  const [priority, setPriority] = useState(1);
  const [due, setDue] = useState(null);
  const [remind, setRemind] = useState(null);
  const [remindAuto, setRemindAuto] = useState(true);
  const [repeat, setRepeat] = useState('');
  const [tagList, setTagList] = useState([]);
  const [projectIds, setProjectIds] = useState([]);
  const [subs, setSubs] = useState([]);
  const [subInput, setSubInput] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open) return;
    if (editing) {
      setTitle(editing.title || '');
      setNotes(editing.notes || '');
      setPriority(editing.priority ?? 1);
      const du = editing.due_at ? dayjs(editing.due_at) : null;
      const rd = editing.remind_at ? dayjs(editing.remind_at) : null;
      setDue(du);
      setRemind(rd);
      setRemindAuto(
        (rd && du && du.diff(rd) === 2 * 60 * 60 * 1000)
        || (!rd && !du),
      );
      setRepeat(editing.repeat || '');
      setTagList((editing.tags || '').split(',').filter(Boolean));
      setSubs(parseSubtasks(editing));
      fetchEntityProjectIds('todo', editing.id).then(setProjectIds).catch(() => setProjectIds([]));
    } else {
      setTitle(''); setNotes(''); setPriority(1);
      setDue(defaultDue()); setRemind(null); setRemindAuto(true);
      setRepeat(''); setTagList([]); setProjectIds([]); setSubs([]);
    }
    setSubInput('');
  }, [open, editing]);

  const remindVal = remindAuto && due ? due.subtract(2, 'hour') : remind;

  const addSub = () => {
    const v = subInput.trim();
    if (!v) return;
    setSubs((prev) => [...prev, { id: Date.now() + Math.random(), title: v, done: false }]);
    setSubInput('');
  };

  const ok = async () => {
    if (!title.trim()) return;
    setSaving(true);
    try {
      await onOk({
        title: title.trim(),
        notes: notes.trim(),
        priority,
        due_at: due ? due.valueOf() : null,
        remind_at: remindVal ? remindVal.valueOf() : null,
        repeat,
        tags: tagList.join(','),
        subtasks: subs,
        project_ids: projectIds,
      });
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open={open}
      title={editing ? '编辑待办' : '新建待办'}
      width={560}
      okText={editing ? '保存' : '创建'}
      cancelText="取消"
      confirmLoading={saving}
      okButtonProps={{ disabled: !title.trim() }}
      onOk={ok}
      onCancel={onCancel}
      destroyOnClose
    >
      <div className="todo-form">
        <Input
          autoFocus
          placeholder="要做什么？"
          value={title}
          maxLength={200}
          onChange={(e) => setTitle(e.target.value)}
          onPressEnter={ok}
        />
        <Input.TextArea
          placeholder="备注（可留空）"
          value={notes}
          maxLength={2000}
          autoSize={{ minRows: 2, maxRows: 5 }}
          onChange={(e) => setNotes(e.target.value)}
        />
        <div className="todo-form-grid">
          <div className="todo-form-item">
            <label>优先级</label>
            <Segmented
              value={priority}
              onChange={(v) => setPriority(v)}
              options={[{ label: '低', value: 0 }, { label: '中', value: 1 }, { label: '高', value: 2 }]}
            />
          </div>
          <div className="todo-form-item">
            <label>重复</label>
            <Segmented
              block
              value={repeat}
              onChange={setRepeat}
              options={[
                { value: '', label: '不重复' },
                { value: 'daily', label: '每天' },
                { value: 'weekly', label: '每周' },
                { value: 'weekdays', label: '工作日' },
                { value: 'monthly', label: '每月' },
              ]}
            />
          </div>
        </div>
        <div className="todo-form-item">
          <label>截止时间</label>
          <DatePicker
            showTime={{ format: 'HH:mm', minuteStep: 15 }}
            format="YYYY-MM-DD HH:mm"
            value={due}
            onChange={setDue}
            style={{ width: '100%' }}
            placeholder="不定时"
          />
          <div className="td-chips" role="group" aria-label="快捷截止时间">
            {duePresets().map((p) => (
              <button
                key={p.key}
                type="button"
                className={`td-chip${due && due.isSame(p.v, 'minute') ? ' on' : ''}`}
                onClick={() => setDue(p.v)}
              >
                {p.label}
              </button>
            ))}
            <button
              type="button"
              className={`td-chip${!due ? ' on' : ''}`}
              onClick={() => { setDue(null); setRemind(null); }}
            >
              不定时
            </button>
          </div>
        </div>
        <div className="todo-form-item">
          <label>提醒时间{remindAuto && due && <span className="td-chip-hint"> · 自动跟随截止</span>}</label>
          <DatePicker
            showTime={{ format: 'HH:mm', minuteStep: 15 }}
            format="YYYY-MM-DD HH:mm"
            value={remindVal}
            onChange={(d) => { setRemindAuto(false); setRemind(d); }}
            style={{ width: '100%' }}
            placeholder="不提醒"
          />
          <div className="td-chips" role="group" aria-label="快捷提醒时间">
            <button
              type="button"
              className={`td-chip${remindAuto && due ? ' on' : ''}`}
              disabled={!due}
              onClick={() => setRemindAuto(true)}
            >
              提前 2 小时
            </button>
            <button
              type="button"
              className={`td-chip${!remindAuto && remindVal && due && remindVal.isSame(due.subtract(1, 'hour'), 'minute') ? ' on' : ''}`}
              disabled={!due}
              onClick={() => { setRemindAuto(false); setRemind(due.subtract(1, 'hour')); }}
            >
              提前 1 小时
            </button>
            <button
              type="button"
              className={`td-chip${!remindAuto && remindVal && due && remindVal.isSame(due.subtract(30, 'minute'), 'minute') ? ' on' : ''}`}
              disabled={!due}
              onClick={() => { setRemindAuto(false); setRemind(due.subtract(30, 'minute')); }}
            >
              提前 30 分
            </button>
            <button
              type="button"
              className={`td-chip${!remindAuto && !remindVal ? ' on' : ''}`}
              onClick={() => { setRemindAuto(false); setRemind(null); }}
            >
              不提醒
            </button>
          </div>
        </div>
        <div className="todo-form-item">
          <label>所属项目</label>
          <ProjectTagPicker kind="todo" mode="select" size="middle" value={projectIds} onChange={setProjectIds} />
        </div>
        <div className="todo-form-item">
          <label>标签</label>
          <Select
            mode="tags"
            value={tagList}
            onChange={setTagList}
            placeholder="回车添加，如：工作"
            style={{ width: '100%' }}
            options={(tags || []).map((t) => ({ value: t, label: `#${t}` }))}
            maxTagCount={5}
          />
        </div>
        <div className="todo-form-item">
          <label>子任务{subs.length > 0 && `（${subs.filter((s) => s.done).length}/${subs.length}）`}</label>
          <div className="todo-form-subs">
            {subs.map((s, i) => (
              <div className="todo-form-sub" key={s.id}>
                <Checkbox
                  checked={!!s.done}
                  onChange={(e) => setSubs((prev) => prev.map(
                    (x, j) => (j === i ? { ...x, done: e.target.checked } : x)))}
                />
                <span className={`todo-sub-title${s.done ? ' done' : ''}`}>{s.title}</span>
                <Button
                  size="small"
                  type="text"
                  danger
                  icon={<DeleteOutlined />}
                  onClick={() => setSubs((prev) => prev.filter((_, j) => j !== i))}
                />
              </div>
            ))}
            <Input
              size="small"
              placeholder="添加子任务，回车确认…"
              prefix={<PlusOutlined style={{ color: 'var(--text3)' }} />}
              value={subInput}
              onChange={(e) => setSubInput(e.target.value)}
              onPressEnter={addSub}
              onBlur={addSub}
            />
          </div>
        </div>
      </div>
    </Modal>
  );
}
