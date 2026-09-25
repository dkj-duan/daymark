import { COLOR_SWATCHES } from '../constants.jsx';

export default function ColorField({ label, value, onChange }) {
  return (
    <div className="img-color-field">
      <div className="img-color-label">
        <span>{label}</span>
        <i className="cur" style={{ background: value }} title={value} />
      </div>
      <div className="img-color-swatches" role="radiogroup" aria-label={label}>
        {COLOR_SWATCHES.map((c) => (
          <button
            key={c}
            type="button"
            role="radio"
            aria-checked={(value || '').toLowerCase() === c}
            className={`img-swatch${(value || '').toLowerCase() === c ? ' on' : ''}`}
            style={{ background: c }}
            onClick={() => onChange(c)}
            title={c}
          />
        ))}
        <label className="img-swatch custom" style={{ background: value || '#ccc' }} title="自定义颜色">
          <input
            type="color"
            value={value || '#ffffff'}
            onChange={(e) => onChange(e.target.value)}
            aria-label="自定义颜色"
          />
        </label>
      </div>
    </div>
  );
}
