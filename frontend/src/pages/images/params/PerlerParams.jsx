import { Checkbox, InputNumber, Slider } from 'antd';

const PALETTES = [
  { value: '48', label: '经典 48 色' },
  { value: '24', label: '精简 24 色' },
  { value: 'free', label: '全彩像素' },
];
const BOARDS = [
  { value: 'cream', label: '米白底' },
  { value: 'dark', label: '深色底' },
  { value: 'none', label: '透明底' },
];
const DITHERS = [
  { value: false, label: '平整珠面' },
  { value: true, label: '细腻（轻抖动）' },
];

const MAX_COLORS = [
  { value: 0, label: '不限' },
  { value: 64, label: '64 色' },
  { value: 48, label: '48 色' },
  { value: 36, label: '36 色' },
  { value: 24, label: '24 色' },
];

export default function PerlerParams({
  perlerBeads, setPerlerBeads,
  perlerPalette, setPerlerPalette,
  perlerBoard, setPerlerBoard,
  perlerBeadPx, setPerlerBeadPx,
  perlerChart, setPerlerChart,
  perlerDither, setPerlerDither,
  perlerSat, setPerlerSat,
  perlerMaxColors, setPerlerMaxColors,
}) {
  return (
    <>
      <h4>拼豆效果 <span className="tag">创意</span></h4>
      <div className="img-tools-hint">
        照片颗粒化为拼豆珠帘画：真实色板最近色 + 圆珠高光/中孔渲染。
        勾选「拼豆图纸」会同时导出带色号图例的施工图（P1…Pn 按用量排序），
        照着图纸就能买珠拼制。
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">
          <span>颗粒数（短边）</span><b>{perlerBeads} 珠</b>
        </div>
        <Slider min={16} max={160} step={2} value={perlerBeads}
          onChange={setPerlerBeads} />
        <div className="img-tools-hint">颗数越多越细腻，渲染越久；经典拼豆板为 29 / 58 珠</div>
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">色板</div>
        <div className="img-tools-chip-row">
          {PALETTES.map((o) => (
            <button key={o.value} type="button"
              className={`img-tools-chip${perlerPalette === o.value ? ' on' : ''}`}
              onClick={() => setPerlerPalette(o.value)}>
              {o.label}
            </button>
          ))}
        </div>
        <div className="img-tools-hint">固定色板 = 可真实买到的拼豆颜色；全彩 = 不限色纯像素风</div>
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">底板</div>
        <div className="img-tools-chip-row">
          {BOARDS.map((o) => (
            <button key={o.value} type="button"
              className={`img-tools-chip${perlerBoard === o.value ? ' on' : ''}`}
              onClick={() => setPerlerBoard(o.value)}>
              {o.label}
            </button>
          ))}
        </div>
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">色彩过渡</div>
        <div className="img-tools-chip-row">
          {DITHERS.map((o) => (
            <button key={String(o.value)} type="button"
              className={`img-tools-chip${perlerDither === o.value ? ' on' : ''}`}
              onClick={() => setPerlerDither(o.value)}>
              {o.label}
            </button>
          ))}
        </div>
        <div className="img-tools-hint">
          误差扩散用邻近异色珠混出过渡（肤色/天空更细腻）；平整模式每区一色更「像素」
        </div>
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">
          <span>饱和度</span><b>×{Number(perlerSat).toFixed(2)}</b>
        </div>
        <Slider min={0.6} max={2.2} step={0.05} value={perlerSat}
          onChange={setPerlerSat} />
        <div className="img-tools-hint">照片直接映射会偏灰；×1.2 左右最接近热门拼豆作品的鲜活感</div>
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">最多用色</div>
        <div className="img-tools-chip-row">
          {MAX_COLORS.map((o) => (
            <button key={o.value} type="button"
              className={`img-tools-chip${perlerMaxColors === o.value ? ' on' : ''}`}
              onClick={() => setPerlerMaxColors(o.value)}>
              {o.label}
            </button>
          ))}
        </div>
        <div className="img-tools-hint">零碎色（&lt;4 颗）自动并入最近色；限色后图例更短、买珠更省</div>
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">
          <span>导出珠径</span><b>{perlerBeadPx}px / 珠</b>
        </div>
        <Slider min={8} max={48} step={2} value={perlerBeadPx}
          onChange={setPerlerBeadPx} />
        <div className="img-tools-hint">决定导出图片分辨率：颗粒数 × 珠径</div>
      </div>
      <Checkbox checked={perlerChart} onChange={(e) => setPerlerChart(e.target.checked)}>
        同时生成拼豆图纸（色号图例）
      </Checkbox>
    </>
  );
}
