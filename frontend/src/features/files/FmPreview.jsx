/* 文件预览渲染器：空格浮层的唯一实现（FmPreview large）。
   图片/音视频走 /api/files/raw 流；文本 / Office / zip 走 JSON 接口；
   docx / pptx 走前端渲染库（docx-preview / pptx-preview，动态 import、
   失败或超大自动回退到提取文本）；xlsx 走 /api/files/xlsx 单格网格（数据
   与对比页同一份提取）；PDF 走后端按页渲染 PNG（可选依赖 PyMuPDF，
   缺包时错误文案自带安装提示）。 */
import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Button, Spin } from 'antd';
import {
  CopyOutlined, FolderOpenOutlined, LeftOutlined, RightOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { Markdown } from '../../lib/markdown.jsx';
import { useSkeleton } from '../../lib/ui.jsx';
import { fmtBytes } from '../../pages/upload/constants.jsx';
import { fmtStamp } from './fmShared.jsx';

const rawUrl = (p) => `/api/files/raw?path=${encodeURIComponent(p)}`;

// CodeMirror 只在代码类文本命中语言时按需加载（与 JSON 编辑器同一套依赖），
// 大文本仍走 <pre>——把 10 万行日志塞进编辑器会把浮层拖死。
const CodeMirror = React.lazy(() => import('@uiw/react-codemirror'));
const CODE_HIGHLIGHT_MAX = 200_000;

function PaneMsg({ children }) {
  return <div className="fm-pane-msg">{children}</div>;
}

/* ---------- 图片（浮层里支持滚轮缩放） ---------- */

function ImagePane({ file, large }) {
  // 缩放 + 平移：transform: translate(x,y) scale(s)。放大（>1）后可拖动
  // 查看局部；缩放以鼠标位置为锚点（指哪放大哪）；双击复位。
  const [scale, setScale] = useState(1);
  const [off, setOff] = useState({ x: 0, y: 0 });
  const [err, setErr] = useState(false);
  const wrapRef = useRef(null);
  const dragRef = useRef(null);     // {sx, sy, ox, oy} 拖动起点

  useEffect(() => { setScale(1); setOff({ x: 0, y: 0 }); setErr(false); }, [file.path]);

  const reset = () => { setScale(1); setOff({ x: 0, y: 0 }); };
  const clampOff = (s, o) => (s <= 1 ? { x: 0, y: 0 } : o);

  /* 浮层里用原生监听：React 的 onWheel 在根节点是 passive，preventDefault 无效 */
  useEffect(() => {
    const el = wrapRef.current;
    if (!el || !large) return undefined;
    const onWheel = (e) => {
      e.preventDefault();
      const factor = e.deltaY > 0 ? 0.9 : 1.1;
      setScale((s0) => {
        const s1 = Math.min(5, Math.max(0.2, s0 * factor));
        setOff((o0) => {
          // 以光标为锚点：光标指向的图像点在缩放前后保持在屏幕同一位置
          const rect = el.getBoundingClientRect();
          const cx = e.clientX - (rect.left + rect.width / 2);
          const cy = e.clientY - (rect.top + rect.height / 2);
          const k = s1 / s0;
          return clampOff(s1, {
            x: cx - (cx - o0.x) * k,
            y: cy - (cy - o0.y) * k,
          });
        });
        return s1;
      });
    };
    const onDown = (e) => {
      if (e.button !== 0) return;
      dragRef.current = { sx: e.clientX, sy: e.clientY };
    };
    const onMove = (e) => {
      const d = dragRef.current;
      if (!d) return;
      setOff((o) => {
        const nx = o.x + (e.clientX - d.sx);
        const ny = o.y + (e.clientY - d.sy);
        d.sx = e.clientX;
        d.sy = e.clientY;
        return { x: nx, y: ny };      // 放大后自由拖动，不设边界（比回弹手软）
      });
    };
    const onUp = () => {
      dragRef.current = null;
      setScale((s) => { if (s <= 1) setOff({ x: 0, y: 0 }); return s; });
    };
    const onDbl = () => reset();
    el.addEventListener('wheel', onWheel, { passive: false });
    el.addEventListener('mousedown', onDown);
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
    el.addEventListener('dblclick', onDbl);
    return () => {
      el.removeEventListener('wheel', onWheel);
      el.removeEventListener('mousedown', onDown);
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
      el.removeEventListener('dblclick', onDbl);
    };
  }, [large]);

  const zoomed = large && scale > 1;
  if (err) return <PaneMsg>图片加载失败</PaneMsg>;
  return (
    <div className={`fm-img-wrap${zoomed ? ' fm-img-pan' : ''}`} ref={wrapRef}
         title={zoomed ? '拖动查看 · 双击复位' : undefined}>
      <img
        className="fm-img"
        src={rawUrl(file.path)}
        alt={file.name}
        draggable={false}
        style={large
          ? { transform: `translate(${off.x}px, ${off.y}px) scale(${scale})`,
              transition: dragRef.current ? 'none' : undefined }
          : undefined}
        onError={() => setErr(true)}
      />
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
  const Tag = kind === 'video' ? 'video' : 'audio';
  return (
    <Tag
      ref={ref}
      className={kind === 'video' ? 'fm-media' : 'fm-audio'}
      src={rawUrl(file.path)}
      controls
    />
  );
}

/* ---------- 文本 / Markdown / Office（提取文本） ---------- */

function useDarkTheme() {
  const read = () => document.documentElement.getAttribute('data-theme') === 'dark';
  const [dark, setDark] = useState(read);
  useEffect(() => {
    const el = document.documentElement;
    const obs = new MutationObserver(() => setDark(read()));
    obs.observe(el, { attributes: true, attributeFilter: ['data-theme'] });
    return () => obs.disconnect();
  }, []);
  return dark;
}

/* 按文件名匹配 CodeMirror 语言；匹配不到（纯文本 / 日志 / 字幕）返回 null，
   调用方回落 <pre>。语言包在 load() 时才按需下载，不进主包。 */
function useLanguageExtension(file) {
  const [lang, setLang] = useState(null);
  useEffect(() => {
    let alive = true;
    setLang(null);
    const name = String(file.name || '');
    if (!name) return undefined;
    import('@codemirror/language-data').then(async ({ languages }) => {
      const lower = name.toLowerCase();
      const desc = languages.find((d) =>
        (d.extensions || []).some((e) => lower.endsWith(`.${String(e).toLowerCase()}`))
        || (d.filename && d.filename.test(name)));
      if (!desc) return;
      const support = await desc.load();
      if (alive) setLang(support.extension || null);
    }).catch((e) => {
      console.warn('代码高亮加载失败，回退纯文本：', e);
    });
    return () => { alive = false; };
  }, [file.path, file.name]);
  return lang;
}

function TextPane({ file }) {
  const [state, setState] = useState({ loading: true, data: null, error: '' });
  const dark = useDarkTheme();
  const lang = useLanguageExtension(file);
  const showLoading = useSkeleton(state.loading, { delay: 160, minShow: 200 });

  useEffect(() => {
    let alive = true;
    setState({ loading: true, data: null, error: '' });
    api('GET', `/api/files/text?path=${encodeURIComponent(file.path)}`)
      .then((d) => { if (alive) setState({ loading: false, data: d, error: '' }); })
      .catch((e) => { if (alive) setState({ loading: false, data: null, error: e.message }); });
    return () => { alive = false; };
  }, [file.path]);

  if (state.error) return <PaneMsg>{state.error}</PaneMsg>;
  if (!state.data || showLoading) return <PaneMsg><Spin size="small" /> 加载中…</PaneMsg>;
  const { data } = state;
  const text = data.text || '';
  const highlight = lang && data.kind !== 'markdown' && text.length <= CODE_HIGHLIGHT_MAX;
  return (
    <div className="fm-text-wrap">
      {data.note ? <div className="fm-prev-note">{data.note}</div> : null}
      {data.kind === 'markdown' ? (
        <div className="fm-md fm-scroll"><Markdown text={data.text} /></div>
      ) : highlight ? (
        <div className="fm-code">
          <React.Suspense fallback={<pre className="fm-text fm-scroll">{text}</pre>}>
            <CodeMirror
              value={text}
              height="100%"
              theme={dark ? 'dark' : 'light'}
              extensions={[lang]}
              editable={false}
              basicSetup={{
                lineNumbers: true,
                foldGutter: false,
                highlightActiveLine: false,
                autocompletion: false,
                bracketMatching: false,
                closeBrackets: false,
                searchKeymap: false,
              }}
            />
          </React.Suspense>
        </div>
      ) : (
        <pre className="fm-text fm-scroll">{text}</pre>
      )}
      {data.truncated ? (
        <div className="fm-prev-note">内容较大，仅展示开头（用「打开」看全文）</div>
      ) : null}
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
    const host = hostRef.current;
    if (host) host.innerHTML = '';   // 换文件先清上一份——动态 import / 取数期间别挂着旧内容
    setState({ loading: true, error: '' });
    (async () => {
      try {
        const { renderAsync } = await import('docx-preview');
        const res = await fetch(rawUrl(file.path));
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
    return () => { alive = false; };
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
  const [state, setState] = useState({ loading: true, error: '' });
  const tooBig = Number(file.size || 0) > PPTX_RENDER_MAX;
  const showLoading = useSkeleton(state.loading, { delay: 200, minShow: 240 });

  useEffect(() => {
    if (tooBig) return undefined;
    let alive = true;
    const host = hostRef.current;
    if (host) host.innerHTML = '';   // 换文件先清上一份
    setState({ loading: true, error: '' });
    (async () => {
      try {
        const { init } = await import('pptx-preview');
        const res = await fetch(rawUrl(file.path));
        if (!res.ok) throw new Error(`取文件失败（HTTP ${res.status}）`);
        const buf = await sanitizePptx(await res.arrayBuffer());
        if (!alive || !host) return;
        // list 模式：所有幻灯片按序堆叠、滚动阅读（slide 模式自带的翻页按钮样式不跟主题）。
        // 宽度要预留纵向滚动条——幻灯片插入后撑出滚动条，可用宽会缩 8px，按满宽算会多出横向滚动条
        const viewer = init(host, {
          width: Math.max(320, host.clientWidth - 16),
          mode: 'list',
        });
        await viewer.preview(buf);
        if (alive) setState({ loading: false, error: '' });
      } catch (e) {
        if (alive) setState({ loading: false, error: friendlyDocError(e) });
      }
    })();
    return () => { alive = false; };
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

function SheetGrid({ data }) {
  const [si, setSi] = useState(0);
  const gridRef = useRef(null);
  const [fill, setFill] = useState({ rows: 0, tail: 0 });
  const sheets = data.sheets || [];
  const sheet = sheets[Math.min(si, sheets.length - 1)];
  const rowCount = sheet?.rows.length || 0;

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
      setFill((cur) => (cur.rows === rows && cur.tail === tail ? cur : { rows, tail }));
    };
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, [rowCount, sheet?.name, si]);

  if (!sheet) return <PaneMsg>没有可显示的工作表</PaneMsg>;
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
  /* 按每列最长内容给权重：内容长的列多分宽度、短的列少分，
     总宽仍由 1fr 吃满预览区；列多到放不下时按 64px 下限横向滚动。 */
  const colWeights = Array.from({ length: cols }, (_, k) => {
    let max = 4;
    for (const row of sheet.rows) {
      const len = String(row.cells[k] ?? '').length;
      if (len > max) max = len;
    }
    return Math.min(28, max);
  });
  const colTemplate = `44px ${colWeights.map((w) => `minmax(64px, ${w}fr)`).join(' ')}`;
  const first = sheet.rows[0]?.n ?? 0;
  const last = sheet.rows[sheet.rows.length - 1]?.n ?? 0;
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
      <div className="fm-xlsx-grid fm-scroll" ref={gridRef}>
        <div className="fm-xlsx-inner" style={{ gridTemplateColumns: colTemplate }}>
          <div className="fm-xlsx-head corner">行</div>
          {letters.map((l) => <div key={`h${l}`} className="fm-xlsx-head">{l}</div>)}
          {sheet.rows.map((row) => (
            <React.Fragment key={row.n}>
              <div className="fm-xlsx-num">{row.n}</div>
              {Array.from({ length: cols }, (_, k) => (
                <div className="fm-xlsx-cell" key={k} title={row.cells[k] || ''}>
                  <span className="fm-xlsx-cell-txt">{row.cells[k] ?? ''}</span>
                </div>
              ))}
            </React.Fragment>
          ))}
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
          ? `${sheet.name} · 第 ${first}–${last} 行（该表共 ${sheet.total_rows} 行${
            sheet.truncated ? '，预览已截断——完整内容请「打开」' : ''}）`
          : `${sheet.name} · 空表`}
      </div>
    </div>
  );
}

function XlsxPane({ file }) {
  const [state, setState] = useState({ loading: true, data: null, error: '' });
  const showLoading = useSkeleton(state.loading, { delay: 160, minShow: 220 });

  useEffect(() => {
    let alive = true;
    setState({ loading: true, data: null, error: '' });
    api('GET', `/api/files/xlsx?path=${encodeURIComponent(file.path)}`)
      .then((d) => { if (alive) setState({ loading: false, data: d, error: '' }); })
      .catch((e) => { if (alive) setState({ loading: false, data: null, error: e.message }); });
    return () => { alive = false; };
  }, [file.path]);

  if (state.error) return <PaneMsg>{state.error}</PaneMsg>;
  if (!state.data || showLoading) return <PaneMsg><Spin size="small" /> 加载中…</PaneMsg>;
  return <SheetGrid key={file.path} data={state.data} />;
}

function DelimitedPane({ file }) {
  const [state, setState] = useState({ loading: true, data: null, error: '' });
  const showLoading = useSkeleton(state.loading, { delay: 160, minShow: 220 });

  useEffect(() => {
    let alive = true;
    setState({ loading: true, data: null, error: '' });
    api('GET', `/api/files/table?path=${encodeURIComponent(file.path)}`)
      .then((d) => { if (alive) setState({ loading: false, data: d, error: '' }); })
      .catch((e) => { if (alive) setState({ loading: false, data: null, error: e.message }); });
    return () => { alive = false; };
  }, [file.path]);

  if (state.error) return <PaneMsg>{state.error}</PaneMsg>;
  if (!state.data || showLoading) return <PaneMsg><Spin size="small" /> 加载中…</PaneMsg>;
  return <SheetGrid key={file.path} data={state.data} />;
}

/* ---------- PDF：后端按页渲染 PNG ---------- */

function PdfPane({ file }) {
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(0);
  const [zoom, setZoom] = useState(1.5);
  const [url, setUrl] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const showLoading = useSkeleton(loading, { delay: 160, minShow: 200 });

  useEffect(() => { setPage(1); setZoom(1.5); }, [file.path]);

  useEffect(() => {
    let alive = true;
    let objUrl = '';
    setLoading(true);
    setError('');
    fetch(`/api/files/pdf-page?path=${encodeURIComponent(file.path)}&page=${page}&zoom=${zoom}`)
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
    return () => { alive = false; if (objUrl) URL.revokeObjectURL(objUrl); };
  }, [file.path, page, zoom]);

  if (error) return <PaneMsg>{error}</PaneMsg>;

  return (
    <div className="fm-pdf">
      <div className="fm-pdf-bar">
        <Button size="small" type="text" icon={<LeftOutlined />} disabled={page <= 1}
          onClick={() => setPage((p) => Math.max(1, p - 1))} title="上一页" />
        <span className="fm-pdf-page">{page} / {pages || '…'}</span>
        <Button size="small" type="text" icon={<RightOutlined />}
          disabled={!pages || page >= pages}
          onClick={() => setPage((p) => Math.min(pages, p + 1))} title="下一页" />
        <span className="fm-spacer" />
        <Button size="small" type="text" disabled={zoom <= 0.6}
          onClick={() => setZoom((z) => Math.max(0.5, z - 0.25))}>−</Button>
        <span className="fm-pdf-page">{Math.round(zoom * 100)}%</span>
        <Button size="small" type="text" disabled={zoom >= 3}
          onClick={() => setZoom((z) => Math.min(3, z + 0.25))}>＋</Button>
      </div>
      <div className="fm-pdf-view fm-scroll">
        {showLoading || !url ? <PaneMsg><Spin size="small" /> 渲染中…</PaneMsg>
          : <img className="fm-pdf-img" src={url} alt={`${file.name} 第 ${page} 页`} />}
      </div>
    </div>
  );
}

/* ---------- 压缩包清单（zip / tar 系 / gz / bz2 / xz / 7z） ---------- */

function ArchivePane({ file }) {
  const [state, setState] = useState({ loading: true, data: null, error: '' });
  const showLoading = useSkeleton(state.loading, { delay: 160, minShow: 200 });

  useEffect(() => {
    let alive = true;
    setState({ loading: true, data: null, error: '' });
    api('GET', `/api/files/archive?path=${encodeURIComponent(file.path)}`)
      .then((d) => { if (alive) setState({ loading: false, data: d, error: '' }); })
      .catch((e) => { if (alive) setState({ loading: false, data: null, error: e.message }); });
    return () => { alive = false; };
  }, [file.path]);

  if (state.error) return <PaneMsg>{state.error}</PaneMsg>;
  if (!state.data || showLoading) return <PaneMsg><Spin size="small" /> 加载中…</PaneMsg>;
  const { data } = state;
  return (
    <div className="fm-zip">
      <div className="fm-zip-head">
        {data.format ? `${data.format} · ` : ''}共 {data.total} 项
        {data.truncated ? `（仅列出前 ${data.entries.length} 项）` : ''}
      </div>
      <div className="fm-scroll fm-zip-list">
        {data.entries.map((e, i) => (
          <div className="fm-zip-row" key={`${e.name}-${i}`}>
            <span className="fm-zip-name" title={e.name}>{e.name}</span>
            {!e.is_dir && <span className="fm-zip-size">{fmtBytes(e.size)}</span>}
          </div>
        ))}
      </div>
    </div>
  );
}

/* ---------- 无内置预览：元信息 ---------- */

function MetaPane({ file }) {
  const rows = [
    ['名称', file.name],
    ['类型', file.kind === 'dir' ? '文件夹' : (file.ext || '未知')],
    ['大小', file.is_dir ? '—' : fmtBytes(file.size)],
    ['修改时间', fmtStamp(file.mtime)],
    ['路径', file.path],
  ];
  return (
    <div className="fm-meta">
      {rows.map(([k, v]) => (
        <div className="fm-meta-row" key={k}>
          <span className="fm-meta-k">{k}</span>
          <span className="fm-meta-v" title={String(v)}>{String(v)}</span>
        </div>
      ))}
      {file.kind !== 'dir' ? (
        <div className="fm-prev-note">该类型暂无内置预览，可「打开」用默认程序查看</div>
      ) : null}
    </div>
  );
}

/* ---------- 顶层分发 ---------- */

export default function FmPreview({ file, large = false, chrome = true,
                                    onOpen, onReveal, onCopyPath }) {
  if (!file) {
    return <PaneMsg>选中文件后在这里预览</PaneMsg>;
  }
  const kind = file.kind;
  // ext 两种口径都来：浏览条目带点（.docx），搜索结果不带点（docx）——统一成带点比较
  const ext = `.${String(file.ext || '').replace(/^\./, '').toLowerCase()}`;
  return (
    <div className={`fm-prev${large ? ' fm-prev-large' : ''}`}>
      <div className="fm-prev-meta">
        <span className="fm-prev-name" title={file.name}>{file.name}</span>
        <span className="fm-prev-dim">
          {file.is_dir ? '文件夹' : fmtBytes(file.size)} · {fmtStamp(file.mtime)}
        </span>
      </div>
      <div className="fm-prev-body">
        {kind === 'image' && <ImagePane file={file} large={large} />}
        {kind === 'video' && <MediaPane key={file.path} file={file} kind="video" />}
        {kind === 'audio' && <MediaPane key={file.path} file={file} kind="audio" />}
        {kind === 'office' && ext === '.docx' && <DocxPane file={file} />}
        {kind === 'office' && ext === '.pptx' && <PptxPane file={file} />}
        {kind === 'office' && ext === '.xlsx' && <XlsxPane file={file} />}
        {(kind === 'text' || kind === 'markdown'
          || (kind === 'office' && !RICH_OFFICE_EXTS.includes(ext)))
          && <TextPane key={file.path} file={file} />}
        {kind === 'table' && <DelimitedPane file={file} />}
        {kind === 'pdf' && <PdfPane file={file} />}
        {(kind === 'archive' || kind === 'zip') && <ArchivePane file={file} />}
        {(kind === 'unknown' || kind === 'dir') && <MetaPane file={file} />}
      </div>
      {chrome && !file.is_dir ? (
        <div className="fm-prev-foot">
          <Button size="small" icon={<FolderOpenOutlined />} onClick={() => onOpen?.(file)}>
            打开
          </Button>
          <Button size="small" onClick={() => onReveal?.(file)}>定位</Button>
          <Button size="small" icon={<CopyOutlined />}
            onClick={() => onCopyPath?.(file)}>复制路径</Button>
        </div>
      ) : null}
    </div>
  );
}
