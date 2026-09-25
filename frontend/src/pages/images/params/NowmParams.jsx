import { Button, Slider } from 'antd';
import { ClearOutlined, UndoOutlined } from '@ant-design/icons';
import EngineChips from '../components/EngineChips.jsx';

export default function NowmParams({
  cvReady, installingCv, installCv,
  cvLama, cvShiftmap, nowmAlgo, setNowmAlgo,
  nowmRadius, setNowmRadius,
  nowmAreas, setNowmAreas,
}) {
  return (
    <>
      <h4>去水印</h4>
      <div className="img-tools-hint">
        在预览图上<b>拖拽框选</b>水印区域（可框多个），点「开始处理」用修补算法填掉水印。
        适合<b>小面积</b>水印；框选略大于水印笔画效果最佳。
      </div>
      {cvReady === false && (
        <div className="img-tools-hint" style={{
          padding: '8px 10px', borderRadius: 8,
          background: 'rgba(37,99,235,.08)', border: '1px dashed rgba(37,99,235,.4)',
        }}>
          去水印引擎（OpenCV，约 40MB）未安装。
          <Button size="small" type="primary" style={{ marginLeft: 8 }}
            loading={installingCv} onClick={installCv}>
            一键安装
          </Button>
        </div>
      )}
      <EngineChips cvLama={cvLama} cvShiftmap={cvShiftmap} nowmAlgo={nowmAlgo} setNowmAlgo={setNowmAlgo} />
      <div className="img-tools-field">
        <div className="img-tools-field-label"><span>修补半径</span><b>{nowmRadius}px</b></div>
        <Slider min={2} max={20} value={nowmRadius} onChange={(v) => setNowmRadius(Number(v))} />
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">
          <span>已框选区域</span><b>{nowmAreas.length} 个</b>
        </div>
        <div className="img-tools-chip-row">
          <button type="button" className="img-tools-chip" disabled={!nowmAreas.length}
            onClick={() => setNowmAreas((prev) => prev.slice(0, -1))}>
            <UndoOutlined /> 撤销上一个
          </button>
          <button type="button" className="img-tools-chip" disabled={!nowmAreas.length}
            onClick={() => setNowmAreas([])}>
            <ClearOutlined /> 全部清除
          </button>
        </div>
      </div>
    </>
  );
}
