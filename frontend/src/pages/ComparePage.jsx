import React, { useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, Input } from 'antd';
import {
  FileTextOutlined, PictureOutlined, SwapOutlined, ArrowUpOutlined, ArrowDownOutlined,
  FolderOpenOutlined, ClearOutlined, DiffOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import '../styles/compare.css';

const fileUrl = (p) => `/api/videos/file?path=${encodeURIComponent(p)}`;
const baseName = (p) => String(p || '').split(/[\\/]/).pop();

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
  const rows = left;  // equal 块左右行数一致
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

function TextResult({ result }) {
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
    <div className="cmp-result">
      <div className="cmp-bar">
        <span className={`chip add`}>+{result.stats.added} 新增</span>
        <span className="chip del">−{result.stats.removed} 删除</span>
        <span className="chip mod">~{result.stats.changed} 修改</span>
        <div className="spacer" />
        {result.same && <span className="chip ok">两份内容完全相同</span>}
        <Button size="small" icon={<ArrowUpOutlined />} disabled={!changes.length}
          onClick={() => goto(navIdx - 1)} />
        <span className="cmp-nav-num">
          {changes.length ? `${navIdx + 1}/${changes.length}` : '0/0'}
        </span>
        <Button size="small" icon={<ArrowDownOutlined />} disabled={!changes.length}
          onClick={() => goto(navIdx + 1)} />
        <Button size="small" onClick={() => setOnlyChanges((v) => !v)}>
          {onlyChanges ? '显示全部' : '只看差异'}
        </Button>
      </div>
      <div className="cmp-grid" data-only={onlyChanges || undefined}>
        <div className="cmp-head">A（原内容）</div>
        <div className="cmp-head" />
        <div className="cmp-head">B（新内容）</div>
        <div className="cmp-head" />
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
    </div>
  );
}

/* ---------- 图片对比 ---------- */
function ImageResult({ result }) {
  const [view, setView] = useState('side');
  const [blend, setBlend] = useState(50);   // 滑动对比：左右分界位置
  const [fade, setFade] = useState(50);     // 淡化对比：A 图叠加不透明度
  const canDiff = result.same_size && result.diff_url;
  const VIEWS = [
    ['blend', '滑动对比'], ['fade', '淡化对比'],
    ['side', '左右对比'], ['diff', '差异高亮'],
  ];

  return (
    <div className="cmp-result">
      <div className="cmp-bar">
        {result.identical ? <span className="chip ok">两张图完全相同</span> : null}
        <span className="chip">
          A：{result.size_a[0]}×{result.size_a[1]}
        </span>
        <span className="chip">
          B：{result.size_b[0]}×{result.size_b[1]}
        </span>
        {result.changed_ratio != null && (
          <span className={`chip ${result.changed_ratio > 0 ? 'mod' : 'ok'}`}>
            差异像素 {(result.changed_ratio * 100).toFixed(2)}%
          </span>
        )}
        <div className="spacer" />
        {canDiff && VIEWS.map(([v, label]) => (
          <button key={v} type="button"
            className={`chip btn${view === v ? ' on' : ''}`}
            onClick={() => setView(v)}>
            {label}
          </button>
        ))}
      </div>
      {!result.same_size && (
        <div className="cmp-warn">
          两张图片尺寸不同，无法逐像素对比，仅支持并排查看。
        </div>
      )}
      {view === 'side' && (
        <div className="cmp-img-side">
          <img src={fileUrl(result.left.path)} alt="A" />
          <img src={fileUrl(result.right.path)} alt="B" />
        </div>
      )}
      {view === 'diff' && canDiff && (
        <div className="cmp-img-one">
          <img src={result.diff_url} alt="差异热区" />
        </div>
      )}
      {view === 'blend' && canDiff && (
        <div className="cmp-blend">
          <div className="cmp-blend-view">
            <img src={fileUrl(result.right.path)} alt="B" />
            <img src={fileUrl(result.left.path)} alt="A"
              style={{ clipPath: `inset(0 ${100 - blend}% 0 0)` }} />
            <div className="cmp-blend-line" style={{ left: `${blend}%` }} />
          </div>
          <input type="range" min={0} max={100} value={blend}
            onChange={(e) => setBlend(Number(e.target.value))} />
        </div>
      )}
      {view === 'fade' && canDiff && (
        <div className="cmp-blend">
          <div className="cmp-blend-view">
            <img src={fileUrl(result.right.path)} alt="B" />
            <img src={fileUrl(result.left.path)} alt="A"
              style={{ opacity: fade / 100 }} />
          </div>
          <input type="range" min={0} max={100} value={fade}
            onChange={(e) => setFade(Number(e.target.value))} />
          <div className="cmp-hint">
            拖动滑块调整 A 图（原图）叠加不透明度：0% 只看 B（新图），100% 只看 A（原图）。
          </div>
        </div>
      )}
    </div>
  );
}

/* ---------- 主页面 ---------- */
export default function ComparePage() {
  const { message } = AntApp.useApp();
  const [mode, setMode] = useState('text');
  const [srcA, setSrcA] = useState({ text: '', path: '', name: '' });
  const [srcB, setSrcB] = useState({ text: '', path: '', name: '' });
  const [textResult, setTextResult] = useState(null);
  const [imgResult, setImgResult] = useState(null);
  const [loading, setLoading] = useState(false);

  const pickFile = async (side) => {
    const apiObj = window.pywebview?.api;
    if (!apiObj?.pick_compare_file) {
      message.info('选择文件需在桌面端使用；浏览器模式可直接粘贴文本/手动输入路径');
      return;
    }
    const p = await apiObj.pick_compare_file(mode === 'image' ? 'image' : 'text');
    if (!p) return;
    const patch = { path: p, name: baseName(p) };
    (side === 'A' ? setSrcA : setSrcB)((prev) => ({
      ...prev, ...patch,
      text: mode === 'text' ? '' : prev.text,
    }));
  };

  const swap = () => {
    setSrcA(srcB);
    setSrcB(srcA);
  };

  const clearSide = (side) => {
    const empty = { text: '', path: '', name: '' };
    (side === 'A' ? setSrcA : setSrcB)(empty);
  };

  const run = async () => {
    if (mode === 'text') {
      if (!srcA.text.trim() && !srcA.path) { message.warning('A 侧内容为空'); return; }
      if (!srcB.text.trim() && !srcB.path) { message.warning('B 侧内容为空'); return; }
      setLoading(true);
      try {
        const d = await api('POST', '/api/compare/text', {
          left: srcA.path ? { path: srcA.path } : { text: srcA.text },
          right: srcB.path ? { path: srcB.path } : { text: srcB.text },
        });
        setTextResult(d);
        setImgResult(null);
        if (d.same) message.success('两份内容完全相同');
      } catch (e) {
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
      } catch (e) {
        message.error(e.message);
      } finally {
        setLoading(false);
      }
    }
  };

  const srcCard = (side, src, setSrc) => (
    <div className="cmp-card">
      <div className="cmp-card-head">
        <span className="cmp-tag">{side}</span>
        <span className="cmp-name" title={src.path || ''}>
          {src.path ? src.name : (mode === 'text' ? '粘贴文本' : '点击选择图片')}
        </span>
        <div className="spacer" />
        {mode === 'text' && (
          <Button size="small" type="text" icon={<FileTextOutlined />}
            onClick={() => pickFile(side)} title="载入本地文件">载入文件</Button>
        )}
        {mode === 'image' && (
          <Button size="small" type="primary" icon={<FolderOpenOutlined />}
            onClick={() => pickFile(side)}>选择图片</Button>
        )}
        <Button size="small" type="text" icon={<ClearOutlined />}
          onClick={() => clearSide(side)} title="清空" />
      </div>
      {mode === 'text' ? (
        <Input.TextArea
          value={src.path ? undefined : src.text}
          placeholder={src.path ? `将对比文件：${src.name}` : '在此粘贴内容…'}
          disabled={!!src.path}
          onChange={(e) => setSrc((prev) => ({ ...prev, text: e.target.value }))}
          variant="borderless"
          className="cmp-textarea"
          autoSize={{ minRows: 6, maxRows: 10 }}
        />
      ) : (
        <div className={`cmp-img-slot${src.path ? ' has' : ''}`}
          onClick={() => !src.path && pickFile(side)}>
          {src.path
            ? <img src={fileUrl(src.path)} alt={src.name} />
            : <DiffOutlined style={{ fontSize: 34, opacity: 0.35 }} />}
        </div>
      )}
    </div>
  );

  return (
    <div className="page-compare">
      <div className="cmp-top">
        <div className="cmp-modes">
          <button type="button" className={`cmp-mode${mode === 'text' ? ' on' : ''}`}
            onClick={() => setMode('text')}>
            <FileTextOutlined /> 文本对比
          </button>
          <button type="button" className={`cmp-mode${mode === 'image' ? ' on' : ''}`}
            onClick={() => setMode('image')}>
            <PictureOutlined /> 图片对比
          </button>
        </div>
        <div className="spacer" />
        <Button icon={<SwapOutlined />} onClick={swap} title="交换 A / B">交换</Button>
        <Button type="primary" icon={<DiffOutlined />} loading={loading} onClick={run}>
          开始对比
        </Button>
      </div>
      <div className="cmp-sources">
        <div className="cmp-hint">
          文本模式支持任意文本、代码文件与 docx / xlsx / pptx / pdf（自动抽取内容后逐行对比）；
          图片模式支持 png / jpg / webp / gif / bmp。
        </div>
        {srcCard('A', srcA, setSrcA)}
        {srcCard('B', srcB, setSrcB)}
      </div>
      {textResult && <TextResult result={textResult} />}
      {imgResult && <ImageResult result={imgResult} />}
    </div>
  );
}
