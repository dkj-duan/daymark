import React, { useRef, useState } from 'react';
import { Button, Tooltip } from 'antd';
import {
  ArrowLeftOutlined, BorderOutlined, SwapOutlined, ZoomInOutlined, ZoomOutOutlined,
} from '@ant-design/icons';
import ImageCompare from '../../components/ImageCompare.jsx';
import { fileUrl } from './compareUtils.js';

const VIEWS = [
  ['blend', '滑动对比'],
  ['fade', '淡化叠加'],
  ['side', '左右并排'],
  ['diff', '差异热区'],
];

/** 图片对比结果：滑动 / 淡化 / 并排 / 差异热区 + 缩放控制 + 透明棋盘底纹开关 */
export default function CompareImageResult({ result, labelA = 'A', labelB = 'B', onBack, onSwap }) {
  const canDiff = result.same_size && result.diff_url;
  const [view, setView] = useState(canDiff ? 'blend' : 'side');
  const [blend, setBlend] = useState(50);
  const [fade, setFade] = useState(50);
  const [zoom, setZoom] = useState(100);
  const [checker, setChecker] = useState(false);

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
      <div className="cmp-toolbar">
        <Button size="small" className="cmp-back" icon={<ArrowLeftOutlined />} onClick={onBack}>编辑源</Button>
        <span className="cmp-toolbar-title">图片对比</span>

        <div className="cmp-stat-group">
          {result.identical ? <span className="cmp-chip ok">完全相同</span> : null}
          <span className="cmp-chip">A {result.size_a[0]}×{result.size_a[1]}</span>
          <span className="cmp-chip">B {result.size_b[0]}×{result.size_b[1]}</span>
          {result.changed_ratio != null && (
            <span className={`cmp-chip ${result.changed_ratio > 0 ? 'mod' : 'ok'}`}>
              差异像素 {(result.changed_ratio * 100).toFixed(2)}%
            </span>
          )}
        </div>

        <div className="spacer" />

        <div className="cmp-opt-group">
          <Tooltip title="缩小">
            <Button size="small" icon={<ZoomOutOutlined />} disabled={zoom <= 50}
              onClick={() => setZoom((z) => Math.max(50, z - 25))} />
          </Tooltip>
          <button type="button" className="cmp-chip btn" onClick={() => setZoom(100)} title="恢复适屏 100%">
            {zoom}%
          </button>
          <Tooltip title="放大">
            <Button size="small" icon={<ZoomInOutlined />} disabled={zoom >= 250}
              onClick={() => setZoom((z) => Math.min(250, z + 25))} />
          </Tooltip>
          <Tooltip title="切换透明图片棋盘格底纹">
            <button
              type="button"
              className={`cmp-chip btn${checker ? ' on' : ''}`}
              onClick={() => setChecker((v) => !v)}
            >
              <BorderOutlined /> 透明底
            </button>
          </Tooltip>
        </div>

        {canDiff && (
          <div className="cmp-opt-group">
            {VIEWS.map(([v, label]) => (
              <button key={v} type="button"
                className={`cmp-chip btn${view === v ? ' on' : ''}`}
                onClick={() => setView(v)}>{label}</button>
            ))}
          </div>
        )}

        {onSwap && (
          <Tooltip title="互换 A / B 并重新对比">
            <Button size="small" icon={<SwapOutlined />} onClick={onSwap} />
          </Tooltip>
        )}
      </div>

      <div className={`cmp-result-body cmp-img-stage${checker ? ' is-checker' : ''}`}>
        {!result.same_size && (
          <div className="cmp-warn">两张图片分辨率不同，无法逐像素差分，已自动切换为左右并排模式。</div>
        )}

        <div className="cmp-img-canvas" style={{ width: `${zoom}%` }}>
          {view === 'side' && (
            <div className="cmp-img-side">
              <figure><img src={fileUrl(result.left.path)} alt="A" /><figcaption>A · {labelA}</figcaption></figure>
              <figure><img src={fileUrl(result.right.path)} alt="B" /><figcaption>B · {labelB}</figcaption></figure>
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
              leftAlt={labelA}
              rightAlt={labelB}
              style={{ width: '100%' }}
            />
          )}

          {view === 'fade' && canDiff && (
            <div className="cmp-fade-wrap">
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
              <div className="cmp-fade-tip">
                <span>在图上左右拖动调整混合比例（当前 A 侧不透明度 {Math.round(fade)}%）</span>
              </div>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
