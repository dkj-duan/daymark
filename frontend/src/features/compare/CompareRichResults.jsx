import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button } from 'antd';
import { ArrowLeftOutlined } from '@ant-design/icons';
import CompareTextResult from './CompareTextResult.jsx';
import { fileUrl } from './compareUtils.js';

/* ---------- xlsx 网格对比（新增只看差异行） ---------- */
export function GridResult({ result, onBack }) {
  const [sheetIdx, setSheetIdx] = useState(0);
  const [onlyDiff, setOnlyDiff] = useState(false);
  const sheet = result.sheets[sheetIdx] || result.sheets[0];
  const cols = Math.max(sheet?.cols || 1, 1);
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
  const template = `44px repeat(${cols}, minmax(72px, 1fr)) 14px 44px repeat(${cols}, minmax(72px, 1fr))`;
  const rows = onlyDiff ? (sheet?.rows || []).filter((r) => r.t !== 'eq') : (sheet?.rows || []);

  const cell = (v, cls, j, row) => (
    <div key={`${row.t}-${row.nl ?? 'x'}-${row.nr ?? 'y'}-${j}`}
      className={`cmp-xcell ${cls}`} title={v ?? ''}>
      {v ?? ''}
    </div>
  );

  return (
    <section className="cmp-result">
      <div className="cmp-toolbar">
        <Button size="small" className="cmp-back" icon={<ArrowLeftOutlined />} onClick={onBack}>编辑源</Button>
        <span className="cmp-toolbar-title">表格对比</span>
        <div className="cmp-stat-group">
          <span className="cmp-chip add">+{result.stats.added} 新增</span>
          <span className="cmp-chip del">−{result.stats.removed} 删除</span>
          <span className="cmp-chip mod">~{result.stats.changed} 修改</span>
          {result.same && <span className="cmp-chip ok">完全一致</span>}
        </div>
        <div className="spacer" />
        <button
          type="button"
          className={`cmp-chip btn${onlyDiff ? ' on' : ''}`}
          onClick={() => setOnlyDiff((v) => !v)}
        >
          只看差异行
        </button>
        <div className="cmp-opt-group">
          {result.sheets.map((s, i) => (
            <button key={s.name} type="button"
              className={`cmp-chip btn${i === sheetIdx ? ' on' : ''}`}
              onClick={() => setSheetIdx(i)}>
              {s.name}
            </button>
          ))}
        </div>
      </div>

      <div className="cmp-result-body cmp-xwrap">
        {rows.length === 0 ? (
          <div className="cmp-grid-empty">当前工作表没有差异行</div>
        ) : (
          <div className="cmp-xgrid" style={{ gridTemplateColumns: template }}>
            <div className="cmp-xhead corner">行</div>
            {letters.map((l, i) => <div key={`ha${i}`} className="cmp-xhead">{l}</div>)}
            <div className="cmp-xgut-head" />
            <div className="cmp-xhead corner">行</div>
            {letters.map((l, i) => <div key={`hb${i}`} className="cmp-xhead">{l}</div>)}
            {rows.map((row, ri) => {
              const cl = row.l || [];
              const cr = row.r || [];
              const d = row.d || [];
              const side = (arr, isLeft, k) => {
                if (row.t === 'del' && isLeft) return cell(arr[k], 'x-del', k, row);
                if (row.t === 'add' && !isLeft) return cell(arr[k], 'x-add', k, row);
                if (row.t === 'mod' && arr) return cell(arr[k], d[k] ? 'x-mod' : '', k, row);
                if (row.t === 'eq') return cell(arr[k], '', k, row);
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
        )}
      </div>
    </section>
  );
}

/* ---------- docx 预览对比（docx-preview 渲染原文 + 块级描色 + 逐行回退） ---------- */
export function DocxResult({ result, pathA, pathB, labelA, labelB, onBack }) {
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
        const loadBuf = async (p) => {
          const res = await fetch(fileUrl(p));
          if (!res.ok) throw new Error(`取文件失败（HTTP ${res.status}）`);
          return res.arrayBuffer();
        };
        const [bufA, bufB] = await Promise.all([loadBuf(pathA), loadBuf(pathB)]);
        if (!alive) return;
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
          const container = sec.querySelector('article') || sec;
          const blocks = [...container.children].filter(
            (n) => n.tagName === 'P' || n.tagName === 'TABLE',
          );
          if (blocks.length !== items.length) return false;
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
    if (syncing.current || !from || !to) return;
    syncing.current = true;
    to.scrollTop = from.scrollTop;
    requestAnimationFrame(() => { syncing.current = false; });
  };

  return (
    <section className="cmp-result">
      <div className="cmp-toolbar">
        <Button size="small" className="cmp-back" icon={<ArrowLeftOutlined />} onClick={onBack}>编辑源</Button>
        <span className="cmp-toolbar-title">文档对比</span>
        <div className="cmp-stat-group">
          <span className="cmp-chip add">+{result.stats.added} 新增</span>
          <span className="cmp-chip del">−{result.stats.removed} 删除</span>
          <span className="cmp-chip mod">~{result.stats.changed} 修改</span>
          {result.same && <span className="cmp-chip ok">完全一致</span>}
        </div>
        <div className="spacer" />
        {renderFailed && view === 'preview' && (
          <span className="cmp-chip del">样式渲染不可用，请切换「逐行对比」</span>
        )}
        {overlayDone === false && !renderFailed && (
          <span className="cmp-chip">结构复杂，暂无法段落描色</span>
        )}
        <div className="cmp-opt-group">
          <button type="button" className={`cmp-chip btn${view === 'preview' ? ' on' : ''}`}
            onClick={() => setView('preview')}>原文预览</button>
          <button type="button" className={`cmp-chip btn${view === 'lines' ? ' on' : ''}`}
            onClick={() => setView('lines')}>逐行对比</button>
        </div>
      </div>

      {view === 'preview' ? (
        <div className="cmp-docx-panes">
          <div className="cmp-docx-col">
            <div className="cmp-head ha"><span>A · {labelA}</span></div>
            <div className="cmp-docx-pane" ref={leftRef}
              onScroll={syncScroll(leftRef.current, rightRef.current)} />
          </div>
          <div className="cmp-docx-col">
            <div className="cmp-head hb"><span>B · {labelB}</span></div>
            <div className="cmp-docx-pane" ref={rightRef}
              onScroll={syncScroll(rightRef.current, leftRef.current)} />
          </div>
        </div>
      ) : (
        <div className="cmp-result-body">
          <CompareTextResult result={result.text} labelA={labelA} labelB={labelB} embedded />
        </div>
      )}
    </section>
  );
}

/* ---------- pdf：逐页预览（支持只看差异页） + 逐行文本 ---------- */
export function PdfResult({ result, labelA, labelB, onBack }) {
  const [view, setView] = useState('pages');
  const [onlyDiffPages, setOnlyDiffPages] = useState(false);
  const changedPages = result.pages.filter((p) => !p.same).length;
  const shownPages = onlyDiffPages ? result.pages.filter((p) => !p.same) : result.pages;

  return (
    <section className="cmp-result">
      <div className="cmp-toolbar">
        <Button size="small" className="cmp-back" icon={<ArrowLeftOutlined />} onClick={onBack}>编辑源</Button>
        <span className="cmp-toolbar-title">PDF 对比</span>
        <div className="cmp-stat-group">
          <span className="cmp-chip">共 {result.pages.length} 页</span>
          <span className={`cmp-chip ${changedPages ? 'mod' : 'ok'}`}>
            {changedPages ? `${changedPages} 页有差异` : '全部页面一致'}
          </span>
        </div>
        <div className="spacer" />
        {view === 'pages' && changedPages > 0 && (
          <button
            type="button"
            className={`cmp-chip btn${onlyDiffPages ? ' on' : ''}`}
            onClick={() => setOnlyDiffPages((v) => !v)}
          >
            只看差异页
          </button>
        )}
        <div className="cmp-opt-group">
          <button type="button" className={`cmp-chip btn${view === 'pages' ? ' on' : ''}`}
            onClick={() => setView('pages')}>页面预览</button>
          <button type="button" className={`cmp-chip btn${view === 'lines' ? ' on' : ''}`}
            onClick={() => setView('lines')}>逐行对比</button>
        </div>
      </div>

      <div className="cmp-result-body">
        {view === 'pages' ? (
          <div className="cmp-pdf-pages">
            {shownPages.map((p) => (
              <div key={p.n} className="cmp-pdf-row">
                <div className="cmp-pdf-tag">
                  <span className={`cmp-chip ${p.same ? 'ok' : 'mod'}`}>
                    第 {p.n} 页{p.same ? ' · 一致' : ' · 有差异'}
                  </span>
                </div>
                <div className="cmp-pdf-imgs">
                  <figure>
                    {p.a ? <img src={p.a} alt={`A 第${p.n}页`} loading="lazy" /> : <span className="cmp-void">此页不存在</span>}
                    <figcaption>A · {labelA}</figcaption>
                  </figure>
                  <figure>
                    {p.b ? <img src={p.b} alt={`B 第${p.n}页`} loading="lazy" /> : <span className="cmp-void">此页不存在</span>}
                    <figcaption>B · {labelB}</figcaption>
                  </figure>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <CompareTextResult result={result.text} labelA={labelA} labelB={labelB} embedded />
        )}
      </div>
    </section>
  );
}
