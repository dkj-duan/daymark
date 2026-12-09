import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import 'antd/dist/reset.css';
import '../styles/base.css';      // 设计令牌（--bg/--text/--card…），与 ip-quick 同模式
import '../styles/search-quick.css';
import ThemeRoot from '../components/ThemeRoot.jsx';
import SearchInput from '../components/SearchInput.jsx';
import { fmIcon, nameTokensOf, tailPath } from '../features/files/fmShared.jsx';
import { Hi } from '../lib/search.jsx';
import { startPopupWindowDrag } from '../lib/popupWindow.js';

document.title = '日迹 · 文件搜索';

/* 小窗第一原则是快：无入场动效、键盘流（输入即搜 / ↑↓ / Enter 打开 / Tab 操作 / Esc）。
   头部只留输入框，键位提示与状态在底部瘦条。 */

const LAST_KEY = 'vigil_fq_last';

async function fetchJson(path, opts) {
  const res = await fetch(path, opts);
  if (!res.ok) {
    const d = await res.json().catch(() => ({}));
    throw new Error(d.error || `HTTP ${res.status}`);
  }
  return res.json();
}

function closeWin() {
  if (window.pywebview?.api?.close_search) window.pywebview.api.close_search();
  else window.close();
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch { /* WebView2 权限缺省时走 execCommand 兜底 */ }
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

/* 唤起主窗口并跳路由（桌面端桥；浏览器模式返回 false 由调用方降级提示） */
async function navToMain(hash) {
  const apiObj = window.pywebview?.api;
  if (!apiObj?.nav_main) return false;
  try {
    const r = await apiObj.nav_main(hash);
    return !!(r && r.ok);
  } catch {
    return false;
  }
}

async function openHit(hit) {
  try {
    await fetchJson('/api/files/open', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: hit.path }),
    });
    closeWin();
  } catch (e) {
    window.alert(e.message || '打开失败');
  }
}

async function revealHit(hit) {
  try {
    await fetchJson('/api/files/reveal', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: hit.path }),
    });
  } catch { /* 定位失败也别卡住关窗 */ }
  closeWin();
}

/* 「发去工具」：先登记单文件读放行（目标页的媒体流按路径回显），再唤起主窗带 ?in= */
async function sendToTools(base, hit) {
  try {
    await fetchJson('/api/paths/allow', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: hit.path }),
    });
  } catch { /* 登记失败也让主窗试一次 */ }
  const ok = await navToMain(`${base}?in=${encodeURIComponent(hit.path)}`);
  if (ok) closeWin();
  else window.alert('「发去工具」需在桌面端运行');
}

const SYNTAX_ROWS = [
  { key: 'name', label: '名称', chips: ['报告', 'xmbg'], note: '文件名 / 拼音首字母' },
  { key: 'ext', label: '类型', chips: ['ext:pdf', 'ext:png,jpg'], note: '逗号分隔多个' },
  { key: 'size', label: '大小', chips: ['size:>10M', 'size:<500K'], note: '> < >= <= · K/M/G/T' },
  { key: 'mtime', label: '时间', chips: ['mtime:>2026-01-01', 'mtime:<2025-06-01'], note: '日期 YYYY-MM-DD' },
  { key: 'path', label: '路径', chips: ['path:下载'], note: '路径里包含' },
  { key: 'content', label: '正文', chips: ['内容:预算'], note: '文本 / 代码正文（content: 同义）' },
  { key: 'mix', label: '组合', chips: ['ext:pdf 内容:预算 size:>1M'], note: '空格分隔，同时满足' },
];

const pad2 = (n) => String(n).padStart(2, '0');
const isoDaysAgo = (days) => {
  const d = new Date();
  d.setDate(d.getDate() - days);
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
};

function SearchQuick() {
  const [q, setQ] = useState('');
  const [items, setItems] = useState([]);
  const [recents, setRecents] = useState([]);
  const [sel, setSel] = useState(0);
  const [total, setTotal] = useState(0);
  const [indexed, setIndexed] = useState(null);   // null=未知 / false=未索引 / true=有
  const [count, setCount] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [lastQuery, setLastQuery] = useState(() => {
    try { return localStorage.getItem(LAST_KEY) || ''; } catch { return ''; }
  });
  const [acts, setActs] = useState(null);         // 动作面板的目标项
  const [actSel, setActSel] = useState(0);
  const [flash, setFlash] = useState('');
  const inputRef = useRef(null);
  const listRef = useRef(null);
  const timer = useRef(null);
  const flashTimer = useRef(null);

  const searching = q.trim().length > 0;
  const list = searching ? items : recents;
  const nameTokens = useMemo(() => nameTokensOf(q), [q]);
  const quickFilters = useMemo(() => ([
    ['文档', 'ext:docx,xlsx,pptx'],
    ['图片', 'ext:png,jpg'],
    ['今天', `mtime:>${isoDaysAgo(0)}`],
    ['近 7 天', `mtime:>${isoDaysAgo(6)}`],
    ['大文件', 'size:>100M'],
  ]), []);

  const focusInput = useCallback(() => inputRef.current?.focus(), []);

  /* 点示例 / 预设：空输入时直接填入，已有条件往后追加（空格 = AND） */
  const fillQuery = useCallback((text) => {
    setQ((prev) => (prev.trim() ? `${prev.trim()} ${text}` : text));
    focusInput();
  }, [focusInput]);

  const showFlash = useCallback((msg) => {
    setFlash(msg);
    if (flashTimer.current) clearTimeout(flashTimer.current);
    flashTimer.current = setTimeout(() => setFlash(''), 1500);
  }, []);

  const loadRecents = useCallback(() => {
    fetchJson('/api/files/recent')
      .then((d) => setRecents(d.results || []))
      .catch(() => { /* 空态少一块而已，不打扰 */ });
  }, []);

  const loadStatus = useCallback(() => {
    fetchJson('/api/files/index/status')
      .then((d) => {
        setIndexed((d.count || 0) > 0);
        setCount(d.count || 0);
      })
      .catch(() => setIndexed(null));
  }, []);

  useEffect(() => {
    focusInput();
    loadRecents();
    loadStatus();
    const onReshow = () => {
      setQ('');
      setItems([]);
      setSel(0);
      setError('');
      setActs(null);
      loadRecents();
      loadStatus();
      try { setLastQuery(localStorage.getItem(LAST_KEY) || ''); } catch { /* 无所谓 */ }
      focusInput();
    };
    window.addEventListener('vigil-reshow', onReshow);
    return () => window.removeEventListener('vigil-reshow', onReshow);
  }, [focusInput, loadRecents, loadStatus]);

  const runSearch = useCallback(async (text) => {
    const key = String(text || '').trim();
    if (!key) {
      setItems([]);
      setError('');
      setLoading(false);
      return;
    }
    setLoading(true);
    setError('');
    try {
      const d = await fetchJson(
        `/api/files/search?q=${encodeURIComponent(key)}&limit=100`);
      setItems(d.results || []);
      setTotal(d.total || 0);
      setSel(0);
      setLastQuery(key);
      try { localStorage.setItem(LAST_KEY, key); } catch { /* 无所谓 */ }
    } catch (e) {
      setItems([]);
      setError(e.message || '搜索失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => runSearch(q), 180);
    return () => { if (timer.current) clearTimeout(timer.current); };
  }, [q, runSearch]);

  /* 选中行跟随滚动 */
  useEffect(() => {
    listRef.current?.querySelector('.fq-row.on')?.scrollIntoView({ block: 'nearest' });
  }, [sel, list]);

  const actionsFor = (hit) => {
    if (!hit) return [];
    const rows = [
      { key: 'open', label: '打开', hint: 'Enter', run: () => openHit(hit) },
      { key: 'reveal', label: '在资源管理器中显示', hint: 'Ctrl+Enter', run: () => revealHit(hit) },
      { key: 'copy-path', label: '复制路径', hint: 'Ctrl+C', run: async () => {
        showFlash((await copyText(hit.path)) ? '已复制路径' : '复制失败');
        setActs(null);
        focusInput();
      } },
      { key: 'copy-name', label: '复制文件名', run: async () => {
        showFlash((await copyText(hit.name)) ? '已复制文件名' : '复制失败');
        setActs(null);
        focusInput();
      } },
    ];
    if (!hit.is_dir) {
      if (hit.kind === 'image') {
        rows.push({ key: 'to-images', label: '发去图片处理', run: () => sendToTools('#/images', hit) });
        rows.push({ key: 'to-qr', label: '发去二维码识别', run: () => sendToTools('#/qr', hit) });
      }
      if (hit.kind === 'audio') {
        rows.push({ key: 'to-audio', label: '发去音频处理', run: () => sendToTools('#/audio', hit) });
      }
      if (hit.kind === 'video') {
        rows.push({ key: 'to-video', label: '发去视频处理', run: () => sendToTools('#/videos', hit) });
      }
      if (hit.kind === 'pdf') {
        rows.push({ key: 'to-pdf', label: '发去 PDF 工具', run: () => sendToTools('#/pdftools', hit) });
      }
      rows.push({ key: 'to-compare', label: '发去内容对比', run: () => sendToTools('#/compare', hit) });
    }
    return rows;
  };

  const openActs = useCallback((hit) => {
    setActs(hit);
    setActSel(0);
    inputRef.current?.blur();   // 面板期间别让输入框吃掉按键
  }, []);

  const closeActs = useCallback(() => {
    setActs(null);
    focusInput();
  }, [focusInput]);

  const goIndex = async () => {
    const ok = await navToMain('#/files');
    if (!ok) window.alert('请在桌面端使用，或直接打开「文件管理」页');
    else closeWin();
  };

  const onKey = (e) => {
    if (acts) {
      const rows = actionsFor(acts);
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        setActSel((i) => (i + 1) % rows.length);
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        setActSel((i) => (i - 1 + rows.length) % rows.length);
      } else if (e.key === 'Enter') {
        e.preventDefault();
        rows[actSel]?.run();
      } else if (e.key === 'Escape' || e.key === 'Tab') {
        e.preventDefault();
        closeActs();
      }
      return;
    }
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (list.length) setSel((i) => (i + 1) % list.length);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (!searching && sel === 0) {
        // 空输入时 ↑ = 召回上次搜索词（标准手感）
        let last = '';
        try { last = localStorage.getItem(LAST_KEY) || ''; } catch { /* ignore */ }
        if (last) { setQ(last); return; }
      }
      if (list.length) setSel((i) => (i - 1 + list.length) % list.length);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      const hit = list[sel];
      if (!hit) return;
      if (e.ctrlKey) revealHit(hit);
      else openHit(hit);
    } else if (e.key === 'Tab' || e.key === 'ArrowRight') {
      e.preventDefault();
      if (list[sel]) openActs(list[sel]);
    } else if ((e.ctrlKey || e.metaKey) && (e.key === 'c' || e.key === 'C')) {
      if (String(window.getSelection()?.toString() || '')) return;   // 选中文本时不抢
      const hit = list[sel];
      if (hit) {
        e.preventDefault();
        copyText(hit.path).then((ok) => showFlash(ok ? '已复制路径' : '复制失败'));
      }
    } else if (e.key === 'Escape') {
      e.preventDefault();
      if (q) { setQ(''); setSel(0); }  // 两段式：先清空
      else closeWin();                 // 空输入再按才关闭
    }
  };

  /* 挂在 document 上：动作面板打开时输入框失焦，事件也不再经过 shell 节点 */
  useEffect(() => {
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  });

  const renderRow = (hit, i) => {
    const [icon, tone] = fmIcon(hit.kind, hit.ext || '');
    return (
      <div
        key={hit.path}
        className={`fq-row${i === sel ? ' on' : ''}`}
        title={`${hit.name}\n${hit.path}`}
        onMouseEnter={() => setSel(i)}
        onClick={() => { setSel(i); focusInput(); }}
        onDoubleClick={() => openHit(hit)}
        onContextMenu={(e) => { e.preventDefault(); setSel(i); openActs(hit); }}
      >
        <span className={`fq-ico fq-t-${tone}`}>{icon}</span>
        <span className="fq-body">
          <span className="fq-name">
            <Hi text={hit.name} q={searching ? nameTokens : ''} />
            {searching && hit.match === 'pinyin' ? (
              <span className="fq-badge" title="拼音命中">拼</span>
            ) : null}
            {searching && hit.match === 'content' ? (
              <span className="fq-badge" title="正文命中">文</span>
            ) : null}
          </span>
          <span className="fq-dir">{tailPath(hit.dir || '')}</span>
        </span>
        <span className="fq-actions">
          <button
            type="button"
            title="在资源管理器中显示"
            onClick={(ev) => { ev.stopPropagation(); revealHit(hit); }}
          >
            定位
          </button>
        </span>
      </div>
    );
  };

  const footLeft = () => {
    if (flash) return <span className="fq-flash">{flash}</span>;
    if (error) return <span className="fq-err">{error}</span>;
    if (searching) {
      if (loading) return '搜索中…';
      if (total > items.length) return `共 ${total} 条，显示前 ${items.length}`;
      return `${items.length} 条结果`;
    }
    return count ? `索引 ${count} 项` : '本地索引';
  };

  return (
    <div className="fq-shell">
      <header className="fq-head" onMouseDown={(event) => startPopupWindowDrag('search', event)}>
        <SearchInput
          ref={inputRef}
          className="fq-input"
          value={q}
          spellCheck={false}
          placeholder="搜索文件：名称 / 拼音（xmbg）/ ext:pdf、内容:预算"
          onChange={(e) => setQ(e.target.value)}
        />
      </header>

      <div className="fq-list" ref={listRef}>
        {searching ? (
          <>
            {error ? <div className="fq-msg">{error}</div> : null}
            {!error && !loading && items.length === 0 ? (
              <div className="fq-msg">
                {indexed === false
                  ? '索引还没有建立——用下面的按钮去建立'
                  : '没有匹配结果'}
              </div>
            ) : null}
            {items.map(renderRow)}
          </>
        ) : (
          <div className="fq-empty">
            {indexed === false ? (
              <div className="fq-notice">
                <span>还没有建立索引：全盘或自选目录建立后即可秒搜</span>
                <button type="button" onClick={goIndex}>去建立索引</button>
              </div>
            ) : null}
            {indexed === true && !count ? (
              <div className="fq-notice">
                <span>索引里还没有文件——检查索引目录设置</span>
                <button type="button" onClick={goIndex}>去文件管理页</button>
              </div>
            ) : null}

            <div className="fq-empty-hero">
              <div className="fq-empty-title">直接输入就搜，整台电脑都能找</div>
              <div className="fq-empty-sub">
                名称 / 拼音首字母 / ext: 类型 / size: 大小 / mtime: 日期 / path: 路径 / 内容: 正文
              </div>
            </div>

            {lastQuery ? (
              <div className="fq-last">
                <span className="fq-last-label">上次搜索</span>
                <button type="button" className="fq-chip"
                        onClick={() => { setQ(lastQuery); focusInput(); }}>
                  {lastQuery}
                </button>
              </div>
            ) : null}

            {recents.length ? (
              <>
                <div className="fq-sec">最近打开</div>
                {recents.map(renderRow)}
              </>
            ) : null}

            <div className="fq-sec">快速筛选（点一下填进搜索框）</div>
            <div className="fq-chips">
              {quickFilters.map(([label, chip]) => (
                <button
                  type="button"
                  key={chip}
                  className="fq-chip fq-preset"
                  title={chip}
                  onClick={() => fillQuery(chip)}
                >
                  {label}<code>{chip}</code>
                </button>
              ))}
            </div>

            <div className="fq-sec">语法速查（点示例填进搜索框，空格组合需同时满足）</div>
            <div className="fq-guide">
              {SYNTAX_ROWS.map((row) => (
                <div className="fq-guide-row" key={row.key}>
                  <span className="fq-guide-label">{row.label}</span>
                  <span className="fq-guide-chips">
                    {row.chips.map((chip) => (
                      <button
                        type="button"
                        key={chip}
                        className="fq-chip"
                        onClick={() => fillQuery(chip)}
                      >
                        {chip}
                      </button>
                    ))}
                  </span>
                  <span className="fq-guide-note">{row.note}</span>
                </div>
              ))}
            </div>
            <div className="fq-guide-foot">
              不认识的词按文件名搜；结果按名称前缀 &gt; 包含 &gt; 其他排序，打开过的文件更靠前。
            </div>
          </div>
        )}
      </div>

      <footer className="fq-foot">
        <span className="fq-foot-left">{footLeft()}</span>
        <span className="fq-spacer" />
        <span className="fq-keys">
          <kbd className="fq-kbd">↑↓</kbd> 选择
          <kbd className="fq-kbd">Enter</kbd> 打开
          <kbd className="fq-kbd">Tab</kbd> 操作
          <kbd className="fq-kbd">Esc</kbd> {q ? '清空' : '关闭'}
        </span>
      </footer>

      {acts ? (
        <div
          className="fq-acts-mask"
          onMouseDown={(e) => { if (e.target === e.currentTarget) closeActs(); }}
        >
          <div className="fq-acts">
            <div className="fq-acts-title" title={acts.path}>{acts.name}</div>
            {actionsFor(acts).map((row, i) => (
              <button
                type="button"
                key={row.key}
                className={`fq-act-row${i === actSel ? ' on' : ''}`}
                onMouseEnter={() => setActSel(i)}
                onClick={() => row.run()}
              >
                <span>{row.label}</span>
                {row.hint ? <kbd className="fq-kbd">{row.hint}</kbd> : null}
              </button>
            ))}
            <div className="fq-acts-foot">↑↓ 选择 · Enter 执行 · Esc 返回</div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

createRoot(document.getElementById('root')).render(
  <ThemeRoot>
    <SearchQuick />
  </ThemeRoot>,
);
