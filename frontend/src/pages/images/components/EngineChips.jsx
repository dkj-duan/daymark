export default function EngineChips({ cvLama, cvShiftmap, nowmAlgo, setNowmAlgo }) {
  return (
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
  );
}
