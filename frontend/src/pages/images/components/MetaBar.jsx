import { formatBytes } from '../utils/fileUtils.js';

function gcd(a, b) {
  let x = Math.abs(Math.round(a));
  let y = Math.abs(Math.round(b));
  while (y) {
    const t = y;
    y = x % y;
    x = t;
  }
  return x || 1;
}

function aspectLabel(w, h) {
  if (!w || !h) return '';
  const d = gcd(w, h);
  const rw = Math.round(w / d);
  const rh = Math.round(h / d);
  if (rw <= 32 && rh <= 32) return `${rw}:${rh}`;
  return `${(w / h).toFixed(2)}:1`;
}

export default function MetaBar({ active, imgNat, rotate }) {
  if (!active || !imgNat.w) return null;
  const ext = (active.name || '').split('.').pop()?.toUpperCase() || '';
  const ratio = aspectLabel(imgNat.w, imgNat.h);
  const items = [`${imgNat.w}×${imgNat.h}`];
  if (ratio) items.push(ratio);
  if (active.size) items.push(formatBytes(active.size));
  if (ext && ext !== active.name.toUpperCase()) items.push(ext);
  if (rotate) items.push(`旋转 ${rotate}°`);
  return (
    <div className="img-meta-bar" title={active.name}>
      <span className="img-meta-name">{active.name}</span>
      {items.map((x, idx) => (
        <span key={`${idx}-${x}`} className="img-meta-chip">{x}</span>
      ))}
    </div>
  );
}
