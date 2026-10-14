import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Input, Space, Tag, Typography } from 'antd';
import { EditOutlined, SendOutlined } from '@ant-design/icons';
import BrandMark from './BrandMark.jsx';

const PRESET_TAGS = ['开发', '需求', 'bug', '优化', '其他'];
const MAX = 2000;

function closeWin() {
  if (window.pywebview?.api?.close_quick) {
    window.pywebview.api.close_quick();
  } else {
    window.close();
  }
}

async function persist(title, content, tags) {
  if (window.pywebview?.api?.save_quick) {
    const ok = await window.pywebview.api.save_quick(
      title, content, tags.join(','),
    );
    if (!ok) throw new Error('保存失败');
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
}

/** 全局热键速记小窗 —— Ant Design，与主应用同主题；关闭走系统标题栏 / Esc。
 *  embedded：作为启动器的「速记完整表单」视图嵌入（Esc 返回启动器）。 */
export default function QuickNote({ embedded = false, onBack = null }) {
  const { message } = AntApp.useApp();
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
    // 窗口被呼出抢到前台时（OS 焦点就绪晚于首次聚焦）重新聚焦输入框
    const onFocus = () => setTimeout(focus, 30);
    window.addEventListener('focus', onFocus);
    const t = setTimeout(focus, 200);
    return () => {
      window.removeEventListener('pywebviewready', onReady);
      window.removeEventListener('focus', onFocus);
      clearTimeout(t);
    };
  }, []);

  // 窗口关闭改成隐藏复用：重新呼出时按"新窗口"的语义清空并聚焦
  useEffect(() => {
    const onReshow = () => {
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
    const body = content.trim();
    if (!body) {
      message.warning('请填写工作内容');
      contentRef.current?.focus();
      return;
    }
    setSaving(true);
    try {
      await persist(title.trim(), body, tags);
      message.success('已记录');
      setTitle('');
      setContent('');
      setTags([]);
      // 存好即关窗；浏览器模式关不掉时表单已清空，可接着记下一条
      closeWin();
    } catch (e) {
      message.error(e.message || '保存失败，请重试');
    }
    setSaving(false);
    contentRef.current?.focus();
  };

  useEffect(() => {
    const onKey = (e) => {
      if (e.ctrlKey && e.key === 'Enter') {
        e.preventDefault();
        save();
      }
      if (e.key === 'Escape') {
        e.preventDefault();
        // 嵌在启动器里：Esc 回启动器；独立窗口：Esc 关窗
        if (onBack) onBack();
        else closeWin();
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  });

  return (
    <div className="qn-root">
      <div className="qn-shell">
        <header className="qn-header">
          <BrandMark size={32} />
          <div className="qn-brand">
            <Typography.Text strong className="qn-title">速记</Typography.Text>
            <Typography.Text type="secondary" className="qn-sub">
              记录每一天的成长
            </Typography.Text>
          </div>
          <span className="qn-kbd">{embedded ? 'Esc 返回启动器' : 'Esc 关闭'}</span>
        </header>

        <main className="qn-body">
          <Input
            ref={titleRef}
            allowClear
            maxLength={100}
            className="qn-input"
            prefix={<EditOutlined />}
            placeholder="今天的工作主题（可留空）"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />

          <div className="qn-editor">
            <textarea
              ref={contentRef}
              className="qn-textarea"
              maxLength={MAX}
              placeholder="今天做了什么？记下来…"
              value={content}
              onChange={(e) => setContent(e.target.value)}
            />
            <span className="qn-count">{content.length}/{MAX}</span>
          </div>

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
        </main>

        <footer className="qn-footer">
          <span className="qn-hint">Ctrl+Enter 保存</span>
          <Button
            type="primary"
            icon={<SendOutlined />}
            loading={saving}
            onClick={save}
          >
            保存
          </Button>
        </footer>
      </div>
    </div>
  );
}
