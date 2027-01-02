import { useCallback, useEffect, useRef } from 'react';
import {
  applyCorner, applyMove, applyPresetToCrop, constrainByRatio, getRatioValue,
} from '../utils/cropUtils.js';
import { replayStrokes } from '../utils/brushUtils.js';

/**
 * 图片舞台画布交互：画笔涂抹、水印拖拽、去水印框选、裁剪框拖拽与比例重置。
 */
export default function useImageInteractions({
  tool,
  isBrushTool,
  busy,
  imgNat,
  singleFit,
  layerRef,
  eraseCanvasRef,
  brushCircleRef,
  cutoutAlpha,
  cutoutAlphaImgRef,
  eraseStrokes,
  setEraseStrokes,
  eraseSize,
  eraseErase,
  wmX,
  wmY,
  wmScale,
  wmFontSize,
  wmImage,
  setWmX,
  setWmY,
  setWmScale,
  setWmFontSize,
  rotate,
  flip,
  crop,
  setCrop,
  cropRatio,
  setCropRatio,
  setNowmAreas,
  setNowmDrag,
}) {
  const eraseDrawRef = useRef(null);
  const wmDrag = useRef(null);
  const nowmDragRef = useRef(null);
  const cropDrag = useRef(null);

  const redrawEraseDisplay = useCallback((strokes) => {
    const cv = eraseCanvasRef.current;
    if (!cv || !imgNat.w || !imgNat.h) return;
    const ctx = cv.getContext('2d');
    const base = tool === 'cutout' ? cutoutAlphaImgRef.current : null;
    const sx = cv.width / imgNat.w;
    const sy = cv.height / imgNat.h;
    replayStrokes(ctx, strokes.map((stroke) => ({
      ...stroke,
      size: stroke.size * sx,
      points: stroke.points.map(([x, y]) => [x * sx, y * sy]),
    })), 'display', tool, base);
  }, [cutoutAlphaImgRef, eraseCanvasRef, imgNat.h, imgNat.w, tool]);

  useEffect(() => {
    if (!isBrushTool) return;
    redrawEraseDisplay([...eraseStrokes, ...(eraseDrawRef.current ? [eraseDrawRef.current] : [])]);
  }, [isBrushTool, eraseStrokes, cutoutAlpha, singleFit.w, singleFit.h, imgNat.w, redrawEraseDisplay]);

  const erasePos = (e) => {
    const cv = eraseCanvasRef.current;
    if (!cv) return null;
    const r = cv.getBoundingClientRect();
    if (!r.width || !r.height) return null;
    return [
      Math.round((e.clientX - r.left) * imgNat.w / r.width),
      Math.round((e.clientY - r.top) * imgNat.h / r.height),
    ];
  };

  const beginErasePaint = (e) => {
    if (!isBrushTool || busy || !imgNat.w) return;
    e.preventDefault();
    const p = erasePos(e);
    if (!p) return;
    try { e.currentTarget.setPointerCapture(e.pointerId); } catch { /* ignore */ }
    eraseDrawRef.current = { points: [p], erase: eraseErase, size: eraseSize };
    redrawEraseDisplay([...eraseStrokes, eraseDrawRef.current]);
  };

  const moveBrushCircle = (e) => {
    const cv = eraseCanvasRef.current;
    const circle = brushCircleRef.current;
    if (!cv || !circle) return;
    const r = cv.getBoundingClientRect();
    if (!r.width) return;
    circle.style.left = `${e.clientX - r.left}px`;
    circle.style.top = `${e.clientY - r.top}px`;
    circle.style.display = busy ? 'none' : 'block';
  };

  const moveErasePaint = (e) => {
    moveBrushCircle(e);
    const s = eraseDrawRef.current;
    if (!s) return;
    const p = erasePos(e);
    if (!p) return;
    s.points.push(p);
    redrawEraseDisplay([...eraseStrokes, s]);
  };

  const endErasePaint = () => {
    const s = eraseDrawRef.current;
    if (!s) return;
    eraseDrawRef.current = null;
    setEraseStrokes((prev) => [...prev, s]);
    if (brushCircleRef.current) brushCircleRef.current.style.display = 'none';
  };

  const beginWmDrag = (mode) => (e) => {
    e.preventDefault();
    e.stopPropagation();
    const layer = layerRef.current;
    if (!layer || !imgNat.w || !imgNat.h) return;
    const rect = layer.getBoundingClientRect();
    wmDrag.current = {
      mode,
      startX: e.clientX,
      startY: e.clientY,
      originX: wmX,
      originY: wmY,
      originScale: wmScale,
      originFont: wmFontSize,
      rectW: rect.width || 1,
      rectH: rect.height || 1,
    };
    const onMove = (ev) => {
      const d = wmDrag.current;
      if (!d) return;
      const dx = ((ev.clientX - d.startX) / d.rectW) * 100;
      const dy = ((ev.clientY - d.startY) / d.rectH) * 100;
      if (d.mode === 'move') {
        setWmX(Math.max(0, Math.min(96, d.originX + dx)));
        setWmY(Math.max(0, Math.min(96, d.originY + dy)));
      } else {
        const delta = (dx + dy) / 2;
        if (wmImage) {
          setWmScale(Math.max(10, Math.min(300, Math.round(d.originScale + delta))));
        } else {
          const pxPerPct = imgNat.w / 100;
          setWmFontSize(Math.max(8, Math.min(400, Math.round(d.originFont + delta * pxPerPct))));
        }
      }
    };
    const onUp = () => {
      wmDrag.current = null;
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  const stagePoint = (e) => {
    const layer = layerRef.current;
    if (!layer || !imgNat.w) return null;
    const rad = (Number(rotate) * Math.PI) / 180;
    const sx = flip === 'horizontal' || flip === 'both' ? -1 : 1;
    const sy = flip === 'vertical' || flip === 'both' ? -1 : 1;
    const cos = Math.cos(rad);
    const sin = Math.sin(rad);
    const ma = sx * cos;
    const mb = sy * sin;
    const mc = -sx * sin;
    const md = sy * cos;
    const det = ma * md - mb * mc;
    if (!det) return null;
    const rect = layer.getBoundingClientRect();
    const vx = e.clientX - (rect.left + rect.width / 2);
    const vy = e.clientY - (rect.top + rect.height / 2);
    const ix = (md * vx - mc * vy) / det;
    const iy = (-mb * vx + ma * vy) / det;
    const lw = layer.offsetWidth || 1;
    const lh = layer.offsetHeight || 1;
    return {
      x: Math.max(0, Math.min(imgNat.w, ((ix + lw / 2) / lw) * imgNat.w)),
      y: Math.max(0, Math.min(imgNat.h, ((iy + lh / 2) / lh) * imgNat.h)),
    };
  };

  const beginNowmDrag = (e) => {
    if (tool !== 'nowm' || !imgNat.w) return;
    e.stopPropagation();
    e.preventDefault();
    const p = stagePoint(e);
    if (!p) return;
    nowmDragRef.current = { startX: p.x, startY: p.y };
    setNowmDrag({ x: p.x, y: p.y, w: 1, h: 1 });
    const onMove = (ev) => {
      const q = stagePoint(ev);
      if (!q || !nowmDragRef.current) return;
      const { startX, startY } = nowmDragRef.current;
      setNowmDrag({
        x: Math.min(startX, q.x),
        y: Math.min(startY, q.y),
        w: Math.abs(q.x - startX),
        h: Math.abs(q.y - startY),
      });
    };
    const onUp = () => {
      nowmDragRef.current = null;
      setNowmDrag((cur) => {
        if (cur && cur.w >= 4 && cur.h >= 4) setNowmAreas((prev) => [...prev, cur]);
        return null;
      });
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  const beginDrag = (mode) => (e) => {
    e.stopPropagation();
    e.preventDefault();
    if (tool !== 'transform' || !imgNat.w) return;
    const p = stagePoint(e);
    if (!p) return;
    cropDrag.current = { mode, startX: p.x, startY: p.y, origin: { ...crop } };
    if (mode === 'new') setCrop({ x: p.x, y: p.y, w: 1, h: 1 });
    const onMove = (ev) => {
      const q = stagePoint(ev);
      if (!q || !cropDrag.current) return;
      const d = cropDrag.current;
      const ratio = getRatioValue(cropRatio);
      if (d.mode === 'new') {
        setCrop(constrainByRatio(d.startX, d.startY, q.x, q.y, imgNat, ratio));
      } else if (d.mode === 'move') {
        setCrop(applyMove(d.origin, q, d.startX, d.startY, imgNat));
      } else {
        setCrop(applyCorner(d.mode, d.origin, q, d.startX, d.startY, imgNat, ratio));
      }
    };
    const onUp = () => {
      cropDrag.current = null;
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  const resetCrop = useCallback(() => {
    const ratio = getRatioValue(cropRatio);
    setCrop(ratio
      ? applyPresetToCrop(ratio, imgNat, null)
      : { x: 0, y: 0, w: imgNat.w, h: imgNat.h });
  }, [cropRatio, imgNat, setCrop]);

  const setRatio = (key) => {
    setCropRatio(key);
    const ratio = getRatioValue(key);
    if (imgNat.w) {
      setCrop(ratio
        ? applyPresetToCrop(ratio, imgNat, null)
        : { x: 0, y: 0, w: imgNat.w, h: imgNat.h });
    }
  };

  return {
    beginErasePaint,
    moveErasePaint,
    endErasePaint,
    beginWmDrag,
    beginNowmDrag,
    beginDrag,
    resetCrop,
    setRatio,
  };
}
