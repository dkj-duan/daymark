import { InputNumber, Slider } from 'antd';

const COLOR_CHIPS = [
  { value: 'free', label: '不限' },
  { value: '96', label: '96 色' },
  { value: '64', label: '64 色' },
  { value: '48', label: '48 色' },
  { value: '32', label: '32 色' },
  { value: '16', label: '16 色' },
  { value: '8', label: '8 色' },
];
const DITHER_CHIPS = [
  { value: false, label: '平整' },
  { value: true, label: '误差扩散' },
];

export default function PixelateParams({
  pixelBlocks, setPixelBlocks,
  pixelColors, setPixelColors,
  pixelDither, setPixelDither,
  pixelGrid, setPixelGrid,
  pixelCell, setPixelCell,
  pixelSat, setPixelSat,
}) {
  const limited = pixelColors !== 'free';
  return (
    <>
      <h4>像素图 <span className="tag">创意</span></h4>
      <div className="img-tools-hint">
        照片转为复古像素画：方块栅格降采样 + 硬边放大（8-bit 风）。
        限色后「误差扩散」才会生效——不限色时每个方块保留原色，抖动无意义。
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">
          <span>像素块数（短边）</span><b>{pixelBlocks} 块</b>
        </div>
        <Slider min={24} max={512} step={8} value={pixelBlocks}
          onChange={setPixelBlocks} />
        <div className="img-tools-hint">插画 / 人像想出细节建议 160–240 块 + 48–96 色；越少越「复古」</div>
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">限色</div>
        <div className="img-tools-chip-row">
          {COLOR_CHIPS.map((o) => (
            <button key={o.value} type="button"
              className={`img-tools-chip${pixelColors === o.value ? ' on' : ''}`}
              onClick={() => setPixelColors(o.value)}>
              {o.label}
            </button>
          ))}
        </div>
        <div className="img-tools-hint">限色是像素画的灵魂：老游戏机常用 8 / 16 色</div>
      </div>
      {limited && (
        <div className="img-tools-field">
          <div className="img-tools-field-label">色彩过渡</div>
          <div className="img-tools-chip-row">
            {DITHER_CHIPS.map((o) => (
              <button key={String(o.value)} type="button"
                className={`img-tools-chip${pixelDither === o.value ? ' on' : ''}`}
                onClick={() => setPixelDither(o.value)}>
                {o.label}
              </button>
            ))}
          </div>
          <div className="img-tools-hint">误差扩散用邻近色点混出渐变；平整更「硬核像素」</div>
        </div>
      )}
      <div className="img-tools-field">
        <div className="img-tools-field-label">
          <span>饱和度</span><b>×{Number(pixelSat).toFixed(2)}</b>
        </div>
        <Slider min={0.6} max={2.2} step={0.05} value={pixelSat}
          onChange={setPixelSat} />
        <div className="img-tools-hint">像素块大色块最吃饱和度，×1.15 左右最「复古游戏」</div>
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">
          <span>导出块尺寸</span><b>{pixelCell}px / 块</b>
        </div>
        <Slider min={2} max={32} step={2} value={pixelCell}
          onChange={setPixelCell} />
        <div className="img-tools-hint">输出分辨率 = 块数 × 块尺寸（硬边放大不糊）</div>
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">网格线</div>
        <div className="img-tools-chip-row">
          <button type="button"
            className={`img-tools-chip${!pixelGrid ? ' on' : ''}`}
            onClick={() => setPixelGrid(false)}>无网格</button>
          <button type="button"
            className={`img-tools-chip${pixelGrid ? ' on' : ''}`}
            onClick={() => setPixelGrid(true)}>显示网格</button>
        </div>
        <div className="img-tools-hint">网格线方便对照拼豆 / 方格绣 / Minecraft 建造</div>
      </div>
    </>
  );
}
