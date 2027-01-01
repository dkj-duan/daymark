import { StopOutlined } from '@ant-design/icons';
import { Button } from 'antd';
import Particles from '../../../components/Particles.jsx';

export default function BusyOverlay({ busy, busyLabel, cancelState, onCancel }) {
  if (!busy) return null;
  return (
    <div className="img-busy-overlay">
      <div className="img-busy-card">
        {/* 等待动画：点阵聚成「照片」图标（相框+山与太阳），
            idle 让形状自己持续流动，不需要鼠标；指针也能推开 */}
        <div className="busy-pts" aria-hidden="true">
          <Particles shape="Photo" idle grain="Coarse" reach={70} force={40} />
        </div>
        <div role="status">
          <div className="img-busy-label">{cancelState === 'requested' ? '正在停止任务' : busyLabel}</div>
          <div className="img-busy-sub">
            {cancelState === 'requested' ? '当前图片处理完后停止' : '正在处理图片，请稍候…'}
          </div>
        </div>
        <div className="img-busy-bar"><span /></div>
        {onCancel && (
          <Button className="img-busy-cancel" icon={<StopOutlined />} onClick={onCancel}
            loading={cancelState === 'requesting'} disabled={cancelState === 'requested'}>
            {cancelState === 'requested' ? '已请求取消' : '取消任务'}
          </Button>
        )}
      </div>
    </div>
  );
}
