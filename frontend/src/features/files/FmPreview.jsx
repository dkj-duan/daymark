/* 文件预览渲染器：文件页浮层与独立预览窗共用。
   图片/音视频走 /api/files/raw 流；文本 / Office / zip 走 JSON 接口；
   docx / pptx 走前端渲染库（docx-preview / pptx-preview，动态 import、
   失败或超大自动回退到提取文本）；xlsx 走 /api/files/xlsx 单格网格（数据
   与对比页同一份提取）；PDF 走后端按页渲染 PNG（可选依赖 PyMuPDF，
   缺包时错误文案自带安装提示）。 */
import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Button, Spin } from 'antd';
import { LeftOutlined, RightOutlined } from '@ant-design/icons';
import TextPane from './TextPreview.jsx';
import { usePreviewRequest } from './usePreviewRequest.js';
import { useSkeleton } from '../../lib/ui.jsx';
import { fmtBytes } from '../../pages/upload/constants.jsx';
import { fmIcon, fmKindLabel, fmtStamp } from './fmShared.jsx';

const rawUrl = (p) => `/api/files/raw?path=${encodeURIComponent(p)}`;

function PaneMsg({ children }) {
  return <div className="fm-pane-msg">{children}</div>;
}

/* ---------- 图片（浮层里支持滚轮缩放） ---------- */

const initialView = { scale: 1, x: 0, y: 0, angle: 0 };

function ImagePane({ file }) {
  const [view, setView] = useState(initialView);
  const [size, setSize] = useState(null);
  const [box, setBox] = useState({ width: 0, height: 0 });
  const [failed, setFailed] = useState(false);
  const viewport = useRef(null);
  const drag = useRef(null);
  // 浏览器原生支持的常见格式直接走 /api/files/raw 流式解码（比后端 Pillow 重编码快得多）；
  // 仅对无法原生解码的 TIFF/PSD/TGA 及超 32MB 巨图走后端静态预览。
  const reduced = /\.(tiff?|psd|tga)$/i.test(file.name)
    || (file.size > 32 * 1024 * 1024 && /\.(jpe?g|png|bmp|webp)$/i.test(file.name));

  const zoom = React.useCallback((factor, cx = 0, cy = 0) => {
    setView(old => {
      const scale = Math.min(5, Math.max(0.2, old.scale * factor));
      const k = scale / old.scale;
      return { ...old, scale, x: scale <= 1 ? 0 : cx - (cx - old.x) * k,
        y: scale <= 1 ? 0 : cy - (cy - old.y) * k };
    });
  }, []);

  useEffect(() => {
    const el = viewport.current;
    if (!el || failed) return;
    const observer = new ResizeObserver(([entry]) => setBox(entry.contentRect));
    observer.observe(el);
    const wheel = e => {
      e.preventDefault();
      const rect = el.getBoundingClientRect();
      zoom(e.deltaY > 0 ? 0.9 : 1.1, e.clientX - rect.left - rect.width / 2,
        e.clientY - rect.top - rect.height / 2);
    };
    el.addEventListener('wheel', wheel, { passive: false });
    return () => { observer.disconnect(); el.removeEventListener('wheel', wheel); };
  }, [failed, zoom]);

  if (failed) return <PaneMsg>图片过大或无法解码，请用默认程序打开</PaneMsg>;
  const { scale, x, y, angle } = view;
  const swapped = angle % 180 !== 0;
  const fit = size ? Math.min(1, box.width / (swapped ? size.height : size.width),
    box.height / (swapped ? size.width : size.height)) : 0;
  const actualScale = fit > 0 ? (1 / fit) : 1;
  const isActual = fit > 0 && Math.abs(scale * fit - 1) < 0.02;
  const extTag = String(file.ext || '').replace(/^\./, '').toUpperCase();
  const reset = () => setView(initialView);
  const toggleActual = () => {
    if (!fit) return;
    setView(old => (Math.abs(old.scale * fit - 1) < 0.02
      ? { ...initialView, angle: old.angle }
      : { ...initialView, angle: old.angle, scale: Math.min(5, Math.max(0.2, actualScale)) }));
  };
  return (
    <div className="fm-text-wrap">
      <div className="pv-tools">
        <small>{size ? `${size.width} × ${size.height}` : ''}{extTag ? ` · ${extTag}` : ''}{reduced ? ' · 静态预览' : ''}</small>
        <span className="fm-spacer" />
        <button title="缩小" disabled={scale <= 0.2} onClick={() => zoom(0.8)}>−</button>
        <button onClick={reset} title="恢复适屏">{fit ? `${Math.round(scale * fit * 100)}%` : '适屏'}</button>
        <button title="放大" disabled={scale >= 5} onClick={() => zoom(1.25)}>＋</button>
        <button aria-pressed={isActual} title="切换原始 1:1 像素 / 适屏" onClick={toggleActual}>1:1</button>
        <button onClick={() => setView({ ...initialView, angle: (angle + 90) % 360 })}>旋转</button>
        <button onClick={reset}>复位</button>
      </div>
      <div className={'fm-img-wrap' + (scale * fit > fit + 0.01 || scale > 1 ? ' fm-img-pan' : '')} ref={viewport}
        onDoubleClick={toggleActual}
        onPointerDown={e => {
          if (e.button || scale <= 1) return;
          e.currentTarget.setPointerCapture(e.pointerId);
          drag.current = { x: e.clientX - x, y: e.clientY - y, id: e.pointerId };
        }}
        onPointerMove={e => {
          if (drag.current?.id !== e.pointerId) return;
          const dx = e.clientX - drag.current.x;
          const dy = e.clientY - drag.current.y;
          setView(prev => ({ ...prev, x: dx, y: dy }));
        }}
        onLostPointerCapture={() => { drag.current = null; }}>
        <img className="fm-img" src={rawUrl(file.path) + (reduced ? '&preview=image' : '')}
          alt={file.name} decoding="async" draggable={false}
          onLoad={({ currentTarget: img }) => setSize({ width: img.naturalWidth, height: img.naturalHeight })}
          style={{ transform: `translate(${x}px, ${y}px) rotate(${angle}deg) scale(${scale * fit})` }}
          onError={() => setFailed(true)} />
      </div>
    </div>
  );
}

/* ---------- 音视频 ---------- */

/* 空格播放/暂停，不需要先点一下播放器。
   文件页浮层的键盘处理会吞掉空格（防止透传去滚动背后的列表），所以这里在
   **捕获阶段**接住并 preventDefault，否则事件到不了媒体；焦点在按钮/输入框等
   可交互元素上时放行（空格该激活按钮），按住不放的 repeat 事件忽略。 */
function MediaPane({ file, kind }) {
  const ref = useRef(null);
  const [failed, setFailed] = useState(false);
  const [playing, setPlaying] = useState(false);
  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== ' ' || e.repeat) return;
      const t = e.target;
      const tag = String((t && t.tagName) || '').toLowerCase();
      if (tag === 'button' || tag === 'a' || tag === 'input' || tag === 'textarea'
          || tag === 'select' || (t && t.isContentEditable)) return;
      const el = ref.current;
      if (!el) return;
      e.preventDefault();
      if (el.paused) el.play().catch((err) => console.warn('媒体播放失败：', err));
      else el.pause();
    };
    document.addEventListener('keydown', onKey, true);
    return () => document.removeEventListener('keydown', onKey, true);
  }, []);
  if (failed) return <PaneMsg>当前播放器不支持该编码，请用默认程序打开</PaneMsg>;
  if (kind === 'audio') {
    const ext = String(file.ext || '').replace(/^\./, '').toUpperCase();
    return (
      <div className="pv-audio-card">
        <div className={`pv-audio-art${playing ? ' playing' : ''}`} aria-hidden="true">
          <span className="pv-audio-eq"><i /><i /><i /><i /></span>
        </div>
        <div className="pv-audio-meta">
          <strong title={file.name}>{file.name}</strong>
          <small>{[ext || '音频', fmtBytes(file.size), '空格播放 / 暂停'].filter(Boolean).join(' · ')}</small>
        </div>
        <audio
          ref={ref}
          className="fm-audio"
          src={rawUrl(file.path)}
          onPlay={() => setPlaying(true)}
          onPause={() => setPlaying(false)}
          onEnded={() => setPlaying(false)}
          onError={() => setFailed(true)}
          preload="metadata"
          controls
        />
      </div>
    );
  }
  return (
    <div className="pv-video-stage">
      <video
        ref={ref}
        className="fm-media"
        src={rawUrl(file.path)}
        onError={() => setFailed(true)}
        preload="metadata"
        controls
      />
    </div>
  );
}


/* ---------- docx / pptx：前端库原文渲染（失败自动回退提取文本） ---------- */

const DOCX_RENDER_MAX = 15 * 1024 * 1024;   // 超过就直出文本，别让渲染库卡住浮层
const PPTX_RENDER_MAX = 30 * 1024 * 1024;
const RICH_OFFICE_EXTS = ['.docx', '.pptx', '.xlsx'];   // 有专属渲染器、不再走提取文本

/* 渲染库的原始报错多是英文（JSZip 的「is this a zip file」等）——给用户看人话 */
function friendlyDocError(e) {
  const msg = String((e && e.message) || e || '渲染失败');
  if (/zip file|central directory/i.test(msg)) return '文件不是有效的 Office 文档';
  if (/Cannot convert undefined or null|Cannot read properties of undefined/i.test(msg)) {
    return '文件结构异常（部分必需元素缺失或写法非常规）';
  }
  return msg;
}

/* pptx-preview 的手写 XML 解析器有两个脆点（2026-10-16 拿真实微信文件定位）：
   ① 空元素写成 `<tag attr>空白</tag>`（非自闭合）时，节点会退化成裸字符串、attrs 全丢，
      主题解析对 undefined 读 .val 直接崩——而库把异常静默吞掉，现象是「10 页的 PPT 全空白」；
   ② 有的生成器不写 `p:defaultTextStyle`，库读它时 Object.keys(undefined) 抛错。
   喂给库之前先归一化：纯空白内容的元素收成自闭合（`a:t` 除外——空格可能是真实文本），
   缺 defaultTextStyle 就补一段最小可用的。没改到任何东西就原样返回（好文件零开销）。 */
const PP_EMPTY_EL = /<([A-Za-z_][\w:.-]*)((?:[^<>"']|"[^"]*"|'[^']*')*?)>\s*<\/\1>/g;
const PP_DEFAULT_TEXT_STYLE = '<p:defaultTextStyle><a:lvl1pPr/></p:defaultTextStyle>';

async function sanitizePptx(buf) {
  try {
    const { default: JSZip } = await import('jszip');
    const zip = await JSZip.loadAsync(buf);
    let touched = 0;
    const jobs = [];
    zip.forEach((path, entry) => {
      if (entry.dir || !/\.(xml|rels)$/i.test(path)) return;
      jobs.push(entry.async('string').then((text) => {
        let fixed = text.replace(PP_EMPTY_EL, (m, tag, attrs) => {
          if (tag === 'a:t') return m;
          touched += 1;
          return `<${tag}${attrs}/>`;
        });
        if (path === 'ppt/presentation.xml' && !fixed.includes('p:defaultTextStyle')) {
          fixed = fixed.replace('</p:presentation>', PP_DEFAULT_TEXT_STYLE + '</p:presentation>');
          touched += 1;
        }
        if (fixed !== text) zip.file(path, fixed);
      }));
    });
    await Promise.all(jobs);
    if (!touched) return buf;
    return await zip.generateAsync({ type: 'arraybuffer', compression: 'STORE' });
  } catch {
    return buf;   // 归一化失败不拦路：原样喂给渲染库，行为与没有它时一致
  }
}

function OfficeFallback({ file, reason }) {
  return (
    <div className="fm-text-wrap">
      <div className="fm-prev-note">{reason}，已回退为提取文本预览</div>
      <TextPane key={file.path} file={file} />
    </div>
  );
}

function DocxPane({ file }) {
  const hostRef = useRef(null);
  const [state, setState] = useState({ loading: true, error: '' });
  const tooBig = Number(file.size || 0) > DOCX_RENDER_MAX;
  const showLoading = useSkeleton(state.loading, { delay: 200, minShow: 240 });

  useEffect(() => {
    if (tooBig) return undefined;
    let alive = true;
    const controller = new AbortController();
    const host = hostRef.current;
    if (host) host.innerHTML = '';   // 换文件先清上一份——动态 import / 取数期间别挂着旧内容
    setState({ loading: true, error: '' });
    (async () => {
      try {
        const { renderAsync } = await import('docx-preview');
        const res = await fetch(rawUrl(file.path) + '&preview=office', { signal: controller.signal });
        if (!res.ok) throw new Error(`取文件失败（HTTP ${res.status}）`);
        const buf = await res.arrayBuffer();
        if (!alive || !host) return;
        // 连续流式：跟随容器宽度、不分页——浮层里滚动阅读比重建 A4 纸页更顺；
        // docx-preview 0.4 对字符串不当 fetch（当 base64 解析报「不是 zip」），必须先取 ArrayBuffer
        await renderAsync(buf, host, host, {
          className: 'fm-docx-doc',
          inWrapper: true,
          ignoreWidth: true,
          ignoreHeight: true,
          breakPages: false,
          ignoreLastRenderedPageBreak: true,
        });
        if (alive) setState({ loading: false, error: '' });
      } catch (e) {
        if (alive) setState({ loading: false, error: friendlyDocError(e) });
      }
    })();
    return () => { alive = false; controller.abort(); };
  }, [file.path, tooBig]);

  if (tooBig) {
    return <OfficeFallback file={file}
      reason={`文件超过 ${Math.round(DOCX_RENDER_MAX / 1024 / 1024)}MB`} />;
  }
  if (state.error) return <OfficeFallback file={file} reason={`样式渲染失败（${state.error}）`} />;
  return (
    <div className="fm-office-wrap">
      <div className="fm-docx fm-scroll" ref={hostRef} />
      {showLoading ? (
        <div className="fm-office-loading"><Spin size="small" /> 渲染中…</div>
      ) : null}
    </div>
  );
}

function PptxPane({ file }) {
  const hostRef = useRef(null);
  const bufRef = useRef(null);
  const modRef = useRef(null);
  const widthRef = useRef(0);
  const [state, setState] = useState({ loading: true, error: '' });
  const tooBig = Number(file.size || 0) > PPTX_RENDER_MAX;
  const showLoading = useSkeleton(state.loading, { delay: 200, minShow: 240 });

  useEffect(() => {
    if (tooBig) return undefined;
    let alive = true;
    let timer = null;
    const controller = new AbortController();
    const host = hostRef.current;
    bufRef.current = null;
    widthRef.current = 0;
    if (host) host.innerHTML = '';   // 换文件先清上一份
    setState({ loading: true, error: '' });

    const renderSlides = async (targetW) => {
      if (!alive || !host || !bufRef.current || !modRef.current) return;
      const w = Math.max(320, Math.round(targetW - 16));
      if (widthRef.current && Math.abs(w - widthRef.current) < 60) return;
      widthRef.current = w;
      host.innerHTML = '';
      // list 模式：所有幻灯片按序堆叠、滚动阅读（slide 模式自带的翻页按钮样式不跟主题）。
      // 宽度预留纵向滚动条，避免多出横向滚动条。
      const viewer = modRef.current.init(host, { width: w, mode: 'list' });
      await viewer.preview(bufRef.current.slice(0));
    };

    const observer = host ? new ResizeObserver(([entry]) => {
      if (!bufRef.current) return;
      clearTimeout(timer);
      timer = setTimeout(() => {
        renderSlides(entry.contentRect.width).catch(() => {});
      }, 160);
    }) : null;
    if (host && observer) observer.observe(host);

    (async () => {
      try {
        const mod = await import('pptx-preview');
        const res = await fetch(rawUrl(file.path) + '&preview=office', { signal: controller.signal });
        if (!res.ok) throw new Error(`取文件失败（HTTP ${res.status}）`);
        const buf = await sanitizePptx(await res.arrayBuffer());
        if (!alive || !host) return;
        modRef.current = mod;
        bufRef.current = buf;
        await renderSlides(host.clientWidth || 960);
        if (alive) setState({ loading: false, error: '' });
      } catch (e) {
        if (alive) setState({ loading: false, error: friendlyDocError(e) });
      }
    })();
    return () => { alive = false; clearTimeout(timer); observer?.disconnect(); controller.abort(); };
  }, [file.path, tooBig]);

  if (tooBig) {
    return <OfficeFallback file={file}
      reason={`文件超过 ${Math.round(PPTX_RENDER_MAX / 1024 / 1024)}MB`} />;
  }
  if (state.error) return <OfficeFallback file={file} reason={`样式渲染失败（${state.error}）`} />;
  return (
    <div className="fm-office-wrap">
      <div className="fm-pptx fm-scroll" ref={hostRef} />
      {showLoading ? (
        <div className="fm-office-loading"><Spin size="small" /> 渲染中…</div>
      ) : null}
    </div>
  );
}

/* ---------- xlsx / CSV / TSV：工作表网格（同一份只读渲染） ---------- */

const XLSX_ROW_H = 24;   // 与 files.css 的 --fm-xlsx-row-h 保持一致

// 滚动时仅移动可见范围，列名和列宽只在切换工作表时计算。
function sheetLayout(sheet) {
  const cols = Math.max(sheet?.cols || 0, 1);
  const letters = Array.from({ length: cols }, (_, i) => {
    let s = '';
    for (let n = i + 1; n > 0; n = Math.floor((n - 1) / 26)) {
      s = String.fromCharCode(65 + (n - 1) % 26) + s;
    }
    return s;
  });
  const widths = Array.from({ length: cols }, (_, k) => {
    let weight = 4;
    for (const row of sheet?.rows || []) {
      weight = Math.max(weight, String(row.cells[k] ?? '').length);
      if (weight >= 28) break;
    }
    return `minmax(64px, ${Math.min(28, weight)}fr)`;
  });
  return { cols, letters, colTemplate: '44px ' + widths.join(' ') };
}

const SheetRow = React.memo(function SheetRow({ row, cols }) {
  return <>
    <div className="fm-xlsx-num">{row.n}</div>
    {Array.from({ length: cols }, (_, k) => (
      <div className="fm-xlsx-cell" key={k} title={row.cells[k] ?? ''}>
        <span className="fm-xlsx-cell-txt">{row.cells[k] ?? ''}</span>
      </div>
    ))}
  </>;
});

function SheetGrid({ data }) {
  const [si, setSi] = useState(0);
  const [offset, setOffset] = useState(0);
  const gridRef = useRef(null);
  const [fill, setFill] = useState({ rows: 0, tail: 0, visible: 36 });
  const sheets = data.sheets || [];
  const sheet = sheets[Math.min(si, sheets.length - 1)];
  const rowCount = sheet?.rows.length || 0;
  const { cols, letters, colTemplate } = React.useMemo(() => sheetLayout(sheet), [sheet]);

  /* 数据区没占满预览高度时补空白行（Excel 同款观感）；宽度由 1fr 列自适应铺满。
     最后不足一行的余量用 tail 行补齐（否则底部会留一条没有格线的白边）。
     用 ResizeObserver 跟预览窗口尺寸，切换工作表时重算。 */
  useLayoutEffect(() => {
    const el = gridRef.current;
    if (!el) return undefined;
    const update = () => {
      const used = (rowCount + 1) * XLSX_ROW_H;
      const remaining = Math.max(0, el.clientHeight - used);
      const rows = Math.floor(remaining / XLSX_ROW_H);
      const tail = remaining - rows * XLSX_ROW_H;
      const visible = Math.ceil(el.clientHeight / XLSX_ROW_H) + 12;
      setFill({ rows, tail, visible });
    };
    el.scrollTop = 0;
    setOffset(0);
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, [rowCount, sheet?.name, si]);

  if (!sheet) return <PaneMsg>没有可显示的工作表</PaneMsg>;
  const first = sheet.rows[0]?.n ?? 0;
  const last = sheet.rows[sheet.rows.length - 1]?.n ?? 0;
  const from = Math.max(0, Math.min(offset, rowCount - fill.visible));
  const to = Math.min(rowCount, from + fill.visible);
  return (
    <div className="fm-xlsx">
      {sheets.length > 1 ? (
        <div className="fm-xlsx-tabs">
          {sheets.map((s, i) => (
            <button type="button" key={s.name}
              className={`fm-xlsx-tab${i === si ? ' on' : ''}`}
              onClick={() => setSi(i)}>{s.name}</button>
          ))}
        </div>
      ) : null}
      <div className="fm-xlsx-grid fm-scroll" ref={gridRef}
        onScroll={e => setOffset(Math.max(0, Math.floor(e.currentTarget.scrollTop / XLSX_ROW_H) - 6))}>
        <div className="fm-xlsx-inner" style={{ gridTemplateColumns: colTemplate }}>
          <div className="fm-xlsx-head corner">行</div>
          {letters.map((l) => <div key={`h${l}`} className="fm-xlsx-head">{l}</div>)}
          {from > 0 && <div style={{ gridColumn: '1 / -1', height: from * XLSX_ROW_H }} />}
          {sheet.rows.slice(from, to).map(row => <SheetRow key={row.n} row={row} cols={cols} />)}
          {to < rowCount && <div style={{ gridColumn: '1 / -1', height: (rowCount - to) * XLSX_ROW_H }} />}
          {Array.from({ length: fill.rows }, (_, r) => (
            <React.Fragment key={`fill${r}`}>
              <div className="fm-xlsx-num" />
              {Array.from({ length: cols }, (_, k) => (
                <div className="fm-xlsx-cell" key={k} />
              ))}
            </React.Fragment>
          ))}
          {fill.tail > 0 ? (
            <React.Fragment key="fill-tail">
              <div className="fm-xlsx-num" style={{ height: fill.tail }} />
              {Array.from({ length: cols }, (_, k) => (
                <div className="fm-xlsx-cell" key={k} style={{ height: fill.tail }} />
              ))}
            </React.Fragment>
          ) : null}
        </div>
      </div>
      <div className="fm-xlsx-note">
        {sheet.rows.length
          ? `${sheet.name} · 第 ${first}–${last} 行${sheet.partial ? '' : ' · 共 ' + sheet.total_rows + ' 行'}${
            sheet.truncated ? ' · 仅显示部分内容' : ''}`
          : `${sheet.name} · 空表`}
      </div>
    </div>
  );
}

function TablePane({ file, xlsx = false }) {
  const [source, setSource] = useState(false);
  const { data, error } = usePreviewRequest(xlsx ? 'xlsx' : 'table', file.path);
  if (!data && !error) return <PaneMsg><Spin size="small" /> 读取表格…</PaneMsg>;
  if (xlsx) return error ? <PaneMsg>{error}</PaneMsg> : <SheetGrid data={data} />;
  return <div className="fm-text-wrap">
    <div className="pv-tools">
      <button aria-pressed={!source} onClick={() => setSource(false)}>表格</button>
      <button aria-pressed={source} onClick={() => setSource(true)}>原文</button>
      {!source && data && <small>{data.sheets[0].cols} 列 · {data.encoding.toUpperCase()}</small>}
    </div>
    {source ? <TextPane file={file} /> : error ? <PaneMsg>{error}</PaneMsg> : <SheetGrid data={data} />}
  </div>;
}

/* ---------- PDF：后端按页渲染 PNG ---------- */

function PdfPane({ file }) {
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(0);
  const [zoom, setZoom] = useState(1);
  const [resolution, setResolution] = useState(1.5);
  const [url, setUrl] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const showLoading = useSkeleton(loading, { delay: 160, minShow: 200 });

  useEffect(() => {
    const timer = setTimeout(() => setResolution(zoom > 1.5 ? 2.5 : 1.5), 220);
    return () => clearTimeout(timer);
  }, [zoom]);

  useEffect(() => {
    let alive = true;
    const controller = new AbortController();
    let objUrl = '';
    setLoading(true);
    setError('');
    fetch(`/api/files/pdf-page?path=${encodeURIComponent(file.path)}&page=${page}&zoom=${resolution}`, { signal: controller.signal })
      .then(async (res) => {
        if (!res.ok) {
          const d = await res.json().catch(() => ({}));
          throw new Error(d.error || `HTTP ${res.status}`);
        }
        const blob = await res.blob();
        if (!alive) return undefined;
        objUrl = URL.createObjectURL(blob);
        setPages(Number(res.headers.get('X-Pdf-Pages')) || 0);
        setUrl(objUrl);
        setLoading(false);
        return undefined;
      })
      .catch((e) => {
        if (alive) { setError(e.message); setLoading(false); }
      });
    return () => { alive = false; controller.abort(); if (objUrl) URL.revokeObjectURL(objUrl); };
  }, [file.path, page, resolution]);

  if (error) return <PaneMsg>{error}</PaneMsg>;

  return (
    <div className="fm-pdf">
      <div className="fm-pdf-bar">
        <Button size="small" type="text" icon={<LeftOutlined />} disabled={page <= 1}
          onClick={() => setPage((p) => Math.max(1, p - 1))} title="上一页" />
        <input className="pv-page-input" key={page} aria-label="跳转页码" type="number" min={1}
          max={pages || 1} defaultValue={page} disabled={!pages}
          onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); e.currentTarget.blur(); } }}
          onBlur={e => {
            const target = Math.min(pages, Math.max(1, parseInt(e.target.value, 10) || page));
            e.target.value = target; setPage(target);
          }} />
        <span className="fm-pdf-page">/ {pages || '…'}</span>
        <Button size="small" type="text" icon={<RightOutlined />}
          disabled={!pages || page >= pages}
          onClick={() => setPage((p) => Math.min(pages, p + 1))} title="下一页" />
        <span className="fm-spacer" />
        <Button size="small" type="text" disabled={zoom <= 0.6}
          onClick={() => setZoom((z) => Math.max(0.5, z - 0.25))}>−</Button>
        <Button size="small" type="text" title="适应宽度" onClick={() => setZoom(1)}>
          {zoom === 1 ? '适宽' : Math.round(zoom * 100) + '%'}
        </Button>
        <Button size="small" type="text" disabled={zoom >= 3}
          onClick={() => setZoom((z) => Math.min(3, z + 0.25))}>＋</Button>
      </div>
      <div className="fm-pdf-view fm-scroll" key={page}>
        {showLoading || !url ? <PaneMsg><Spin size="small" /> 渲染中…</PaneMsg>
          : <img className="fm-pdf-img" src={url} style={{ width: zoom * 100 + '%' }} alt={`${file.name} 第 ${page} 页`} />}
      </div>
    </div>
  );
}

/* ---------- 压缩包清单（zip / tar 系 / gz / bz2 / xz / 7z） ---------- */

function ArchivePane({ file }) {
  const { data, error } = usePreviewRequest('archive', file.path);
  const [query, setQuery] = useState('');
  const [page, setPage] = useState(0);
  if (!data) return <PaneMsg>{error || '正在读取目录…'}</PaneMsg>;
  const term = query.trim().toLowerCase();
  const entries = data.entries.filter(item => item.name.toLowerCase().includes(term));
  const pages = Math.ceil(entries.length / 100);
  return <div className="fm-zip">
    <div className="pv-tools">
      <label className="pv-find"><input placeholder="筛选文件名或路径" value={query}
        onChange={e => { setQuery(e.target.value); setPage(0); }} /></label>
      <small>{data.format} · {entries.length} / {data.total} 项{data.truncated ? '（部分）' : ''}</small>
      <span className="fm-spacer" />
      {pages > 1 && <>
        <button disabled={!page} onClick={() => setPage(page - 1)} title="上一页"><LeftOutlined /></button>
        <small>{page + 1} / {pages}</small>
        <button disabled={page + 1 >= pages} onClick={() => setPage(page + 1)} title="下一页"><RightOutlined /></button>
      </>}
    </div>
    <div className="fm-scroll fm-zip-list" key={page + term}>
      {entries.slice(page * 100, page * 100 + 100).map((entry, i) =>
        <div className="fm-zip-row" key={i}>
          <span className="fm-zip-name" title={entry.name}>{entry.name}</span>
          <span className="fm-zip-size">{entry.is_dir ? '文件夹' : fmtBytes(entry.size)}</span>
        </div>)}
      {!entries.length && <div className="pv-empty">没有匹配的文件</div>}
    </div>
  </div>;
}

/* ---------- 无内置预览：元信息 ---------- */

function MetaPane({ file }) {
  const ext = String(file.ext || '').replace(/^\./, '').toLowerCase();
  const [icon] = fmIcon(file.kind, ext);
  const label = fmKindLabel(file.kind, ext);
  const rows = [
    ['类型', file.kind === 'dir' ? '文件夹' : (ext ? `.${ext} · ${label}` : '未知')],
    ['大小', file.is_dir ? '—' : `${fmtBytes(file.size)}（${Number(file.size || 0).toLocaleString()} 字节）`],
    ['修改时间', fmtStamp(file.mtime)],
    ['路径', file.path],
  ];
  return (
    <div className="pv-meta-wrap">
      <div className="pv-meta-card">
        <div className="pv-meta-hero">{icon}</div>
        <div className="pv-meta-title">
          <strong title={file.path}>{file.name}</strong>
          <span className="pv-meta-pill">{file.kind === 'dir' ? '文件夹' : (ext ? ext.toUpperCase() : label)}</span>
        </div>
        <div className="fm-meta">
          {rows.map(([k, v]) => (
            <div className="fm-meta-row" key={k}>
              <span className="fm-meta-k">{k}</span>
              <span className="fm-meta-v" title={String(v)}>{String(v)}</span>
            </div>
          ))}
        </div>
        {file.kind !== 'dir' ? (
          <div className="fm-prev-note">该类型暂无内置预览，可点右下角「打开」用默认程序查看</div>
        ) : null}
      </div>
    </div>
  );
}

/* ---------- 顶层分发 ---------- */

export default function FmPreview({ file }) {
  if (!file) {
    return <PaneMsg>选中文件后在这里预览</PaneMsg>;
  }
  const kind = file.kind;
  // ext 两种口径都来：浏览条目带点（.docx），搜索结果不带点（docx）——统一成带点比较
  const ext = `.${String(file.ext || '').replace(/^\./, '').toLowerCase()}`;
  return (
    <div className="fm-prev fm-prev-large">
      <div className="fm-prev-body">
        {kind === 'image' && <ImagePane file={file} />}
        {kind === 'video' && <MediaPane key={file.path} file={file} kind="video" />}
        {kind === 'audio' && <MediaPane key={file.path} file={file} kind="audio" />}
        {kind === 'office' && ext === '.docx' && <DocxPane file={file} />}
        {kind === 'office' && ext === '.pptx' && <PptxPane file={file} />}
        {kind === 'office' && ext === '.xlsx' && <TablePane file={file} xlsx />}
        {(kind === 'text' || kind === 'markdown'
          || (kind === 'office' && !RICH_OFFICE_EXTS.includes(ext)))
          && <TextPane key={file.path} file={file} />}
        {kind === 'table' && <TablePane file={file} />}
        {kind === 'pdf' && <PdfPane file={file} />}
        {(kind === 'archive' || kind === 'zip') && <ArchivePane file={file} />}
        {(kind === 'unknown' || kind === 'dir') && <MetaPane file={file} />}
      </div>
    </div>
  );
}
