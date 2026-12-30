import React, { useEffect, useMemo, useState } from 'react';
import { Alert, Modal, Spin, Tag } from 'antd';
import { KeyOutlined, WarningOutlined } from '@ant-design/icons';
import { api } from '../lib/api.js';
import { prettyHotkey } from './HotkeyInput.jsx';

const IN_APP_GROUPS = [
  {
    title: '全局导航与 AI',
    items: [
      { keys: 'Ctrl + K', label: '打开全局搜索与命令面板（含 > 速记指令）' },
      { keys: 'Ctrl + Shift + L', label: '展开 / 收起右下角全局 AI 对话助手' },
      { keys: 'Ctrl + / 或 Shift + ?', label: '打开 / 关闭本快捷键速查表' },
      { keys: 'Esc', label: '从任意工具页返回工具箱 / 关闭当前浮层' },
      { keys: '/', label: '在工具箱 / 抓包页聚焦搜索框' },
    ],
  },
  {
    title: 'SSH 终端与开发工具',
    items: [
      { keys: 'Ctrl + Shift + A', label: 'SSH 页展开 / 收起 AI 运维助手' },
      { keys: 'Ctrl + Shift + F', label: 'SSH 终端内关键词查找' },
      { keys: 'Alt + 1 ~ 9', label: 'SSH 终端快速切换第 1~9 个已连会话' },
      { keys: 'Ctrl + P', label: '在 GitHub 仓库「文件」页签模糊快搜文件' },
      { keys: '← / →', label: '在 GitHub 热榜详情抽屉中切换上 / 下一个项目' },
    ],
  },
];

function normalizeCombo(raw) {
  const parts = String(raw || '').trim().toLowerCase().split('+').map((p) => p.trim()).filter(Boolean);
  if (!parts.length) return '';
  const mods = parts.filter((p) => ['ctrl', 'alt', 'shift', 'win', 'meta'].includes(p)).sort();
  const keys = parts.filter((p) => !['ctrl', 'alt', 'shift', 'win', 'meta'].includes(p));
  return [...mods, ...keys].join('+');
}

function extractHotkeys(s) {
  if (!s || typeof s !== 'object') return [];
  const rows = [
    { label: '全局启动器 / 速记小窗', on: s.app?.hotkey_enabled, combo: s.app?.hotkey },
    { label: '命令面板', on: s.app?.palette_hotkey_enabled !== false, combo: s.app?.palette_hotkey || 'ctrl+k' },
    { label: '截图 OCR / 钉图', on: s.app?.snip_hotkey_enabled, combo: s.app?.snip_hotkey },
    { label: '剪贴板小窗', on: s.clipboard?.hotkey_enabled, combo: s.clipboard?.hotkey },
    { label: '快捷待办小窗', on: s.todo?.hotkey_enabled, combo: s.todo?.hotkey },
    { label: '开发日志 / 日报热键', on: s.report?.hotkey_enabled, combo: s.report?.hotkey },
    { label: '快捷 SSH 终端小窗', on: s.ssh?.quick_hotkey_enabled, combo: s.ssh?.quick_hotkey },
    { label: '文件秒搜小窗', on: s.files?.hotkey_enabled, combo: s.files?.hotkey },
    { label: 'IP 诊断小窗', on: s.ip?.hotkey_enabled, combo: s.ip?.hotkey },
    { label: '屏幕录制热键', on: s.record?.record_hotkey_enabled, combo: s.record?.record_hotkey },
  ];
  return rows.filter((r) => r.combo);
}

export default function ShortcutsModal({ open, onClose, go }) {
  const [loading, setLoading] = useState(false);
  const [globalRows, setGlobalRows] = useState([]);

  useEffect(() => {
    if (!open) return;
    setLoading(true);
    api('GET', '/api/settings').then(
      (s) => setGlobalRows(extractHotkeys(s)),
      () => setGlobalRows([]),
    ).finally(() => setLoading(false));
  }, [open]);

  const conflictCombos = useMemo(() => {
    const counts = new Map();
    for (const r of globalRows) {
      if (r.on === false) continue;
      const norm = normalizeCombo(r.combo);
      if (!norm) continue;
      counts.set(norm, (counts.get(norm) || 0) + 1);
    }
    const dups = new Set();
    for (const [k, n] of counts.entries()) {
      if (n > 1) dups.add(k);
    }
    return dups;
  }, [globalRows]);

  return (
    <Modal
      open={open}
      onCancel={onClose}
      footer={null}
      width={660}
      title={<span><KeyOutlined style={{ color: 'var(--primary)', marginRight: 7 }} />快捷键总览与冲突检测</span>}
    >
      <div className="sc-wrap">
        {IN_APP_GROUPS.map((grp) => (
          <section className="sc-sec" key={grp.title}>
            <div className="sc-sec-head">
              <strong>{grp.title}</strong>
            </div>
            <div className="sc-list">
              {grp.items.map((it) => (
                <div className="sc-row" key={it.keys}>
                  <span>{it.label}</span>
                  <kbd className="sc-kbd">{it.keys}</kbd>
                </div>
              ))}
            </div>
          </section>
        ))}

        <section className="sc-sec">
          <div className="sc-sec-head">
            <strong>桌面全局热键（来自当前设置）</strong>
            <button type="button" className="sc-link" onClick={() => { onClose?.(); go?.('#/settings?section=hotkeys'); }}>
              去修改
            </button>
          </div>
          {conflictCombos.size > 0 && (
            <Alert
              type="warning"
              showIcon
              icon={<WarningOutlined />}
              style={{ marginBottom: 8 }}
              message={`检测到 ${conflictCombos.size} 组启用的全局热键冲突，可能导致部分热键无法生效，请点击右上角「去修改」调整。`}
            />
          )}
          {loading ? (
            <div style={{ padding: '18px 0', textAlign: 'center' }}><Spin size="small" /></div>
          ) : (
            <div className="sc-list">
              {globalRows.map((it) => {
                const isConflict = it.on !== false && conflictCombos.has(normalizeCombo(it.combo));
                return (
                  <div className={`sc-row${it.on === false ? ' is-off' : ''}`} key={it.label}>
                    <span>
                      {it.label}
                      {it.on === false && <Tag style={{ marginLeft: 6, fontSize: 11 }}>已停用</Tag>}
                      {isConflict && <Tag color="error" style={{ marginLeft: 6, fontSize: 11 }}>按键冲突</Tag>}
                    </span>
                    <kbd className="sc-kbd">{prettyHotkey(it.combo)}</kbd>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </div>
    </Modal>
  );
}
