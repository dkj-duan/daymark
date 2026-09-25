import { Slider } from 'antd';
import ColorField from '../components/ColorField.jsx';

export default function MergeParams({
  tool, toolMeta,
  mergeDir, setMergeDir,
  mergeGap, setMergeGap,
  mergeBg, setMergeBg,
  mergeDelay, setMergeDelay,
}) {
  return (
    <>
      <h4>{toolMeta?.label}</h4>
      {tool === 'merge_image' && (
        <>
          <div className="img-tools-chip-row">
            <button
              type="button"
              className={`img-tools-chip${mergeDir === 'vertical' ? ' on' : ''}`}
              onClick={() => setMergeDir('vertical')}
            >
              纵向
            </button>
            <button
              type="button"
              className={`img-tools-chip${mergeDir === 'horizontal' ? ' on' : ''}`}
              onClick={() => setMergeDir('horizontal')}
            >
              横向
            </button>
          </div>
          <div className="img-tools-field">
            <div className="img-tools-field-label"><span>间距</span><b>{mergeGap}px</b></div>
            <Slider min={0} max={40} value={mergeGap} onChange={setMergeGap} />
          </div>
          <ColorField label="背景色" value={mergeBg} onChange={setMergeBg} />
        </>
      )}
      {tool === 'merge_gif' && (
        <div className="img-tools-field">
          <div className="img-tools-field-label"><span>帧间隔</span><b>{mergeDelay}ms</b></div>
          <Slider min={40} max={1000} step={10} value={mergeDelay} onChange={setMergeDelay} />
        </div>
      )}
      <div className="img-tools-hint">按列表顺序合并为 1 个输出；等比对齐到公共边（横拼等高、竖拼等宽）。</div>
    </>
  );
}
