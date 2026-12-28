import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Input, Space, Tag } from 'antd';
import {
  CheckSquareOutlined, EditOutlined, InboxOutlined, ProfileOutlined, SendOutlined,
} from '@ant-design/icons';
import PopupHeader from './PopupHeader.jsx';
import { isComposing } from '../lib/popupWindow.js';
import { emitDomainChange } from '../lib/bus.js';

const PRESET_TAGS = ['开发', '需求', 'bug', '优化', '其他'];
const MAX = 2000;

const TARGETS = [
  { key: 'daily', label: '工作日报', icon: <ProfileOutlined />, placeholder: '今天做了什么？记下来…' },
  { key: 'inbox', label: '统一收件箱', icon: <InboxOutlined />, placeholder: '随手收集灵感、链接或待整理事项…' },
  { key: 'todo', label: '新建待办', icon: <CheckSquareOutlined />, placeholder: '输入待办事项（默认截止今天/明天 18:00）…' },
];

function closeWin() {
  if (window.pywebview?.api?.close_quick) {
    window.pywebview.api.close_quick();
  } else {
    window.close();
  }
}

async function execLauncherAction(item) {
  if (window.pywebview?.api?.launcher_exec) {
    const r = await window.pywebview.api.launcher_exec(item);
    if (!r?.ok) throw new Error(r?.error || '保存失败');
    emitDomainChange(item?.kind === 'todo' ? 'todo' : 'inbox');
    return r;
  }
  const res = await fetch('/api/launcher/exec', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ item }),
  });
  const d = await res.json().catch(() => ({}));
  if (!res.ok || !d?.ok) throw new Error(d?.error || `HTTP ${res.status}`);
  emitDomainChange(item?.kind === 'todo' ? 'todo' : 'inbox');
  return d;
}

async function persistDaily(title, content, tags) {
  if (window.pywebview?.api?.save_quick) {
    const ok = await window.pywebview.api.save_quick(
      title, content, tags.join(','),
    );
    if (!ok) throw new Error('保存失败');
    emitDomainChange('records');
    return;
  }
  const res = await fetch('/api/report/entries', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title, content, tags }),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.error || `HTTP ${res.status}`);
  }
  emitDomainChange('records');
}

/** 全局热键速记小窗 —— Ant Design，与主应用同主题；关闭走系统标题栏 / Esc。
 *  embedded：作为启动器的「速记完整表单」视图嵌入（Esc 返回启动器）。 */
export default function QuickNote({ embedded = false, onBack = null }) {
  const { message } = AntApp.useApp();
  const [target, setTarget] = useState('daily');
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [tags, setTags] = useState([]);
  const [saving, setSaving] = useState(false);
  const titleRef = useRef(null);
  const contentRef = useRef(null);

  useEffect(() => {
    const focus = () => (contentRef.current || titleRef.current)?.focus?.();
    const onReady = () => setTimeout(focus, 50);
    window.addEventListener('pywebviewready', onReady);
    const onFocus = () => setTimeout(focus, 30);
    window.addEventListener('focus', onFocus);
    const t = setTimeout(focus, 200);
    return () => {
      window.removeEventListener('pywebviewready', onReady);
      window.removeEventListener('focus', onFocus);
      clearTimeout(t);
    };
  }, []);

  useEffect(() => {
    const onReshow = () => {
      setTarget('daily');
      setTitle('');
      setContent('');
      setTags([]);
      setTimeout(() => (contentRef.current || titleRef.current)?.focus?.(), 30);
    };
    window.addEventListener('vigil-reshow', onReshow);
    return () => window.removeEventListener('vigil-reshow', onReshow);
  }, []);

  const toggleTag = (t) => {
    setTags((prev) => (prev.includes(t) ? prev.filter((x) => x !== t) : [...prev, t]));
  };

  const save = async () => {
    if (saving) return;
    const body = content.trim();
    if (!body) {
      message.warning('请填写内容');
      contentRef.current?.focus();
      return;
    }
    setSaving(true);
    try {
      if (target === 'daily') {
        await persistDaily(title.trim(), body, tags);
        message.success('已记录到今日日报');
      } else if (target === 'inbox') {
        const joined = [title.trim(), body].filter(Boolean).join('\n');
        await execLauncherAction({ kind: 'inbox-capture', text: joined });
        message.success('已存入统一收件箱');
      } else {
        const text = title.trim() ? `${title.trim()}：${body}` : body;
        const r = await execLauncherAction({ kind: 'todo-add', text });
        message.success(r.message || '已创建待办');
      }
      setTitle('');
      setContent('');
      setTags([]);
      closeWin();
    } catch (e) {
      message.error(e.message || '保存失败，请重试');
    }
    setSaving(false);
    contentRef.current?.focus();
  };

  useEffect(() => {
    const onKey = (e) => {
      if (isComposing(e) || e.defaultPrevented || e.repeat) return;
      if (e.ctrlKey && e.key === 'Enter') {
        e.preventDefault();
        save();
      }
      if (e.key === 'Escape') {
        e.preventDefault();
        if (onBack) onBack();
        else closeWin();
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  });

  const activeTarget = TARGETS.find((t) => t.key === target) || TARGETS[0];

  return (
    <div className="qn-root">
      <div className="qn-shell">
        <PopupHeader feature="quick" icon={<EditOutlined />} title="速记" detail={activeTarget.label} onClose={closeWin}>
          {embedded && <button type="button" className="popup-tool" onClick={onBack}>返回启动器 · Esc</button>}
        </PopupHeader>

        <main className="qn-body">
          <div className="qn-targets" role="tablist" aria-label="保存目标">
            {TARGETS.map((item) => (
              <button
                key={item.key}
                type="button"
                role="tab"
                aria-selected={target === item.key}
                className={`qn-target${target === item.key ? ' on' : ''}`}
                onClick={() => { setTarget(item.key); setTimeout(() => contentRef.current?.focus(), 0); }}
              >
                {item.icon}
                <span>{item.label}</span>
              </button>
            ))}
          </div>

          {target !== 'todo' && (
            <Input
              ref={titleRef}
              allowClear
              maxLength={100}
              className="qn-input"
              prefix={<EditOutlined />}
              placeholder={target === 'daily' ? '今天的工作主题（可留空）' : '主题或标题（可留空）'}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
          )}

          <div className="qn-editor">
            <textarea
              ref={contentRef}
              className="qn-textarea"
              maxLength={MAX}
              placeholder={activeTarget.placeholder}
              value={content}
              onChange={(e) => setContent(e.target.value)}
            />
            <span className="qn-count">{content.length}/{MAX}</span>
          </div>

          {target === 'daily' && (
            <div className="qn-tags">
              <span className="qn-tags-label">标签</span>
              <Space size={[6, 6]} wrap>
                {PRESET_TAGS.map((t) => {
                  const on = tags.includes(t);
                  return (
                    <Tag.CheckableTag
                      key={t}
                      checked={on}
                      onChange={() => toggleTag(t)}
                      className="qn-chip"
                    >
                      #{t}
                    </Tag.CheckableTag>
                  );
                })}
              </Space>
            </div>
          )}
        </main>

        <footer className="qn-footer">
          <span className="qn-hint">Ctrl+Enter 保存{embedded ? ' · Esc 返回' : ''}</span>
          <Button
            type="primary"
            icon={<SendOutlined />}
            loading={saving}
            onClick={save}
          >
            {target === 'daily' ? '保存日报' : target === 'inbox' ? '存入收件箱' : '创建待办'}
          </Button>
        </footer>
      </div>
    </div>
  );
}
