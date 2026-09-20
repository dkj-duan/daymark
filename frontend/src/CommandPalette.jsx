import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  CheckSquareOutlined, CopyOutlined, EditOutlined, FileTextOutlined,
  FundProjectionScreenOutlined, GlobalOutlined, HomeOutlined, PlusOutlined,
  RobotOutlined, SearchOutlined, SnippetsOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import { api } from './api.js';

const ACTIONS = [
  { id: 'go-home', title: '打开首页', sub: '工作台', icon: <HomeOutlined />, href: '#/' },
  { id: 'go-daily', title: '打开日报', sub: '随手记与 Git', icon: <EditOutlined />, href: '#/daily' },
  { id: 'go-generate', title: '打开周报', sub: '生成与精修', icon: <FundProjectionScreenOutlined />, href: '#/generate' },
  { id: 'go-todo', title: '打开待办', sub: '任务管理', icon: <CheckSquareOutlined />, href: '#/todo' },
  { id: 'go-clipboard', title: '打开剪贴板', sub: '历史与置顶', icon: <SnippetsOutlined />, href: '#/clipboard' },
  { id: 'go-sites', title: '打开网站监听', sub: '服务状态', icon: <GlobalOutlined />, href: '#/sites' },
  { id: 'new-todo', title: '新建待办', sub: '跳转到待办并打开表单', icon: <PlusOutlined />, href: '#/todo?new=1' },
  { id: 'new-note', title: '速记今日工作', sub: '回到首页随手记', icon: <FileTextOutlined />, href: '#/' },
  { id: 'open-settings', title: '打开设置', sub: '热键 / 通知 / 数据', icon: <ThunderboltOutlined />, href: '#/settings' },
  { id: 'refine-report', title: '周报 AI 精修', sub: '压缩 / 补成果 / 拆结构', icon: <RobotOutlined />, href: '#/generate?refine=1' },
  { id: 'export-data', title: '导出数据', sub: '设置 → 数据与隐私', icon: <CopyOutlined />, href: '#/settings?section=data' },
];

export default function CommandPalette({ open, onClose, go }) {
  const [q, setQ] = useState('');
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(false);
  const [active, setActive] = useState(0);
  const inputRef = useRef(null);
  const listRef = useRef(null);

  useEffect(() => {
    if (open) {
      setQ('');
      setActive(0);
      setTimeout(() => inputRef.current?.focus(), 30);
    }
  }, [open]);

  const runSearch = useCallback(async (text) => {
    const key = text.trim();
    if (!key) {
      setItems(ACTIONS.slice(0, 8).map((a) => ({ ...a, type: 'action' })));
      return;
    }
    setLoading(true);
    try {
      const d = await api('GET', `/api/search?q=${encodeURIComponent(key)}`);
      const out = [];
      const hit = (s) => String(s || '').toLowerCase().includes(key.toLowerCase());
      for (const t of (d.todos || []).slice(0, 5)) {
        out.push({
          id: `todo-${t.id}`, type: 'todo', title: t.title,
          sub: t.done ? '已完成' : '待办', icon: <CheckSquareOutlined />,
          href: `#/todo?q=${encodeURIComponent(t.title)}`,
        });
      }
      for (const e of (d.entries || []).slice(0, 4)) {
        out.push({
          id: `entry-${e.id}`, type: 'entry',
          title: e.title || e.content || '日报',
          sub: `${e.day || ''} · ${e.source === 'git' ? 'Git' : '随手记'}`,
          icon: <FileTextOutlined />, href: `#/daily?day=${e.day || ''}`,
        });
      }
      for (const p of (d.projects || []).slice(0, 3)) {
        out.push({
          id: `proj-${p.id}`, type: 'project', title: p.name,
          sub: p.path, icon: <EditOutlined />, href: '#/git',
        });
      }
      for (const m of (d.monitors || []).slice(0, 3)) {
        out.push({
          id: `mon-${m.id}`, type: 'monitor', title: m.name || m.target,
          sub: m.target, icon: <GlobalOutlined />, href: '#/sites',
        });
      }
      for (const c of (d.clips || []).slice(0, 3)) {
        out.push({
          id: `clip-${c.id}`, type: 'clip',
          title: (c.text_preview || c.content || '剪贴板').slice(0, 48),
          sub: c.kind || 'clipboard', icon: <SnippetsOutlined />, href: '#/clipboard',
        });
      }
      for (const a of ACTIONS) {
        if (hit(a.title) || hit(a.sub)) out.push({ ...a, type: 'action' });
      }
      setItems(out.slice(0, 12));
      setActive(0);
    } catch {
      setItems(ACTIONS.filter((a) => a.title.includes(key) || a.sub.includes(key))
        .map((a) => ({ ...a, type: 'action' })));
    }
    setLoading(false);
  }, []);

  useEffect(() => {
    if (!open) return;
    const t = setTimeout(() => runSearch(q), 180);
    return () => clearTimeout(t);
  }, [q, open, runSearch]);

  const commit = useCallback((item) => {
    if (!item) return;
    if (item.href) go(item.href);
    onClose();
  }, [go, onClose]);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
      } else if (e.key === 'ArrowDown') {
        e.preventDefault();
        setActive((i) => Math.min(items.length - 1, i + 1));
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        setActive((i) => Math.max(0, i - 1));
      } else if (e.key === 'Enter') {
        e.preventDefault();
        commit(items[active]);
      }
    };
    document.addEventListener('keydown', onKey, true);
    return () => document.removeEventListener('keydown', onKey, true);
  }, [open, items, active, commit, onClose]);

  const groups = useMemo(() => {
    const map = new Map();
    items.forEach((it, idx) => {
      const key = it.type === 'action' ? '快捷操作' : '搜索结果';
      if (!map.has(key)) map.set(key, []);
      map.get(key).push({ ...it, _idx: idx });
    });
    return [...map.entries()];
  }, [items]);

  if (!open) return null;

  return (
    <div className="cmdk-overlay" role="presentation" onMouseDown={(e) => {
      if (e.target === e.currentTarget) onClose();
    }}>
      <div className="cmdk card" role="dialog" aria-modal="true" aria-label="命令面板">
        <div className="cmdk-input-row">
          <SearchOutlined className="cmdk-ico" />
          <input
            ref={inputRef}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="搜索待办、日报、剪贴板…或输入操作"
            aria-label="命令面板搜索"
          />
          <kbd className="cmdk-kbd">Esc</kbd>
        </div>
        <div className="cmdk-list" ref={listRef}>
          {loading && <div className="cmdk-empty">搜索中…</div>}
          {!loading && items.length === 0 && (
            <div className="cmdk-empty">没有匹配结果。试试「周报」「待办」或页面名。</div>
          )}
          {!loading && groups.map(([label, list]) => (
            <div key={label}>
              <div className="cmdk-group">{label}</div>
              {list.map((it) => (
                <button
                  key={it.id}
                  type="button"
                  className={`cmdk-item${it._idx === active ? ' active' : ''}`}
                  onMouseEnter={() => setActive(it._idx)}
                  onClick={() => commit(it)}
                >
                  <span className="cmdk-item-ico">{it.icon}</span>
                  <span className="cmdk-item-body">
                    <span className="cmdk-item-title">{it.title}</span>
                    <span className="cmdk-item-sub">{it.sub}</span>
                  </span>
                  <span className="cmdk-item-type">{it.type === 'action' ? '操作' : it.type}</span>
                </button>
              ))}
            </div>
          ))}
        </div>
        <div className="cmdk-foot">
          <span>↑↓ 选择</span>
          <span>Enter 打开</span>
          <span>Esc 关闭</span>
          <span className="cmdk-foot-right">热键可在「设置 → 全局热键」修改</span>
        </div>
      </div>
    </div>
  );
}
