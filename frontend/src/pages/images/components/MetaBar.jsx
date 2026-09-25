import { formatBytes } from '../utils/fileUtils.js';

export default function MetaBar({ active, imgNat, rotate }) {
  if (!active || !imgNat.w) return null;
  const ext = (active.name || '').split('.').pop()?.toUpperCase() || '';
  const items = [`${imgNat.w}×${imgNat.h}`];
  if (active.size) items.push(formatBytes(active.size));
  if (ext && ext !== active.name.toUpperCase()) items.push(ext);
  if (rotate) items.push(`旋转 ${rotate}°`);
  return (
    <div className="img-meta-bar" title={active.name}>
      <span className="img-meta-name">{active.name}</span>
      {items.map((x) => (
        <span key={x} className="img-meta-chip">{x}</span>
      ))}
    </div>
  );
}
