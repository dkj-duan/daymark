import React from 'react';
import { fileUrl } from './constants.js';

/** 右舞台实时视觉参考层：
 *  - watermark：在 PDF 预览之上叠加可即时响应透明度/角度/字号/颜色/布局的水印层；
 *  - stamp：展示签章/电子签名将落入的归一化位置参考框。 */
export default function WatermarkOverlay({ tool, opts }) {
  if (tool === 'watermark') {
    const isImg = opts.wmKind === 'image';
    const opacity = Number(opts.wmOpacity ?? 0.22);
    const angle = Number(opts.wmAngle ?? -30);
    const layout = opts.wmLayout || 'tile';
    const text = (opts.wmText || '').trim();
    if (!isImg && !text) return null;
    if (isImg && !opts.wmImagePath) return null;

    const cells = layout === 'tile' ? Array.from({ length: 12 }) : [0];
    const styleBase = {
      opacity,
      transform: `rotate(${angle}deg)`,
      color: opts.wmColor || '#64748b',
      fontSize: `${Math.max(12, Math.min(64, Number(opts.wmSize || 36) * 0.65))}px`,
    };

    return (
      <div className={`pdfs-wm-overlay layout-${layout}`} aria-hidden="true">
        {cells.map((_, i) => (
          <div key={i} className="pdfs-wm-cell" style={layout === 'corner' ? { opacity, color: opts.wmColor } : styleBase}>
            {isImg ? (
              <img
                src={fileUrl(opts.wmImagePath)}
                alt=""
                style={{ width: `${Math.round(Number(opts.wmScale || 0.25) * 260)}px` }}
              />
            ) : (
              <span>{text}</span>
            )}
          </div>
        ))}
        <span className="pdfs-overlay-tag">实时位置参考 · {opts.wmOverlay === false ? '导出置于文字下方' : '导出置于顶层'}</span>
      </div>
    );
  }

  if (tool === 'stamp') {
    const left = `${Math.round(Number(opts.stampX ?? 0.8) * 100)}%`;
    const top = `${Math.round(Number(opts.stampY ?? 0.82) * 100)}%`;
    const width = `${Math.round(Number(opts.stampWidth ?? 0.22) * 100)}%`;
    return (
      <div className="pdfs-stamp-overlay" aria-hidden="true">
        <div
          className="pdfs-stamp-marker"
          style={{ left, top, width, opacity: Number(opts.stampOpacity ?? 0.92) }}
        >
          {opts.stampImagePath ? (
            <img src={fileUrl(opts.stampImagePath)} alt="" />
          ) : (
            <span>签章位置</span>
          )}
        </div>
        <span className="pdfs-overlay-tag">拖动右侧坐标滑块调整位置（目标：{opts.stampTarget === 'last' ? '末页' : opts.stampTarget === 'first' ? '首页' : opts.stampTarget === 'all' ? '全部页' : `第 ${opts.stampPage} 页`}）</span>
      </div>
    );
  }

  return null;
}
