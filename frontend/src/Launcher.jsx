import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Empty, Input } from 'antd';
import {
  ApiOutlined, BookOutlined, CheckSquareOutlined, DesktopOutlined, EditOutlined,
  FileTextOutlined, FolderOpenOutlined, GithubOutlined, GlobalOutlined,
  HistoryOutlined, ProfileOutlined, ReloadOutlined, SearchOutlined, SnippetsOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import QuickNote from './QuickNote.jsx';

/* 结果类型 → 图标与徽标色（与主应用命令面板同语言） */
const KIND_META = {
  page: { icon: <ThunderboltOutlined />, label: '页面' },
  app: { icon: <DesktopOutlined />, label: '应用' },
  todo: { icon: <CheckSquareOutlined />, label: '待办' },
  'todo-add': { icon: <CheckSquareOutlined />, label: '待办' },
  note: { icon: <FileTextOutlined />, label: '笔记' },
  entry: { icon: <ProfileOutlined />, label: '日报' },
  devlog: { icon: <BookOutlined />, label: '日志' },
  report: { icon: <ProfileOutlined />, label: '报告' },
  project: { icon: <GithubOutlined />, label: 'Git' },
  monitor: { icon: <GlobalOutlined />, label: '监听' },
  port: { icon: <ApiOutlined />, label: '端口' },
  clip: { icon: <SnippetsOutlined />, label: '剪贴板' },
  file: { icon: <FolderOpenOutlined />, label: '文件' },
  'quick-save': { icon: <EditOutlined />, label: '速记' },
  form: { icon: <EditOutlined />, label: '速记' },
  'memory-toggle': { icon: <HistoryOutlined />, label: '记忆' },
  'app-rescan': { icon: <ReloadOutlined />, label: '扫描' },
  trending: { icon: <GithubOutlined />, label: '热榜' },
};

const hasBridge = () => typeof window !== 'undefined' && !!window.pywebview?.api?.launcher_search;

async function searchAll(q) {
  if (hasBridge()) {
    const r = await window.pywebview.api.launcher_search(q);
    return r.items || [];
  }
  const res = await fetch(`/api/launcher/search?q=${encodeURIComponent(q)}`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const d = await res.json();
  return d.items || [];
}

async function execItem(item) {
  if (hasBridge()) {
    return window.pywebview.api.launcher_exec(item) || {};
  }
  const res = await fetch('/api/launcher/exec', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ item }),
  });
  const d = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
  return d;
}

function closeWin() {
  if (window.pywebview?.api?.close_launcher) {
    window.pywebview.api.close_launcher();
  } else {
    window.close();
  }
}

/** uTools 式全局启动器：quick 小窗升级版。
 *  搜索三源：内置动作 / 本机应用 / 日迹内容；键盘 ↑↓ 选择、Enter 执行、Esc 关闭；
 *  「速记工作内容」动作内嵌原速记完整表单（onBack 返回启动器）。 */
export default function Launcher() {
  const { message } = AntApp.useApp();
  const [q, setQ] = useState('');
  const [items, setItems] = useState([]);
  /* 首屏就在加载：防抖那 160ms 里「列表空 + 不在加载」会先亮一帧
     「输入关键词开始搜索」再跳成列表，看着像没数据 */
  const [loading, setLoading] = useState(true);
  const [loaded, setLoaded] = useState(false);    // 至少查过一次，空态才有意义
  const [failed, setFailed] = useState(false);    // 取数失败（桥/接口没就绪）要明说，别装成"没结果"
  const [reloadKey, setReloadKey] = useState(0);  // 窗口复用 / 桥就绪 → 重新拉一次默认列表
  const [active, setActive] = useState(0);
  const [mode, setMode] = useState('search');
  const [flash, setFlash] = useState('');   // 执行成功的短暂反馈
  const inputRef = useRef(null);
  const listRef = useRef(null);
  const itemsRef = useRef([]);
  const loadedRef = useRef(false);
  const seq = useRef(0);

  useEffect(() => { itemsRef.current = items; }, [items]);
  useEffect(() => { loadedRef.current = loaded; }, [loaded]);

  const runSearch = useCallback(async (text) => {
    const cur = ++seq.current;
    setLoading(true);
    try {
      const list = await searchAll(text.trim());
      if (cur !== seq.current) return;
      setItems(list);
      setActive(0);
      setFailed(false);
    } catch (e) {
      if (cur !== seq.current) return;
      setItems([]);
      setFailed(true);
    }
    if (cur === seq.current) { setLoading(false); setLoaded(true); }
  }, []);

  useEffect(() => {
    /* 空查询＝默认列表（页面直达），没必要等防抖：开机/再呼出应当立刻铺出来；
       敲字时才需要 160ms 防抖 */
    const t = setTimeout(() => runSearch(q), q.trim() ? 160 : 0);
    return () => clearTimeout(t);
  }, [q, reloadKey, runSearch]);

  /* 窗口隐藏复用：再次呼出按新窗口语义重置。
     必须同时 bump reloadKey——上次是空查询的话 setQ('') 不改变依赖，
     光清空会让启动器停在没有默认数据的空窗上。 */
  useEffect(() => {
    const onReshow = () => {
      setQ(''); setItems([]); setActive(0); setMode('search'); setFlash('');
      setReloadKey((k) => k + 1);
      setTimeout(() => inputRef.current?.focus(), 40);
    };
    window.addEventListener('vigil-reshow', onReshow);
    return () => window.removeEventListener('vigil-reshow', onReshow);
  }, []);

  useEffect(() => {
    const focus = () => {
      setTimeout(() => inputRef.current?.focus(), 40);
      /* 已经查过一轮却还是空的（冷启动桥没就绪 / 取数失败）→ 借着焦点补一次；
         首屏那几次 focus 不参与，免得反复重置防抖把首查推后 */
      if (loadedRef.current && !itemsRef.current.length) setReloadKey((k) => k + 1);
    };
    window.addEventListener('pywebviewready', focus);
    window.addEventListener('focus', focus);
    const t = setTimeout(focus, 120);
    return () => {
      window.removeEventListener('pywebviewready', focus);
      window.removeEventListener('focus', focus);
      clearTimeout(t);
    };
  }, []);

  const commit = useCallback(async (item) => {
    if (!item) return;
    if (item.kind === 'form') {          // 速记完整表单：切视图不关窗
      setMode('form');
      return;
    }
    try {
      const r = await execItem(item);
      if (r && r.ok) {
        if (r.navigate && !hasBridge()) {
          // 浏览器降级：启动器页直接跳主应用
          location.href = `/${r.navigate}`;
          return;
        }
        setFlash(r.message || '已执行');
        setTimeout(closeWin, r.message ? 550 : 120);
      } else {
        message.error((r && r.error) || '执行失败');
      }
    } catch (e) {
      message.error(e.message || '执行失败，请重试');
    }
  }, [message]);

  const onKeyDown = (e) => {
    if (e.key === 'Escape') {
      e.preventDefault();
      closeWin();
      return;
    }
    if (!items.length) return;
    if (e.key === 'ArrowDown' || (e.key === 'n' && e.ctrlKey)) {
      e.preventDefault();
      setActive((i) => Math.min(i + 1, items.length - 1));
    } else if (e.key === 'ArrowUp' || (e.key === 'p' && e.ctrlKey)) {
      e.preventDefault();
      setActive((i) => Math.max(i - 1, 0));
    } else if (e.key === 'Enter') {
      e.preventDefault();
      commit(items[active]);
    }
  };

  useEffect(() => {
    const el = listRef.current?.querySelector('.lc-item.active');
    el?.scrollIntoView({ block: 'nearest' });
  }, [active, items]);

  if (mode === 'form') {
    return <QuickNote embedded onBack={() => { setMode('search'); setTimeout(() => inputRef.current?.focus(), 30); }} />;
  }

  return (
    <div className="lc-root">
      <div className="lc-inputbar">
        <SearchOutlined className="lc-search-ico" />
        <input
          ref={inputRef}
          className="lc-input"
          placeholder="搜索应用、笔记、待办、剪贴板… 没有匹配时回车速记一句话"
          value={q}
          spellCheck={false}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={onKeyDown}
        />
        {loading && <span className="lc-loading-dot" />}
      </div>

      <div className="lc-list" ref={listRef}>
        {items.map((it, i) => {
          const meta = KIND_META[it.kind] || { icon: <ThunderboltOutlined />, label: it.kind };
          return (
            <button
              type="button" key={it.id}
              className={`lc-item${i === active ? ' active' : ''}`}
              onMouseMove={() => setActive(i)}
              onClick={() => commit(it)}
            >
              <span className="lc-item-ico">{meta.icon}</span>
              <span className="lc-item-main">
                <span className="lc-item-title">{it.title}</span>
                {it.sub && <span className="lc-item-sub">{it.sub}</span>}
              </span>
              <span className="lc-item-kind">{meta.label}</span>
            </button>
          );
        })}
        {loaded && !items.length && !loading && (
          <Empty
            className="lc-empty"
            imageStyle={{ height: 56 }}
            description={failed
              ? '没取到数据 · Esc 关掉再按一次热键重开'
              : (q.trim() ? '没有匹配的结果' : '输入关键词开始搜索')}
          />
        )}
      </div>

      <footer className="lc-foot">
        <span className="lc-foot-hint">
          <kbd>↑</kbd><kbd>↓</kbd> 选择 · <kbd>Enter</kbd> 执行 · <kbd>Esc</kbd> 关闭
        </span>
        <span className={`lc-flash${flash ? ' show' : ''}`}>{flash || ''}</span>
      </footer>
    </div>
  );
}
