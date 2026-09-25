import BrushControls from '../components/BrushControls.jsx';

export default function CutoutParams({
  cutoutAlphaState,
  tool, eraseSize, setEraseSize,
  eraseStrokes, setEraseStrokes,
  eraseErase, setEraseErase,
}) {
  return (
    <>
      <h4>人像抠图</h4>
      <div className="img-tools-hint">
        自动识别画面中的人物（<b>蓝色区域</b>），背景透明输出 PNG。
        AI 漏掉的部分用<b>画笔涂绿</b>追加；多涂了用「撤销 / 清除」重来。
        批量处理时逐张检测人物，笔画套用到所有同尺寸图片。
      </div>
      {cutoutAlphaState === 'loading' && (
        <div className="img-tools-hint">正在识别画面中的人物…</div>
      )}
      {cutoutAlphaState === 'fail' && (
        <div className="img-tools-hint">
          自动识别失败（人物不明显或模型未就绪），可直接用画笔涂抹要保留的区域。
        </div>
      )}
      <BrushControls
        tool={tool}
        eraseSize={eraseSize}
        setEraseSize={setEraseSize}
        eraseStrokes={eraseStrokes}
        setEraseStrokes={setEraseStrokes}
        eraseErase={eraseErase}
        setEraseErase={setEraseErase}
        eraser={false}
      />
    </>
  );
}
