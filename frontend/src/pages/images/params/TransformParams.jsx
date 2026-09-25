import { Button, Slider, Space } from 'antd';
import { RotateLeftOutlined, RotateRightOutlined } from '@ant-design/icons';
import { CROP_RATIOS } from '../constants.jsx';

export default function TransformParams({
  cropRatio, setRatio,
  crop, imgNat,
  rotate, setRotate,
  flip, setFlip,
  nudgeRotate, resetCrop,
}) {
  return (
    <>
      <div className="img-tools-field">
        <div className="img-tools-field-label">裁剪比例</div>
        <div className="img-tools-ratio-row">
          {CROP_RATIOS.map((r) => (
            <button
              key={r.key}
              type="button"
              className={`img-tools-chip${cropRatio === r.key ? ' on' : ''}`}
              onClick={() => setRatio(r.key)}
            >
              {r.label}
            </button>
          ))}
        </div>
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">
          <span>区域（原图像素）</span>
          <b>{Math.round(crop.w)}×{Math.round(crop.h)}</b>
        </div>
        <div className="img-tools-hint">
          x={Math.round(crop.x)} y={Math.round(crop.y)}
          {imgNat.w ? ` · 源 ${imgNat.w}×${imgNat.h}` : ''} · 在预览上拖拽调整
        </div>
      </div>
      <Space.Compact style={{ width: '100%' }}>
        <Button size="small" style={{ width: '33%' }} icon={<RotateLeftOutlined />} onClick={() => nudgeRotate(-90)}>左转</Button>
        <Button size="small" style={{ width: '33%' }} icon={<RotateRightOutlined />} onClick={() => nudgeRotate(90)}>右转</Button>
        <Button
          size="small"
          style={{ width: '34%' }}
          onClick={() => { setRotate(0); setFlip(null); resetCrop(); }}
        >
          复位
        </Button>
      </Space.Compact>
      <div className="img-tools-field">
        <div className="img-tools-field-label"><span>角度</span><b>{rotate}°</b></div>
        <Slider min={0} max={359} value={rotate} onChange={setRotate} />
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">翻转</div>
        <div className="img-tools-chip-row">
          {[
            { v: 'horizontal', l: '水平' },
            { v: 'vertical', l: '垂直' },
            { v: 'both', l: '双向' },
          ].map((o) => (
            <button
              key={o.v}
              type="button"
              className={`img-tools-chip${flip === o.v ? ' on' : ''}`}
              onClick={() => setFlip((cur) => (cur === o.v ? null : o.v))}
            >
              {o.l}
            </button>
          ))}
        </div>
      </div>
      <div className="img-tools-hint">
        裁剪/旋转/翻转（不改缩放）· 与「修改尺寸」分工不同 · Enter 处理
      </div>
    </>
  );
}
