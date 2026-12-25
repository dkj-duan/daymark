import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Input } from 'antd';
import {
  FileTextOutlined, PictureOutlined, SwapOutlined, ArrowUpOutlined, ArrowDownOutlined,
  ArrowLeftOutlined, FolderOpenOutlined, ClearOutlined, DiffOutlined, InboxOutlined,
  FolderOutlined, SearchOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { allowUserPath } from '../lib/util.js';
import {
  cmpSide, cmpSlotEmpty, emptyCmpSlots, loadCmpMode, loadCmpSlots, placeCmpSlots,
  saveCmpMode, saveCmpSlots, stripInParam,
} from '../features/files/fmShared.jsx';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import ImageCompare from '../components/ImageCompare.jsx';
import '../styles/compare.css';
import '../styles/images.css';

const fileUrl = (p) => `/api/videos/file?path=${encodeURIComponent(p)}`;
const baseName = (p) => String(p || '').split(/[\\/]/).pop();
const joinPath = (dir, rel) => `${dir.replace(/[\\/]+$/, '')}/${rel}`;
const fmtSize = (n) => {
  if (n == null) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
};

/* ---------- 统一结果工具栏：‹ 返回 + 标题 + 统计 chips + 右侧类型控件 ---------- */
function ResultToolbar({ onBack, title, children }) {
  return (
    <div className={`cmp-toolbar${onBack ? '' : ' embedded'}`}>
      {onBack && (
        <Button size="small" className="cmp-back" icon={<ArrowLeftOutlined />}
          onClick={onBack}>返回</Button>
      )}
      {title && <span className="cmp-toolbar-title">{title}</span>}
      {children}
    </div>
  );
}

/* ---------- 文本行渲染：行内字符级高亮 ---------- */
function Tx({ text, segs }) {
  if (text == null) return null;
  if (!segs) return text;
  return segs.map(([t, k], i) => (
    k === 'eq' ? <span key={i}>{t}</span>
      : <mark key={i} className={`cmp-${k}`}>{t}</mark>
  ));
}

/* 相同行块：超过 8 行默认折叠（保留首 3 尾 1） */
function EqualBlock({ left, right }) {
  const [open, setOpen] = useState(false);
  const rows = left;
  const collapsible = rows.length > 8;
  const hidden = collapsible && !open ? rows.length - 4 : 0;
  const shown = collapsible && !open
    ? { head: rows.slice(0, 3), tail: rows.slice(-1) }
    : null;
  return (
    <>
      {(shown ? shown.head : rows).map(([ln, tx], i) => (
        <React.Fragment key={`h${i}`}>
          <div className="cmp-ln eq">{ln}</div>
          <div className="cmp-tx eq">{tx}</div>
          <div className="cmp-ln eq">{right[i]?.[0] ?? ''}</div>
          <div className="cmp-tx eq">{right[i]?.[1] ?? ''}</div>
        </React.Fragment>
      ))}
      {shown && (
        <button type="button" className="cmp-fold" onClick={() => setOpen(true)}>
          ··· 相同内容已折叠（{hidden} 行）· 点击展开 ···
        </button>
      )}
      {shown && shown.tail.map(([ln, tx], i) => (
        <React.Fragment key={`t${i}`}>
          <div className="cmp-ln eq">{ln}</div>
          <div className="cmp-tx eq">{tx}</div>
          <div className="cmp-ln eq">{right[rows.length - 1 + i]?.[0] ?? ''}</div>
          <div className="cmp-tx eq">{right[rows.length - 1 + i]?.[1] ?? ''}</div>
        </React.Fragment>
      ))}
    </>
  );
}

function DiffBlock({ block, regRef }) {
  const rows = Math.max(block.left?.length || 0, block.right?.length || 0);
  const out = [];
  for (let k = 0; k < rows; k += 1) {
    const l = block.left?.[k];
    const r = block.right?.[k];
    out.push(
      <React.Fragment key={k}>
        <div className={`cmp-ln ${l ? block.type : 'void'}`}>{l?.[0] ?? ''}</div>
        <div className={`cmp-tx ${l ? block.type : 'void'}`}>
          <Tx text={l?.[1]} segs={l?.[2]} />
        </div>
        <div className={`cmp-ln ${r ? block.type : 'void'}`}>{r?.[0] ?? ''}</div>
        <div className={`cmp-tx ${r ? block.type : 'void'}`}>
          <Tx text={r?.[1]} segs={r?.[2]} />
        </div>
      </React.Fragment>,
    );
  }
  return (
    <div className="cmp-change" ref={regRef}>
      {out}
    </div>
  );
}

/* ---------- 文本 diff（纯文本 / docx·pdf 逐行内嵌复用） ---------- */
function TextResult({ result, onBack, embedded = false }) {
  const changes = result.blocks.filter((b) => b.type !== 'equal');
  const [navIdx, setNavIdx] = useState(0);
  const [onlyChanges, setOnlyChanges] = useState(false);
  const refs = useRef([]);
  refs.current = [];

  const goto = (idx) => {
    if (!changes.length) return;
    const next = (idx + changes.length) % changes.length;
    setNavIdx(next);
    refs.current[next]?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  };

  return (
    <section className="cmp-result">
      <ResultToolbar onBack={embedded ? null : onBack} title={embedded ? null : '文本对比'}>
        <span className="cmp-chip add">+{result.stats.added} 新增</span>
        <span className="cmp-chip del">−{result.stats.removed} 删除</span>
        <span className="cmp-chip mod">~{result.stats.changed} 修改</span>
        {result.same && <span className="cmp-chip ok">两份内容完全相同</span>}
        <div className="spacer" />
        <span className="cmp-nav-num">
          {changes.length ? `${navIdx + 1}/${changes.length}` : '0/0'}
        </span>
        <Button size="small" icon={<ArrowUpOutlined />} disabled={!changes.length}
          onClick={() => goto(navIdx - 1)} title="上一处变更" />
        <Button size="small" icon={<ArrowDownOutlined />} disabled={!changes.length}
          onClick={() => goto(navIdx + 1)} title="下一处变更" />
        <Button size="small" onClick={() => setOnlyChanges((v) => !v)}>
          {onlyChanges ? '显示全部' : '只看差异'}
        </Button>
      </ResultToolbar>
      <div className="cmp-grid" data-only={onlyChanges || undefined}>
        <div className="cmp-head ha">A（原内容）</div>
        <div className="cmp-head hb">B（新内容）</div>
        {result.blocks.map((b, bi) => {
          if (b.type === 'equal') {
            if (onlyChanges) return null;
            return <EqualBlock key={bi} left={b.left} right={b.right} />;
          }
          return (
            <DiffBlock key={bi} block={b}
              regRef={(el) => { refs.current[changes.indexOf(b)] = el; }} />
          );
        })}
      </div>
    </section>
  );
}

/* ---------- xlsx 网格对比 ---------- */
function GridResult({ result, onBack }) {
  const [sheetIdx, setSheetIdx] = useState(0);
  const sheet = result.sheets[sheetIdx];
  const cols = Math.max(sheet.cols, 1);
  const letters = Array.from({ length: cols }, (_, i) => {
    let s = '';
    let n = i + 1;
    while (n) {
      n -= 1;
      s = String.fromCharCode(65 + (n % 26)) + s;
      n = Math.floor(n / 26);
    }
    return s;
  });
  const template = `44px repeat(${cols}, minmax(64px, 1fr)) 16px 44px repeat(${cols}, minmax(64px, 1fr))`;

  const cell = (v, cls, j, row) => (
    <div key={`${row.t}-${row.nl ?? 'x'}-${row.nr ?? 'y'}-${j}`}
      className={`cmp-xcell ${cls}`} title={v ?? ''}>
      {v ?? ''}
    </div>
  );

  return (
    <section className="cmp-result">
      <ResultToolbar onBack={onBack} title="表格对比">
        <span className="cmp-chip add">+{result.stats.added} 行新增</span>
        <span className="cmp-chip del">−{result.stats.removed} 行删除</span>
        <span className="cmp-chip mod">~{result.stats.changed} 行修改</span>
        {result.same && <span className="cmp-chip ok">两份内容完全相同</span>}
        <div className="spacer" />
        {result.sheets.map((s, i) => (
          <button key={s.name} type="button"
            className={`cmp-chip btn${i === sheetIdx ? ' on' : ''}`}
            onClick={() => setSheetIdx(i)}>
            {s.name}
          </button>
        ))}
      </ResultToolbar>
      <div className="cmp-result-body">
        <div className="cmp-xgrid" style={{ gridTemplateColumns: template }}>
          <div className="cmp-xhead corner">行</div>
          {letters.map((l, i) => <div key={`ha${i}`} className="cmp-xhead">{l}</div>)}
          <div className="cmp-xgut-head" />
          <div className="cmp-xhead corner">行</div>
          {letters.map((l, i) => <div key={`hb${i}`} className="cmp-xhead">{l}</div>)}
          {sheet.rows.map((row, ri) => {
            const w = Math.max(cols, (row.l || row.r || []).length);
            const cl = row.l || [];
            const cr = row.r || [];
            const d = row.d || [];
            const side = (arr, isLeft, k) => {
              if (row.t === 'del' && isLeft) return cell(arr[k], 'x-del', k, row);
              if (row.t === 'add' && !isLeft) return cell(arr[k], 'x-add', k, row);
              if (row.t === 'mod' && arr) {
                return cell(arr[k], d[k] ? 'x-mod' : '', k, row);
              }
              return cell('', 'x-void', k, row);
            };
            return (
              <React.Fragment key={ri}>
                <div className={`cmp-xnum ${row.t}`}>{row.nl ?? ''}</div>
                {Array.from({ length: cols }, (_, k) => side(cl, true, k))}
                <div className="cmp-xgut" />
                <div className={`cmp-xnum ${row.t}`}>{row.nr ?? ''}</div>
                {Array.from({ length: cols }, (_, k) => side(cr, false, k))}
              </React.Fragment>
            );
          })}
        </div>
      </div>
    </section>
  );
}

/* ---------- docx 预览对比（docx-preview 渲染原文 + 块级描色） ---------- */
function DocxResult({ result, pathA, pathB, onBack }) {
  const { message } = AntApp.useApp();
  const [view, setView] = useState('preview');
  const [overlayDone, setOverlayDone] = useState(null);
  const [renderFailed, setRenderFailed] = useState(false);
  const fellBack = useRef(false);
  const leftRef = useRef(null);
  const rightRef = useRef(null);
  const syncing = useRef(false);

  useEffect(() => {
    if (view !== 'preview') return undefined;
    let alive = true;
    (async () => {
      try {
        const { renderAsync } = await import('docx-preview');
        const le = leftRef.current;
        const re = rightRef.current;
        if (!le || !re) return;
        le.innerHTML = '';
        re.innerHTML = '';
        // docx-preview 0.4 的 renderAsync 对字符串不做 fetch（当 base64 解析会报
        // "is this a zip file"），必须先取成 ArrayBuffer 再交给它
        const loadBuf = async (p) => {
          const res = await fetch(fileUrl(p));
          if (!res.ok) throw new Error(`取文件失败（HTTP ${res.status}）`);
          return res.arrayBuffer();
        };
        const [bufA, bufB] = await Promise.all([loadBuf(pathA), loadBuf(pathB)]);
        if (!alive) return;
        // 与文件页预览同款选项：跟随分栏宽度、不分页——列窄，固定 A4 纸宽会横向滚动
        const renderOpts = {
          className: 'cmp-docx-doc',
          inWrapper: true,
          ignoreWidth: true,
          ignoreHeight: true,
          breakPages: false,
          ignoreLastRenderedPageBreak: true,
        };
        await renderAsync(bufA, le, le, renderOpts);
        await renderAsync(bufB, re, re, renderOpts);
        if (!alive) return;
        const apply = (el, items) => {
          const sec = el.querySelector('.cmp-docx-doc-wrapper > section')
            || el.querySelector('section') || el;
          // docx-preview 0.4 起段落包在 section > article 里，块级描色要认 article 这一层
          const container = sec.querySelector('article') || sec;
          const blocks = [...container.children].filter(
            (n) => n.tagName === 'P' || n.tagName === 'TABLE');
          if (blocks.length !== items.length) return false; // 结构对不上就不描色
          blocks.forEach((node, i) => {
            const st = items[i].status;
            if (st === 'mod') node.classList.add('cmp-docx-mod');
            if (st === 'del') node.classList.add('cmp-docx-del');
            if (st === 'add') node.classList.add('cmp-docx-add');
          });
          return true;
        };
        const a = apply(le, result.left);
        const b = apply(re, result.right);
        setOverlayDone(a && b);
      } catch (e) {
        // 样式渲染失败不给白板：docx 响应里随包带着完整文本 diff（result.text），
        // 首次失败自动切「逐行对比」；用户手动切回来时用状态条说明原因
        setRenderFailed(true);
        if (!fellBack.current) {
          fellBack.current = true;
          setView('lines');
          message.warning(`文档样式渲染失败（${e.message || e}），已自动切换到「逐行对比」`);
        }
      }
    })();
    return () => { alive = false; };
  }, [view, pathA, pathB, result, message]);

  const syncScroll = (from, to) => () => {
    if (syncing.current) return;
    syncing.current = true;
    to.scrollTop = from.scrollTop;
    requestAnimationFrame(() => { syncing.current = false; });
  };

  return (
    <section className="cmp-result">
      <ResultToolbar onBack={onBack} title="文档对比">
        <span className="cmp-chip add">+{result.stats.added} 新增</span>
        <span className="cmp-chip del">−{result.stats.removed} 删除</span>
        <span className="cmp-chip mod">~{result.stats.changed} 修改</span>
        {result.same && <span className="cmp-chip ok">两份内容完全相同</span>}
        <div className="spacer" />
        {renderFailed && view === 'preview' && (
          <span className="cmp-chip del">样式渲染不可用，请用「逐行对比」查看</span>
        )}
        {overlayDone === false && !renderFailed && (
          <span className="cmp-chip">文档结构特殊，改动描色不可用（预览仍可查看）</span>
        )}
        <button type="button" className={`cmp-chip btn${view === 'preview' ? ' on' : ''}`}
          onClick={() => setView('preview')}>原文预览</button>
        <button type="button" className={`cmp-chip btn${view === 'lines' ? ' on' : ''}`}
          onClick={() => setView('lines')}>逐行对比</button>
      </ResultToolbar>
      {view === 'preview' ? (
        <div className="cmp-docx-panes">
          <div className="cmp-docx-pane" ref={leftRef}
            onScroll={syncScroll(leftRef.current, rightRef.current)} />
          <div className="cmp-docx-pane" ref={rightRef}
            onScroll={syncScroll(rightRef.current, leftRef.current)} />
        </div>
      ) : (
        <div className="cmp-result-body">
          <TextResult result={result.text} embedded />
        </div>
      )}
    </section>
  );
}

/* ---------- pdf：逐页预览 + 逐行文本 ---------- */
function PdfResult({ result, onBack }) {
  const [view, setView] = useState('pages');
  const changedPages = result.pages.filter((p) => !p.same).length;

  return (
    <section className="cmp-result">
      <ResultToolbar onBack={onBack} title="PDF 对比">
        <span className="cmp-chip">{result.pages.length} 页</span>
        <span className={`cmp-chip ${changedPages ? 'mod' : 'ok'}`}>
          {changedPages ? `${changedPages} 页有差异` : '全部页面一致'}
        </span>
        <div className="spacer" />
        <button type="button" className={`cmp-chip btn${view === 'pages' ? ' on' : ''}`}
          onClick={() => setView('pages')}>页面预览</button>
        <button type="button" className={`cmp-chip btn${view === 'lines' ? ' on' : ''}`}
          onClick={() => setView('lines')}>逐行对比</button>
      </ResultToolbar>
      <div className="cmp-result-body">
        {view === 'pages' ? (
          <div className="cmp-pdf-pages">
            {result.pages.map((p) => (
              <div key={p.n} className="cmp-pdf-row">
                <div className="cmp-pdf-tag">
                  <span className={`cmp-chip ${p.same ? 'ok' : 'mod'}`}>
                    第 {p.n} 页{p.same ? '' : ' · 有差异'}
                  </span>
                </div>
                <div className="cmp-pdf-imgs">
                  <figure>
                    {p.a ? <img src={p.a} alt={`A 第${p.n}页`} /> : <span className="cmp-void">此页不存在</span>}
                    <figcaption>A</figcaption>
                  </figure>
                  <figure>
                    {p.b ? <img src={p.b} alt={`B 第${p.n}页`} /> : <span className="cmp-void">此页不存在</span>}
                    <figcaption>B</figcaption>
                  </figure>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <TextResult result={result.text} embedded />
        )}
      </div>
    </section>
  );
}

/* ---------- 图片对比 ---------- */
function ImageResult({ result, onBack }) {
  const [view, setView] = useState('blend');
  const [blend, setBlend] = useState(50);
  const [fade, setFade] = useState(50);
  const canDiff = result.same_size && result.diff_url;
  const VIEWS = [
    ['blend', '滑动对比'], ['fade', '淡化对比'],
    ['side', '左右对比'], ['diff', '差异高亮'],
  ];

  /* 淡化对比：在图上左右拖动调整 A 图不透明度（替代滑条） */
  const fadeBoxRef = useRef(null);
  const fadeDrag = useRef(false);
  const setFadeFromX = (clientX) => {
    const el = fadeBoxRef.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    if (!r.width) return;
    const p = ((clientX - r.left) / r.width) * 100;
    setFade(Math.min(100, Math.max(0, Math.round(p * 10) / 10)));
  };

  return (
    <section className="cmp-result">
      <ResultToolbar onBack={onBack} title="图片对比">
        {result.identical ? <span className="cmp-chip ok">两张图完全相同</span> : null}
        <span className="cmp-chip">A：{result.size_a[0]}×{result.size_a[1]}</span>
        <span className="cmp-chip">B：{result.size_b[0]}×{result.size_b[1]}</span>
        {result.changed_ratio != null && (
          <span className={`cmp-chip ${result.changed_ratio > 0 ? 'mod' : 'ok'}`}>
            差异像素 {(result.changed_ratio * 100).toFixed(2)}%
          </span>
        )}
        <div className="spacer" />
        {canDiff && VIEWS.map(([v, label]) => (
          <button key={v} type="button"
            className={`cmp-chip btn${view === v ? ' on' : ''}`}
            onClick={() => setView(v)}>{label}</button>
        ))}
      </ResultToolbar>
      <div className="cmp-result-body">
        {!result.same_size && (
          <div className="cmp-warn">两张图片尺寸不同，无法逐像素对比，仅支持并排查看。</div>
        )}
        {view === 'side' && (
          <div className="cmp-img-side">
            <figure><img src={fileUrl(result.left.path)} alt="A" /><figcaption>A</figcaption></figure>
            <figure><img src={fileUrl(result.right.path)} alt="B" /><figcaption>B</figcaption></figure>
          </div>
        )}
        {view === 'diff' && canDiff && (
          <div className="cmp-img-one"><img src={result.diff_url} alt="差异热区" /></div>
        )}
        {view === 'blend' && canDiff && (
          <ImageCompare
            leftUrl={fileUrl(result.left.path)}
            rightUrl={fileUrl(result.right.path)}
            pos={blend}
            onPosChange={setBlend}
            leftAlt="A"
            rightAlt="B"
            style={{ width: '100%' }}
          />
        )}
        {view === 'fade' && canDiff && (
          <div
            ref={fadeBoxRef}
            className="cmp-blend-view cmp-fade-drag"
            onPointerDown={(e) => {
              e.preventDefault();
              fadeDrag.current = true;
              try { e.currentTarget.setPointerCapture(e.pointerId); } catch { /* ignore */ }
              setFadeFromX(e.clientX);
            }}
            onPointerMove={(e) => { if (fadeDrag.current) setFadeFromX(e.clientX); }}
            onPointerUp={(e) => {
              fadeDrag.current = false;
              try { e.currentTarget.releasePointerCapture(e.pointerId); } catch { /* ignore */ }
            }}
            onPointerCancel={() => { fadeDrag.current = false; }}
          >
            <img src={fileUrl(result.right.path)} alt="B" />
            <img src={fileUrl(result.left.path)} alt="A" style={{ opacity: fade / 100 }} />
            <div className="cmp-fade-bar" style={{ width: `${fade}%` }} />
          </div>
        )}
      </div>
    </section>
  );
}

/* ---------- 目录对比：三组文件清单，点「对比」跳回文件模式逐个看差异 ---------- */
const DIR_TABS = [
  ['changed', '内容不同', 'mod'],
  ['left_only', '仅在 A', 'del'],
  ['right_only', '仅在 B', 'add'],
];
/* 每个页签自己的总数键。必须按「页签自身」取，不能按当前选中的页签取——
   否则三个页签会一起显示当前页签的数字（曾经就是这样：截图里
   chips 写着 11 仅在 A / 16 仅在 B，三个页签却全是 0）。 */
const DIR_TOTAL_KEY = {
  changed: 'changed_total',
  left_only: 'left_only_total',
  right_only: 'right_only_total',
};

function DirResult({ result, onBack, onOpenDiff }) {
  const s = result.stats;
  const [tab, setTab] = useState('changed');
  const rows = result[tab] || [];
  const rowOf = (r, kind) => (
    <div key={`${kind}-${r.rel}`} className="cmp-dir-row">
      <span className="rel" title={r.rel}>{r.rel}</span>
      {kind === 'changed' ? (
        <>
          <span className="size" title="A 侧大小">{fmtSize(r.size_l)}</span>
          <span className="size" title="B 侧大小">{fmtSize(r.size_r)}</span>
          <Button size="small" type="text" icon={<DiffOutlined />}
            onClick={() => onOpenDiff(r.rel)} title="逐行查看该文件的差异">对比</Button>
        </>
      ) : (
        <>
          <span className="size">{fmtSize(r.size)}</span>
          <span className="size" />
          <span className="cmp-dir-hint">{kind === 'left_only' ? 'B 侧没有' : 'A 侧没有'}</span>
        </>
      )}
    </div>
  );
  return (
    <section className="cmp-result">
      <ResultToolbar onBack={onBack} title="目录对比">
        <span className="cmp-chip">A：{s.left_files} 个文件</span>
        <span className="cmp-chip">B：{s.right_files} 个文件</span>
        {s.same > 0 && <span className="cmp-chip ok">{s.same} 个相同</span>}
        <span className={`cmp-chip ${s.changed_total ? 'mod' : 'ok'}`}>
          {s.changed_total} 个不同
        </span>
        <span className="cmp-chip del">{s.left_only_total} 仅在 A</span>
        <span className="cmp-chip add">{s.right_only_total} 仅在 B</span>
        {s.hash_unknown > 0 && (
          <span className="cmp-chip" title="超出单次内容比对预算，未逐字节校验">
            {s.hash_unknown} 个待确认
          </span>
        )}
        <div className="spacer" />
        <span className="cmp-chip">{s.ms} ms</span>
      </ResultToolbar>
      <div className="cmp-result-body">
        <div className="cmp-dir-tabs">
          {DIR_TABS.map(([key, label, tone]) => (
            <button key={key} type="button"
              className={`cmp-chip btn${tab === key ? ` on ${tone}` : ''}`}
              onClick={() => setTab(key)}>
              {label} {s[DIR_TOTAL_KEY[key]]}
            </button>
          ))}
          {result.truncated[tab] && (
            <span className="cmp-dir-hint">数量过多，仅显示前 {rows.length} 条（总数以上方为准）</span>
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
                  <span className="cmp-dir-hint" />
                </>
              ) : (
                <>
                  <span className="size">大小</span>
                  <span className="size" />
                  <span className="cmp-dir-hint" />
                </>
              )}
            </div>
            {rows.map((r) => rowOf(r, tab))}
          </div>
        ) : (
          <div className="cmp-dir-empty">
            {tab !== 'changed'
              ? '这一侧没有独有文件'
              : (s.left_only_total || s.right_only_total)
                /* 没有「同名但内容不同」的文件时，别只说「没有不同」——
                   两侧各自独有的文件恰恰是这次对比的主要结论，要指路。 */
                ? `没有内容不同的同名文件；仅 A 独有 ${s.left_only_total} 个、仅 B 独有 ${s.right_only_total} 个（见上方面签）`
                : '两个目录没有内容不同的文件'}
          </div>
        )}
      </div>
    </section>
  );
}

/* ---------- 主页面：全屏两态工作台（输入态 ⇄ 结果态） ---------- */
export default function ComparePage({ initialIn, initialIns, clipA = '', clipB = '' }) {
  const { message } = AntApp.useApp();
  /* 默认页签：上次用的还在就用它；否则落「有内容」的那个页签——
     一次选两个图片自动跳过来时（URL 不带模式），不能停在空的文本页签上 */
  const [mode, setMode] = useState(() => {
    const saved = loadCmpMode();
    const slots = loadCmpSlots();
    const has = (m) => !cmpSlotEmpty(slots[m].A) || !cmpSlotEmpty(slots[m].B);
    if ((saved === 'text' || saved === 'image' || saved === 'dir') && (saved === 'dir' || has(saved))) {
      return saved;
    }
    if (has('text')) return 'text';
    if (has('image')) return 'image';
    return 'text';
  });
  const [view, setView] = useState('input');
  // 每个 tab 的 A/B 源相互独立：切模式不带文件过去，切回来也不丢
  const [srcs, setSrcs] = useState(() => {
    const slot = () => ({
      A: { text: '', path: '', name: '' },
      B: { text: '', path: '', name: '' },
    });
    const saved = loadCmpSlots();   // 上次「发去内容对比」留下的 A/B（跨页跨目录收集）
    return {
      text: { A: cmpSide(saved?.text?.A), B: cmpSide(saved?.text?.B) },
      image: { A: cmpSide(saved?.image?.A), B: cmpSide(saved?.image?.B) },
      dir: slot(),
    };
  });

  /* 槽位随编辑实时回写（清空一侧 → 下次「发去」补那一侧；换 A/B 也跟随） */
  useEffect(() => { saveCmpSlots(srcs); }, [srcs]);
  useEffect(() => { saveCmpMode(mode); }, [mode]);
  /* 抓包页「在内容对比页打开」交棒（sessionStorage 一次性消费，不写磁盘） */
  useEffect(() => {
    let raw = null;
    try {
      raw = sessionStorage.getItem('daymark_compare_handoff');
      if (raw) sessionStorage.removeItem('daymark_compare_handoff');
    } catch {
      return;
    }
    if (!raw) return;
    try {
      const data = JSON.parse(raw);
      if (data?.left || data?.right) {
        setMode('text');
        setSrcs((prev) => ({
          ...prev,
          text: {
            A: { text: String(data.left || ''), path: '', name: 'Request' },
            B: { text: String(data.right || ''), path: '', name: 'Response' },
          },
        }));
      }
    } catch {
      // 忽略损坏的交棒数据
    }
  }, []);
  /* 退出对比页 = 这次对比结束：清掉 A/B 槽位（2026-10 用户口径）——否则旧的 A/B
     一直占位，「发去内容对比」新文件会被「两格已满」挡住；文件页的收集通知卡也随之消失。
     收集阶段本来就发生在文件页（单发不跳转），不会打断收集流程 */
  useEffect(() => () => { saveCmpSlots(emptyCmpSlots()); }, []);
  const srcA = srcs[mode].A;
  const srcB = srcs[mode].B;
  const setSide = (side, updater) => setSrcs((prev) => ({
    ...prev,
    [mode]: {
      ...prev[mode],
      [side]: typeof updater === 'function' ? updater(prev[mode][side]) : updater,
    },
  }));
  const setSrcA = (u) => setSide('A', u);
  const setSrcB = (u) => setSide('B', u);

  /* 文件管理「发去内容对比」交棒（走 ?in= 的入口：搜索小窗 / 旧链接）：
     填充规则与文件页共用 placeCmpSlots——按类型填「第一个空槽」，两格已满不覆盖。
     （文件页单个发送留在那边只提醒，不会经过这里；一次选两个才会直接跳来） */
  useEffect(() => {
    const ins = (initialIns && initialIns.length) ? initialIns : (initialIn ? [initialIn] : []);
    if (!ins.length) return undefined;
    const plan = placeCmpSlots(srcs, ins);
    if (plan.placed) setSrcs(plan.next);
    if (plan.mode) setMode(plan.mode);
    if (plan.leftover > 0) {
      message.info(plan.placed
        ? `已填入 ${plan.placed} 个；对比页两格已满，其余 ${plan.leftover} 个未覆盖`
        : '对比页 A / B 已就位——本次发送未覆盖已选好的文件');
    } else if (plan.complete) {
      message.success('A / B 已就位，可以开始对比');
    } else if (plan.placed) {
      message.success('已放入对比——再发一个文件即凑齐（可从任意目录再发）');
    }
    stripInParam();
    return undefined;
  }, [initialIn, initialIns]);  // eslint-disable-line react-hooks/exhaustive-deps
  const [textResult, setTextResult] = useState(null);
  const [imgResult, setImgResult] = useState(null);
  const [dirResult, setDirResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [pdfMissing, setPdfMissing] = useState(false);
  const [installingPdf, setInstallingPdf] = useState(false);
  const [dragSide, setDragSide] = useState(null);
  const autoRunRef = useRef(false);   // 目录→文件对比跳转后自动执行一次

  /* 选中即预览（2026-10-16 用户口径）：文本模式下每侧载入文件后，直接把
     抽取出的内容铺进卡片——不用先点「开始对比」才看得到。预览与对比走
     同一条解析链（/api/compare/peek → compare.peek_text），所见即将比。
     防抖 200ms（连换文件只拉最后一次）；序号防串台（过期响应直接丢）。 */
  const [peek, setPeek] = useState({ A: null, B: null });
  const [peekBump, setPeekBump] = useState(0);   // 装完 PDF 支持后 +1 强制重拉
  const peekRef = useRef(peek);
  peekRef.current = peek;
  const peekSeq = useRef({ A: 0, B: 0 });
  useEffect(() => {
    if (mode !== 'text') return undefined;
    const timers = [];
    const load = (side, path) => {
      const seq = (peekSeq.current[side] += 1);
      setPeek((p) => ({ ...p, [side]: { path, status: 'loading' } }));
      api('POST', '/api/compare/peek', { path }).then((d) => {
        if (peekSeq.current[side] !== seq) return;
        setPdfMissing(false);
        setPeek((p) => ({ ...p, [side]: { path, status: 'ok', ...d } }));
      }).catch((e) => {
        if (peekSeq.current[side] !== seq) return;
        if (/pymupdf/i.test(e.message || '')) setPdfMissing(true);
        setPeek((p) => ({ ...p, [side]: { path, status: 'err', error: e.message } }));
      });
    };
    for (const [side, src] of [['A', srcA], ['B', srcB]]) {
      const cur = peekRef.current[side];
      if (!src.path) {
        if (cur) setPeek((p) => ({ ...p, [side]: null }));
        continue;
      }
      if (cur && cur.path === src.path && cur.status !== 'err') continue;
      timers.push(setTimeout(() => load(side, src.path), 200));
    }
    return () => timers.forEach((t) => clearTimeout(t));
  }, [mode, srcA.path, srcB.path, peekBump]);   // eslint-disable-line react-hooks/exhaustive-deps

  const hasResult = !!(textResult || imgResult || dirResult);

  /* 结果态按 Esc 返回输入态 */
  useEffect(() => {
    if (view !== 'result') return undefined;
    const onKey = (e) => {
      if (e.key !== 'Escape' || e.defaultPrevented) return;
      e.preventDefault();
      setView('input');
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [view]);

  const uploadFile = async (file) => {
    const res = await fetch(`/api/compare/upload?name=${encodeURIComponent(file.name)}`, {
      method: 'POST', body: file,
    });
    const d = await res.json().catch(() => ({}));
    if (!res.ok || !d.path) throw new Error(d.error || '上传失败');
    return d.path;
  };

  const applyDroppedFile = async (side, file) => {
    if (mode === 'dir') {
      message.info('文件夹模式请点「选择文件夹」或直接粘贴路径，不支持拖放');
      return;
    }
    const set = side === 'A' ? setSrcA : setSrcB;
    const name = file.name || 'file';
    const dot = name.lastIndexOf('.');
    const ext = dot >= 0 ? name.slice(dot).toLowerCase() : '';
    try {
      if (mode === 'image') {
        if (!['.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp'].includes(ext)) {
          message.warning('请拖入图片文件（png / jpg / webp / gif / bmp）');
          return;
        }
        const path = await uploadFile(file);
        set({ text: '', path, name });
        return;
      }
      const docExts = ['.docx', '.xlsx', '.pptx', '.pdf'];
      const textExts = ['.txt', '.md', '.log', '.json', '.xml', '.csv', '.yml',
        '.yaml', '.ini', '.html', '.css', '.js', '.py'];
      if (docExts.includes(ext)) {
        const path = await uploadFile(file);
        set({ text: '', path, name });
        return;
      }
      if (textExts.includes(ext) || (file.type || '').startsWith('text/')) {
        const reader = new FileReader();
        reader.onload = () => set({ text: String(reader.result || ''), path: '', name });
        reader.readAsText(file, 'utf-8');
        return;
      }
      message.warning('不支持的文件类型');
    } catch (e) {
      message.error(e.message);
    }
  };

  const installPdf = async (retry) => {
    setInstallingPdf(true);
    try {
      const d = await api('POST', '/api/compare/install-pdf', {});
      if (d.ok) {
        message.success(d.message || 'PDF 支持安装成功');
        setPdfMissing(false);
        setPeek({ A: null, B: null });          // 之前因缺 PyMuPDF 报错的预览重拉
        setPeekBump((x) => x + 1);
        if (retry) await run();
      } else {
        message.error(d.message || '安装失败');
      }
    } catch (e) {
      message.error(e.message);
    } finally {
      setInstallingPdf(false);
    }
  };

  const pickFile = async (side) => {
    const apiObj = window.pywebview?.api;
    if (!apiObj?.pick_compare_file) {
      message.info('选择文件需在桌面端使用；浏览器模式可直接粘贴文本/手动输入路径');
      return;
    }
    const p = await apiObj.pick_compare_file(mode === 'image' ? 'image' : 'text');
    if (!p) return;
    allowUserPath(p);
    const patch = { path: p, name: baseName(p) };
    (side === 'A' ? setSrcA : setSrcB)((prev) => ({
      ...prev, ...patch, text: mode === 'text' ? '' : prev.text,
    }));
  };

  const pickFolder = async (side) => {
    const apiObj = window.pywebview?.api;
    if (!apiObj?.pick_folder) {
      message.info('选择文件夹需在桌面端使用；浏览器模式可直接手动输入路径');
      return;
    }
    const p = await apiObj.pick_folder(side === 'A' ? srcA.path : srcB.path);
    if (!p) return;
    (side === 'A' ? setSrcA : setSrcB)((prev) => ({ ...prev, path: p, name: baseName(p) }));
  };

  const swap = () => {
    setSrcA(srcB); setSrcB(srcA);
    setPeek((p) => ({ A: p.B, B: p.A }));   // 预览跟着换侧（路径没变，不重拉）
  };
  const clearSide = (side) => (side === 'A' ? setSrcA : setSrcB)({ text: '', path: '', name: '' });
  const clearAll = () => {
    setSrcA({ text: '', path: '', name: '' });
    setSrcB({ text: '', path: '', name: '' });
    setTextResult(null);
    setImgResult(null);
    setDirResult(null);
    setView('input');
  };

  /* 目录对比结果里点某文件 → 切回文件模式预填两侧路径并自动对比 */
  const openDiff = (rel) => {
    if (!dirResult) return;
    autoRunRef.current = true;
    setTextResult(null);
    setImgResult(null);
    setMode('text');
    // 直接写 text 槽：此渲染闭包里 mode 还是 dir，走包装 setter 会写进 dir 槽
    setSrcs((prev) => ({
      ...prev,
      text: {
        ...prev.text,
        A: { text: '', path: joinPath(dirResult.left, rel), name: baseName(rel) },
        B: { text: '', path: joinPath(dirResult.right, rel), name: baseName(rel) },
      },
    }));
    setView('input');
  };

  /* 剪贴板小窗多选 2 条 → 一键对比交棒（#/compare?clip_a=&clip_b=） */
  useEffect(() => {
    if (!clipA || !clipB) return undefined;
    let alive = true;
    api('GET', `/api/clipboard/compare-pair?a=${encodeURIComponent(clipA)}&b=${encodeURIComponent(clipB)}`)
      .then((d) => {
        if (!alive || !d) return;
        const m = d.mode === 'image' ? 'image' : 'text';
        autoRunRef.current = true;
        setTextResult(null);
        setImgResult(null);
        setDirResult(null);
        setMode(m);
        if (m === 'image') {
          if (d.left?.path) allowUserPath(d.left.path);
          if (d.right?.path) allowUserPath(d.right.path);
          setSrcs((prev) => ({
            ...prev,
            image: {
              A: { text: '', path: d.left?.path || '', name: d.left?.name || '剪贴板图片 A' },
              B: { text: '', path: d.right?.path || '', name: d.right?.name || '剪贴板图片 B' },
            },
          }));
        } else {
          setSrcs((prev) => ({
            ...prev,
            text: {
              A: { text: String(d.left?.text || ''), path: '', name: d.left?.name || '剪贴板 A' },
              B: { text: String(d.right?.text || ''), path: '', name: d.right?.name || '剪贴板 B' },
            },
          }));
        }
        setView('input');
        history.replaceState(null, '', '#/compare');
      })
      .catch((e) => {
        if (alive) message.error(e.message || '读取剪贴板对比内容失败');
      });
    return () => { alive = false; };
  }, [clipA, clipB, message]);

  /* openDiff / 剪贴板对比预填完成后自动跑一次（等 state 真正落定） */
  useEffect(() => {
    if (!autoRunRef.current) return;
    const ready = mode === 'text'
      ? ((srcA.path || srcA.text.trim()) && (srcB.path || srcB.text.trim()))
      : (srcA.path && srcB.path);
    if (!ready) return;
    autoRunRef.current = false;
    run();
  }, [mode, srcA, srcB]);  // eslint-disable-line react-hooks/exhaustive-deps

  const run = async () => {
    if (mode === 'dir') {
      if (!srcA.path || !srcB.path) { message.warning('请先选择两个文件夹'); return; }
      setLoading(true);
      try {
        const d = await api('POST', '/api/compare/dirs',
          { left: srcA.path, right: srcB.path });
        setDirResult(d);
        setTextResult(null);
        setImgResult(null);
        setView('result');
        if (d.stats.changed_total === 0 && d.stats.left_only_total === 0
            && d.stats.right_only_total === 0) {
          message.success('两个目录内容完全一致');
        }
      } catch (e) {
        message.error(e.message);
      } finally {
        setLoading(false);
      }
      return;
    }
    if (mode === 'text') {
      if (!srcA.text.trim() && !srcA.path) { message.warning('A 侧内容为空'); return; }
      if (!srcB.text.trim() && !srcB.path) { message.warning('B 侧内容为空'); return; }
      setLoading(true);
      try {
        const d = await api('POST', '/api/compare/text', {
          left: srcA.path ? { path: srcA.path } : { text: srcA.text },
          right: srcB.path ? { path: srcB.path } : { text: srcB.text },
        });
        setPdfMissing(false);
        setTextResult(d);
        setImgResult(null);
        setView('result');
        if (d.same) message.success('两份内容完全相同');
      } catch (e) {
        if (/pymupdf/i.test(e.message || '')) setPdfMissing(true);
        message.error(e.message);
      } finally {
        setLoading(false);
      }
    } else {
      if (!srcA.path || !srcB.path) { message.warning('请先选择两张图片'); return; }
      setLoading(true);
      try {
        const d = await api('POST', '/api/compare/image', {
          left: { path: srcA.path }, right: { path: srcB.path },
        });
        setImgResult(d);
        setTextResult(null);
        setView('result');
      } catch (e) {
        message.error(e.message);
      } finally {
        setLoading(false);
      }
    }
  };

  const renderTextKind = () => {
    if (!textResult) return null;
    if (textResult.type === 'grid') return <GridResult result={textResult} onBack={() => setView('input')} />;
    if (textResult.type === 'docx') {
      return (
        <DocxResult result={textResult} pathA={srcA.path} pathB={srcB.path}
          onBack={() => setView('input')} />
      );
    }
    if (textResult.type === 'pdf') return <PdfResult result={textResult} onBack={() => setView('input')} />;
    return <TextResult result={textResult} onBack={() => setView('input')} />;
  };

  /* 切模式清掉上一模式的结果，避免「查看结果」串台 */
  const switchMode = (m) => {
    if (m === mode) return;
    setMode(m);
    setTextResult(null);
    setImgResult(null);
    setDirResult(null);
    setView('input');
    autoRunRef.current = false;
  };

  /* 选中即预览的内容条目：只认「与当前 src.path 对得上」的缓存——
     换文件后旧预览绝不能挂在卡片上（防抖窗口里会短暂对不上） */
  const peekFor = (side, src) => {
    const pk = peek[side];
    return pk && pk.path === src.path ? pk : null;
  };

  const srcCard = (side, src, setSrc) => (
    <div
      className={`cmp-card side-${side.toLowerCase()}${dragSide === side ? ' drag' : ''}`}
      onDragOver={(e) => { e.preventDefault(); setDragSide(side); }}
      onDragLeave={() => setDragSide((s) => (s === side ? null : s))}
      onDrop={(e) => {
        e.preventDefault();
        setDragSide(null);
        const f = e.dataTransfer.files && e.dataTransfer.files[0];
        if (f) applyDroppedFile(side, f);
      }}
    >
      <div className="cmp-card-head">
        <span className="cmp-badge">{side}</span>
        <span className="cmp-name" title={src.path || ''}>
          {src.path ? src.name : (mode === 'dir' ? '未选择文件夹'
            : mode === 'text' ? '粘贴文本' : '未选择图片')}
        </span>
        <div className="spacer" />
        {mode === 'dir' && (
          <Button size="small" type="text" icon={<FolderOpenOutlined />}
            onClick={() => pickFolder(side)}>选择文件夹</Button>
        )}
        {mode === 'text' && (
          <Button size="small" type="text" icon={<FileTextOutlined />}
            onClick={() => pickFile(side)}>载入文件</Button>
        )}
        {mode === 'image' && (
          <Button size="small" type="text" icon={<FolderOpenOutlined />}
            onClick={() => pickFile(side)}>选择图片</Button>
        )}
        <Button size="small" type="text" danger icon={<ClearOutlined />}
          onClick={() => clearSide(side)} title="清空" />
      </div>
      {mode === 'dir' ? (
        src.path ? (
          /* 已填路径：与文本模式 .cmp-loaded 同款，一眼看出这侧已就绪 */
          <div className="cmp-loaded">
            <FolderOpenOutlined className="icon" />
            <div className="meta">
              <div className="fn">{src.name || baseName(src.path) || src.path}</div>
              <div className="sub">对比两棵目录树：内容不同 / 仅一侧存在的文件</div>
            </div>
          </div>
        ) : (
          /* 未填：与文本 / 图片空态同一套大号虚线热区，路径输入并排在热区上方。
             文件夹不支持拖放，所以文案说破「点选 / 粘贴」两条路。 */
          <div className="cmp-dir-pick">
            <Input
              value={src.path}
              placeholder="粘贴文件夹路径，或点下方选择"
              onChange={(e) => setSrc((prev) => ({ ...prev, path: e.target.value, name: baseName(e.target.value) }))}
              allowClear
            />
            <div className="cmp-upload" onClick={() => pickFolder(side)}>
              <FolderOpenOutlined className="icon" />
              <div className="t1">点击选择文件夹</div>
              <div className="t2">内容不同 / 仅一侧存在的文件 · 不支持拖放</div>
            </div>
          </div>
        )
      ) : mode === 'text' ? (
        src.path ? (
          peekFor(side, src)?.status === 'ok' ? (
            <>
              <div className="cmp-peek">{peekFor(side, src).text || '（空文件）'}</div>
              <div className="cmp-peek-foot">
                {peekFor(side, src).truncated
                  ? `仅预览前 ${peekFor(side, src).shown_lines} 行（共 ${peekFor(side, src).total_lines} 行）`
                  : `共 ${peekFor(side, src).total_lines} 行`}
              </div>
            </>
          ) : (
            <div className="cmp-loaded">
              <FileTextOutlined className="icon" />
              <div className="meta">
                <div className="fn">{src.name}</div>
                <div className={`sub${peekFor(side, src)?.status === 'err' ? ' err' : ''}`}>
                  {peekFor(side, src)?.status === 'err'
                    ? peekFor(side, src).error
                    : '正在读取内容预览…'}
                </div>
              </div>
            </div>
          )
        ) : src.text ? (
          <Input.TextArea
            value={src.text}
            placeholder="在此粘贴内容，或直接把文件拖进这张卡片…"
            onChange={(e) => setSrc((prev) => ({ ...prev, text: e.target.value }))}
            variant="borderless"
            className="cmp-textarea"
          />
        ) : (
          <div className="cmp-upload" onClick={() => pickFile(side)}>
            <InboxOutlined className="icon" />
            <div className="t1">点击选择，或把文件拖到这里</div>
            <div className="t2">文本 / 代码 / docx / xlsx / pptx / pdf</div>
          </div>
        )
      ) : src.path ? (
        <div className="cmp-img-slot has" onClick={() => pickFile(side)}>
          <img src={fileUrl(src.path)} alt={src.name} />
        </div>
      ) : (
        <div className="cmp-upload" onClick={() => pickFile(side)}>
          <PictureOutlined className="icon" />
          <div className="t1">点击选择，或把图片拖到这里</div>
          <div className="t2">png / jpg / webp / gif / bmp</div>
        </div>
      )}
    </div>
  );

  return (
    <div className="page-compare">
      {/* 页头：全站统一（components/PageHead.jsx）。对比模式走第二行 tools（SegTabs），
          「清空」是唯一破坏性动作走 acts；输入态的主操作行（.cmp-actions）留在工作台里 */}
      <PageHead
        icon={<DiffOutlined />}
        title="内容对比"
        sub={mode === 'dir'
          ? '对比两棵目录树，找内容不同 / 仅一侧存在的文件；大目录自动走哈希预算'
          : '支持文本、代码与 docx / xlsx / pptx / pdf（自动抽取内容）；图片支持 png / jpg / webp / gif / bmp'}
        tools={(
          <SegTabs
            items={[
              { value: 'text', label: '文本', icon: <FileTextOutlined /> },
              { value: 'image', label: '图片', icon: <PictureOutlined /> },
              { value: 'dir', label: '文件夹', icon: <FolderOutlined /> },
            ]}
            value={mode}
            onChange={switchMode}
            ariaLabel="对比模式"
          />
        )}
        acts={(
          <Button danger icon={<ClearOutlined />} onClick={clearAll}>清空</Button>
        )}
      />

      {view === 'input' ? (
        <>
          <div className="cmp-sources">
            {srcCard('A', srcA, setSrcA)}
            <div className="cmp-swap-wrap">
              <button type="button" className="cmp-swap" title="交换 A / B" onClick={swap}>
                <SwapOutlined />
              </button>
            </div>
            {srcCard('B', srcB, setSrcB)}
          </div>

          <div className="cmp-actions">
            <Button type="primary" size="large" icon={<DiffOutlined />}
              loading={loading} onClick={run}>
              开始对比
            </Button>
            {hasResult && (
              <Button size="large" onClick={() => setView('result')}>
                查看结果
              </Button>
            )}
          </div>

          {pdfMissing && (
            <div className="cmp-pdf-install">
              <span>对比 PDF 需要安装 PyMuPDF 组件（约 20MB，走国内镜像，无需任何代理）。</span>
              <Button type="primary" size="small" loading={installingPdf}
                onClick={() => installPdf(true)}>
                一键安装 PDF 支持
              </Button>
            </div>
          )}
        </>
      ) : (
        <>
          {dirResult && (
            <DirResult result={dirResult} onBack={() => setView('input')}
              onOpenDiff={openDiff} />
          )}
          {textResult && renderTextKind()}
          {imgResult && <ImageResult result={imgResult} onBack={() => setView('input')} />}
        </>
      )}
    </div>
  );
}
