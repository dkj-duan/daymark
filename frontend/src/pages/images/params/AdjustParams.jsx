import { Button, Slider } from 'antd';
import { UndoOutlined } from '@ant-design/icons';

const DEFAULT_ADJUST = {
  brightness: 1,
  contrast: 1,
  saturation: 1,
  sharpness: 1,
  blur: 0,
  grayscale: false,
  sepia: false,
  invert: false,
};

export default function AdjustParams({ adjust, setAdjust }) {
  const cur = adjust || DEFAULT_ADJUST;
  const setField = (key, val) => setAdjust((prev) => ({ ...prev, [key]: val }));
  const isDirty = (
    Math.abs(cur.brightness - 1) > 0.005
    || Math.abs(cur.contrast - 1) > 0.005
    || Math.abs(cur.saturation - 1) > 0.005
    || Math.abs(cur.sharpness - 1) > 0.005
    || cur.blur > 0.05
    || cur.grayscale || cur.sepia || cur.invert
  );

  return (
    <>
      <div className="img-tools-field">
        <div className="img-tools-field-label">
          <span>亮度</span>
          <b>{Math.round(cur.brightness * 100)}%</b>
        </div>
        <Slider min={0.4} max={1.8} step={0.02} value={cur.brightness}
          onChange={(v) => setField('brightness', v ?? 1)} />
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">
          <span>对比度</span>
          <b>{Math.round(cur.contrast * 100)}%</b>
        </div>
        <Slider min={0.4} max={1.8} step={0.02} value={cur.contrast}
          onChange={(v) => setField('contrast', v ?? 1)} />
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">
          <span>饱和度</span>
          <b>{Math.round(cur.saturation * 100)}%</b>
        </div>
        <Slider min={0} max={2.2} step={0.02} value={cur.saturation}
          onChange={(v) => setField('saturation', v ?? 1)} />
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">
          <span>锐度（导出应用）</span>
          <b>{cur.sharpness.toFixed(2)}×</b>
        </div>
        <Slider min={0} max={2.5} step={0.05} value={cur.sharpness}
          onChange={(v) => setField('sharpness', v ?? 1)} />
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">
          <span>高斯模糊</span>
          <b>{cur.blur.toFixed(1)}px</b>
        </div>
        <Slider min={0} max={12} step={0.5} value={cur.blur}
          onChange={(v) => setField('blur', v ?? 0)} />
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">风格开关</div>
        <div className="img-tools-chip-row">
          <button
            type="button"
            className={`img-tools-chip${cur.grayscale ? ' on' : ''}`}
            onClick={() => setField('grayscale', !cur.grayscale)}
          >
            黑白
          </button>
          <button
            type="button"
            className={`img-tools-chip${cur.sepia ? ' on' : ''}`}
            onClick={() => setField('sepia', !cur.sepia)}
          >
            怀旧
          </button>
          <button
            type="button"
            className={`img-tools-chip${cur.invert ? ' on' : ''}`}
            onClick={() => setField('invert', !cur.invert)}
          >
            反色
          </button>
        </div>
      </div>
      <Button
        size="small"
        icon={<UndoOutlined />}
        disabled={!isDirty}
        onClick={() => setAdjust({ ...DEFAULT_ADJUST })}
      >
        重置调色参数
      </Button>
      <div className="img-tools-hint">
        亮度/对比度/饱和度/模糊/风格支持实时预览；锐度在导出时由本地引擎精确增强。
      </div>
    </>
  );
}
