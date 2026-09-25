import { Checkbox, Slider } from 'antd';
import { FORMAT_CHIPS } from '../constants.jsx';

export default function CompressParams({
  quality, setQuality, format, setFormat, stripExif, setStripExif,
}) {
  return (
    <>
      <h4>图片压缩 <span className="tag">质量</span></h4>
      <div className="img-tools-field">
        <div className="img-tools-field-label"><span>压缩质量</span><b>{quality}</b></div>
        <Slider min={1} max={100} value={quality} onChange={setQuality} />
        <div className="img-tools-hint">值越高越清晰，文件也越大</div>
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">输出格式</div>
        <div className="img-tools-chip-row">
          {FORMAT_CHIPS.map((o) => (
            <button
              key={o.value}
              type="button"
              className={`img-tools-chip${(format === 'keep' ? 'jpeg' : format) === o.value ? ' on' : ''}`}
              onClick={() => setFormat(o.value)}
            >
              {o.label}
            </button>
          ))}
        </div>
      </div>
      <Checkbox checked={stripExif} onChange={(e) => setStripExif(e.target.checked)}>去除 EXIF</Checkbox>
    </>
  );
}
