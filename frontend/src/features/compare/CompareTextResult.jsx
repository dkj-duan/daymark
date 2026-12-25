import React, { useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, Dropdown, Input, Tooltip } from 'antd';
import {
  ArrowDownOutlined, ArrowLeftOutlined, ArrowUpOutlined, BookOutlined,
  ColumnWidthOutlined, CopyOutlined, DownloadOutlined, MenuOutlined,
  MoreOutlined, SearchOutlined, SwapOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import {
  buildDiffMarkdown, buildUnifiedDiff, downloadTextFile,
} from './compareUtils.js';

function Tx({ text, segs, filterKw }) {
  if (text == null) return null;
  if (!segs) {
    if (!filterKw) return text;
    return highlightSearch(text, filterKw);
  }
  return segs.map(([t, k], i) => (
    k === 'eq'
      ? <span key={i}>{filterKw ? highlightSearch(t, filterKw) : t}</span>
      : <mark key={i} className={`cmp-${k}`}>{filterKw ? highlightSearch(t, filterKw) : t}</mark>
  ));
}

function highlightSearch(str, kw) {
  const s = String(str || '');
  const q = String(kw || '').trim();
  if (!q) return s;
  const esc = q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  try {
    return s.split(new RegExp(`(${esc})`, 'ig')).map((seg, i) => (
      i % 2 === 1 ? <mark key={i} className="cmp-find">{seg}</mark> : seg
    ));
  } catch {
    return s;
  }
}

function blockMatchesFilter(block, kw) {
  if (!kw) return true;
  const k = kw.toLowerCase();
  const hit = (rows) => (rows || []).some((r) => String(r?.[1] || '').toLowerCase().includes(k));
  return hit(block.left) || hit(block.right);
}

/* 并排模式：相同行块超过 8 行默认折叠（首 3 尾 1） */
function EqualBlockSplit({ left, right, filterKw }) {
  const [open, setOpen] = useState(false);
  const rows = left || [];
  const collapsible = rows.length > 8 && !filterKw;
  const hidden = collapsible && !open ? rows.length - 4 : 0;
  const shown = collapsible && !open
    ? { head: rows.slice(0, 3), tail: rows.slice(-1) }
    : null;
  return (
    <>
      {(shown ? shown.head : rows).map(([ln, tx], i) => (
        <React.Fragment key={`h${i}`}>
          <div className="cmp-ln eq">{ln}</div>
          <div className="cmp-tx eq"><Tx text={tx} filterKw={filterKw} /></div>
          <div className="cmp-ln eq">{right[i]?.[0] ?? ''}</div>
          <div className="cmp-tx eq"><Tx text={right[i]?.[1]} filterKw={filterKw} /></div>
        </React.Fragment>
      ))}
      {shown && (
        <button type="button" className="cmp-fold" onClick={() => setOpen(true)}>
          ··· 展开中间 {hidden} 行相同内容 ···
        </button>
      )}
      {shown && shown.tail.map(([ln, tx], i) => (
        <React.Fragment key={`t${i}`}>
          <div className="cmp-ln eq">{ln}</div>
          <div className="cmp-tx eq"><Tx text={tx} filterKw={filterKw} /></div>
          <div className="cmp-ln eq">{right[rows.length - 1 + i]?.[0] ?? ''}</div>
          <div className="cmp-tx eq"><Tx text={right[rows.length - 1 + i]?.[1]} filterKw={filterKw} /></div>
        </React.Fragment>
      ))}
    </>
  );
}

function DiffBlockSplit({ block, active, regRef, filterKw }) {
  const rows = Math.max(block.left?.length || 0, block.right?.length || 0);
  const out = [];
  for (let k = 0; k < rows; k += 1) {
    const l = block.left?.[k];
    const r = block.right?.[k];
    out.push(
      <React.Fragment key={k}>
        <div className={`cmp-ln ${l ? block.type : 'void'}`}>{l?.[0] ?? ''}</div>
        <div className={`cmp-tx ${l ? block.type : 'void'}`}>
          <Tx text={l?.[1]} segs={l?.[2]} filterKw={filterKw} />
        </div>
        <div className={`cmp-ln ${r ? block.type : 'void'}`}>{r?.[0] ?? ''}</div>
        <div className={`cmp-tx ${r ? block.type : 'void'}`}>
          <Tx text={r?.[1]} segs={r?.[2]} filterKw={filterKw} />
        </div>
      </React.Fragment>,
    );
  }
  return (
    <div className={`cmp-change${active ? ' is-current' : ''}`} ref={regRef}>
      {out}
    </div>
  );
}

/* 统一视图（Unified Diff）：适合代码审查与窄屏阅读 */
function EqualBlockUnified({ left, right, filterKw }) {
  const [open, setOpen] = useState(false);
  const rows = left || [];
  const collapsible = rows.length > 8 && !filterKw;
  const hidden = collapsible && !open ? rows.length - 4 : 0;
  const shown = collapsible && !open
    ? { head: rows.slice(0, 3), tail: rows.slice(-1) }
    : null;
  return (
    <>
      {(shown ? shown.head : rows).map(([ln, tx], i) => (
        <React.Fragment key={`uh${i}`}>
          <div className="cmp-ln eq">{ln}</div>
          <div className="cmp-ln eq">{right[i]?.[0] ?? ''}</div>
          <div className="cmp-sig eq"> </div>
          <div className="cmp-tx eq"><Tx text={tx} filterKw={filterKw} /></div>
        </React.Fragment>
      ))}
      {shown && (
        <button type="button" className="cmp-fold" onClick={() => setOpen(true)}>
          ··· 展开中间 {hidden} 行相同内容 ···
        </button>
      )}
      {shown && shown.tail.map(([ln, tx], i) => (
        <React.Fragment key={`ut${i}`}>
          <div className="cmp-ln eq">{ln}</div>
          <div className="cmp-ln eq">{right[rows.length - 1 + i]?.[0] ?? ''}</div>
          <div className="cmp-sig eq"> </div>
          <div className="cmp-tx eq"><Tx text={tx} filterKw={filterKw} /></div>
        </React.Fragment>
      ))}
    </>
  );
}

function DiffBlockUnified({ block, active, regRef, filterKw }) {
  return (
    <div className={`cmp-change${active ? ' is-current' : ''}`} ref={regRef}>
      {(block.left || []).map((l, idx) => (
        <React.Fragment key={`ul${idx}`}>
          <div className="cmp-ln delete">{l[0]}</div>
          <div className="cmp-ln delete" />
          <div className="cmp-sig delete">−</div>
          <div className="cmp-tx delete"><Tx text={l[1]} segs={l[2]} filterKw={filterKw} /></div>
        </React.Fragment>
      ))}
      {(block.right || []).map((r, idx) => (
        <React.Fragment key={`ur${idx}`}>
          <div className="cmp-ln insert" />
          <div className="cmp-ln insert">{r[0]}</div>
          <div className="cmp-sig insert">+</div>
          <div className="cmp-tx insert"><Tx text={r[1]} segs={r[2]} filterKw={filterKw} /></div>
        </React.Fragment>
      ))}
    </div>
  );
}

/** 文本 Diff 结果视图：
 *  - 并排（Split）/ 统一（Unified）双视图
 *  - 只看差异 / 自动换行 / 忽略空白 / 忽略大小写 / 页内搜索
 *  - 变更块上下跳转（带高亮定位）
 *  - 互换 A/B、复制 Diff、导出 .md、存为笔记 */
export default function CompareTextResult({
  result, labelA = 'A（原内容）', labelB = 'B（新内容）',
  onBack, onSwap, embedded = false,
  ignoreWs = false, ignoreCase = false, onToggleOption, loading = false,
}) {
  const { message } = AntApp.useApp();
  const [layout, setLayout] = useState('split');
  const [onlyChanges, setOnlyChanges] = useState(false);
  const [wrap, setWrap] = useState(true);
  const [findText, setFindText] = useState('');
  const [navIdx, setNavIdx] = useState(0);
  const refs = useRef([]);
  refs.current = [];

  const kw = findText.trim();
  const visibleBlocks = useMemo(() => {
    return (result.blocks || []).filter((b) => {
      if (onlyChanges && b.type === 'equal') return false;
      return blockMatchesFilter(b, kw);
    });
  }, [result.blocks, onlyChanges, kw]);

  const changes = useMemo(
    () => visibleBlocks.filter((b) => b.type !== 'equal'),
    [visibleBlocks],
  );

  const goto = (idx) => {
    if (!changes.length) return;
    const next = (idx + changes.length) % changes.length;
    setNavIdx(next);
    refs.current[next]?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  };

  const copyPatch = async () => {
    try {
      await navigator.clipboard.writeText(buildUnifiedDiff(result.blocks, labelA, labelB));
      message.success('已复制 Unified Diff');
    } catch {
      message.error('复制失败');
    }
  };

  const exportMd = () => {
    const md = buildDiffMarkdown(result, labelA, labelB);
    downloadTextFile(`diff-${Date.now()}.md`, md);
    message.success('已导出对比报告（.md）');
  };

  const saveToNote = async () => {
    try {
      const md = buildDiffMarkdown(result, labelA, labelB);
      const res = await api('POST', '/api/notes', {
        title: `内容对比 · ${labelA} vs ${labelB}`.slice(0, 80),
        body: md,
        folder: '内容对比',
        tags: '对比',
      });
      const uid = res?.note?.uid;
      if (uid) {
        message.open({
          type: 'success',
          duration: 4,
          content: (
            <span className="cmp-toast-link">
              已存为笔记（内容对比）
              <button type="button" onClick={() => { location.hash = `#/notes/${uid}`; }}>打开查看</button>
            </span>
          ),
        });
      }
    } catch (e) {
      message.error(e.message || '存为笔记失败');
    }
  };

  const moreMenu = {
    items: [
      { key: 'copy', icon: <CopyOutlined />, label: '复制 Unified Diff 补丁' },
      { key: 'export', icon: <DownloadOutlined />, label: '导出对比报告（.md）' },
      { key: 'note', icon: <BookOutlined />, label: '保存为日迹笔记' },
    ],
    onClick: ({ key }) => {
      if (key === 'copy') copyPatch();
      else if (key === 'export') exportMd();
      else if (key === 'note') saveToNote();
    },
  };

  return (
    <section className={`cmp-result${loading ? ' is-busy' : ''}`}>
      <div className={`cmp-toolbar${embedded ? ' embedded' : ''}`}>
        {!embedded && onBack && (
          <Button size="small" className="cmp-back" icon={<ArrowLeftOutlined />} onClick={onBack}>
            编辑源
          </Button>
        )}
        {!embedded && <span className="cmp-toolbar-title">文本对比</span>}

        <div className="cmp-stat-group">
          <span className="cmp-chip add">+{result.stats.added} 新增</span>
          <span className="cmp-chip del">−{result.stats.removed} 删除</span>
          <span className="cmp-chip mod">~{result.stats.changed} 修改</span>
          {result.same && <span className="cmp-chip ok">完全一致</span>}
        </div>

        <div className="spacer" />

        <Input
          size="small"
          allowClear
          className="cmp-find-input"
          prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
          placeholder="筛选内容…"
          value={findText}
          onChange={(e) => { setFindText(e.target.value); setNavIdx(0); }}
        />

        {!embedded && onToggleOption && (
          <div className="cmp-opt-group" role="group" aria-label="比对规则">
            <Tooltip title="忽略行首尾与连续空白差异">
              <button
                type="button"
                className={`cmp-chip btn${ignoreWs ? ' on' : ''}`}
                onClick={() => onToggleOption('ignoreWs')}
              >
                忽略空白
              </button>
            </Tooltip>
            <Tooltip title="忽略英文字母大小写差异">
              <button
                type="button"
                className={`cmp-chip btn${ignoreCase ? ' on' : ''}`}
                onClick={() => onToggleOption('ignoreCase')}
              >
                忽略大小写
              </button>
            </Tooltip>
          </div>
        )}

        <div className="cmp-opt-group" role="group" aria-label="视图模式">
          <Tooltip title="左右并排对比">
            <button
              type="button"
              className={`cmp-chip btn${layout === 'split' ? ' on' : ''}`}
              onClick={() => setLayout('split')}
            >
              <ColumnWidthOutlined /> 并排
            </button>
          </Tooltip>
          <Tooltip title="单栏统一 Diff 视图">
            <button
              type="button"
              className={`cmp-chip btn${layout === 'unified' ? ' on' : ''}`}
              onClick={() => setLayout('unified')}
            >
              <MenuOutlined /> 统一
            </button>
          </Tooltip>
          <button
            type="button"
            className={`cmp-chip btn${onlyChanges ? ' on' : ''}`}
            onClick={() => { setOnlyChanges((v) => !v); setNavIdx(0); }}
          >
            只看差异
          </button>
          <Tooltip title={wrap ? '切换为单行横向滚动' : '切换为自动折行'}>
            <button
              type="button"
              className={`cmp-chip btn${wrap ? ' on' : ''}`}
              onClick={() => setWrap((v) => !v)}
            >
              换行
            </button>
          </Tooltip>
        </div>

        <div className="cmp-nav-group">
          <span className="cmp-nav-num">
            {changes.length ? `${Math.min(navIdx + 1, changes.length)}/${changes.length}` : '0/0'}
          </span>
          <Tooltip title="上一处变更">
            <Button size="small" icon={<ArrowUpOutlined />} disabled={!changes.length}
              onClick={() => goto(navIdx - 1)} />
          </Tooltip>
          <Tooltip title="下一处变更">
            <Button size="small" icon={<ArrowDownOutlined />} disabled={!changes.length}
              onClick={() => goto(navIdx + 1)} />
          </Tooltip>
        </div>

        {!embedded && onSwap && (
          <Tooltip title="互换 A / B 并重新对比">
            <Button size="small" icon={<SwapOutlined />} onClick={onSwap} />
          </Tooltip>
        )}

        {!embedded && (
          <Dropdown trigger={['click']} menu={moreMenu}>
            <Button size="small" icon={<MoreOutlined />}>导出</Button>
          </Dropdown>
        )}
      </div>

      <div className={`cmp-grid${layout === 'unified' ? ' is-unified' : ''}${wrap ? '' : ' is-nowrap'}`}>
        {layout === 'split' ? (
          <>
            <div className="cmp-head ha" title={labelA}><span>A · {labelA}</span></div>
            <div className="cmp-head hb" title={labelB}><span>B · {labelB}</span></div>
          </>
        ) : (
          <div className="cmp-head hu">
            <span className="hu-a" title={labelA}>− {labelA}</span>
            <span className="hu-sep">/</span>
            <span className="hu-b" title={labelB}>+ {labelB}</span>
          </div>
        )}

        {visibleBlocks.length === 0 ? (
          <div className="cmp-grid-empty">
            {kw ? `没有包含「${kw}」的行` : (onlyChanges ? '两份内容完全一致，没有差异行' : '暂无内容')}
          </div>
        ) : visibleBlocks.map((b, bi) => {
          if (b.type === 'equal') {
            return layout === 'split'
              ? <EqualBlockSplit key={bi} left={b.left} right={b.right} filterKw={kw} />
              : <EqualBlockUnified key={bi} left={b.left} right={b.right} filterKw={kw} />;
          }
          const changeIdx = changes.indexOf(b);
          const isCur = changeIdx === navIdx && changes.length > 0;
          return layout === 'split' ? (
            <DiffBlockSplit
              key={bi}
              block={b}
              active={isCur}
              filterKw={kw}
              regRef={(el) => { refs.current[changeIdx] = el; }}
            />
          ) : (
            <DiffBlockUnified
              key={bi}
              block={b}
              active={isCur}
              filterKw={kw}
              regRef={(el) => { refs.current[changeIdx] = el; }}
            />
          );
        })}
      </div>
    </section>
  );
}
