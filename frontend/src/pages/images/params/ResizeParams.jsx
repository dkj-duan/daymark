import { Checkbox, Slider } from 'antd';
import { RESIZE_MODES } from '../constants.jsx';

export default function ResizeParams({
  resizeMode, setResizeMode, resizeValue, setResizeValue,
  noUpscale, setNoUpscale, imgNat,
}) {
  return (
    <>
      <h4>修改尺寸</h4>
      <div className="img-tools-field">
        <div className="img-tools-field-label">方式</div>
        <div className="img-tools-chip-row">
          {RESIZE_MODES.map((o) => (
            <button
              key={o.value}
              type="button"
              className={`img-tools-chip${resizeMode === o.value ? ' on' : ''}`}
              onClick={() => setResizeMode(o.value)}
            >
              {o.label}
            </button>
          ))}
        </div>
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label"><span>数值</span><b>{resizeValue}{resizeMode === 'percent' ? '%' : 'px'}</b></div>
        <Slider
          min={1}
          max={resizeMode === 'percent' ? 200 : 4096}
          step={resizeMode === 'percent' ? 1 : 16}
          value={resizeValue}
          onChange={(v) => setResizeValue(v ?? 100)}
        />
      </div>
      <Checkbox checked={noUpscale} onChange={(e) => setNoUpscale(e.target.checked)}>不放大</Checkbox>
      <div className="img-tools-hint">按比例缩放整张图（改像素大小）；裁剪/旋转请用「变换」</div>
      {imgNat.w > 0 && (
        <div className="img-tools-hint">
          {imgNat.w}×{imgNat.h}
          {resizeMode === 'percent'
            ? ` → ${Math.round(imgNat.w * resizeValue / 100)}×${Math.round(imgNat.h * resizeValue / 100)}`
            : ` → 最长边 ${resizeValue}`}
        </div>
      )}
    </>
  );
}
