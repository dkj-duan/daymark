import { useEffect, useRef } from 'react';
import { fmtTime } from './audioUtils.js';

const COLUMNS = 240;
const HEIGHT = 28;
const clamp = (value, min, max) => Math.max(min, Math.min(value, max));
const shortTime = (seconds) => fmtTime(seconds).split('.')[0];

export default function WaveOverview({ peaks, duration, start, span, playhead, onScroll }) {
  const canvasRef = useRef(null);
  const dragRef = useRef(null);
  const windowStart = start / duration;
  const windowWidth = span / duration;
  const maxStart = Math.max(0, duration - span);

  useEffect(() => {
    const ctx = canvasRef.current?.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, COLUMNS * 2, HEIGHT);
    ctx.fillStyle = '#2aa889';
    const pairs = Math.floor(peaks.length / 2);
    const columns = Math.min(COLUMNS, pairs);
    const width = COLUMNS * 2 / columns;
    for (let i = 0; i < columns; i += 1) {
      const from = Math.floor(i * pairs / columns);
      const to = Math.floor((i + 1) * pairs / columns);
      let lo = 0;
      let hi = 0;
      for (let k = from; k < to; k += 1) {
        lo = Math.min(lo, peaks[k * 2]);
        hi = Math.max(hi, peaks[k * 2 + 1]);
      }
      const top = HEIGHT / 2 - hi * HEIGHT * 0.45;
      const height = Math.max(1, (hi - lo) * HEIGHT * 0.45);
      ctx.fillRect(i * width, top, Math.max(1, width - 1), height);
    }
  }, [peaks]);

  const fractionAt = (event) => {
    const bounds = event.currentTarget.getBoundingClientRect();
    return clamp((event.clientX - bounds.left) / bounds.width, 0, 1);
  };
  const scrollTo = (time) => onScroll(clamp(time, 0, maxStart));
  const startDrag = (event) => {
    if (event.button !== 0 || dragRef.current) return;
    const fraction = fractionAt(event);
    const within = fraction >= windowStart && fraction <= windowStart + windowWidth;
    const offset = within ? fraction - windowStart : windowWidth / 2;
    dragRef.current = { pointer: event.pointerId, offset };
    event.currentTarget.focus({ preventScroll: true });
    event.currentTarget.setPointerCapture(event.pointerId);
    scrollTo((fraction - offset) * duration);
  };
  const moveDrag = (event) => {
    const drag = dragRef.current;
    if (drag?.pointer === event.pointerId) scrollTo((fractionAt(event) - drag.offset) * duration);
  };
  const stopDrag = () => { dragRef.current = null; };
  const onKeyDown = (event) => {
    const step = span * 0.15;
    const positions = {
      ArrowLeft: start - step, ArrowDown: start - step,
      ArrowRight: start + step, ArrowUp: start + step,
      PageUp: start + span, PageDown: start - span, Home: 0, End: maxStart,
    };
    if (!(event.key in positions)) return;
    event.preventDefault();
    event.stopPropagation();
    scrollTo(positions[event.key]);
  };
  const rangeLabel = `${shortTime(start)} 至 ${shortTime(Math.min(duration, start + span))}`;

  return (
    <div className="aud-wave-overview">
      <div className="aud-wave-track" role="slider" tabIndex={0}
        aria-label="波形视图位置" aria-valuemin={0} aria-valuemax={maxStart}
        aria-valuenow={clamp(start, 0, maxStart)} aria-valuetext={rangeLabel}
        onPointerDown={startDrag} onPointerMove={moveDrag} onPointerUp={stopDrag}
        onPointerCancel={stopDrag} onLostPointerCapture={stopDrag} onKeyDown={onKeyDown}>
        <canvas width={COLUMNS * 2} height={HEIGHT} ref={canvasRef} aria-hidden="true" />
        <span className="aud-wave-window" aria-hidden="true"
          style={{ left: `${windowStart * 100}%`, width: `${windowWidth * 100}%` }} />
        <span className="aud-wave-overview-playhead" aria-hidden="true"
          style={{ left: `${clamp(playhead / duration, 0, 1) * 100}%` }} />
      </div>
      <span className="aud-wave-range" aria-hidden="true">{rangeLabel}</span>
    </div>
  );
}
