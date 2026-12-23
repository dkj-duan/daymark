import BrushControls from '../components/BrushControls.jsx';
import ModelDownloadBox from '../components/ModelDownloadBox.jsx';

export default function CutoutParams({
  cutoutAlphaState,
  cvCutout,
  tool, eraseSize, setEraseSize,
  eraseStrokes, setEraseStrokes,
  eraseErase, setEraseErase,
}) {
  return (
    <>
      <h4>人像抠图</h4>
      <div className="img-tools-hint">
        自动识别画面中的人物（<b>绿色区域</b>），背景透明输出 PNG。
        AI 漏掉的用<b>画笔涂绿</b>补上，多识别的用<b>橡皮擦</b>擦掉
        （橡皮可直接清除 AI 识别区）。批量处理时逐张检测人物，笔画套用到所有同尺寸图片。
      </div>
      {cvCutout === false && (
        <ModelDownloadBox
          modelKey="cutout"
          title="人像分割模型"
          sizeMb={168}
          note="下载后自动识别人物主体；未下载时可直接用下方画笔手动涂抹保留区域。"
        />
      )}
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
        eraser
        modeAddLabel="补上"
        modeEraseLabel="擦掉"
      />
    </>
  );
}
