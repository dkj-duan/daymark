# Ports Page UI Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use compose:subagent (recommended) or compose:execute to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Redesign the 端口监听 page as a port-first list + right inspector so users can answer “8080 被谁占了” and kill the process safely.

**Architecture:** Keep the existing backend contract (`GET /api/ports`, `POST /api/ports/kill`) and row key `addr:port:pid`. Rewrite `PortsPage.jsx` (header summary chips, toolbar with address filter, dense port list, process-aware inspector) and replace `ports.css` with styles that match Daymark tokens. No other pages or Python modules change.

**Tech Stack:** React 18 + Ant Design 5 + Vite; CSS variables from `base.css` / `dark.css`. Verification is `npm run check` + `npm run build` (no frontend unit-test runner in this repo).

**Spec:** `docs/compose/specs/2026-09-22-ports-ui-redesign-design.md`

## Global Constraints

- Do not change backend: `vigil/ports.py`, `vigil/api.py`, or `/api/ports*` contracts.
- Row identity remains `r.key || \`${r.addr}:${r.port}:${r.pid}\``.
- Kill stays only in the inspector (never on list rows); always `modal.confirm` before `POST /api/ports/kill`.
- Use only CSS variables from `base.css` / `dark.css` (no hard-coded light-only colors).
- Touch only: `frontend/src/pages/PortsPage.jsx`, `frontend/src/styles/ports.css` (plus optional README/screenshot in Task 3).
- Chinese UI copy as in the spec (端口监听 / 重新扫描 / 关闭端口 / 结束进程并关闭端口 / …).
- Address filter values: `all` | `net` | `loop` | `lan` mapping to `addrKind` tones `all` | `loop` | `lan`.
- Quick chips write the port number into search only (client filter); no API calls.
- After kill success or failure: reload with `force=true`; on success clear selection.

---

### Task 1: Rewrite `ports.css` layout and components

**Covers:** [S1], [S3]

**Files:**
- Modify: `frontend/src/styles/ports.css` (full rewrite)

**Interfaces:**
- Consumes: CSS variables `--bg --card --border --text --text2 --text3 --primary --primary-hover --primary-weak --green --orange --red --purple --cyan --cyan-bg --surface --surface-2 --surface-3 --hover --soft --soft-border --shadow-1 --ease --dur-fast --radius` and `html[data-theme="dark"]` overrides from `base.css`.
- Produces: class names used by Task 2 `PortsPage.jsx`:
  - layout: `.ports-screen`, `.ports-head`, `.ports-head-top`, `.ports-head-title`, `.ports-head-ico`, `.ports-summary`, `.ports-sum-item`, `.ports-sum-item b`, `.ports-sum-item span`, `.ports-sum-item.muted`
  - body: `.ports-body`, `.ports-list-pane`, `.ports-list-toolbar`, `.ports-col-head`, `.ports-list`, `.ports-row-btn`, `.ports-row-btn.active`, `.ports-col-port`, `.ports-col-proc`, `.ports-proc-ico`, `.ports-proc-name`, `.ports-col-addr`, `.ports-addr-chip`, `.ports-kind`, `.ports-kind-all`, `.ports-kind-loop`, `.ports-kind-lan`, `.ports-col-pid`
  - inspector: `.ports-inspector`, `.ports-insp-empty`, `.ports-insp-empty-ico`, `.ports-insp-empty-title`, `.ports-insp-empty-sub`, `.ports-quick`, `.ports-quick-title`, `.ports-quick-list`, `.ports-quick-chip`, `.ports-insp-body`, `.ports-insp-head`, `.ports-insp-port`, `.ports-insp-meta`, `.ports-insp-proc`, `.ports-insp-sub`, `.ports-insp-grid`, `.ports-insp-actions`, `.port-kill-btn`, `.ports-siblings`, `.ports-siblings-title`, `.ports-siblings-list`, `.ports-sib`, `.ports-insp-note`
  - responsive: `@media (max-width: 1100px)`, `@media (max-width: 720px)` (hide addr/PID columns)

- [ ] **Step 1: Replace `ports.css` with the full stylesheet below**

```css
/* 日迹 · 端口监听：端口优先列表 + 右侧检查器 */

.ports-screen { gap: 0; }

.ports-head {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-bottom: 12px;
}
.ports-head-top {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.ports-head-title {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
  flex: 1;
}
.ports-head-ico {
  width: 40px;
  height: 40px;
  border-radius: 12px;
  display: grid;
  place-items: center;
  font-size: 18px;
  background: var(--primary-weak);
  color: var(--primary);
  flex: none;
}
.ports-head-top .page-title { margin: 0; font-size: 18px; }
.ports-head-top .page-title .sub { display: inline; }

.ports-summary {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.ports-sum-item {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 99px;
  background: var(--surface-2);
  border: 1px solid var(--soft-border);
  min-width: 0;
}
.ports-sum-item b {
  font-size: 13px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: var(--text);
  line-height: 1.2;
}
.ports-sum-item span {
  font-size: 11.5px;
  color: var(--text3);
}
.ports-sum-item.muted b { color: var(--text2); font-size: 12.5px; }

.ports-body {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr) 320px;
  gap: 14px;
  align-items: stretch;
}

.ports-list-pane {
  position: relative;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  padding: 0;
}
.ports-list-toolbar {
  flex: none;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 14px;
  border-bottom: 1px solid var(--border);
  flex-wrap: wrap;
}
.ports-list-toolbar .ant-input,
.ports-list-toolbar .ant-input-affix-wrapper {
  flex: 1;
  min-width: 160px;
  max-width: 300px;
}

.ports-col-head {
  flex: none;
  display: grid;
  grid-template-columns: 84px minmax(0, 1.3fr) minmax(0, 1.2fr) 80px;
  gap: 10px;
  padding: 8px 16px;
  font-size: 11.5px;
  font-weight: 600;
  color: var(--text3);
  background: var(--soft);
  border-bottom: 1px solid var(--border);
  letter-spacing: .02em;
}
.ports-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  padding: 6px;
}

.ports-row-btn {
  width: 100%;
  display: grid;
  grid-template-columns: 84px minmax(0, 1.3fr) minmax(0, 1.2fr) 80px;
  gap: 10px;
  align-items: center;
  margin: 0;
  padding: 10px;
  border: 1px solid transparent;
  border-radius: 10px;
  background: transparent;
  color: var(--text);
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: background .12s, border-color .12s, box-shadow .12s;
}
.ports-row-btn:hover {
  background: var(--hover);
  border-color: var(--soft-border);
}
.ports-row-btn:focus-visible {
  outline: 2px solid var(--primary);
  outline-offset: 1px;
}
.ports-row-btn.active {
  background: var(--primary-weak);
  border-color: rgba(37, 99, 235, .35);
  box-shadow: inset 3px 0 0 var(--primary);
}

.ports-col-port {
  font-family: Consolas, "SF Mono", Menlo, monospace;
  font-size: 16.5px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: var(--primary);
  letter-spacing: -.02em;
}
.ports-row-btn.active .ports-col-port { color: var(--primary-hover); }

.ports-col-proc {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.ports-proc-ico { color: var(--text3); flex: none; font-size: 13px; }
.ports-proc-name {
  font-size: 13.5px;
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ports-col-addr {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.ports-addr-chip {
  font-family: Consolas, monospace;
  font-size: 12px;
  color: var(--text2);
  background: var(--surface-3);
  border-radius: 6px;
  padding: 1px 7px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 100%;
}
.ports-kind {
  font-style: normal;
  font-size: 10.5px;
  font-weight: 600;
  color: var(--text3);
  background: var(--surface-2);
  border: 1px solid var(--soft-border);
  border-radius: 99px;
  padding: 0 7px;
  line-height: 1.5;
  flex: none;
}
.ports-kind-all { color: var(--primary); background: var(--primary-weak); border-color: transparent; }
.ports-kind-loop { color: var(--text2); }
.ports-kind-lan { color: var(--cyan); background: var(--cyan-bg); border-color: transparent; }

.ports-col-pid {
  font-family: Consolas, monospace;
  font-size: 12.5px;
  color: var(--text3);
  font-variant-numeric: tabular-nums;
  text-align: right;
}

/* 右侧检查器 */
.ports-inspector {
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  padding: 0;
}
.ports-insp-empty {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding: 24px 20px;
  gap: 8px;
  color: var(--text3);
}
.ports-insp-empty-ico {
  width: 48px;
  height: 48px;
  border-radius: 14px;
  display: grid;
  place-items: center;
  font-size: 20px;
  background: var(--surface-3);
  color: var(--text3);
  margin-bottom: 2px;
}
.ports-insp-empty-title {
  font-size: 14px;
  font-weight: 700;
  color: var(--text2);
}
.ports-insp-empty-sub {
  font-size: 12.5px;
  line-height: 1.6;
  max-width: 240px;
}

.ports-quick {
  width: 100%;
  max-width: 260px;
  margin-top: 10px;
  text-align: left;
}
.ports-quick-title {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--text3);
  margin-bottom: 8px;
  text-align: center;
}
.ports-quick-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  justify-content: center;
}
.ports-quick-chip {
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text2);
  border-radius: 99px;
  padding: 3px 10px;
  font-size: 11.5px;
  font-family: Consolas, monospace;
  cursor: pointer;
  transition: background .12s, border-color .12s, color .12s;
}
.ports-quick-chip:hover {
  background: var(--primary-weak);
  border-color: transparent;
  color: var(--primary);
}
.ports-quick-chip:focus-visible {
  outline: 2px solid var(--primary);
  outline-offset: 1px;
}

.ports-insp-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 16px;
  min-height: 0;
  overflow-y: auto;
}
.ports-insp-head {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}
.ports-insp-port {
  width: 64px;
  height: 64px;
  border-radius: 14px;
  display: grid;
  place-items: center;
  font-family: Consolas, monospace;
  font-size: 20px;
  font-weight: 800;
  font-variant-numeric: tabular-nums;
  background: var(--primary-weak);
  color: var(--primary);
  flex: none;
  letter-spacing: -.03em;
}
.ports-insp-meta { min-width: 0; }
.ports-insp-proc {
  font-size: 14.5px;
  font-weight: 700;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ports-insp-sub {
  margin-top: 4px;
  font-size: 12px;
  color: var(--text3);
  word-break: break-all;
}
.ports-insp-sub code {
  font-family: Consolas, monospace;
  background: var(--surface-3);
  border-radius: 4px;
  padding: 0 4px;
}

.ports-insp-grid {
  margin: 0;
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.ports-insp-grid > div {
  background: var(--soft);
  border: 1px solid var(--soft-border);
  border-radius: 10px;
  padding: 10px 12px;
  min-width: 0;
}
.ports-insp-grid dt {
  font-size: 11px;
  color: var(--text3);
  margin: 0 0 4px;
}
.ports-insp-grid dd {
  margin: 0;
  font-size: 13.5px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ports-insp-grid code {
  font-family: Consolas, monospace;
  font-size: 12.5px;
}

.ports-insp-actions {
  display: flex;
  gap: 8px;
}
.ports-insp-actions .ant-btn { flex: 1; }

.port-kill-btn.ant-btn {
  color: var(--text2);
  border-color: var(--border);
  background: var(--surface);
  box-shadow: none;
}
.port-kill-btn.ant-btn:hover:not(:disabled) {
  color: var(--text);
  border-color: var(--border);
  background: var(--hover);
}
.port-kill-btn.ant-btn:active:not(:disabled) {
  background: var(--surface-3);
}
.port-kill-btn.ant-btn .anticon { color: var(--text3); }
.port-kill-btn.ant-btn:hover:not(:disabled) .anticon { color: var(--text2); }

.ports-siblings {
  border-top: 1px solid var(--border);
  padding-top: 12px;
}
.ports-siblings-title {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  font-size: 12.5px;
  font-weight: 700;
  color: var(--text2);
  margin-bottom: 8px;
}
.ports-siblings-title span {
  font-size: 11px;
  font-weight: 400;
  color: var(--text3);
}
.ports-siblings-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.ports-sib {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--surface);
  cursor: pointer;
  font: inherit;
  color: var(--text);
  transition: background .12s, border-color .12s;
}
.ports-sib:hover {
  background: var(--hover);
  border-color: var(--border);
}
.ports-sib:focus-visible {
  outline: 2px solid var(--primary);
  outline-offset: 1px;
}
.ports-sib b {
  font-family: Consolas, monospace;
  font-size: 13px;
  color: var(--primary);
}
.ports-sib code {
  font-family: Consolas, monospace;
  font-size: 11.5px;
  color: var(--text3);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 120px;
}

.ports-insp-note {
  margin: 0;
  font-size: 12px;
  line-height: 1.55;
  color: var(--text3);
  background: var(--orange-bg);
  border: 1px solid transparent;
  border-radius: 8px;
  padding: 8px 10px;
}

@media (max-width: 1100px) {
  .ports-body { grid-template-columns: 1fr; }
  .ports-inspector { min-height: 280px; }
}
@media (max-width: 720px) {
  .ports-summary { gap: 6px; }
  .ports-col-head,
  .ports-row-btn {
    grid-template-columns: 72px minmax(0, 1fr) !important;
  }
  .ports-col-addr,
  .ports-col-pid,
  .ports-col-head span:nth-child(3),
  .ports-col-head span:nth-child(4) { display: none !important; }
  .ports-list-toolbar .ant-segmented { width: 100%; }
}

html[data-theme="dark"] .ports-addr-chip,
html[data-theme="dark"] .ports-insp-sub code {
  background: var(--surface-3);
  color: var(--text2);
}
html[data-theme="dark"] .ports-insp-grid > div {
  background: var(--surface-2);
  border-color: var(--soft-border);
}
html[data-theme="dark"] .ports-sib {
  background: var(--surface);
  border-color: var(--border);
}
html[data-theme="dark"] .ports-row-btn.active {
  box-shadow: inset 3px 0 0 var(--primary);
}
html[data-theme="dark"] .ports-quick-chip {
  background: var(--surface);
  border-color: var(--border);
}
```

- [ ] **Step 2: Confirm file length and no leftover old selectors**

Run: `powershell -c "(Get-Content frontend/src/styles/ports.css).Count"`
Expected: roughly 420–480 lines; file contains `.ports-summary` and `.ports-quick-chip`; must NOT contain `.ports-metrics` or `.ports-metric` (old metric cards removed).

- [ ] **Step 3: Commit CSS**

```bash
git add frontend/src/styles/ports.css
git commit -m "style: 端口页布局改为端口优先列表+检查器样式"
```

---

### Task 2: Rewrite `PortsPage.jsx`

**Covers:** [S1], [S2], [S4], [S5]

**Files:**
- Modify: `frontend/src/pages/PortsPage.jsx` (full rewrite)

**Interfaces:**
- Consumes:
  - `api('GET', '/api/ports' | '/api/ports?force=1')` → `{ ports: Row[] }` where `Row = { addr: string, port: number, pid: number, process?: string, name?: string, key?: string, proto?: string }`
  - `api('POST', '/api/ports/kill', { pid, port })`
  - `PageLoading`, `PageError`, `FreshAt`, `BackToTop` from `../ui.jsx`
  - props: `initialQ?: string`, `selectedPid?: number | null` (from `App.jsx` `#/ports?q=&pid=`)
- Produces: default export `PortsPage`; CSS class names listed in Task 1.

- [ ] **Step 1: Replace `PortsPage.jsx` with the full component below**

```jsx
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, Empty, Input, Segmented, Tooltip, Typography } from 'antd';
import {
  ApiOutlined, CopyOutlined, DesktopOutlined, ReloadOutlined,
  SearchOutlined, StopOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import { PageLoading, PageError, FreshAt, BackToTop } from '../ui.jsx';

/** 行唯一键：同一 PID 可监听多个地址/端口，必须按 地址+端口+PID 选中 */
function rowKey(r) {
  return r.key || `${r.addr}:${r.port}:${r.pid}`;
}

function addrKind(addr) {
  const a = String(addr || '').toLowerCase();
  if (a === '0.0.0.0' || a === '::' || a === '*') return { label: '全部网卡', tone: 'all' };
  if (a === '127.0.0.1' || a === '::1' || a.startsWith('127.')) return { label: '本机回环', tone: 'loop' };
  return { label: '指定地址', tone: 'lan' };
}

const KIND_FILTERS = [
  { label: '全部', value: 'all' },
  { label: '全部网卡', value: 'net' },
  { label: '本机回环', value: 'loop' },
  { label: '指定', value: 'lan' },
];

/** 空检查器快捷入口：只写入搜索框，纯前端过滤 */
const QUICK_PORTS = [
  { port: '80', label: 'HTTP' },
  { port: '443', label: 'HTTPS' },
  { port: '3306', label: 'MySQL' },
  { port: '5432', label: 'PG' },
  { port: '6379', label: 'Redis' },
  { port: '8080', label: 'Alt' },
];

function sortRows(list, mode) {
  const arr = [...list];
  if (mode === 'proc') {
    arr.sort((a, b) => String(a.process || a.name || '').localeCompare(String(b.process || b.name || ''), 'zh')
      || a.port - b.port || a.pid - b.pid);
  } else if (mode === 'pid') {
    arr.sort((a, b) => a.pid - b.pid || a.port - b.port || String(a.addr).localeCompare(b.addr));
  } else {
    arr.sort((a, b) => a.port - b.port || a.pid - b.pid || String(a.addr).localeCompare(b.addr));
  }
  return arr;
}

function matchKind(row, kindFilter) {
  if (kindFilter === 'all') return true;
  const tone = addrKind(row.addr).tone;
  if (kindFilter === 'net') return tone === 'all';
  return tone === kindFilter;
}

/**
 * 端口监听：端口优先列表 + 右侧检查器
 * 左：大号端口扫描列表；右：详情 / 同进程端口 / 复制与关闭
 */
export default function PortsPage({ initialQ = '', selectedPid = null }) {
  const { message, modal } = AntApp.useApp();
  const [rows, setRows] = useState(null);
  const [freshAt, setFreshAt] = useState(null);
  const [loadError, setLoadError] = useState(false);
  const [q, setQ] = useState(initialQ);
  const [kindFilter, setKindFilter] = useState('all');
  const [selKey, setSelKey] = useState(null);
  const [sortMode, setSortMode] = useState('port');
  const [busy, setBusy] = useState(false);
  const [killing, setKilling] = useState(false);
  const rowsRef = useRef(null);
  const listRef = useRef(null);

  useEffect(() => {
    if (initialQ) setQ(initialQ);
  }, [initialQ]);

  const load = useCallback(async (force = false) => {
    setLoadError(false);
    try {
      const d = await api('GET', `/api/ports${force ? '?force=1' : ''}`);
      const list = d.ports || [];
      rowsRef.current = list;
      setRows(list);
      setFreshAt(Date.now());
    } catch (e) {
      setLoadError(true);
      if (rowsRef.current == null) message.error(e.message);
    }
  }, [message]);

  useEffect(() => {
    load(true);
    const t = setInterval(() => { if (!document.hidden) load(false); }, 15000);
    return () => clearInterval(t);
  }, [load]);

  /* 全局搜索带 pid+端口进入：只选中匹配的那一行 */
  useEffect(() => {
    if (selectedPid == null || !rows) return;
    const portS = String(initialQ || '').trim();
    const hit = rows.find((r) => r.pid === selectedPid && (!portS || String(r.port) === portS))
      || rows.find((r) => r.pid === selectedPid && portS && String(r.port).includes(portS))
      || null;
    if (hit) setSelKey(rowKey(hit));
  }, [selectedPid, initialQ, rows]);

  useEffect(() => {
    if (!selKey || !listRef.current) return;
    const el = listRef.current.querySelector(`[data-key="${CSS.escape(selKey)}"]`);
    if (el) el.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }, [selKey, rows]);

  const filtered = useMemo(() => {
    const list = rows ?? [];
    const s = q.trim().toLowerCase();
    const base = (s
      ? list.filter((r) => (
        String(r.port).includes(s)
        || String(r.addr).toLowerCase().includes(s)
        || String(r.process || '').toLowerCase().includes(s)
        || String(r.pid).includes(s)
        || String(r.name || '').toLowerCase().includes(s)
      ))
      : list).filter((r) => matchKind(r, kindFilter));
    return sortRows(base, sortMode);
  }, [rows, q, kindFilter, sortMode]);

  const selected = useMemo(
    () => filtered.find((r) => rowKey(r) === selKey)
      || (rows || []).find((r) => rowKey(r) === selKey)
      || null,
    [filtered, rows, selKey],
  );

  const siblings = useMemo(() => {
    if (!selected) return [];
    return (rows || []).filter((r) => r.pid === selected.pid && rowKey(r) !== rowKey(selected))
      .sort((a, b) => a.port - b.port);
  }, [rows, selected]);

  const stats = useMemo(() => {
    const list = rows ?? [];
    return {
      total: list.length,
      ports: new Set(list.map((r) => r.port)).size,
      pids: new Set(list.map((r) => r.pid)).size,
      filtered: filtered.length,
    };
  }, [rows, filtered.length]);

  const killPort = (row) => {
    const label = `${row.addr}:${row.port}`;
    modal.confirm({
      title: `关闭端口 ${label}？`,
      width: 480,
      content: (
        <div style={{ fontSize: 13, lineHeight: 1.7 }}>
          <p>将强制结束进程以停止监听：</p>
          <p style={{
            background: 'var(--orange-bg)',
            border: '1px solid var(--orange)',
            borderRadius: 8,
            padding: '8px 12px',
            color: 'var(--text)',
          }}
          >
            <b>{row.process || '未知进程'}</b>
            <br />
            PID <b>{row.pid}</b> · {row.addr}:{row.port}
          </p>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            结束的是该进程（可能同时占用多个端口）；系统关键进程请勿结束。
          </Typography.Text>
        </div>
      ),
      okText: '结束进程并关闭端口',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        const key = rowKey(row);
        setKilling(true);
        setBusy(true);
        try {
          await api('POST', '/api/ports/kill', { pid: row.pid, port: row.port });
          message.success(`已结束 PID ${row.pid}（进程占用的监听会一并消失）`);
          if (selKey === key) setSelKey(null);
          await load(true);
        } catch (e) {
          message.error(e.message || '关闭失败');
          await load(true);
        }
        setBusy(false);
        setKilling(false);
      },
    });
  };

  const copyAddr = async (row) => {
    const text = `${row.addr}:${row.port}`;
    try {
      await navigator.clipboard.writeText(text);
      message.success(`已复制 ${text}`);
    } catch {
      message.warning(text);
    }
  };

  if (rows === null && loadError) return <PageError onRetry={() => load(true)} />;
  if (rows === null) return <PageLoading minHeight={200} />;

  const showClearFilter = filtered.length === 0 && (q.trim() || kindFilter !== 'all');

  return (
    <div className="page-screen ports-screen">
      <header className="fit-none ports-head">
        <div className="ports-head-top">
          <div className="ports-head-title">
            <span className="ports-head-ico"><ApiOutlined /></span>
            <div>
              <h1 className="page-title" style={{ margin: 0 }}>
                端口监听
                <span className="sub">本机 TCP LISTEN · 按行选中，详情在右侧处理</span>
              </h1>
            </div>
          </div>
          <FreshAt time={freshAt} />
          <Button
            icon={<ReloadOutlined spin={busy} />}
            loading={busy}
            onClick={() => load(true)}
          >
            重新扫描
          </Button>
        </div>

        <div className="ports-summary" aria-label="监听概览">
          <div className="ports-sum-item">
            <b>{stats.ports}</b>
            <span>端口</span>
          </div>
          <div className="ports-sum-item">
            <b>{stats.total}</b>
            <span>监听</span>
          </div>
          <div className="ports-sum-item">
            <b>{stats.pids}</b>
            <span>进程</span>
          </div>
          {(q.trim() || kindFilter !== 'all') && (
            <div className="ports-sum-item muted">
              <b>{stats.filtered}</b>
              <span>筛选</span>
            </div>
          )}
        </div>
      </header>

      <div className="ports-body">
        <section className="ports-list-pane card" aria-label="监听列表">
          <div className="ports-list-toolbar">
            <Input
              allowClear
              prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
              placeholder="搜索端口 / 进程 / PID / 地址"
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
            <Segmented
              size="small"
              value={kindFilter}
              onChange={setKindFilter}
              options={KIND_FILTERS}
            />
            <Segmented
              size="small"
              value={sortMode}
              onChange={setSortMode}
              options={[
                { label: '端口', value: 'port' },
                { label: '进程', value: 'proc' },
                { label: 'PID', value: 'pid' },
              ]}
            />
            {selKey && (
              <Button size="small" type="text" onClick={() => setSelKey(null)}>
                取消选中
              </Button>
            )}
          </div>

          <div className="ports-col-head" aria-hidden="true">
            <span>端口</span>
            <span>进程</span>
            <span>地址</span>
            <span>PID</span>
          </div>

          <div className="ports-list" ref={listRef}>
            {filtered.length === 0 ? (
              <Empty
                style={{ padding: '48px 0' }}
                description={(
                  <span>
                    {q.trim() || kindFilter !== 'all' ? '没有匹配的监听端口' : '没有发现 TCP LISTEN 端口'}
                    {showClearFilter && (
                      <>
                        {' · '}
                        <button
                          type="button"
                          className="link-btn"
                          onClick={() => { setQ(''); setKindFilter('all'); }}
                        >
                          清除筛选
                        </button>
                      </>
                    )}
                  </span>
                )}
              />
            ) : filtered.map((r) => {
              const key = rowKey(r);
              const active = selKey === key;
              const kind = addrKind(r.addr);
              return (
                <button
                  key={key}
                  type="button"
                  data-key={key}
                  className={`ports-row-btn${active ? ' active' : ''}`}
                  onClick={() => setSelKey(active ? null : key)}
                  aria-pressed={active}
                >
                  <span className="ports-col-port">{r.port}</span>
                  <span className="ports-col-proc">
                    <DesktopOutlined className="ports-proc-ico" />
                    <span className="ports-proc-name">{r.process || r.name || '未知进程'}</span>
                  </span>
                  <span className="ports-col-addr">
                    <code className="ports-addr-chip">{r.addr}</code>
                    <em className={`ports-kind ports-kind-${kind.tone}`}>{kind.label}</em>
                  </span>
                  <span className="ports-col-pid">{r.pid}</span>
                </button>
              );
            })}
            {filtered.length > 0 && (
              <div className="scroll-load-end">
                <span className="scroll-load-text">已显示全部 {filtered.length} 条</span>
              </div>
            )}
          </div>
          <BackToTop containerRef={listRef} />
        </section>

        <aside className="ports-inspector card" aria-label="监听详情">
          {!selected ? (
            <div className="ports-insp-empty">
              <div className="ports-insp-empty-ico"><ApiOutlined /></div>
              <div className="ports-insp-empty-title">选择一条监听</div>
              <div className="ports-insp-empty-sub">
                左侧点击行查看详情；关闭端口在右侧操作，避免误触。
              </div>
              <div className="ports-quick">
                <div className="ports-quick-title">按端口找</div>
                <div className="ports-quick-list">
                  {QUICK_PORTS.map((it) => (
                    <button
                      key={it.port}
                      type="button"
                      className="ports-quick-chip"
                      onClick={() => setQ(it.port)}
                      title={`筛选端口 ${it.port}（${it.label}）`}
                    >
                      :{it.port} {it.label}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          ) : (
            <div className="ports-insp-body">
              <div className="ports-insp-head">
                <div className="ports-insp-port">{selected.port}</div>
                <div className="ports-insp-meta">
                  <div className="ports-insp-proc">{selected.process || selected.name || '未知进程'}</div>
                  <div className="ports-insp-sub">
                    {addrKind(selected.addr).label}
                    {' · '}
                    <code>{selected.addr}:{selected.port}</code>
                  </div>
                </div>
              </div>

              <dl className="ports-insp-grid">
                <div>
                  <dt>PID</dt>
                  <dd>{selected.pid}</dd>
                </div>
                <div>
                  <dt>监听地址</dt>
                  <dd><code>{selected.addr}</code></dd>
                </div>
                <div>
                  <dt>端口</dt>
                  <dd>{selected.port}</dd>
                </div>
                <div>
                  <dt>同 PID 监听</dt>
                  <dd>{1 + siblings.length} 项</dd>
                </div>
              </dl>

              <div className="ports-insp-actions">
                <Tooltip title="复制 地址:端口">
                  <Button
                    icon={<CopyOutlined />}
                    onClick={() => copyAddr(selected)}
                  >
                    复制
                  </Button>
                </Tooltip>
                <Tooltip title="结束进程以关闭该端口">
                  <Button
                    className="port-kill-btn"
                    icon={<StopOutlined />}
                    loading={killing}
                    onClick={() => killPort(selected)}
                  >
                    关闭端口
                  </Button>
                </Tooltip>
              </div>

              {siblings.length > 0 && (
                <div className="ports-siblings">
                  <div className="ports-siblings-title">
                    同一进程的其他监听
                    <span>点选切换</span>
                  </div>
                  <div className="ports-siblings-list">
                    {siblings.map((s) => (
                      <button
                        key={rowKey(s)}
                        type="button"
                        className="ports-sib"
                        onClick={() => setSelKey(rowKey(s))}
                      >
                        <b>:{s.port}</b>
                        <code>{s.addr}</code>
                      </button>
                    ))}
                  </div>
                </div>
              )}

              <p className="ports-insp-note">
                结束进程会关闭该 PID 占用的全部监听；系统关键进程请勿结束。
              </p>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
```

- [ ] **Step 2: Run JSX import check**

Run: `npm run check` (cwd `frontend/`)
Expected: exit 0, no “used but not imported” errors for `PortsPage.jsx`.

- [ ] **Step 3: Build frontend**

Run: `npm run build` (cwd `frontend/`)
Expected: `vite build` succeeds; `dist/` written. Fix any syntax/import errors if the command fails.

- [ ] **Step 4: Commit component**

```bash
git add frontend/src/pages/PortsPage.jsx
git commit -m "feat: 端口监听改为端口优先列表+检查器（摘要条/地址筛选/快捷端口）"
```

---

### Task 3: Verify against spec and optional docs

**Covers:** [S5], [S4]

**Files:**
- Optional modify: `README.md` (ports bullet only if wording is stale)
- Optional replace: `docs/screenshots/ports.png`

**Interfaces:**
- Consumes: Task 1 CSS + Task 2 component as shipped.
- Produces: verification evidence; no new runtime APIs.

- [ ] **Step 1: Re-run verification**

Run: `npm run check; npm run build` (cwd `frontend/`)
Expected: both succeed.

- [ ] **Step 2: Run backend ports tests (unchanged contract)**

Run: `python -m pytest tests/test_ports.py tests/test_kill_port.py -q`
Expected: all pass (backend untouched).

- [ ] **Step 3: Manual checklist (if a UI session is available)**

Confirm: search, address filter, sort, row select, copy, kill confirm modal, global-search deep link (`#/ports?q=&pid=`), width ≤1100 and ≤720, dark theme. If no UI session is available, note that in the commit/PR body and rely on build + class-name consistency.

- [ ] **Step 4: Optional README / screenshot**

If wording in `README.md` still says “主从双栏” details only, keep feature text accurate in one line. Update `docs/screenshots/ports.png` only when a screenshot can be captured; do not invent binary screenshots.

- [ ] **Step 5: Commit if docs changed**

```bash
git add README.md docs/screenshots/ports.png
git commit -m "docs: 同步端口监听截图与说明"
```

Skip this commit if nothing changed.
