import React, { useMemo, useState } from 'react';
import { App as AntApp, Button, Input } from 'antd';
import {
  ArrowLeftOutlined, CopyOutlined, DiffOutlined, SearchOutlined,
} from '@ant-design/icons';
import { fmtSize } from './compareUtils.js';

const DIR_TABS = [
  ['changed', '内容不同', 'mod'],
  ['left_only', '仅在 A', 'del'],
  ['right_only', '仅在 B', 'add'],
];

const DIR_TOTAL_KEY = {
  changed: 'changed_total',
  left_only: 'left_only_total',
  right_only: 'right_only_total',
};

/** 目录树对比结果：三组语义页签 + 路径即时搜索 + 复制差异清单 + 逐个文件直达对比 */
export default function CompareDirResult({ result, onBack, onOpenDiff }) {
  const { message } = AntApp.useApp();
  const s = result.stats;
  const [tab, setTab] = useState(() => (
    s.changed_total > 0 ? 'changed'
      : s.left_only_total > 0 ? 'left_only'
        : s.right_only_total > 0 ? 'right_only' : 'changed'
  ));
  const [kw, setKw] = useState('');

  const rawRows = result[tab] || [];
  const rows = useMemo(() => {
    const q = kw.trim().toLowerCase();
    if (!q) return rawRows;
    return rawRows.filter((r) => String(r.rel || '').toLowerCase().includes(q));
  }, [rawRows, kw]);

  const copySummary = async () => {
    const lines = [
      `目录对比：A=${result.left} vs B=${result.right}`,
      `统计：相同 ${s.same} · 内容不同 ${s.changed_total} · 仅 A ${s.left_only_total} · 仅 B ${s.right_only_total}`,
      '',
      ...rows.map((r) => `[${tab}] ${r.rel}`),
    ];
    try {
      await navigator.clipboard.writeText(lines.join('\n'));
      message.success('已复制当前列表路径');
    } catch {
      message.error('复制失败');
    }
  };

  return (
    <section className="cmp-result">
      <div className="cmp-toolbar">
        <Button size="small" className="cmp-back" icon={<ArrowLeftOutlined />} onClick={onBack}>编辑源</Button>
        <span className="cmp-toolbar-title">目录对比</span>
        <div className="cmp-stat-group">
          <span className="cmp-chip">A {s.left_files} 文件</span>
          <span className="cmp-chip">B {s.right_files} 文件</span>
          {s.same > 0 && <span className="cmp-chip ok">{s.same} 相同</span>}
          <span className={`cmp-chip ${s.changed_total ? 'mod' : 'ok'}`}>{s.changed_total} 不同</span>
          <span className="cmp-chip del">{s.left_only_total} 仅在 A</span>
          <span className="cmp-chip add">{s.right_only_total} 仅在 B</span>
          {s.hash_unknown > 0 && (
            <span className="cmp-chip" title="超出单次哈希预算，未逐字节校验">{s.hash_unknown} 待确认</span>
          )}
        </div>
        <div className="spacer" />
        <Input
          size="small"
          allowClear
          className="cmp-find-input"
          prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
          placeholder="筛选相对路径…"
          value={kw}
          onChange={(e) => setKw(e.target.value)}
        />
        <Button size="small" icon={<CopyOutlined />} onClick={copySummary} disabled={!rows.length}>
          复制清单
        </Button>
        <span className="cmp-chip">{s.ms} ms</span>
      </div>

      <div className="cmp-result-body">
        <div className="cmp-dir-tabs">
          {DIR_TABS.map(([key, label, tone]) => (
            <button key={key} type="button"
              className={`cmp-chip btn${tab === key ? ` on ${tone}` : ''}`}
              onClick={() => setTab(key)}>
              {label} · {s[DIR_TOTAL_KEY[key]]}
            </button>
          ))}
          {result.truncated?.[tab] && (
            <span className="cmp-dir-hint">数量过多，仅展示前 {rawRows.length} 条</span>
          )}
        </div>

        {rows.length ? (
          <div className="cmp-dir-list">
            <div className="cmp-dir-row head">
              <span className="rel">相对路径</span>
              {tab === 'changed' ? (
                <>
                  <span className="size">A 大小</span>
                  <span className="size">B 大小</span>
                  <span className="cmp-dir-hint">操作</span>
                </>
              ) : (
                <>
                  <span className="size">大小</span>
                  <span className="size" />
                  <span className="cmp-dir-hint">状态</span>
                </>
              )}
            </div>
            {rows.map((r) => (
              <div key={`${tab}-${r.rel}`} className="cmp-dir-row">
                <span className="rel" title={r.rel}>{r.rel}</span>
                {tab === 'changed' ? (
                  <>
                    <span className="size">{fmtSize(r.size_l)}</span>
                    <span className="size">{fmtSize(r.size_r)}</span>
                    <Button size="small" type="link" icon={<DiffOutlined />}
                      onClick={() => onOpenDiff(r.rel)}>对比</Button>
                  </>
                ) : (
                  <>
                    <span className="size">{fmtSize(r.size)}</span>
                    <span className="size" />
                    <span className="cmp-dir-hint">{tab === 'left_only' ? 'B 侧缺失' : 'A 侧缺失'}</span>
                  </>
                )}
              </div>
            ))}
          </div>
        ) : (
          <div className="cmp-dir-empty">
            {kw
              ? `没有匹配「${kw}」的文件路径`
              : tab !== 'changed'
                ? '这一侧没有独有文件'
                : (s.left_only_total || s.right_only_total)
                  ? `没有内容不同的同名文件；仅 A 独有 ${s.left_only_total} 个、仅 B 独有 ${s.right_only_total} 个`
                  : '两个目录内容完全一致'}
          </div>
        )}
      </div>
    </section>
  );
}
