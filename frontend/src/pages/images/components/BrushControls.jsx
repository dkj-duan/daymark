import { Slider } from 'antd';
import { ClearOutlined, UndoOutlined } from '@ant-design/icons';

export default function BrushControls({
  tool, eraseSize, setEraseSize,
  eraseStrokes, setEraseStrokes,
  eraseErase, setEraseErase,
  eraser = true,
  modeAddLabel = '涂抹',
  modeEraseLabel = '橡皮擦',
}) {
  return (
    <>
      {eraser && (
        <div className="img-tools-field">
          <div className="img-tools-field-label"><span>涂抹方式</span></div>
          <div className="img-mode-switch" role="group" aria-label="涂抹方式">
            <button
              type="button"
              className={!eraseErase ? 'on' : ''}
              onClick={() => setEraseErase(false)}
            >
              {modeAddLabel}
            </button>
            <button
              type="button"
              className={eraseErase ? 'on' : ''}
              onClick={() => setEraseErase(true)}
            >
              {modeEraseLabel}
            </button>
          </div>
        </div>
      )}
      <div className="img-tools-field">
        <div className="img-tools-field-label">
          <span>画笔大小</span><b>{eraseSize}px</b>
        </div>
        <Slider min={8} max={150} value={eraseSize}
          onChange={(v) => setEraseSize(Number(v))} />
      </div>
      <div className="img-brush-bar">
        <span className="cnt">
          {tool === 'cutout' ? '修饰笔画' : '掩膜'} <b>{eraseStrokes.length}</b> 笔
        </span>
        <div className="acts">
          <button
            type="button"
            className="img-mini-btn"
            title="撤销一笔 (Ctrl+Z)"
            disabled={!eraseStrokes.length}
            onClick={() => setEraseStrokes((prev) => prev.slice(0, -1))}
          >
            <UndoOutlined />
            <span>撤销</span>
          </button>
          <button
            type="button"
            className="img-mini-btn"
            title="清除全部"
            disabled={!eraseStrokes.length}
            onClick={() => setEraseStrokes([])}
          >
            <ClearOutlined />
            <span>清除</span>
          </button>
        </div>
      </div>
    </>
  );
}
