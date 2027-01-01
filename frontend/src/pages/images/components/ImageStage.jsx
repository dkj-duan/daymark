import React from 'react';
import { Button } from 'antd';
import {
  CheckOutlined, ClearOutlined, PictureOutlined, PlayCircleOutlined,
} from '@ant-design/icons';
import ImageCompare from '../../../components/ImageCompare.jsx';
import MetaBar from './MetaBar.jsx';
import { MAX_FILES } from '../constants.jsx';

/**
 * 左侧图片处理主舞台：画布预览（合并 / 留白 / 对比 / 画笔 / 去水印 / 水印 / 裁剪）+ 元信息条 + 缩略图队列。
 */
export default function ImageStage({
  stageRef,
  layerRef,
  imgRef,
  eraseCanvasRef,
  brushCircleRef,
  dragOver,
  setDragOver,
  addFiles,
  onPickClick,
  active,
  items,
  setActiveKey,
  selectedKeys,
  toggleSelected,
  allowSelection,
  removeItem,
  clearAll,
  tool,
  isMerge,
  isBrushTool,
  mergeLayout,
  mergeNats,
  runCurrent,
  stageBox,
  imgNat,
  padT,
  padR,
  padB,
  padL,
  padBg,
  compareActive,
  aiCompareInfo,
  aiComparePos,
  setAiComparePos,
  compareOn,
  setCompareOn,
  singleFit,
  canZoomTool,
  previewZoom,
  setPreviewZoom,
  previewStyle,
  adjustCssFilter,
  beginDrag,
  beginNowmDrag,
  nowmAreas,
  setNowmAreas,
  nowmDrag,
  busy,
  beginErasePaint,
  moveErasePaint,
  endErasePaint,
  eraseSize,
  eraseStrokes,
  setEraseStrokes,
  wmText,
  wmImage,
  wmX,
  wmY,
  wmOpacity,
  wmFontSize,
  wmScale,
  wmImgNat,
  beginWmDrag,
  crop,
  cropBoxStyle,
  rotate,
  hasModified,
  activeExported,
}) {
  return (
    <section
      className="img-stage-col"
      onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
      onDragLeave={() => setDragOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragOver(false);
        addFiles(e.dataTransfer.files);
      }}
    >
      <div
        ref={stageRef}
        className={`img-tools-preview-stage${dragOver ? ' drag-over' : ''}`}
      >
        {!active ? (
          <div className="img-tools-drop" onClick={onPickClick}>
            <div className="title">拖放图片到这里</div>
            <Button
              type="primary"
              icon={<PictureOutlined />}
              onClick={(e) => {
                e.stopPropagation();
                onPickClick();
              }}
            >
              选择文件
            </Button>
            <div className="sub">PNG / JPEG / WebP / GIF · 最多 {MAX_FILES} 张 · 支持 Ctrl+V 粘贴</div>
          </div>
        ) : isMerge && mergeLayout ? (
          <>
            <div
              className="img-tools-merge-preview"
              style={{
                width: `${Math.round(mergeLayout.canvasW * mergeLayout.scale)}px`,
                height: `${Math.round(mergeLayout.canvasH * mergeLayout.scale)}px`,
                background: mergeLayout.bg,
                padding: 0,
                position: 'relative',
                overflow: 'hidden',
              }}
            >
              {items.map((it, i) => {
                const cell = mergeLayout.cells[i];
                const nat = mergeNats[it.key];
                if (!cell || !nat) return null;
                return (
                  <React.Fragment key={it.key}>
                    {tool === 'merge_gif' && cell.frameH != null && (
                      <div
                        className="img-tools-merge-frame"
                        style={{
                          position: 'absolute',
                          left: 0,
                          top: `${cell.frameY * mergeLayout.scale}px`,
                          width: `${cell.frameW * mergeLayout.scale}px`,
                          height: `${cell.frameH * mergeLayout.scale}px`,
                          background: mergeLayout.bg,
                          boxSizing: 'border-box',
                          borderTop: i > 0 ? '1px solid var(--border)' : undefined,
                        }}
                      />
                    )}
                    <div
                      className="img-tools-merge-cell"
                      style={{
                        position: 'absolute',
                        left: `${cell.x * mergeLayout.scale}px`,
                        top: `${cell.y * mergeLayout.scale}px`,
                        width: `${cell.w * mergeLayout.scale}px`,
                        height: `${cell.h * mergeLayout.scale}px`,
                      }}
                    >
                      <img
                        src={it.thumbUrl}
                        alt={it.name}
                        draggable={false}
                        style={{ width: '100%', height: '100%', display: 'block' }}
                      />
                      {tool !== 'merge_image' && (
                        <span className="img-tools-merge-badge">
                          {tool === 'merge_pdf' ? `页 ${i + 1}/${items.length}` : `帧 ${i + 1}/${items.length}`}
                        </span>
                      )}
                    </div>
                  </React.Fragment>
                );
              })}
            </div>
            <div className="img-tools-merge-note">
              {mergeLayout.isImageMerge
                ? `输出 ${mergeLayout.canvasW}×${mergeLayout.canvasH}px · ${items.length} 张`
                : tool === 'merge_gif'
                  ? `每帧 ${mergeLayout.cells[0]?.frameW || 0}×${mergeLayout.cells[0]?.frameH || 0}px · ${items.length} 帧`
                  : `${items.length} 页 · 按序示意`}
            </div>
            <div className="img-tools-float" role="toolbar" aria-label="预览快捷操作">
              <button type="button" title="开始处理 (Enter)" onClick={runCurrent}>
                <PlayCircleOutlined />
              </button>
            </div>
          </>
        ) : (
          <>
            {tool === 'pad' ? (
              (() => {
                const outW = (imgNat.w || 0) + padL + padR;
                const outH = (imgNat.h || 0) + padT + padB;
                const availW = stageBox.w || 720;
                const availH = stageBox.h || 520;
                const s = outW && outH ? Math.min(availW / outW, availH / outH, 1) : 1;
                return (
                  <div
                    className="img-tools-pad-frame"
                    style={{
                      width: outW ? `${Math.round(outW * s)}px` : undefined,
                      height: outH ? `${Math.round(outH * s)}px` : undefined,
                      maxWidth: '100%',
                      maxHeight: '100%',
                      background: padBg,
                      boxSizing: 'border-box',
                      padding: `${Math.round(padT * s)}px ${Math.round(padR * s)}px ${Math.round(padB * s)}px ${Math.round(padL * s)}px`,
                    }}
                  >
                    <img
                      ref={imgRef}
                      src={active.url}
                      alt={active.name}
                      draggable={false}
                      style={{ width: '100%', height: '100%', objectFit: 'fill', display: 'block' }}
                    />
                  </div>
                );
              })()
            ) : compareActive && aiCompareInfo ? (
              <div className="img-ai-compare-shell">
                <ImageCompare
                  leftUrl={aiCompareInfo.originalUrl}
                  rightUrl={active.url}
                  pos={aiComparePos}
                  onPosChange={setAiComparePos}
                  leftAlt="原图"
                  rightAlt="处理结果"
                  style={{
                    width: singleFit.w ? `${singleFit.w}px` : undefined,
                    height: singleFit.h ? `${singleFit.h}px` : undefined,
                    maxWidth: '100%',
                    maxHeight: '100%',
                  }}
                />
                <div className="img-compare-chip" role="toolbar">
                  <button type="button" className="on">对比</button>
                  <button type="button" onClick={() => setCompareOn(false)}>看结果</button>
                </div>
              </div>
            ) : (
              <div
                className="img-tools-canvas-wrap"
                style={{
                  width: singleFit.w ? `${singleFit.w}px` : undefined,
                  height: singleFit.h ? `${singleFit.h}px` : undefined,
                  maxWidth: '100%',
                  maxHeight: '100%',
                  transform: canZoomTool && Math.abs(previewZoom - 1) > 0.01 ? `scale(${previewZoom})` : undefined,
                  transformOrigin: 'center center',
                  transition: 'transform 160ms var(--ease-out)',
                }}
              >
                <div
                  ref={layerRef}
                  className="img-tools-transform-layer"
                  onMouseDown={tool === 'transform' ? beginDrag('new')
                    : tool === 'nowm' ? beginNowmDrag : undefined}
                  style={{
                    position: 'relative',
                    cursor: tool === 'nowm' ? 'crosshair' : undefined,
                    ...(tool === 'transform' ? previewStyle : {}),
                    width: singleFit.w ? `${singleFit.w}px` : undefined,
                    height: singleFit.h ? `${singleFit.h}px` : undefined,
                  }}
                >
                  <img
                    ref={imgRef}
                    src={active.url}
                    alt={active.name}
                    draggable={false}
                    style={{
                      width: singleFit.w ? `${singleFit.w}px` : undefined,
                      height: singleFit.h ? `${singleFit.h}px` : undefined,
                      maxWidth: '100%',
                      maxHeight: '100%',
                      objectFit: 'contain',
                      filter: adjustCssFilter || undefined,
                      ...(tool === 'rounded' ? { borderRadius: previewStyle.borderRadius } : {}),
                    }}
                  />
                  {tool === 'nowm' && imgNat.w > 0 && singleFit.w > 0 && (() => {
                    const k = singleFit.w / imgNat.w;
                    const box = (r, cls) => (
                      <div
                        key={cls === 'drag' ? 'drag' : `${r.x}-${r.y}-${r.w}-${r.h}`}
                        className={`img-nowm-box ${cls}`}
                        style={{
                          left: r.x * k,
                          top: r.y * k,
                          width: Math.max(2, r.w * k),
                          height: Math.max(2, r.h * k),
                        }}
                      />
                    );
                    return (
                      <>
                        {nowmAreas.map((r) => box(r, ''))}
                        {nowmDrag && box(nowmDrag, 'drag')}
                      </>
                    );
                  })()}
                  {isBrushTool && imgNat.w > 0 && singleFit.w > 0 && (() => {
                    const k = singleFit.w / imgNat.w;
                    return (
                      <>
                        <canvas
                          ref={eraseCanvasRef}
                          width={Math.max(1, Math.round(imgNat.w * Math.min(1, 1920 / Math.max(imgNat.w, imgNat.h))))}
                          height={Math.max(1, Math.round(imgNat.h * Math.min(1, 1920 / Math.max(imgNat.w, imgNat.h))))}
                          style={{
                            position: 'absolute',
                            left: 0,
                            top: 0,
                            width: `${singleFit.w}px`,
                            height: `${singleFit.h}px`,
                            cursor: busy ? 'wait' : 'none',
                            touchAction: 'none',
                          }}
                          onPointerDown={beginErasePaint}
                          onPointerMove={moveErasePaint}
                          onPointerUp={endErasePaint}
                          onPointerLeave={endErasePaint}
                        />
                        <div
                          ref={brushCircleRef}
                          className="img-brush-circle"
                          style={{
                            width: Math.max(6, eraseSize * k),
                            height: Math.max(6, eraseSize * k),
                            display: 'none',
                          }}
                        />
                      </>
                    );
                  })()}
                  {tool === 'watermark' && (wmText.trim() || wmImage) && (
                    <div
                      className="img-wm-overlay"
                      style={{ left: `${wmX}%`, top: `${wmY}%` }}
                      onMouseDown={beginWmDrag('move')}
                      title="拖动移动"
                    >
                      {wmText.trim() && (
                        <span
                          className="wm-text"
                          style={{
                            opacity: Math.max(0.2, wmOpacity / 100),
                            fontSize: `${Math.max(12, Math.round(wmFontSize * ((singleFit.w || imgNat.w || 1) / Math.max(imgNat.w || 1, 1))))}px`,
                          }}
                        >
                          {wmText}
                        </span>
                      )}
                      {wmImage && (
                        <img
                          className="wm-img"
                          src={wmImage.url}
                          alt=""
                          style={
                            wmImgNat.w && imgNat.w && singleFit.w
                              ? {
                                width: `${Math.max(4, Math.round(wmImgNat.w * (wmScale / 100) * (singleFit.w / imgNat.w)))}px`,
                                height: 'auto',
                              }
                              : { width: `${wmScale}%`, maxWidth: '80%' }
                          }
                        />
                      )}
                      <span
                        className="wm-resize"
                        onMouseDown={beginWmDrag('resize')}
                        title="拖动缩放"
                      />
                    </div>
                  )}
                  {tool === 'transform' && cropBoxStyle && (
                    <div
                      className="img-tools-crop-box"
                      style={cropBoxStyle}
                      onMouseDown={beginDrag('move')}
                    >
                      <span className="img-tools-crop-size">
                        {Math.round(crop.w)}×{Math.round(crop.h)}
                      </span>
                      <span className="handle nw" onMouseDown={beginDrag('nw')} />
                      <span className="handle ne" onMouseDown={beginDrag('ne')} />
                      <span className="handle sw" onMouseDown={beginDrag('sw')} />
                      <span className="handle se" onMouseDown={beginDrag('se')} />
                    </div>
                  )}
                </div>
              </div>
            )}
          </>
        )}
        {active && !isMerge && (canZoomTool || aiCompareInfo) && (
          <div className="img-stage-floatbar" role="toolbar" aria-label="画布工具">
            {canZoomTool && !compareActive && (
              <div className="img-zoom-bar">
                <button type="button" onClick={() => setPreviewZoom((z) => Math.max(0.5, +(z - 0.25).toFixed(2)))} title="缩小">−</button>
                <span>{Math.round(previewZoom * 100)}%</span>
                <button type="button" onClick={() => setPreviewZoom((z) => Math.min(3, +(z + 0.25).toFixed(2)))} title="放大">＋</button>
                {Math.abs(previewZoom - 1) > 0.01 && (
                  <button type="button" className="fit" onClick={() => setPreviewZoom(1)} title="适应窗口">适应</button>
                )}
              </div>
            )}
            {aiCompareInfo && (
              <button
                type="button"
                className={`img-compare-toggle${compareOn ? ' on' : ''}`}
                onClick={() => setCompareOn((v) => !v)}
                title="拖动对比最初原图与当前结果"
              >
                {compareOn ? '返回结果图' : '对比原图'}
              </button>
            )}
          </div>
        )}
      </div>

      {active && (
        <div className="img-meta-strip">
          <MetaBar active={active} imgNat={imgNat} rotate={rotate} />
          {hasModified && (
            <span className={`img-dirty-pill${activeExported ? ' is-exported' : ''}`}>
              {activeExported ? '已导出当前版本' : '当前版本未导出'}
            </span>
          )}
        </div>
      )}

      {items.length > 0 && (
        <div className="img-tools-thumbs">
          <div className="img-quick-acts" role="toolbar" aria-label="队列操作">
            <span className="cnt">{items.length}/{MAX_FILES}</span>
            {(isBrushTool || tool === 'nowm') && (
              <button
                type="button"
                title={isBrushTool ? '清除全部笔画' : '清除全部框选'}
                disabled={!(isBrushTool ? eraseStrokes.length : nowmAreas.length)}
                onClick={() => {
                  if (isBrushTool) setEraseStrokes([]);
                  else setNowmAreas([]);
                }}
              >
                <ClearOutlined />
              </button>
            )}
            <button
              type="button"
              title="清空草稿和撤回历史"
              onClick={clearAll}
            >
              清空草稿
            </button>
          </div>
          {items.map((it) => {
            const checked = selectedKeys.includes(it.key);
            return (
              <div key={it.key} className={`img-thumb-tile${allowSelection && checked ? ' is-selected' : ''}`}>
                <button
                  type="button"
                  className={`img-tools-thumb${active?.key === it.key ? ' active' : ''}`}
                  onClick={(event) => {
                    setActiveKey(it.key);
                    if (allowSelection && (event.ctrlKey || event.metaKey || event.shiftKey)) toggleSelected(it.key);
                  }}
                  aria-label={`预览 ${it.name}`}
                  title={it.name}
                >
                  <img src={it.thumbUrl} alt="" loading="lazy" />
                  {it.status === 'ok' && (
                    <span className="badge ok" title="已应用" aria-label="已应用">
                      <CheckOutlined />
                    </span>
                  )}
                  {it.status === 'fail' && <span className="badge fail" title="失败">!</span>}
                </button>
                {allowSelection && items.length > 1 && (
                  <label className="img-thumb-select" title={`勾选 ${it.name}`}>
                    <input
                      type="checkbox"
                      checked={checked}
                      aria-label={`勾选 ${it.name}`}
                      onChange={() => toggleSelected(it.key)}
                    />
                  </label>
                )}
                <button type="button" className="rm" aria-label={`移除 ${it.name}`} onClick={() => removeItem(it.key)}>
                  ×
                </button>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
