import React, { useEffect, useMemo, useRef } from 'react';
import { fmtTime } from './audioUtils.js';

const MERGE_ROW_H = 72;
const MERGE_PAD = 6;
const MERGE_SNAP_PX = 8;

/** 合并页：多轨时间线（波形块可横向拖动，重叠 = 混音） */
export default function MergeTimeline({ tracks, onMoveTrack }) {
  const canvasRef = useRef(null);
  const dragRef = useRef(null);
  const geomRef = useRef({ width: 600, total: 0.001, frozen: null });
  const tracksRef = useRef(tracks);
  tracksRef.current = tracks;
  const moveRef = useRef(onMoveTrack);
  moveRef.current = onMoveTrack;
  const drawRef = useRef(null);
  const total = useMemo(
    () => Math.max(0.001, ...tracks.map((t) => (t.start || 0) + (t.duration || 0))),
    [tracks],
  );

  const draw = () => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const dpr = window.devicePixelRatio || 1;
    const width = canvas.clientWidth || 600;
    const scale = geomRef.current.frozen || geomRef.current.total;
    const height = Math.max(1, tracks.length) * MERGE_ROW_H + 26;
    if (canvas.width !== Math.round(width * dpr)
        || canvas.height !== Math.round(height * dpr)) {
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      canvas.style.height = `${height}px`;
    }
    const ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    const x = (t) => (t / scale) * (width - MERGE_PAD * 2) + MERGE_PAD;
    geomRef.current.width = width;

    const drag = dragRef.current;
    tracks.forEach((t, i) => {
      const dragging = drag && drag.idx === i;
      ctx.fillStyle = dragging
        ? 'rgba(37, 99, 235, 0.14)'
        : i % 2 ? 'rgba(128,128,128,0.05)' : 'rgba(128,128,128,0.09)';
      ctx.fillRect(MERGE_PAD, i * MERGE_ROW_H + 3, width - MERGE_PAD * 2, MERGE_ROW_H - 6);
    });
    tracks.forEach((t, i) => {
      if (!t.peaks || !t.duration) return;
      const top = i * MERGE_ROW_H + 8;
      const h = MERGE_ROW_H - 16;
      const mid = top + h / 2;
      const dragging = drag && drag.idx === i;
      ctx.fillStyle = dragging ? 'rgba(37, 99, 235, 0.85)' : 'rgba(16, 185, 129, 0.75)';
      const cols = t.peaks.length / 2;
      const x0 = x(t.start);
      const x1 = Math.min(width - 1, x(t.start + t.duration));
      for (let px = 0; px < x1 - x0; px += 1) {
        const c = Math.min(cols - 1, Math.floor((px / (x1 - x0)) * cols));
        const lo = t.peaks[c * 2] || 0;
        const hi = t.peaks[c * 2 + 1] || 0;
        ctx.fillRect(x0 + px, mid - hi * (h / 2), 1,
          Math.max(1, (hi - lo) * (h / 2)));
      }
    });
    if (drag) {
      const t = tracks[drag.idx];
      if (t) {
        const gx = x(t.start || 0);
        ctx.fillStyle = 'rgba(37, 99, 235, 0.5)';
        ctx.fillRect(gx, 0, 1, height);
        const label = fmtTime(t.start || 0);
        ctx.font = '12px system-ui';
        const tw = ctx.measureText(label).width + 12;
        const bx = Math.min(width - tw - 2, Math.max(2, gx + 6));
        ctx.fillStyle = 'rgba(37, 99, 235, 0.92)';
        ctx.fillRect(bx, 4, tw, 18);
        ctx.fillStyle = '#fff';
        ctx.fillText(label, bx + 6, 17);
      }
    }
    ctx.fillStyle = 'rgba(128,128,128,0.9)';
    ctx.font = '11px system-ui';
    const secStep = scale > 300 ? 60 : scale > 60 ? 10 : 5;
    for (let t = 0; t <= scale; t += secStep) {
      const px = x(t);
      ctx.fillRect(px, height - 16, 1, 6);
      ctx.fillText(fmtTime(t).replace(/^00:/, ''), px + 2, height - 4);
    }
  };
  drawRef.current = draw;

  useEffect(() => {
    geomRef.current.total = total;
    if (!dragRef.current) geomRef.current.frozen = null;
    draw();
  }, [tracks, total]);  // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const pxToTime = (px, scale) => {
      const width = geomRef.current.width;
      return ((px - MERGE_PAD) / Math.max(1, width - MERGE_PAD * 2)) * scale;
    };
    const timeToPx = (t, scale) => {
      const width = geomRef.current.width;
      return (t / scale) * (width - MERGE_PAD * 2) + MERGE_PAD;
    };
    const snap = (value, idx, scale) => {
      const width = geomRef.current.width;
      const threshold = (MERGE_SNAP_PX / Math.max(1, width - MERGE_PAD * 2)) * scale;
      let best = value;
      let bestD = threshold;
      const cands = [0];
      tracksRef.current.forEach((t, i) => {
        if (i === idx) return;
        cands.push(t.start || 0, (t.start || 0) + (t.duration || 0));
      });
      for (const cand of cands) {
        const d = Math.abs(value - cand);
        if (d < bestD) {
          bestD = d;
          best = cand;
        }
      }
      return Math.max(0, best);
    };

    const onPointerDown = (e) => {
      const rect = canvas.getBoundingClientRect();
      const px = e.clientX - rect.left;
      const py = e.clientY - rect.top;
      const idx = Math.floor(py / MERGE_ROW_H);
      const t = tracksRef.current[idx];
      if (!t || !t.duration) return;
      const scale = geomRef.current.frozen || geomRef.current.total;
      const x0 = timeToPx(t.start || 0, scale);
      const x1 = timeToPx((t.start || 0) + t.duration, scale);
      if (px < x0 - 5 || px > x1 + 5) return;
      dragRef.current = {
        idx,
        grabOffset: pxToTime(px, scale) - (t.start || 0),
        baseTotal: geomRef.current.total,
        frozenTotal: geomRef.current.total,
      };
      canvas.setPointerCapture(e.pointerId);
      e.preventDefault();
    };

    const onPointerMove = (e) => {
      const drag = dragRef.current;
      const rect = canvas.getBoundingClientRect();
      const px = e.clientX - rect.left;
      if (!drag) {
        const py = e.clientY - rect.top;
        const idx = Math.floor(py / MERGE_ROW_H);
        const t = tracksRef.current[idx];
        if (t && t.duration) {
          const scale = geomRef.current.frozen || geomRef.current.total;
          const inside = px >= timeToPx(t.start || 0, scale) - 5
            && px <= timeToPx((t.start || 0) + t.duration, scale) + 5;
          canvas.style.cursor = inside ? 'ew-resize' : 'default';
        } else {
          canvas.style.cursor = 'default';
        }
        return;
      }
      const t = tracksRef.current[drag.idx];
      if (!t) return;
      const raw = Math.max(0, pxToTime(px, drag.frozenTotal) - drag.grabOffset);
      const next = Math.round(snap(raw, drag.idx, drag.frozenTotal) * 1000) / 1000;
      drag.frozenTotal = Math.max(drag.baseTotal, next + (t.duration || 0) + 0.5);
      if (Math.abs(next - (t.start || 0)) < 0.0005) return;
      moveRef.current(t.path, next);
      drawRef.current?.();
    };

    const onPointerUp = (e) => {
      if (dragRef.current) {
        dragRef.current = null;
        geomRef.current.frozen = null;
        drawRef.current?.();
        try { canvas.releasePointerCapture(e.pointerId); } catch { /* ignore */ }
      }
    };

    canvas.addEventListener('pointerdown', onPointerDown);
    canvas.addEventListener('pointermove', onPointerMove);
    canvas.addEventListener('pointerup', onPointerUp);
    canvas.addEventListener('pointercancel', onPointerUp);
    return () => {
      canvas.removeEventListener('pointerdown', onPointerDown);
      canvas.removeEventListener('pointermove', onPointerMove);
      canvas.removeEventListener('pointerup', onPointerUp);
      canvas.removeEventListener('pointercancel', onPointerUp);
    };
  }, []);

  return <canvas ref={canvasRef} className="aud-merge-canvas" />;
}
