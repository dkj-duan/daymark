import { Slider } from 'antd';
import ColorField from '../components/ColorField.jsx';

export default function PadParams({
  padT, setPadT, padB, setPadB,
  padL, setPadL, padR, setPadR,
  padBg, setPadBg, imgNat,
}) {
  return (
    <>
      <div className="img-tools-field">
        <div className="img-tools-field-label"><span>上边距</span><b>{padT}px</b></div>
        <Slider min={0} max={400} step={4} value={padT} onChange={(v) => setPadT(v ?? 0)} />
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label"><span>下边距</span><b>{padB}px</b></div>
        <Slider min={0} max={400} step={4} value={padB} onChange={(v) => setPadB(v ?? 0)} />
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label"><span>左边距</span><b>{padL}px</b></div>
        <Slider min={0} max={400} step={4} value={padL} onChange={(v) => setPadL(v ?? 0)} />
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label"><span>右边距</span><b>{padR}px</b></div>
        <Slider min={0} max={400} step={4} value={padR} onChange={(v) => setPadR(v ?? 0)} />
      </div>
      <ColorField label="背景色" value={padBg} onChange={setPadBg} />
      <div className="img-tools-hint">
        原图不缩放 · 输出 {imgNat.w ? imgNat.w + padL + padR : '?'}×{imgNat.h ? imgNat.h + padT + padB : '?'}px · 四边直接补外边距
      </div>
    </>
  );
}
