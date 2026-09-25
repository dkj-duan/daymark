import { Slider } from 'antd';

export default function RoundedParams({ radius, setRadius }) {
  return (
    <>
      <h4>添加圆角</h4>
      <div className="img-tools-field">
        <div className="img-tools-field-label"><span>圆角半径</span><b>{radius}px</b></div>
        <Slider min={0} max={80} value={radius} onChange={setRadius} />
        <div className="img-tools-hint">输出 PNG/WebP 保留透明角</div>
      </div>
    </>
  );
}
