import ModelDownloadBox from './ModelDownloadBox.jsx';

export default function EngineChips({ cvLama, cvShiftmap, nowmAlgo, setNowmAlgo }) {
  return (
    <>
      <div className="img-tools-field">
        <div className="img-tools-field-label"><span>修补算法</span></div>
        <div className="img-tools-chip-row">
          {cvLama && (
            <button type="button"
              className={`img-tools-chip${nowmAlgo === 'lama' ? ' on' : ''}`}
              onClick={() => setNowmAlgo('lama')}>AI 修补（最佳）</button>
          )}
          {cvShiftmap && (
            <button type="button"
              className={`img-tools-chip${nowmAlgo === 'shiftmap' ? ' on' : ''}`}
              onClick={() => setNowmAlgo('shiftmap')}>纹理修补</button>
          )}
          <button type="button"
            className={`img-tools-chip${nowmAlgo === 'telea' ? ' on' : ''}`}
            onClick={() => setNowmAlgo('telea')}>Telea（快）</button>
          <button type="button"
            className={`img-tools-chip${nowmAlgo === 'ns' ? ' on' : ''}`}
            onClick={() => setNowmAlgo('ns')}>Navier-Stokes</button>
        </div>
      </div>
      {!cvLama && (
        <ModelDownloadBox
          modelKey="lama"
          title="LaMa AI 修补模型"
          sizeMb={198}
          note="精简包未内置。下载后解锁最佳无痕修补；不下载也可直接用 Telea 等算法。"
        />
      )}
    </>
  );
}
