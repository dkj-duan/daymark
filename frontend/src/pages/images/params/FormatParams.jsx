import { Checkbox, Slider } from 'antd';
import { FORMAT_CHIPS } from '../constants.jsx';

export default function FormatParams({
  quality, setQuality, format, setFormat, stripExif, setStripExif,
}) {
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
      <div className="img-tools-field">
        <div className="img-tools-field-label"><span>质量</span><b>{quality}</b></div>
        <Slider min={1} max={100} value={quality} onChange={setQuality} />
      </div>
      <Checkbox checked={stripExif} onChange={(e) => setStripExif(e.target.checked)}>去除 EXIF</Checkbox>
    </>
  );
}
