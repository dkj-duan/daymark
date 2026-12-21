import { Checkbox, Slider } from 'antd';
import { FORMAT_CHIPS } from '../constants.jsx';
import { formatBytes } from '../utils/fileUtils.js';

export default function FormatParams({
  quality, setQuality, format, setFormat, stripExif, setStripExif, active, imgNat,
}) {
  const px = (imgNat?.w || 0) * (imgNat?.h || 0);
  const est = px && format !== 'png'
    ? Math.max(4096, Math.round(px * (format === 'webp' ? 0.08 + Math.pow(quality / 100, 1.75) * 0.88 : 0.12 + Math.pow(quality / 100, 1.75) * 1.25) * 0.28))
    : null;

  return (
    <>
      <h4>格式转换</h4>
      <div className="img-tools-chip-row">
        {FORMAT_CHIPS.map((o) => (
          <button
            key={o.value}
            type="button"
            className={`img-tools-chip${format === o.value ? ' on' : ''}`}
            onClick={() => setFormat(o.value)}
          >
            {o.label}
          </button>
        ))}
        <button
          type="button"
          className={`img-tools-chip${format === 'keep' ? ' on' : ''}`}
          onClick={() => setFormat('keep')}
        >
          保持原格式
        </button>
      </div>
      <div className="img-tools-hint">
        {format === 'webp'
          ? '现代网页与归档推荐：兼顾画质与体积，保留透明通道'
          : format === 'png'
            ? '无损位图：适合图标、截图与需要透明底的素材'
            : format === 'jpeg'
              ? '照片通用格式：兼容性最佳，不支持透明通道'
              : '保持各文件原始格式，仅应用质量与元数据清理'}
      </div>
      {format !== 'png' && (
        <div className="img-tools-field">
          <div className="img-tools-field-label"><span>质量</span><b>{quality}</b></div>
          <Slider min={1} max={100} value={quality} onChange={setQuality} />
        </div>
      )}
      {est && active?.size > 0 && (
        <div className="img-est-card">
          <div className="img-est-row">
            <span>原图</span>
            <b>{formatBytes(active.size)}</b>
          </div>
          <div className="img-est-row">
            <span>预估输出</span>
            <b className="accent">≈ {formatBytes(est)}</b>
          </div>
        </div>
      )}
      <Checkbox checked={stripExif} onChange={(e) => setStripExif(e.target.checked)}>
        去除 EXIF 隐私元数据
      </Checkbox>
    </>
  );
}
