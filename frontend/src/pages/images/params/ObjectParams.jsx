import { useState } from 'react';
import { DownOutlined, RightOutlined } from '@ant-design/icons';
import BrushControls from '../components/BrushControls.jsx';
import EngineChips from '../components/EngineChips.jsx';

export default function ObjectParams({
  cvLama, cvShiftmap, nowmAlgo, setNowmAlgo,
  tool, eraseSize, setEraseSize,
  eraseStrokes, setEraseStrokes,
  eraseErase, setEraseErase,
}) {
  const [more, setMore] = useState(false);
  return (
    <>
      <h4>物体消除</h4>
      <div className="img-tools-hint">
        在图上<b>涂抹</b>要去掉的路人、电线、杂物，AI 重建背景。批量时同尺寸图共用掩膜。
      </div>
      <BrushControls
        tool={tool}
        eraseSize={eraseSize}
        setEraseSize={setEraseSize}
        eraseStrokes={eraseStrokes}
        setEraseStrokes={setEraseStrokes}
        eraseErase={eraseErase}
        setEraseErase={setEraseErase}
      />
      <button
        type="button"
        className="img-params-more"
        onClick={() => setMore((v) => !v)}
      >
        {more ? <DownOutlined /> : <RightOutlined />}
        修补算法
      </button>
      {more && (
        <div className="img-params-more-body">
          <EngineChips
            cvLama={cvLama} cvShiftmap={cvShiftmap}
            nowmAlgo={nowmAlgo} setNowmAlgo={setNowmAlgo}
          />
        </div>
      )}
    </>
  );
}
