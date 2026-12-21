import { Checkbox, Slider } from 'antd';
import { FORMAT_CHIPS } from '../constants.jsx';
import { formatBytes } from '../utils/fileUtils.js';

function estimateSize(imgNat, format, quality, origSize) {
  const px = (imgNat?.w || 0) * (imgNat?.h || 0);
  if (!px) return null;
  const f = format === 'keep' ? 'jpeg' : format;
  if (f === 'png') {
    const est = Math.round(px * 0.65);
    return origSize ? Math.min(origSize * 1.15, est) : est;
  }
  const q = Math.max(1, Math.min(100, Number(quality) || 80));
  const bpp = f === 'webp'
    ? 0.08 + Math.pow(q / 100, 1.75) * 0.88
    : 0.12 + Math.pow(q / 100, 1.75) * 1.25;
  return Math.max(4096, Math.round(px * bpp * 0.28));
}

export default function CompressParams({
  quality, setQuality, format, setFormat, stripExif, setStripExif, active, imgNat,
}) {
  const effFmt = format === 'keep' ? 'jpeg' : format;
  const est = estimateSize(imgNat, effFmt, quality, active?.size || 0);
  const orig = active?.size || 0;
  const deltaPct = orig && est ? Math.round(((est - orig) / orig) * 100) : null;

  return (
    <>
      <h4>图片压缩 <span className="tag">质量</span></h4>
      <div className="img-tools-field">
        <div className="img-tools-field-label"><span>压缩质量</span><b>{quality}</b></div>
        <Slider min={1} max={100} value={quality} onChange={setQuality} />
        <div className="img-tools-hint">值越高越清晰，文件也越大；推荐 70–85</div>
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">输出格式</div>
        <div className="img-tools-chip-row">
          {FORMAT_CHIPS.map((o) => (
            <button
              key={o.value}
              type="button"
              className={`img-tools-chip${effFmt === o.value ? ' on' : ''}`}
              onClick={() => setFormat(o.value)}
            >
              {o.label}
            </button>
          ))}
        </div>
        <div className="img-tools-hint">
          {effFmt === 'webp'
            ? 'WebP：体积最小（通常比 JPEG 再省 25–35%），支持透明'
            : effFmt === 'png'
              ? 'PNG：无损压缩，适合截图、文字与透明背景'
              : 'JPEG：通用性最好，适合照片（透明区自动铺白）'}
        </div>
      </div>
      {est && (
        <div className="img-est-card">
          <div className="img-est-row">
            <span>当前原图</span>
            <b>{orig ? formatBytes(orig) : '—'}</b>
          </div>
          <div className="img-est-row">
            <span>预估输出</span>
            <b className="accent">
              ≈ {formatBytes(est)}
              {deltaPct != null && (
                <em className={deltaPct <= 0 ? 'down' : 'up'}>
                  {deltaPct <= 0 ? ` ${deltaPct}%` : ` +${deltaPct}%`}
                </em>
              )}
            </b>
          </div>
        </div>
      )}
      <Checkbox checked={stripExif} onChange={(e) => setStripExif(e.target.checked)}>
        去除 EXIF 隐私元数据（拍摄地点/设备）
      </Checkbox>
    </>
  );
}
