/* 结构化富文件预览渲染器：SQLite 数据库 / 字体样张 / SSL 证书 / 邮件 / Jupyter Notebook / DXF 图纸 */
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Spin, message } from 'antd';
import {
  BookOutlined, CheckCircleOutlined, ClockCircleOutlined, CloseCircleOutlined,
  CopyOutlined, DatabaseOutlined, EyeInvisibleOutlined, EyeOutlined,
  KeyOutlined, MailOutlined, PaperClipOutlined, SafetyCertificateOutlined,
  SearchOutlined, TableOutlined,
} from '@ant-design/icons';
import { Markdown } from '../../lib/markdown.jsx';
import { fmtBytes } from '../../pages/upload/constants.jsx';
import { usePreviewRequest } from './usePreviewRequest.js';
import TextPane from './TextPreview.jsx';
import SheetGrid from './SheetGrid.jsx';

const rawUrl = (p) => `/api/files/raw?path=${encodeURIComponent(p)}`;

function EmptyMsg({ children }) {
  return <div className="fm-pane-msg">{children}</div>;
}

/* ---------- 1. SQLite 数据库只读浏览器 ---------- */

export function SqlitePane({ file }) {
  const [table, setTable] = useState('');
  const [filter, setFilter] = useState('');
  const [showSchema, setShowSchema] = useState(false);
  const suffix = table ? '&table=' + encodeURIComponent(table) : '';
  const { data, error } = usePreviewRequest('sqlite', file.path, suffix);

  const tables = data?.tables || [];
  const active = data?.active_table || '';
  const activeMeta = useMemo(() => tables.find((t) => t.name === active), [tables, active]);
  const visibleTables = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return q ? tables.filter((t) => t.name.toLowerCase().includes(q)) : tables;
  }, [tables, filter]);

  if (!data && !error) return <EmptyMsg><Spin size="small" /> 正在读取数据库结构…</EmptyMsg>;
  if (error) return <EmptyMsg>{error}</EmptyMsg>;
  if (!tables.length) return <EmptyMsg>该 SQLite 数据库中没有用户数据表</EmptyMsg>;

  return (
    <div className="pv-sqlite">
      <aside className="pv-sqlite-side">
        <div className="pv-sqlite-head">
          <DatabaseOutlined />
          <span>{data.table_total} 张表 / 视图</span>
        </div>
        {tables.length > 6 && (
          <label className="pv-sqlite-find">
            <SearchOutlined />
            <input
              placeholder="筛选表名"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
            />
          </label>
        )}
        <div className="pv-sqlite-list fm-scroll">
          {visibleTables.map((t) => (
            <button
              type="button"
              key={t.name}
              className={`pv-sqlite-item${t.name === active ? ' on' : ''}`}
              onClick={() => setTable(t.name)}
              title={`${t.name} (${t.type === 'view' ? '视图' : '表'})`}
            >
              <TableOutlined />
              <span className="pv-sqlite-name">{t.name}</span>
              <span className="pv-sqlite-cnt">
                {t.rows == null ? '—' : `${t.rows.toLocaleString()}${t.rows_capped ? '+' : ''}`}
              </span>
            </button>
          ))}
          {!visibleTables.length && <div className="pv-sqlite-none">无匹配表</div>}
        </div>
      </aside>
      <div className="pv-sqlite-main">
        <div className="pv-tools">
          <strong className="pv-sqlite-cur">{active}</strong>
          <small>
            {activeMeta?.type === 'view' ? '视图' : '数据表'} · {activeMeta?.columns?.length || 0} 列
            {activeMeta?.rows != null ? ` · ${activeMeta.rows.toLocaleString()}${activeMeta.rows_capped ? '+' : ''} 行` : ''}
          </small>
          <span className="fm-spacer" />
          <button
            type="button"
            aria-pressed={showSchema}
            onClick={() => setShowSchema((v) => !v)}
          >
            字段结构
          </button>
        </div>
        {showSchema && activeMeta?.columns?.length ? (
          <div className="pv-sqlite-schema">
            {activeMeta.columns.map((c) => (
              <span className={`pv-schema-chip${c.pk ? ' pk' : ''}`} key={c.name}>
                {c.pk && <KeyOutlined />}
                <b>{c.name}</b>
                {c.type && <em>{c.type}</em>}
              </span>
            ))}
          </div>
        ) : null}
        <div className="pv-sqlite-grid">
          {data.sheets?.length ? <SheetGrid data={data} /> : <EmptyMsg>空表</EmptyMsg>}
        </div>
      </div>
    </div>
  );
}

/* ---------- 2. 字体文件实时样张预览 ---------- */

const FONT_PRESETS = {
  zh: '日迹 Daymark：把碎片时间沉淀为清晰脉络。永和九年，岁在癸丑，暮春之初，会于会稽山阴之兰亭。',
  en: 'The quick brown fox jumps over the lazy dog. Pack my box with five dozen liquor jugs! 0123456789',
  code: 'const daymark = (a, b) => a !== b ? `${a} -> ${b}` : [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]; // O0 l1I',
};

export function FontPane({ file }) {
  const [status, setStatus] = useState({ loading: true, error: '', family: '' });
  const [sample, setSample] = useState(FONT_PRESETS.zh);
  const [size, setSize] = useState(32);
  const [preset, setPreset] = useState('zh');

  useEffect(() => {
    let alive = true;
    const family = 'DaymarkPreviewFont_' + Math.random().toString(36).slice(2, 9);
    const face = new FontFace(family, `url("${rawUrl(file.path)}")`);
    setStatus({ loading: true, error: '', family: '' });
    face.load().then((loaded) => {
      if (!alive) return;
      document.fonts.add(loaded);
      setStatus({ loading: false, error: '', family });
    }).catch((err) => {
      if (alive) setStatus({ loading: false, error: `无法加载字体：${err?.message || '格式不受支持'}`, family: '' });
    });
    return () => {
      alive = false;
      try { document.fonts.delete(face); } catch { /* ignore */ }
    };
  }, [file.path]);

  if (status.loading) return <EmptyMsg><Spin size="small" /> 加载字体中…</EmptyMsg>;
  if (status.error) return <EmptyMsg>{status.error}</EmptyMsg>;

  const ext = String(file.ext || '').replace(/^\./, '').toUpperCase();
  const fontStyle = { fontFamily: `"${status.family}", sans-serif` };

  return (
    <div className="pv-font">
      <div className="pv-tools">
        <small>{ext} 字体 · {fmtBytes(file.size)}</small>
        <span className="fm-spacer" />
        {[
          ['zh', '中文'],
          ['en', '英文'],
          ['code', '代码/数字'],
        ].map(([k, label]) => (
          <button
            key={k}
            type="button"
            aria-pressed={preset === k}
            onClick={() => { setPreset(k); setSample(FONT_PRESETS[k]); }}
          >
            {label}
          </button>
        ))}
        <label className="pv-font-slider">
          <small>{size}px</small>
          <input
            type="range"
            min={14}
            max={72}
            value={size}
            onChange={(e) => setSize(Number(e.target.value))}
          />
        </label>
      </div>
      <div className="pv-font-body fm-scroll">
        <div className="pv-font-hero" style={fontStyle}>
          <div className="pv-font-glyphs">Aa Bb Cc 永 日迹 0123456789</div>
          <textarea
            className="pv-font-input"
            style={{ ...fontStyle, fontSize: size }}
            value={sample}
            rows={3}
            onChange={(e) => setSample(e.target.value)}
            placeholder="在此输入任意文字实时试看字形…"
          />
        </div>
        <div className="pv-font-waterfall" style={fontStyle}>
          {[14, 18, 24, 34, 48].map((px) => (
            <div className="pv-font-row" key={px}>
              <span className="pv-font-px">{px}px</span>
              <span className="pv-font-line" style={{ fontSize: px }}>
                {sample.split('\n')[0] || FONT_PRESETS.zh}
              </span>
            </div>
          ))}
        </div>
        <div className="pv-font-charset" style={fontStyle}>
          <div>ABCDEFGHIJKLMNOPQRSTUVWXYZ</div>
          <div>abcdefghijklmnopqrstuvwxyz</div>
          <div>0123456789 !@#$%^&amp;*()-_=+[]{};:&apos;&quot;,.&lt;&gt;/?</div>
        </div>
      </div>
    </div>
  );
}

/* ---------- 3. SSL / X.509 证书检查器 ---------- */

const CERT_STATUS = {
  valid: { label: '证书有效', tone: 'ok', icon: <CheckCircleOutlined /> },
  expiring: { label: '即将过期', tone: 'warn', icon: <ClockCircleOutlined /> },
  expired: { label: '已过期', tone: 'bad', icon: <CloseCircleOutlined /> },
  not_yet_valid: { label: '尚未生效', tone: 'warn', icon: <ClockCircleOutlined /> },
};

export function CertPane({ file }) {
  const { data, error } = usePreviewRequest('cert', file.path);
  const [idx, setIdx] = useState(0);
  const [showRaw, setShowRaw] = useState(false);

  if (!data && !error) return <EmptyMsg><Spin size="small" /> 解析证书中…</EmptyMsg>;
  if (error) return <EmptyMsg>{error}</EmptyMsg>;

  const certs = data.certs || [];
  const cert = certs[Math.min(idx, Math.max(0, certs.length - 1))];

  const copyText = (val, label) => {
    navigator.clipboard?.writeText(val).then(() => message.success(`已复制 ${label}`)).catch(() => {});
  };

  if (!cert) {
    return (
      <div className="fm-text-wrap">
        <div className="pv-tools">
          <small>{data.note || `${data.format} · ${data.pem_kind}`}</small>
        </div>
        <pre className="fm-text fm-scroll">{data.raw_text || '文件内容为空'}</pre>
      </div>
    );
  }

  const st = CERT_STATUS[cert.status] || CERT_STATUS.valid;
  const daysText = cert.days_left >= 0
    ? `剩余 ${cert.days_left} 天`
    : `已过期 ${Math.abs(cert.days_left)} 天`;

  return (
    <div className="pv-cert">
      <div className="pv-tools">
        <small>{data.format} 证书{certs.length > 1 ? `链（共 ${certs.length} 张）` : ''}</small>
        {certs.length > 1 && certs.map((c, i) => (
          <button key={i} type="button" aria-pressed={!showRaw && idx === i} onClick={() => { setIdx(i); setShowRaw(false); }}>
            #{i + 1} {c.subject?.CN || (c.is_ca ? 'CA' : '证书')}
          </button>
        ))}
        <span className="fm-spacer" />
        <button type="button" aria-pressed={!showRaw} onClick={() => setShowRaw(false)}>证书详情</button>
        <button type="button" aria-pressed={showRaw} onClick={() => setShowRaw(true)}>原始 PEM</button>
      </div>
      {showRaw ? (
        <pre className="fm-text fm-scroll">{data.raw_text}</pre>
      ) : (
        <div className="pv-cert-body fm-scroll">
          <div className={`pv-cert-banner ${st.tone}`}>
            <div className="pv-cert-icon"><SafetyCertificateOutlined /></div>
            <div className="pv-cert-title">
              <strong>{cert.subject?.CN || cert.subject?.O || file.name}</strong>
              <div className="pv-cert-sub">
                <span className={`pv-cert-badge ${st.tone}`}>{st.icon} {st.label} · {daysText}</span>
                {cert.is_ca && <span className="pv-cert-tag">CA 根/中间证书</span>}
                {cert.self_signed && <span className="pv-cert-tag">自签名</span>}
                <span className="pv-cert-tag">{cert.key}</span>
              </div>
            </div>
          </div>

          <div className="pv-cert-grid">
            <div className="pv-cert-kv">
              <span>颁发给 (Subject)</span>
              <b>{cert.subject?.rfc4514 || '—'}</b>
            </div>
            <div className="pv-cert-kv">
              <span>签发机构 (Issuer)</span>
              <b>{cert.issuer?.CN || cert.issuer?.O || cert.issuer?.rfc4514 || '—'}</b>
            </div>
            <div className="pv-cert-kv">
              <span>生效时间</span>
              <b>{cert.not_before}</b>
            </div>
            <div className="pv-cert-kv">
              <span>过期时间</span>
              <b>{cert.not_after}</b>
            </div>
            <div className="pv-cert-kv">
              <span>公钥 / 签名算法</span>
              <b>{cert.key} · {cert.sig_alg}</b>
            </div>
            <div className="pv-cert-kv">
              <span>序列号</span>
              <b className="pv-mono">{cert.serial_hex}</b>
            </div>
          </div>

          {cert.sans?.length > 0 && (
            <div className="pv-cert-section">
              <div className="pv-cert-sec-title">备用名称 (SAN · {cert.sans.length})</div>
              <div className="pv-cert-sans">
                {cert.sans.map((s) => <span className="pv-san-chip" key={s}>{s}</span>)}
              </div>
            </div>
          )}

          <div className="pv-cert-section">
            <div className="pv-cert-sec-title">证书指纹</div>
            <div className="pv-cert-fp">
              <span>SHA-256</span>
              <code>{cert.sha256}</code>
              <button type="button" title="复制 SHA-256" onClick={() => copyText(cert.sha256, 'SHA-256')}>
                <CopyOutlined />
              </button>
            </div>
            <div className="pv-cert-fp">
              <span>SHA-1</span>
              <code>{cert.sha1}</code>
              <button type="button" title="复制 SHA-1" onClick={() => copyText(cert.sha1, 'SHA-1')}>
                <CopyOutlined />
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

/* ---------- 4. 邮件结构化预览（.eml / .msg） ---------- */

export function EmlPane({ file }) {
  const { data, error } = usePreviewRequest('eml', file.path);
  const [mode, setMode] = useState('auto');

  if (!data && !error) return <EmptyMsg><Spin size="small" /> 解析邮件中…</EmptyMsg>;
  if (error) return <EmptyMsg>{error}</EmptyMsg>;

  const hasHtml = Boolean(data.html && data.html.trim());
  const hasText = Boolean(data.text && data.text.trim());
  const view = mode === 'auto' ? (hasHtml ? 'html' : 'text') : mode;
  const isEml = data.format === 'EML';

  return (
    <div className="pv-eml">
      <div className="pv-eml-head">
        <div className="pv-eml-subject">
          <MailOutlined />
          <strong>{data.subject || '(无主题)'}</strong>
        </div>
        <div className="pv-eml-meta">
          {data.from && <div><span>发件人</span><b>{data.from}</b></div>}
          {data.to && <div><span>收件人</span><b>{data.to}</b></div>}
          {data.cc && <div><span>抄送</span><b>{data.cc}</b></div>}
          {data.date && <div><span>日期</span><b>{data.date}</b></div>}
        </div>
        {data.attachments?.length > 0 && (
          <div className="pv-eml-att">
            <PaperClipOutlined />
            {data.attachments.map((a, i) => (
              <span className="pv-eml-att-chip" key={i} title={a.content_type || ''}>
                {a.name}{a.size ? ` (${fmtBytes(a.size)})` : ''}
              </span>
            ))}
          </div>
        )}
      </div>
      <div className="pv-tools">
        <small>{data.format} 邮件</small>
        <span className="fm-spacer" />
        {hasHtml && <button type="button" aria-pressed={view === 'html'} onClick={() => setMode('html')}>网页排版</button>}
        {hasText && <button type="button" aria-pressed={view === 'text'} onClick={() => setMode('text')}>纯文本</button>}
        {isEml && <button type="button" aria-pressed={view === 'raw'} onClick={() => setMode('raw')}>源码</button>}
      </div>
      <div className="pv-eml-body">
        {view === 'raw' ? (
          <TextPane file={file} />
        ) : view === 'html' && hasHtml ? (
          <iframe
            className="pv-html-frame"
            sandbox=""
            title={data.subject || file.name}
            srcDoc={data.html}
          />
        ) : (
          <pre className="fm-text fm-scroll">{data.text || '（邮件正文为空）'}</pre>
        )}
      </div>
    </div>
  );
}

/* ---------- 5. Jupyter Notebook (.ipynb) 结构化预览 ---------- */

export function IpynbPane({ file }) {
  const { data, error } = usePreviewRequest('ipynb', file.path);
  const [raw, setRaw] = useState(false);

  if (!data && !error) return <EmptyMsg><Spin size="small" /> 解析 Notebook 中…</EmptyMsg>;
  if (error) return <EmptyMsg>{error}</EmptyMsg>;

  return (
    <div className="pv-nb">
      <div className="pv-tools">
        <small>
          {data.kernel || data.language || 'Jupyter Notebook'} · {data.cell_total} 个单元格
          {data.truncated ? '（仅前 150 个）' : ''}
        </small>
        <span className="fm-spacer" />
        <button type="button" aria-pressed={!raw} onClick={() => setRaw(false)}>Notebook 视图</button>
        <button type="button" aria-pressed={raw} onClick={() => setRaw(true)}>原始 JSON</button>
      </div>
      {raw ? (
        <TextPane file={file} />
      ) : (
        <div className="pv-nb-body fm-scroll">
          {(data.cells || []).map((cell, i) => (
            <div className={`pv-nb-cell ${cell.cell_type}`} key={i}>
              <div className="pv-nb-gutter">
                {cell.cell_type === 'code'
                  ? `In [${cell.execution_count ?? ' '}]`
                  : cell.cell_type === 'markdown' ? 'MD' : 'RAW'}
              </div>
              <div className="pv-nb-content">
                {cell.cell_type === 'markdown' ? (
                  <div className="pv-nb-md"><Markdown text={cell.source || ''} /></div>
                ) : (
                  <pre className="pv-nb-code">{cell.source || ''}</pre>
                )}
                {cell.outputs?.length > 0 && (
                  <div className="pv-nb-outs">
                    {cell.outputs.map((out, oi) => (
                      <div className={`pv-nb-out ${out.kind}`} key={oi}>
                        {out.kind === 'image' ? (
                          <img src={out.src} alt={`单元格输出 ${oi + 1}`} />
                        ) : (
                          <pre>{out.text}</pre>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/* ---------- 6. CAD 图纸 (.dxf) 交互式 SVG 矢量预览 ---------- */

export function DxfPane({ file }) {
  const { data, error } = usePreviewRequest('dxf', file.path);
  const [hidden, setHidden] = useState({});
  const [darkCanvas, setDarkCanvas] = useState(true);
  const [showLayers, setShowLayers] = useState(false);
  const [tf, setTf] = useState({ scale: 1, x: 0, y: 0 });
  const stageRef = useRef(null);
  const dragRef = useRef(null);

  useEffect(() => {
    const el = stageRef.current;
    if (!el) return undefined;
    const onWheel = (e) => {
      e.preventDefault();
      const factor = e.deltaY > 0 ? 0.88 : 1.14;
      setTf((old) => ({ ...old, scale: Math.min(18, Math.max(0.25, old.scale * factor)) }));
    };
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => el.removeEventListener('wheel', onWheel);
  }, [data]);

  if (!data && !error) return <EmptyMsg><Spin size="small" /> 解析 DXF 矢量图纸…</EmptyMsg>;
  if (error) return <EmptyMsg>{error}</EmptyMsg>;

  const layers = data.layers || [];
  const toggleLayer = (name) => setHidden((prev) => ({ ...prev, [name]: !prev[name] }));
  const reset = () => setTf({ scale: 1, x: 0, y: 0 });

  return (
    <div className="pv-dxf">
      <div className="pv-tools">
        <small>
          DXF {data.dxf_version || ''} · {data.rendered_count.toLocaleString()} 图元 · {layers.length} 图层
          {data.truncated ? '（已抽样）' : ''}
        </small>
        <span className="fm-spacer" />
        <button type="button" onClick={() => setTf((o) => ({ ...o, scale: Math.max(0.25, o.scale * 0.8) }))}>−</button>
        <button type="button" onClick={reset}>{Math.round(tf.scale * 100)}%</button>
        <button type="button" onClick={() => setTf((o) => ({ ...o, scale: Math.min(18, o.scale * 1.25) }))}>＋</button>
        <button type="button" aria-pressed={darkCanvas} onClick={() => setDarkCanvas((v) => !v)}>
          {darkCanvas ? '深色画布' : '浅色画布'}
        </button>
        <button type="button" aria-pressed={showLayers} onClick={() => setShowLayers((v) => !v)}>
          图层 ({layers.length})
        </button>
      </div>
      <div className="pv-dxf-body">
        <div
          ref={stageRef}
          className={`pv-dxf-stage${darkCanvas ? ' dark' : ' light'}`}
          onDoubleClick={reset}
          onPointerDown={(e) => {
            if (e.button) return;
            e.currentTarget.setPointerCapture(e.pointerId);
            dragRef.current = { id: e.pointerId, x: e.clientX - tf.x, y: e.clientY - tf.y };
          }}
          onPointerMove={(e) => {
            if (dragRef.current?.id !== e.pointerId) return;
            setTf((o) => ({ ...o, x: e.clientX - dragRef.current.x, y: e.clientY - dragRef.current.y }));
          }}
          onLostPointerCapture={() => { dragRef.current = null; }}
        >
          <svg
            className="pv-dxf-svg"
            viewBox={data.viewBox}
            preserveAspectRatio="xMidYMid meet"
            style={{ transform: `translate(${tf.x}px, ${tf.y}px) scale(${tf.scale})` }}
          >
            {layers.map((layer) => {
              if (hidden[layer.name]) return null;
              const stroke = layer.color === 'currentColor'
                ? (darkCanvas ? '#e2e8f0' : '#1e293b')
                : layer.color;
              return (
                <g key={layer.name} stroke={stroke} fill="none" strokeWidth={data.strokeWidth}
                  strokeLinecap="round" strokeLinejoin="round">
                  {layer.d && <path d={layer.d} vectorEffect="non-scaling-stroke" strokeWidth={1.15} />}
                  {(layer.texts || []).map((t, ti) => (
                    <text
                      key={ti}
                      x={t.x}
                      y={t.y}
                      fill={stroke}
                      stroke="none"
                      fontSize={t.h}
                    >
                      {t.text}
                    </text>
                  ))}
                </g>
              );
            })}
          </svg>
        </div>
        {showLayers && (
          <aside className="pv-dxf-layers fm-scroll">
            {layers.map((layer) => {
              const off = Boolean(hidden[layer.name]);
              const dot = layer.color === 'currentColor' ? 'var(--text)' : layer.color;
              return (
                <button
                  type="button"
                  key={layer.name}
                  className={`pv-dxf-layer${off ? ' off' : ''}`}
                  onClick={() => toggleLayer(layer.name)}
                >
                  <i style={{ background: dot }} />
                  <span className="pv-dxf-lname" title={layer.name}>{layer.name}</span>
                  <small>{layer.count}</small>
                  {off ? <EyeInvisibleOutlined /> : <EyeOutlined />}
                </button>
              );
            })}
          </aside>
        )}
      </div>
    </div>
  );
}

/* ---------- 7. Windows CHM 帮助文档章节阅读器（独立文件与压缩包内共用） ---------- */

export function ChmView({ data, onSelectPage, loading = false, compact = false }) {
  const [filter, setFilter] = useState('');
  const pages = data?.pages || [];
  const active = data?.active_page || '';
  const visible = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return q ? pages.filter((p) => p.title.toLowerCase().includes(q) || p.path.toLowerCase().includes(q)) : pages;
  }, [pages, filter]);

  return (
    <div className={`pv-chm${compact ? ' is-compact' : ''}`}>
      <aside className="pv-chm-side">
        <div className="pv-sqlite-head">
          <BookOutlined />
          <span>{data?.page_total || pages.length} 个章节</span>
        </div>
        {pages.length > 8 && (
          <label className="pv-sqlite-find">
            <SearchOutlined />
            <input placeholder="筛选章节" value={filter} onChange={(e) => setFilter(e.target.value)} />
          </label>
        )}
        <div className="pv-sqlite-list fm-scroll">
          {visible.map((p) => (
            <button
              type="button"
              key={p.path}
              className={`pv-sqlite-item${p.path === active ? ' on' : ''}`}
              onClick={() => onSelectPage(p.path)}
              title={p.title}
            >
              <span className="pv-sqlite-name">{p.title}</span>
            </button>
          ))}
          {!visible.length && <div className="pv-sqlite-none">无匹配章节</div>}
        </div>
      </aside>
      <div className="pv-chm-main">
        {loading ? (
          <EmptyMsg><Spin size="small" /> 加载章节…</EmptyMsg>
        ) : (
          <iframe
            className="pv-html-frame"
            sandbox=""
            title={active || 'CHM 帮助文档'}
            srcDoc={data?.html || ''}
          />
        )}
      </div>
    </div>
  );
}

export function ChmPane({ file }) {
  const [page, setPage] = useState('');
  const suffix = page ? '&page=' + encodeURIComponent(page) : '';
  const { data, error, loading } = usePreviewRequest('chm', file.path, suffix);
  useEffect(() => { setPage(''); }, [file.path]);
  if (!data && !error) return <EmptyMsg><Spin size="small" /> 正在解包 CHM 帮助文档…</EmptyMsg>;
  if (error) return <EmptyMsg>{error}</EmptyMsg>;
  return <ChmView data={data} onSelectPage={setPage} loading={Boolean(loading)} />;
}
